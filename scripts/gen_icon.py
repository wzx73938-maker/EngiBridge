"""Generate the multi-resolution Windows .ico icon for EngiBridge."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ICO_SIZES: tuple[tuple[int, int], ...] = (
    (16, 16),
    (24, 24),
    (32, 32),
    (48, 48),
    (64, 64),
    (128, 128),
    (256, 256),
)


def _rounded_mask(size: int, inset: float, radius: float) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle(
        (inset, inset, size - inset, size - inset),
        radius=radius,
        fill=255,
    )
    return mask


def render_engibridge_icon(size: int = 1024) -> Image.Image:
    """Render the EngiBridge precision-instrument emblem at high resolution."""
    S = max(256, int(size))
    c = S / 2.0
    inset = S * 0.055
    radius = S * 0.225

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    mask = _rounded_mask(S, inset, radius)

    # 1. Vertical anodized-graphite gradient base
    grad = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gpix = grad.load()
    assert gpix is not None
    top_rgb = (35, 42, 54)  # #232A36 machined slate top
    mid_rgb = (18, 22, 29)  # #12161D graphite core
    bot_rgb = (10, 12, 16)  # #0A0C10 obsidian bottom
    y0, y1 = int(inset), int(S - inset)
    span = max(1, y1 - y0)
    for y in range(S):
        t = max(0.0, min(1.0, (y - y0) / span))
        if t < 0.45:
            u = t / 0.45
            r = int(top_rgb[0] + (mid_rgb[0] - top_rgb[0]) * u)
            g = int(top_rgb[1] + (mid_rgb[1] - top_rgb[1]) * u)
            b = int(top_rgb[2] + (mid_rgb[2] - top_rgb[2]) * u)
        else:
            u = (t - 0.45) / 0.55
            r = int(mid_rgb[0] + (bot_rgb[0] - mid_rgb[0]) * u)
            g = int(mid_rgb[1] + (bot_rgb[1] - mid_rgb[1]) * u)
            b = int(mid_rgb[2] + (bot_rgb[2] - mid_rgb[2]) * u)
        for x in range(S):
            gpix[x, y] = (r, g, b, 255)

    img.paste(grad, (0, 0), mask)

    # 2. Subtle top-left metallic sheen & warm Signal Orange core aura
    aura = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ad = ImageDraw.Draw(aura)
    # Soft cool specular top highlight
    ad.ellipse(
        (S * 0.10, -S * 0.14, S * 0.90, S * 0.36),
        fill=(255, 255, 255, 22),
    )
    # Warm Signal Orange center ambient glow
    glow_r = S * 0.25
    ad.ellipse(
        (c - glow_r, c - glow_r, c + glow_r, c + glow_r),
        fill=(255, 90, 31, 68),
    )
    aura = aura.filter(ImageFilter.GaussianBlur(radius=S * 0.085))
    aura_clipped = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    aura_clipped.paste(aura, (0, 0), mask)
    img = Image.alpha_composite(img, aura_clipped)

    # 3. Precision engineering blueprint grid & corner calibration ticks
    grid = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    line_w = max(1, round(S * 0.0032))
    # Faint crosshairs through center
    gd.line(
        [(inset + S * 0.06, c), (S - inset - S * 0.06, c)], fill=(232, 236, 242, 20), width=line_w
    )
    gd.line(
        [(c, inset + S * 0.06), (c, S - inset - S * 0.06)], fill=(232, 236, 242, 20), width=line_w
    )
    # Faint concentric calibration ring
    ring_r = S * 0.335
    gd.ellipse(
        (c - ring_r, c - ring_r, c + ring_r, c + ring_r),
        outline=(232, 236, 242, 26),
        width=max(1, round(S * 0.004)),
    )
    # 4 corner L-shaped calibration brackets
    b_off = inset + S * 0.095
    b_len = S * 0.065
    b_w = max(2, round(S * 0.009))
    b_col = (232, 236, 242, 54)
    for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
        px = b_off if sx == 1 else S - b_off
        py = b_off if sy == 1 else S - b_off
        gd.line([(px, py), (px + sx * b_len, py)], fill=b_col, width=b_w)
        gd.line([(px, py), (px, py + sy * b_len)], fill=b_col, width=b_w)
    grid_clipped = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grid_clipped.paste(grid, (0, 0), mask)
    img = Image.alpha_composite(img, grid_clipped)

    # 4. Crisp outer squircle bevel + top specular hairline
    rim = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    bevel_w = max(2, round(S * 0.015))
    rd.rounded_rectangle(
        (inset, inset, S - inset, S - inset),
        radius=radius,
        outline=(78, 92, 114, 235),
        width=bevel_w,
    )
    # Inner bright hairline
    in2 = inset + bevel_w * 0.85
    rd.rounded_rectangle(
        (in2, in2, S - in2, S - in2),
        radius=max(1.0, radius - bevel_w * 0.85),
        outline=(255, 255, 255, 36),
        width=max(1, round(S * 0.005)),
    )
    img = Image.alpha_composite(img, rim)

    # 5. Central Emblem: Machined Diamond Ring + Horizontal Bridge Nodes + Signal Orange Core
    # Soft drop shadow under the geometric mark for crisp physical elevation
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)

    def _diamond_pts(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
        return [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]

    r_out = S * 0.305
    r_in = S * 0.215
    sh_off = S * 0.018
    sd.polygon(_diamond_pts(c, c + sh_off, r_out), fill=(0, 0, 0, 140))
    sd.polygon(_diamond_pts(c, c + sh_off, r_in), fill=(0, 0, 0, 0))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=S * 0.025))
    img = Image.alpha_composite(img, shadow)

    # Machined silver-white precision diamond ring (4 beveled facets for metallic depth)
    mark = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    md = ImageDraw.Draw(mark)
    # Top-left facet (bright brushed silver)
    md.polygon(
        [(c, c - r_out), (c - r_out, c), (c - r_in, c), (c, c - r_in)],
        fill=(248, 250, 252, 255),  # #F8FAFC
    )
    # Top-right facet (cool silver)
    md.polygon(
        [(c, c - r_out), (c + r_out, c), (c + r_in, c), (c, c - r_in)],
        fill=(226, 232, 240, 255),  # #E2E8F0
    )
    # Bottom-left facet (satin titanium)
    md.polygon(
        [(c - r_out, c), (c, c + r_out), (c, c + r_in), (c - r_in, c)],
        fill=(212, 220, 232, 255),  # #D4DCE8
    )
    # Bottom-right facet (anodized steel)
    md.polygon(
        [(c + r_out, c), (c, c + r_out), (c, c + r_in), (c + r_in, c)],
        fill=(186, 198, 214, 255),  # #BAC6D6
    )

    # Horizontal precision bridge channels & CNC-machined terminal pins
    # Carve crisp dark horizontal isolation channels across the left & right diamond waist
    gap_h = S * 0.044
    md.rectangle(
        (c - r_out - S * 0.02, c - gap_h, c - r_in + S * 0.02, c + gap_h), fill=(15, 19, 25, 255)
    )
    md.rectangle(
        (c + r_in - S * 0.02, c - gap_h, c + r_out + S * 0.02, c + gap_h), fill=(15, 19, 25, 255)
    )

    # Machined silver tapered bridge pins (left input node -> core -> right output node)
    pin_h = S * 0.021
    pin_r = pin_h * 0.5
    md.rounded_rectangle(
        (c - S * 0.355, c - pin_h, c - S * 0.168, c + pin_h),
        radius=pin_r,
        fill=(241, 245, 249, 255),
    )
    md.rounded_rectangle(
        (c + S * 0.168, c - pin_h, c + S * 0.355, c + pin_h),
        radius=pin_r,
        fill=(241, 245, 249, 255),
    )
    # Tiny precision endpoint dots (signal orange micro-dots on outer bridge terminals)
    dot_r = S * 0.014
    for dx in (-S * 0.355 + dot_r * 1.4, S * 0.355 - dot_r * 1.4):
        md.ellipse((c + dx - dot_r, c - dot_r, c + dx + dot_r, c + dot_r), fill=(255, 90, 31, 255))

    # Center Signal Orange luminous precision core (jewel-cut 4-facet diamond)
    r_core = S * 0.122
    # Subtle recessed dark seat bezel so orange pops cleanly
    md.polygon(_diamond_pts(c, c, r_core * 1.16), fill=(14, 17, 22, 235))
    # Lower-right deep signal orange (#E64810)
    md.polygon([(c, c), (c + r_core, c), (c, c + r_core)], fill=(230, 72, 16, 255))
    # Lower-left signature signal orange (#FF5A1F)
    md.polygon([(c, c), (c, c + r_core), (c - r_core, c)], fill=(255, 90, 31, 255))
    # Upper-right luminous orange (#FF7438)
    md.polygon([(c, c), (c, c - r_core), (c + r_core, c)], fill=(255, 116, 56, 255))
    # Upper-left bright specular orange (#FF945E)
    md.polygon([(c, c), (c - r_core, c), (c, c - r_core)], fill=(255, 148, 94, 255))

    # Crisp micro highlight line on outer diamond upper edges
    hl_w = max(1, round(S * 0.005))
    md.line(
        [
            (c - r_out * 0.84, c - r_out * 0.16),
            (c, c - r_out),
            (c + r_out * 0.84, c - r_out * 0.16),
        ],
        fill=(255, 255, 255, 225),
        width=hl_w,
    )

    img = Image.alpha_composite(img, mark)
    return img


def save_windows_ico(out_ico: Path) -> Path:
    master = render_engibridge_icon(1024)
    # Render crisp downsampled layers (small 16/24px icons get a tiny contrast sharpen)
    layers: list[Image.Image] = []
    for w, h in reversed(ICO_SIZES):
        resized = master.resize((w, h), Image.Resampling.LANCZOS)
        if w <= 32:
            # Slight unsharp mask keeps 16px/24px/32px taskbar icons razor sharp
            alpha = resized.getchannel("A")
            rgb = resized.convert("RGB").filter(
                ImageFilter.UnsharpMask(radius=0.8, percent=95, threshold=2)
            )
            resized = Image.merge("RGBA", (*rgb.split(), alpha))
        layers.append(resized)
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    # Pillow saves all provided append_images as exact frames inside the .ico
    layers[0].save(
        out_ico,
        format="ICO",
        sizes=[(im.width, im.height) for im in layers],
        append_images=layers[1:],
    )
    return out_ico


def render_preview_sheet(out_png: Path) -> None:
    """Create a temporary visual QA sheet on dark & light desktop backgrounds."""
    master = render_engibridge_icon(1024)
    sheet = Image.new("RGBA", (960, 420), (24, 28, 36, 255))
    sd = ImageDraw.Draw(sheet)
    # Left half: dark desktop wallpaper simulation; Right half: light wallpaper simulation
    sd.rectangle((0, 0, 480, 420), fill=(18, 24, 38, 255))
    sd.rectangle((480, 0, 960, 420), fill=(236, 240, 246, 255))

    for bx in (0, 480):
        big = master.resize((220, 220), Image.Resampling.LANCZOS)
        sheet.alpha_composite(big, (bx + 44, 52))
        x = bx + 300
        y = 56
        for sz in (96, 48, 32, 16):
            sm = master.resize((sz, sz), Image.Resampling.LANCZOS)
            sheet.alpha_composite(sm, (x, y))
            y += sz + 24

    sheet.save(out_png)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    ico_path = root / "packaging" / "engibridge.ico"
    save_windows_ico(ico_path)
    print(f"Generated {ico_path} ({ico_path.stat().st_size} bytes)")
