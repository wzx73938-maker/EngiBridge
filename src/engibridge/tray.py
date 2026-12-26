"""High-DPI Windows system tray icon and lifecycle controller for EngiBridge."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image as PILImage

logger = logging.getLogger(__name__)

GRAPHITE_BG: tuple[int, int, int, int] = (17, 20, 25, 255)  # #111419
GRAPHITE_BORDER: tuple[int, int, int, int] = (58, 68, 84, 255)  # #3A4454
SIGNAL_ORANGE: tuple[int, int, int, int] = (255, 90, 31, 255)  # #FF5A1F
WHITE_ACCENT: tuple[int, int, int, int] = (248, 250, 252, 255)  # #F8FAFC

IconFactory = Callable[[str, Any, str, Any], Any]


def _import_pystray() -> Any:
    import pystray  # type: ignore[import-untyped]

    return pystray


def create_tray_icon_image(size: int = 64) -> PILImage.Image:
    """Render the unified high-DPI EngiBridge precision-diamond emblem as an RGBA Pillow image.

    Matches ``packaging/engibridge.ico`` (dark graphite squircle, brushed-silver diamond ring
    with horizontal bridge pins, and faceted Signal Orange core) so the tray icon, exe icon,
    and Desktop shortcut share a single unmistakable industrial mark on dark & light taskbars.
    """
    from PIL import Image, ImageDraw

    target_size = max(16, int(size))
    scale = 4
    canvas_size = target_size * scale
    c = canvas_size / 2.0

    def s(coord: float) -> float:
        return coord * (canvas_size / 64.0)

    def _diamond(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
        return [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]

    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Outer anodized graphite squircle with high-contrast border
    draw.rounded_rectangle(
        (s(3.0), s(3.0), s(61.0), s(61.0)),
        radius=s(14.0),
        fill=GRAPHITE_BG,
        outline=GRAPHITE_BORDER,
        width=max(1, round(s(2.4))),
    )

    # Machined silver-white precision diamond ring
    r_out = s(21.5)
    r_in = s(15.0)
    draw.polygon(_diamond(c, c, r_out), fill=WHITE_ACCENT)
    draw.polygon(_diamond(c, c, r_in), fill=GRAPHITE_BG)

    # Isolation channels & horizontal bridge terminal pins
    gap_h = s(3.4)
    draw.rectangle((c - r_out - s(1.5), c - gap_h, c - r_in + s(1.5), c + gap_h), fill=GRAPHITE_BG)
    draw.rectangle((c + r_in - s(1.5), c - gap_h, c + r_out + s(1.5), c + gap_h), fill=GRAPHITE_BG)
    pin_h = s(1.8)
    draw.rounded_rectangle(
        (c - s(24.5), c - pin_h, c - s(11.5), c + pin_h),
        radius=s(0.9),
        fill=WHITE_ACCENT,
    )
    draw.rounded_rectangle(
        (c + s(11.5), c - pin_h, c + s(24.5), c + pin_h),
        radius=s(0.9),
        fill=WHITE_ACCENT,
    )

    # Luminous faceted Signal Orange center diamond core
    r_core = s(9.2)
    draw.polygon(_diamond(c, c, r_core), fill=SIGNAL_ORANGE)
    draw.polygon(
        [(c, c), (c - r_core, c), (c, c - r_core)],
        fill=(255, 148, 94, 255),
    )

    return img.resize((target_size, target_size), Image.Resampling.LANCZOS)


class TrayController:
    """Thread-safe wrapper around ``pystray.Icon`` running in a daemon thread."""

    def __init__(
        self,
        *,
        on_show: Callable[[], None],
        on_open_output: Callable[[], None],
        on_quit: Callable[[], None],
        title: str = "EngiBridge",
        name: str = "EngiBridge",
        icon_factory: IconFactory | None = None,
        image_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._on_show = on_show
        self._on_open_output = on_open_output
        self._on_quit = on_quit
        self._title = title
        self._name = name
        self._icon_factory = icon_factory
        self._image_factory = image_factory
        self._lock = threading.Lock()
        self._icon: Any = None
        self._thread: threading.Thread | None = None
        self._started = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._started and self._icon is not None

    def _safe_invoke(self, label: str, callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:  # noqa: BLE001
            logger.exception("System tray action '%s' failed", label)

    def _handle_show(self, _icon: Any = None, _item: Any = None) -> None:
        self._safe_invoke("show", self._on_show)

    def _handle_open_output(self, _icon: Any = None, _item: Any = None) -> None:
        self._safe_invoke("open_output", self._on_open_output)

    def _handle_quit(self, _icon: Any = None, _item: Any = None) -> None:
        self._safe_invoke("quit", self._on_quit)

    def _build_menu(self) -> Any:
        pystray = _import_pystray()

        return pystray.Menu(
            pystray.MenuItem("显示 EngiBridge", self._handle_show, default=True),
            pystray.MenuItem("打开默认输出目录", self._handle_open_output),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("彻底退出", self._handle_quit),
        )

    def start(self) -> bool:
        """Start the system tray icon in a background daemon thread (idempotent)."""
        with self._lock:
            if self._started:
                return True

        try:
            image = (
                self._image_factory()
                if self._image_factory is not None
                else create_tray_icon_image()
            )
            menu = self._build_menu()
            if self._icon_factory is not None:
                icon = self._icon_factory(self._name, image, self._title, menu)
            else:
                pystray = _import_pystray()
                icon = pystray.Icon(self._name, image, self._title, menu)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to initialize system tray icon", exc_info=True)
            return False

        thread = threading.Thread(
            target=self._run_icon,
            args=(icon,),
            name="engibridge-tray",
            daemon=True,
        )
        with self._lock:
            if self._started:
                with contextlib.suppress(Exception):
                    icon.stop()
                return True
            self._icon = icon
            self._thread = thread
            self._started = True

        thread.start()
        return True

    def _run_icon(self, icon: Any) -> None:
        try:
            icon.run()
        except Exception:  # noqa: BLE001
            logger.exception("System tray event loop exited unexpectedly")
        finally:
            with self._lock:
                if self._icon is icon:
                    self._icon = None
                    self._started = False

    def stop(self) -> None:
        """Stop the system tray icon cleanly without deadlocking (idempotent)."""
        with self._lock:
            icon = self._icon
            thread = self._thread
            self._icon = None
            self._thread = None
            self._started = False

        if icon is not None:
            with contextlib.suppress(Exception):
                icon.stop()

        if thread is not None and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=2.0)

    def notify(self, title: str, message: str) -> None:
        """Send a best-effort system tray toast notification."""
        with self._lock:
            icon = self._icon
        if icon is None:
            return
        with contextlib.suppress(Exception):
            if getattr(icon, "HAS_NOTIFICATION", True):
                icon.notify(message, title)


__all__ = [
    "GRAPHITE_BG",
    "GRAPHITE_BORDER",
    "SIGNAL_ORANGE",
    "WHITE_ACCENT",
    "TrayController",
    "create_tray_icon_image",
]
