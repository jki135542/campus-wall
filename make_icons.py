"""生成 PWA 图标（PNG）。用 Pillow 绘制，与 icon.svg 视觉一致。

用法：python make_icons.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "static" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

PAPER = (244, 239, 228)
INK = (27, 25, 23)
AMBER = (180, 83, 10)


def draw_icon(size: int, maskable: bool = False) -> Image.Image:
    """按 512 基准坐标绘制，再缩放到目标尺寸。"""
    base = 512
    img = Image.new("RGBA", (base, base), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 背景：maskable 版本铺满，普通版本带圆角
    if maskable:
        d.rectangle([0, 0, base, base], fill=PAPER)
    else:
        d.rounded_rectangle([0, 0, base - 1, base - 1], radius=96, fill=PAPER)

    # maskable 需要安全区，整体缩到中间 80%
    inset = 0 if maskable else 40
    scale = 0.8 if maskable else 1.0

    def pt(x: float, y: float) -> tuple[float, float]:
        cx, cy = base / 2, base / 2
        return (cx + (x - cx) * scale, cy + (y - cy) * scale)

    def w(v: float) -> float:
        return v * scale

    if not maskable:
        d.rounded_rectangle(
            [pt(inset, inset), pt(base - inset, base - inset)],
            radius=72,
            outline=INK,
            width=int(w(6)),
        )

    # 立柱与底座
    d.line([pt(256, 150), pt(256, 362)], fill=INK, width=int(w(14)))
    d.line([pt(196, 362), pt(316, 362)], fill=INK, width=int(w(14)))

    # 横梁
    d.line([pt(128, 196), pt(384, 196)], fill=AMBER, width=int(w(14)))

    # 左盘（琥珀）
    d.polygon([pt(128, 196), pt(96, 286), pt(160, 286)], outline=AMBER, width=int(w(12)))
    d.pieslice(
        [pt(88, 246), pt(168, 326)],
        start=0, end=180, fill=AMBER,
    )

    # 右盘（墨色）
    d.polygon([pt(384, 196), pt(352, 286), pt(416, 286)], outline=INK, width=int(w(12)))
    d.pieslice(
        [pt(344, 246), pt(424, 326)],
        start=0, end=180, fill=INK,
    )

    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    targets = [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("icon-maskable-512.png", 512, True),
        ("apple-touch-icon.png", 180, True),
    ]
    for name, size, maskable in targets:
        img = draw_icon(size, maskable)
        path = OUT / name
        img.save(path, "PNG", optimize=True)
        print(f"生成 {path.relative_to(OUT.parent.parent)}  {size}x{size}")


if __name__ == "__main__":
    main()
