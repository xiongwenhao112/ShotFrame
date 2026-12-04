# -*- coding: utf-8 -*-
"""图片合并引擎：把多张图片拼成一张成图。

三个维度：
- 排版 layout：vertical 纵向堆叠 / horizontal 横向并排 / grid 宫格
- 间距与留白：gap 图间距 / pad 外边距 / radius 圆角
- 背景 bg：预设纯色、#RRGGBB 自定义色或透明

只做缩放与排版，不改写图片内容。传入 frame_style 时先逐张加框再拼接，
就能把「多张截图」直接合成一张「多窗口长图」。
"""
import io
import os
from dataclasses import dataclass

from PIL import Image

from .core import frame_image
from .core import _rounded_mask as _core_rounded_mask

LAYOUTS = {
    "vertical":   {"name": "纵向拼接"},
    "horizontal": {"name": "横向拼接"},
    "grid":       {"name": "宫格拼接"},
}

ALIGNS = {
    "center": {"name": "居中"},
    "start":  {"name": "起始对齐"},
}

BG_PRESETS = {
    "white":       {"name": "纯白", "color": (255, 255, 255, 255)},
    "gray":        {"name": "浅灰", "color": (241, 242, 246, 255)},
    "dark":        {"name": "深空", "color": (38, 40, 46, 255)},
    "transparent": {"name": "透明", "color": (0, 0, 0, 0)},
}

MAX_PIXELS = 120_000_000     # 超大拼图的内存保护线
MAX_UPSCALE = 3.0            # 统一尺寸时最多放大 3 倍，避免糊成一团


@dataclass
class MergeStyle:
    layout: str = "vertical"     # LAYOUTS key
    cols: int = 2                # 宫格列数
    gap: int = 16                # 图与图之间的间距
    pad: int = 24                # 画布外边距
    bg: object = "white"         # BG_PRESETS key / "#RRGGBB" / (r,g,b) / (r,g,b,a)
    align: str = "center"        # ALIGNS key
    radius: int = 0              # 每张图的圆角（0 为直角）
    max_width: int = 0           # 成图最大宽度，0 表示不限制
    unify: bool = False          # 纵向统一宽度 / 横向统一高度
    frame_style: object = None   # 传入 core.FrameStyle 则先逐张加框


# ---------------------------------------------------------------- 参数解析

def bg_color(style):
    """解析背景，返回 RGBA 四元组。"""
    bg = style.bg
    if isinstance(bg, str):
        if bg in BG_PRESETS:
            return BG_PRESETS[bg]["color"]
        s = bg.strip().lstrip("#")
        if len(s) == 6:
            try:
                return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
            except ValueError:
                pass
        return BG_PRESETS["white"]["color"]
    colors = tuple(bg)
    if len(colors) >= 4:
        return colors[:4]
    return colors[:3] + (255,)


def is_transparent(style):
    return bg_color(style)[3] == 0


# ---------------------------------------------------------------- 缩放工具

def _fit_width(im, width):
    """按目标宽度等比缩放（放大倍数受 MAX_UPSCALE 限制）。"""
    if width <= 0 or im.width == width:
        return im
    ratio = width / float(im.width)
    if ratio > 1:
        ratio = min(ratio, MAX_UPSCALE)
    w = max(1, int(round(im.width * ratio)))
    h = max(1, int(round(im.height * ratio)))
    return im.resize((w, h), Image.LANCZOS)


def _fit_height(im, height):
    """按目标高度等比缩放。"""
    if height <= 0 or im.height == height:
        return im
    ratio = height / float(im.height)
    if ratio > 1:
        ratio = min(ratio, MAX_UPSCALE)
    w = max(1, int(round(im.width * ratio)))
    h = max(1, int(round(im.height * ratio)))
    return im.resize((w, h), Image.LANCZOS)


def _prepare(images, style):
    """统一转 RGBA，需要时先逐张加框。"""
    out = []
    for im in images:
        im = im.convert("RGBA")
        if style.frame_style is not None:
            im = frame_image(im, style.frame_style).convert("RGBA")
        out.append(im)
    return out


def _shrink(imgs, factor):
    if factor >= 1.0:
        return imgs
    out = []
    for im in imgs:
        w = max(1, int(round(im.width * factor)))
        h = max(1, int(round(im.height * factor)))
        out.append(im.resize((w, h), Image.LANCZOS))
    return out


def _build_rows(imgs, layout, cols):
    """把图片按排版切成「行」，每行若干张。"""
    if layout == "vertical":
        return [[im] for im in imgs]
    if layout == "horizontal":
        return [list(imgs)]
    cols = max(1, min(int(cols or 1), len(imgs)))
    return [list(imgs[i:i + cols]) for i in range(0, len(imgs), cols)]


