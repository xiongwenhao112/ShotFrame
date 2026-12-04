# -*- coding: utf-8 -*-
"""合并功能回归测试：排版几何、背景/间距/圆角、文件输出与 CLI。"""
import io
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from PIL import Image  # noqa: E402

from shotframe.core import FrameStyle, make_sample  # noqa: E402
from shotframe.merge import (ALIGNS, BG_PRESETS, LAYOUTS, MergeStyle,  # noqa
                             bg_color, merge_bytes, merge_files,
                             merge_images)

FAILS = []


def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (tag, name, detail))
    if not cond:
        FAILS.append(name)


def solid(w, h, rgb):
    return Image.new("RGB", (w, h), rgb)


RED, GREEN, BLUE = (255, 0, 0), (0, 160, 0), (0, 0, 255)
WHITE = (255, 255, 255)


def px(im, x, y):
    return im.convert("RGB").getpixel((x, y))


# ---------------------------------------------------------------- 排版几何

def t_vertical():
    a, b = solid(100, 100, RED), solid(100, 100, BLUE)
    out = merge_images([a, b], MergeStyle(layout="vertical", gap=10, pad=10,
                                         bg="white"))
    check("纵向画布尺寸", out.size == (120, 230), str(out.size))
    check("纵向第一张位置", px(out, 60, 50) == RED, str(px(out, 60, 50)))
    check("纵向第二张位置", px(out, 60, 170) == BLUE, str(px(out, 60, 170)))
    check("纵向间距是背景色", px(out, 60, 115) == WHITE, str(px(out, 60, 115)))


def t_horizontal():
    a, b = solid(100, 60, RED), solid(60, 120, GREEN)
    out = merge_images([a, b], MergeStyle(layout="horizontal", gap=10, pad=0,
                                         bg="white"))
    check("横向画布尺寸", out.size == (170, 120), str(out.size))
    check("横向第一张居中于行高", px(out, 50, 60) == RED, str(px(out, 50, 60)))
    check("横向第二张位置", px(out, 140, 60) == GREEN, str(px(out, 140, 60)))
    check("横向间距是背景色", px(out, 105, 60) == WHITE, str(px(out, 105, 60)))


def t_grid():
    a, b, c = (solid(100, 60, RED), solid(140, 60, GREEN),
               solid(100, 80, BLUE))
    out = merge_images([a, b, c], MergeStyle(layout="grid", cols=2, gap=0,
                                            pad=0, bg="white"))
    check("宫格画布尺寸", out.size == (240, 140), str(out.size))
    check("宫格第一格", px(out, 50, 30) == RED, str(px(out, 50, 30)))
    check("宫格第二格", px(out, 120, 30) == GREEN, str(px(out, 120, 30)))
    check("宫格次行居中", px(out, 120, 100) == BLUE, str(px(out, 120, 100)))
    check("宫格末行留白", px(out, 20, 100) == WHITE, str(px(out, 20, 100)))
    # 列数超过图片数时按一行处理，不空转
    one_row = merge_images([a, b, c], MergeStyle(layout="grid", cols=9,
                                                gap=0, pad=0))
    check("宫格列数上限收敛", one_row.size == (340, 80), str(one_row.size))


def t_gap_pad():
    imgs = [solid(80, 50, RED), solid(80, 50, GREEN)]
    base = merge_images(imgs, MergeStyle(gap=0, pad=0))
    wider_gap = merge_images(imgs, MergeStyle(gap=30, pad=0))
    padded = merge_images(imgs, MergeStyle(gap=0, pad=20))
    check("间距只增加高度", wider_gap.size == (base.width, base.height + 30),
          str(wider_gap.size))
    check("外边距四边各加一份", padded.size == (base.width + 40,
                                          base.height + 40),
          str(padded.size))


def t_align():
    narrow, wide = solid(60, 40, RED), solid(200, 40, GREEN)
    center = merge_images([narrow, wide], MergeStyle(gap=0, pad=0,
                                                    align="center"))
    start = merge_images([narrow, wide], MergeStyle(gap=0, pad=0,
                                                   align="start"))
    check("居中时窄图两侧留白", px(center, 5, 20) == WHITE
          and px(center, 100, 20) == RED, str(px(center, 100, 20)))
    check("起始对齐时窄图靠左", px(start, 5, 20) == RED, str(px(start, 5, 20)))


