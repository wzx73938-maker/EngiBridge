"""Unit tests for v2 Windows system tray, close interception, and NativeApi lifecycle."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
from typing import Any

import pytest

from engibridge.api.events import EventBus
from engibridge.app import NativeApi, bind_close_interception
from engibridge.tray import (
    GRAPHITE_BG,
    SIGNAL_ORANGE,
    WHITE_ACCENT,
    TrayController,
    create_tray_icon_image,
)


class FakeTrayIcon:
    """In-memory pystray.Icon test double."""

    HAS_NOTIFICATION = True

    def __init__(self, name: str, icon: Any, title: str, menu: Any) -> None:
        self.name = name
        self.icon = icon
        self.title = title
        self.menu = menu
        self.run_started = threading.Event()
        self.stop_event = threading.Event()
        self.run_calls = 0
        self.stop_calls = 0
        self.notifications: list[tuple[str, str | None]] = []
        self.fail_notify = False

    def run(self) -> None:
        self.run_calls += 1
        self.run_started.set()
        self.stop_event.wait(timeout=5.0)

    def stop(self) -> None:
        self.stop_calls += 1
        self.stop_event.set()

    def notify(self, message: str, title: str | None = None) -> None:
        if self.fail_notify:
            raise RuntimeError("toast unavailable")
        self.notifications.append((message, title))


class FakeEventSlot:
    """Simple += event list mimicking pywebview Event."""

    def __init__(self) -> None:
        self.handlers: list[Any] = []

    def __iadd__(self, fn: Any) -> FakeEventSlot:
        self.handlers.append(fn)
        return self


class FakeEvents:
    def __init__(self) -> None:
        self.closing = FakeEventSlot()
        self.minimized = FakeEventSlot()
        self.maximized = FakeEventSlot()
        self.restored = FakeEventSlot()


class FakeWindow:
    """In-memory PyWebView window double recording all lifecycle calls."""

    def __init__(self) -> None:
        self.events = FakeEvents()
        self.calls: list[str] = []
        self.dialog_calls: list[tuple[Any, bool]] = []
        self.dialog_result: Any = None
        self.minimized = False

    def minimize(self) -> None:
        self.calls.append("minimize")
        self.minimized = True

    def maximize(self) -> None:
        self.calls.append("maximize")
        self.minimized = False

    def restore(self) -> None:
        self.calls.append("restore")
        self.minimized = False

    def hide(self) -> None:
        self.calls.append("hide")

    def show(self) -> None:
        self.calls.append("show")

    def destroy(self) -> None:
        self.calls.append("destroy")

    def create_file_dialog(self, dialog_type: Any, allow_multiple: bool = False) -> Any:
        self.dialog_calls.append((dialog_type, allow_multiple))
        return self.dialog_result


class FakeTrayHandle:
    def __init__(self) -> None:
        self.stop_calls = 0

    def stop(self) -> None:
        self.stop_calls += 1


class FakeJobManagerWithShutdown:
    def __init__(self) -> None:
        self.shutdown_calls = 0

    def shutdown_all(self) -> None:
        self.shutdown_calls += 1


def test_tray_module_uses_lazy_imports_only() -> None:
    """Importing engibridge.tray must NOT eagerly import PIL or pystray."""
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, engibridge.tray; "
                "assert 'PIL' not in sys.modules, 'PIL imported eagerly'; "
                "assert 'pystray' not in sys.modules, 'pystray imported eagerly'"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_create_tray_icon_image_high_dpi_emblem() -> None:
    img = create_tray_icon_image()
    assert img.size == (64, 64)
    assert img.mode == "RGBA"

    pixels = [img.getpixel((x, y)) for y in range(64) for x in range(64)]
    # Rounded corners must be transparent
    assert img.getpixel((0, 0))[3] == 0
    assert img.getpixel((63, 63))[3] == 0

    # Non-empty alpha content
    opaque_pixels = [px for px in pixels if px[3] > 200]
    assert len(opaque_pixels) > 2500

    # Contains dark graphite base, Signal Orange chevron, and white accent pixels
    assert GRAPHITE_BG in pixels
    orange_matches = [
        px for px in pixels if px[3] > 200 and px[0] >= 245 and 80 <= px[1] <= 100 and px[2] <= 45
    ]
    assert SIGNAL_ORANGE in pixels
    assert len(orange_matches) >= 80
    assert WHITE_ACCENT in pixels

    # Custom sizes work and tiny sizes are clamped cleanly
    img_128 = create_tray_icon_image(128)
    assert img_128.size == (128, 128)
    assert img_128.mode == "RGBA"
    assert create_tray_icon_image(4).size == (16, 16)


def test_tray_controller_lifecycle_menu_callbacks_and_idempotency() -> None:
    created_icons: list[FakeTrayIcon] = []
    events: list[str] = []

    def factory(name: str, icon: Any, title: str, menu: Any) -> FakeTrayIcon:
        fake = FakeTrayIcon(name, icon, title, menu)
        created_icons.append(fake)
        return fake

    ctrl = TrayController(
        on_show=lambda: events.append("show"),
        on_open_output=lambda: events.append("open_output"),
        on_quit=lambda: events.append("quit"),
        icon_factory=factory,
    )

    # Start is idempotent
    assert ctrl.start() is True
    assert ctrl.start() is True
    assert len(created_icons) == 1
    icon = created_icons[0]
    assert icon.run_started.wait(timeout=2.0)
    assert ctrl.is_running is True
    assert icon.name == "EngiBridge"
    assert icon.title == "EngiBridge"
    assert icon.icon.size == (64, 64)

    # Inspect menu structure and trigger callbacks
    items = list(icon.menu.items)
    assert len(items) == 4
    show_item, open_item, sep_item, quit_item = items
    assert show_item.text == "显示 EngiBridge"
    assert show_item.default is True
    assert open_item.text == "打开默认输出目录"
    assert sep_item.text == "- - - -" or sep_item._text is None or str(sep_item) == "- - - -"
    assert quit_item.text == "彻底退出"

    show_item(icon)
    open_item(icon)
    quit_item(icon)
    assert events == ["show", "open_output", "quit"]

    # Best-effort notification forwards (message, title) and never raises on error
    ctrl.notify("EngiBridge", "转换完成")
    assert icon.notifications == [("转换完成", "EngiBridge")]
    icon.fail_notify = True
    ctrl.notify("EngiBridge", "ignored error")

    # Stop is idempotent and never raises when called multiple times
    ctrl.stop()
    ctrl.stop()
    assert icon.stop_calls == 1
    assert ctrl.is_running is False
    # Notify after stop is a no-op
    ctrl.notify("EngiBridge", "after stop")


def test_tray_controller_stop_from_inside_quit_callback_does_not_deadlock() -> None:
    created: list[FakeTrayIcon] = []
    quit_ran = threading.Event()
    controller_box: list[TrayController] = []

    def on_quit() -> None:
        controller_box[0].stop()
        quit_ran.set()

    def factory(name: str, icon: Any, title: str, menu: Any) -> FakeTrayIcon:
        fake = FakeTrayIcon(name, icon, title, menu)
        created.append(fake)
        return fake

    ctrl = TrayController(
        on_show=lambda: None,
        on_open_output=lambda: None,
        on_quit=on_quit,
        icon_factory=factory,
    )
    controller_box.append(ctrl)
    assert ctrl.start() is True
    icon = created[0]
    assert icon.run_started.wait(timeout=2.0)

    # Simulate invoking quit callback directly from the tray thread context
    quit_item = list(icon.menu.items)[-1]
    t = threading.Thread(target=quit_item, args=(icon,), daemon=True)
    t.start()
    t.join(timeout=2.0)
    assert not t.is_alive()
    assert quit_ran.is_set()
    assert icon.stop_calls == 1
    assert ctrl.is_running is False


def test_native_api_close_behavior_ask_emits_event_and_blocks_closing() -> None:
    bus = EventBus()
    q: asyncio.Queue[dict[str, Any]] = bus.subscribe()
    win = FakeWindow()
    tray = FakeTrayHandle()
    jobs = FakeJobManagerWithShutdown()

    api = NativeApi(
        event_bus=bus,
        get_close_behavior=lambda: "ask",
        tray=tray,
        jobs=jobs,
    )
    api.attach(win)

    assert api.request_close() == "ask"
    ev1 = q.get_nowait()
    assert ev1["type"] == "window.close_requested"
    assert ev1["payload"] == {}
    assert win.calls == []
    assert tray.stop_calls == 0
    assert jobs.shutdown_calls == 0
    assert api.allow_destroy is False

    # Backwards-compatible close() delegates to request_close()
    assert api.close() == "ask"
    ev2 = q.get_nowait()
    assert ev2["type"] == "window.close_requested"

    # OS close / Alt+F4 handler blocks premature destruction
    assert api.on_closing() is False
    ev3 = q.get_nowait()
    assert ev3["type"] == "window.close_requested"
    assert "destroy" not in win.calls


def test_native_api_close_behavior_tray_hides_window_and_blocks_closing() -> None:
    bus = EventBus()
    q = bus.subscribe()
    win = FakeWindow()
    tray = FakeTrayHandle()
    jobs = FakeJobManagerWithShutdown()

    api = NativeApi(
        event_bus=bus,
        get_close_behavior=lambda: "tray",
        tray=tray,
        jobs=jobs,
    )
    api.attach(win)

    assert api.request_close() == "tray"
    assert win.calls == ["hide"]
    assert q.empty()
    assert tray.stop_calls == 0
    assert jobs.shutdown_calls == 0

    # OS close / Alt+F4 hides to tray and cancels window destruction
    assert api.on_closing() is False
    assert win.calls == ["hide", "hide"]
    assert api.allow_destroy is False

    # Restoring from tray shows window; also calls restore() if minimized
    api.show_window()
    assert win.calls[-1] == "show"
    api.minimize()
    assert win.calls[-1] == "minimize"
    api.show_window()
    assert win.calls[-2:] == ["show", "restore"]


def test_native_api_close_behavior_exit_shuts_down_stops_tray_destroys_and_allows_closing() -> None:
    bus = EventBus()
    win = FakeWindow()
    tray = FakeTrayHandle()
    jobs = FakeJobManagerWithShutdown()

    api = NativeApi(
        event_bus=bus,
        get_close_behavior=lambda: "exit",
        tray=tray,
        jobs=jobs,
    )
    api.attach(win)

    assert api.on_closing() is True
    assert api.allow_destroy is True
    assert jobs.shutdown_calls == 1
    assert tray.stop_calls == 1
    assert win.calls == ["destroy"]

    # Re-entering on_closing or quit_app is safe and idempotent
    assert api.on_closing() is True
    api.quit_app()
    assert jobs.shutdown_calls == 1
    assert tray.stop_calls == 1
    assert win.calls == ["destroy"]


def test_native_api_quit_app_without_shutdown_all_and_live_behavior_switch() -> None:
    bus = EventBus()
    win = FakeWindow()
    tray = FakeTrayHandle()
    mode = {"value": "ask"}

    class PlainJobs:
        pass

    api = NativeApi(
        event_bus=bus,
        get_close_behavior=lambda: mode["value"],
        tray=tray,
        jobs=PlainJobs(),
    )
    api.attach(win)

    assert api.on_closing() is False
    mode["value"] = "tray"
    assert api.on_closing() is False
    assert win.calls == ["hide"]
    mode["value"] = "exit"
    assert api.on_closing() is True
    assert tray.stop_calls == 1
    assert win.calls == ["hide", "destroy"]


def test_bind_close_interception_with_real_pywebview_event() -> None:
    from webview.event import Event

    win = FakeWindow()
    mode = {"value": "ask"}
    api = NativeApi(event_bus=EventBus(), get_close_behavior=lambda: mode["value"])
    api.attach(win)

    closing_event = Event(win, should_lock=True)
    win.events.closing = closing_event  # type: ignore[assignment]
    bind_close_interception(win, api)

    # In pywebview, Event.set() returns True when any handler returns False (i.e. cancel close)
    assert closing_event.set() is True  # ask -> cancel close

    mode["value"] = "tray"
    assert closing_event.set() is True  # tray -> cancel close
    assert win.calls == ["hide"]

    mode["value"] = "exit"
    assert closing_event.set() is False  # exit -> allow close
    assert api.allow_destroy is True
    assert win.calls == ["hide", "destroy"]


def test_open_file_dialog_supports_multiple_and_single_and_choose_output_dir() -> None:
    import webview

    win = FakeWindow()
    api = NativeApi()
    assert api.open_file_dialog() == []
    assert api.choose_output_dir() is None

    api.attach(win)
    win.dialog_result = ("C:/cad/part1.step", "C:/cad/part2.stl")
    files = api.open_file_dialog(multiple=True)
    assert files == ["C:/cad/part1.step", "C:/cad/part2.stl"]
    assert win.dialog_calls[-1] == (webview.FileDialog.OPEN, True)

    # Default parameter is multiple=True
    files_default = api.open_file_dialog()
    assert files_default == ["C:/cad/part1.step", "C:/cad/part2.stl"]
    assert win.dialog_calls[-1] == (webview.FileDialog.OPEN, True)

    # Single-file override
    win.dialog_result = ("C:/cad/single.iges",)
    files_single = api.open_file_dialog(multiple=False)
    assert files_single == ["C:/cad/single.iges"]
    assert win.dialog_calls[-1] == (webview.FileDialog.OPEN, False)

    # Folder chooser
    win.dialog_result = ("C:/Exports",)
    chosen = api.choose_output_dir()
    assert chosen == "C:/Exports"
    assert win.dialog_calls[-1] == (webview.FileDialog.FOLDER, False)

    # Cancelled dialog returns empty / None
    win.dialog_result = None
    assert api.open_file_dialog() == []
    assert api.choose_output_dir() is None


def test_window_toggle_maximize_tracks_state() -> None:
    win = FakeWindow()
    api = NativeApi()
    api.attach(win)

    api.toggle_maximize()
    api.toggle_maximize()
    assert win.calls == ["maximize", "restore"]


@pytest.mark.parametrize("bad_behavior", ["", "unknown", "minimize"])
def test_invalid_close_behavior_falls_back_to_ask(bad_behavior: str) -> None:
    bus = EventBus()
    q = bus.subscribe()
    api = NativeApi(event_bus=bus, get_close_behavior=lambda: bad_behavior)
    assert api.request_close() == "ask"
    assert q.get_nowait()["type"] == "window.close_requested"