def _geometry(imgs, style, gap, pad):
    """算出每行每格的尺寸与整幅画布大小。"""
    layout = style.layout if style.layout in LAYOUTS else "vertical"
    rows = _build_rows(imgs, layout, style.cols)
    ncols = max(len(row) for row in rows)
    # 宫格按列取最大宽度，同一列的图片才会左右对齐
    col_w = [0] * ncols
    if layout == "grid":
        for row in rows:
            for c, im in enumerate(row):
                col_w[c] = max(col_w[c], im.width)
    cell_w = [[(col_w[c] if layout == "grid" else im.width)
               for c, im in enumerate(row)] for row in rows]
    cell_h = [[im.height for im in row] for row in rows]
    row_w = [sum(cw) + gap * (len(cw) - 1) for cw in cell_w]
    row_h = [max(ch) for ch in cell_h]
    widest = max(row_w)
    return {
        "rows": rows, "cell_w": cell_w, "row_w": row_w, "row_h": row_h,
        "widest": widest,
        "width": pad * 2 + widest,
        "height": pad * 2 + sum(row_h) + gap * (len(rows) - 1),
    }


# ---------------------------------------------------------------- 主渲染

def merge_images(images, style=None):
    """把多张 PIL Image 拼成一张，返回 RGB（透明背景时为 RGBA）。"""
    style = style or MergeStyle()
    images = [im for im in images if im is not None]
    if not images:
        raise ValueError("没有可合并的图片")

    imgs = _prepare(images, style)
    gap = max(0, int(style.gap))
    pad = max(0, int(style.pad))
    align = style.align if style.align in ALIGNS else "center"
    layout = style.layout if style.layout in LAYOUTS else "vertical"

    if layout == "vertical" and style.unify:
        target = max(im.width for im in imgs)
        imgs = [_fit_width(im, target) for im in imgs]
    elif layout == "horizontal" and style.unify:
        target = max(im.height for im in imgs)
        imgs = [_fit_height(im, target) for im in imgs]

    # 超大拼图先整体降采样，避免一次性吃掉几个 G 内存
    geo = _geometry(imgs, style, gap, pad)
    for _ in range(3):
        area = geo["width"] * geo["height"]
        if area <= MAX_PIXELS:
            break
        imgs = _shrink(imgs, (MAX_PIXELS / float(area)) ** 0.5)
        geo = _geometry(imgs, style, gap, pad)

    canvas_w = max(1, geo["width"])
    canvas_h = max(1, geo["height"])
    canvas = Image.new("RGBA", (canvas_w, canvas_h), bg_color(style))

    radius_base = max(0, int(style.radius))
    y = pad
    for r, row in enumerate(geo["rows"]):
        # 整行在画布里居中（起始对齐时靠左）
        x = pad + ((geo["widest"] - geo["row_w"][r]) // 2
                   if align == "center" else 0)
        for i, im in enumerate(row):
            cw = geo["cell_w"][r][i]
            ox = x + ((cw - im.width) // 2 if align == "center" else 0)
            oy = y + ((geo["row_h"][r] - im.height) // 2
                      if align == "center" else 0)
            rad = min(radius_base, im.width // 2, im.height // 2)
            if rad > 0:
                canvas.paste(im, (ox, oy), _core_rounded_mask(im.size, rad))
            else:
                canvas.paste(im, (ox, oy))
            x += cw + gap
        y += geo["row_h"][r] + gap

    if style.max_width > 0 and canvas.width > style.max_width:
        ratio = style.max_width / float(canvas.width)
        canvas = canvas.resize(
            (max(1, int(canvas.width * ratio)),
             max(1, int(round(canvas.height * ratio)))), Image.LANCZOS)

    return canvas if is_transparent(style) else canvas.convert("RGB")


# ---------------------------------------------------------------- 文件处理

def default_out_path(paths, out_dir=None):
    """默认输出：首张图片同目录的「合并/首张名字-合并.png」，重名自动加序号。"""
    first = os.path.abspath(paths[0])
    base = os.path.splitext(os.path.basename(first))[0] or "合并"
    folder = out_dir or os.path.join(os.path.dirname(first), "合并")
    dst = os.path.join(folder, base + "-合并.png")
    n = 2
    while os.path.exists(dst):
        dst = os.path.join(folder, "%s-合并-%d.png" % (base, n))
        n += 1
    return dst


def merge_files(paths, out_path=None, style=None, out_dir=None):
    """合并多个图片文件，返回输出路径。"""
    style = style or MergeStyle()
    paths = [p for p in paths if p]
    if not paths:
        raise ValueError("没有可合并的图片")
    imgs = []
    for p in paths:
        with Image.open(p) as raw:
            imgs.append(raw.copy())
    dst = os.path.abspath(out_path) if out_path else default_out_path(
        paths, out_dir)
    parent = os.path.dirname(dst)
    if parent:
        os.makedirs(parent, exist_ok=True)
    out = merge_images(imgs, style)
    if dst.lower().endswith((".jpg", ".jpeg")):
        out.convert("RGB").save(dst, "JPEG", quality=92)
    else:
        out.save(dst, "PNG", optimize=True)
    return dst


def merge_bytes(items, fmt_hint="png", style=None):
    """合并内存图片字节列表，返回 (新字节, 宽, 高)。"""
    style = style or MergeStyle()
    imgs = []
    for data in items:
        with Image.open(io.BytesIO(data)) as raw:
            imgs.append(raw.copy())
    out = merge_images(imgs, style)
    buf = io.BytesIO()
    if fmt_hint in ("jpg", "jpeg") and not is_transparent(style):
        out.save(buf, "JPEG", quality=92)
    else:
        out.save(buf, "PNG", optimize=True)
    return buf.getvalue(), out.width, out.height