def t_unify():
    small, big = solid(100, 40, RED), solid(200, 40, GREEN)
    out = merge_images([small, big], MergeStyle(unify=True, gap=0, pad=0))
    check("统一宽度后两图同宽", out.size == (200, 120), str(out.size))
    # 放大倍数受 MAX_UPSCALE 限制，避免把 10px 小图拉成糊图
    tiny = solid(10, 10, RED)
    out2 = merge_images([tiny, big], MergeStyle(unify=True, gap=0, pad=0))
    check("统一宽度放大有上限", out2.size == (200, 70), str(out2.size))


def t_max_width():
    imgs = [solid(100, 100, RED), solid(100, 100, BLUE)]
    out = merge_images(imgs, MergeStyle(gap=0, pad=10, max_width=60))
    check("成图最大宽度生效", out.width == 60 and out.height == 110,
          str(out.size))
    # 只缩放一次：60 宽里图宽 50，两侧各留 5px 边距
    edge = px(out, 2, 20)
    inside = px(out, 30, 20)
    check("最大宽度不重复缩放", inside[0] > 200 and inside[1] < 60
          and min(edge) > 240, "edge=%s inside=%s" % (edge, inside))


# ---------------------------------------------------------------- 样式参数

def t_bg():
    imgs = [solid(60, 60, RED)]
    trans = merge_images(imgs, MergeStyle(bg="transparent", pad=10))
    check("透明背景输出 RGBA", trans.mode == "RGBA", trans.mode)
    check("透明背景角上真透明", trans.getpixel((0, 0))[3] == 0,
          str(trans.getpixel((0, 0))))
    dark = merge_images(imgs, MergeStyle(bg="dark", pad=10))
    check("深空背景", px(dark, 2, 2) == (38, 40, 46), str(px(dark, 2, 2)))
    hexed = merge_images(imgs, MergeStyle(bg="#FFEEDD", pad=10))
    check("自定义 #RRGGBB 背景", px(hexed, 2, 2) == (255, 238, 221),
          str(px(hexed, 2, 2)))
    check("非法背景色回落纯白",
          bg_color(MergeStyle(bg="nonsense")) == BG_PRESETS["white"]["color"])


def t_radius():
    imgs = [solid(80, 80, RED), solid(80, 80, GREEN)]
    out = merge_images(imgs, MergeStyle(radius=20, pad=10, bg="white"))
    check("圆角不改变画布尺寸", out.size == (100, 196), str(out.size))
    check("圆角切掉角上像素", px(out, 11, 11) == WHITE, str(px(out, 11, 11)))
    check("圆角保留中心像素", px(out, 50, 50) == RED, str(px(out, 50, 50)))
    flat = merge_images(imgs, MergeStyle(radius=0, pad=10))
    check("零圆角保留角上像素", px(flat, 11, 11) == RED, str(px(flat, 11, 11)))


def t_frame_style():
    imgs = [make_sample(400, 260), make_sample(400, 260)]
    plain = merge_images(imgs, MergeStyle(gap=0, pad=0))
    framed = merge_images(imgs, MergeStyle(
        gap=0, pad=0, frame_style=FrameStyle(frame="browser", label="x")))
    check("先加框再合并尺寸变大", framed.width > plain.width
          and framed.height > plain.height,
          "%s -> %s" % (plain.size, framed.size))


def t_single_and_errors():
    one = merge_images([solid(40, 30, RED)], MergeStyle(pad=5))
    check("单图也能合并", one.size == (50, 40), str(one.size))
    try:
        merge_images([])
        ok = False
    except ValueError:
        ok = True
    check("空列表报 ValueError", ok)


def t_bytes():
    data = [io.BytesIO(), io.BytesIO()]
    solid(50, 50, RED).save(data[0], "PNG")
    solid(50, 50, GREEN).save(data[1], "PNG")
    blob, w, h = merge_bytes([d.getvalue() for d in data],
                             style=MergeStyle(gap=0, pad=0))
    check("内存合并返回字节", w == 50 and h == 100, "%dx%d" % (w, h))
    check("内存合并可打开", Image.open(io.BytesIO(blob)).size == (50, 100))


# ---------------------------------------------------------------- 文件与 CLI

def t_files():
    with tempfile.TemporaryDirectory() as td:
        p1 = os.path.join(td, "a.png")
        p2 = os.path.join(td, "b.jpg")
        solid(60, 60, RED).save(p1)
        solid(60, 60, GREEN).save(p2, "JPEG")
        dst = merge_files([p1, p2], None, MergeStyle(gap=4, pad=4))
        check("默认输出到 合并/ 目录",
              os.path.basename(os.path.dirname(dst)) == "合并"
              and os.path.basename(dst) == "a-合并.png", dst)
        check("默认输出可打开", Image.open(dst).size == (68, 132),
              str(Image.open(dst).size))
        dst2 = merge_files([p1, p2])
        check("重名自动加序号", os.path.basename(dst2) == "a-合并-2.png",
              os.path.basename(dst2))
        jpg = os.path.join(td, "out.jpg")
        merge_files([p1, p2], jpg, MergeStyle(bg="white"))
        check("指定 jpg 输出", Image.open(jpg).format == "JPEG",
              str(Image.open(jpg).format))
        try:
            merge_files([os.path.join(td, "missing.png")])
            ok = False
        except OSError:
            ok = True
        check("缺文件抛 OSError", ok)


def t_cli():
    from shotframe.cli import main as cli_main
    with tempfile.TemporaryDirectory() as td:
        p1 = os.path.join(td, "a.png")
        p2 = os.path.join(td, "b.png")
        p3 = os.path.join(td, "c.png")
        for i, p in enumerate((p1, p2, p3)):
            make_sample(400 + i * 40, 240).save(p)
        out = os.path.join(td, "v.png")
        code = cli_main([p1, p2, "--merge", "--merge-gap", "8",
                         "--merge-out", out])
        check("CLI 纵向合并返回码", code == 0 and os.path.exists(out))
        check("CLI 纵向合并尺寸", Image.open(out).size == (488, 536),
              str(Image.open(out).size))
        gout = os.path.join(td, "g.png")
        code = cli_main([td, "--merge", "--merge-layout", "grid",
                         "--merge-cols", "2", "--merge-bg", "#FFEEDD",
                         "--merge-out", gout])
        check("CLI 宫格合并返回码", code == 0 and os.path.exists(gout))
        fout = os.path.join(td, "f.png")
        code = cli_main([p1, p2, "--merge", "--merge-frame",
                         "--frame", "win11", "--bg", "grad-ocean",
                         "--merge-out", fout])
        check("CLI 先加框再合并", code == 0 and Image.open(fout).width > 480,
              str(Image.open(fout).size))
        b = cli_main([p1, p2, "--merge", "--merge-bg", "bogus",
                      "--merge-out", os.path.join(td, "b.png")])
        check("CLI 非法背景色回落", b == 0)
        only_doc = cli_main([os.path.join(td, "a.docx"), "--merge"])
        check("CLI 只有文稿时退出码非 0", only_doc == 1)
        # 非合并模式完全不受影响
        plain = cli_main([p1, "--frame", "plain", "--out", td])
        check("CLI 非合并模式正常", plain == 0)


def t_styles_meta():
    check("排版三种齐备", set(LAYOUTS) == {"vertical", "horizontal", "grid"})
    check("对齐两种齐备", set(ALIGNS) == {"center", "start"})
    check("背景预设含透明", "transparent" in BG_PRESETS)


def main():
    t_vertical()
    t_horizontal()
    t_grid()
    t_gap_pad()
    t_align()
    t_unify()
    t_max_width()
    t_bg()
    t_radius()
    t_frame_style()
    t_single_and_errors()
    t_bytes()
    t_files()
    t_cli()
    t_styles_meta()
    print("=" * 40)
    if FAILS:
        print("有 %d 项失败: %s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
