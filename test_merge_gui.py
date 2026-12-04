# -*- coding: utf-8 -*-
"""GUI 合并流程测试：工具栏按钮状态 -> 合并对话框 -> 输出 -> 复制结果。

跑通打印 MERGE-OK 标记。
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from PIL import Image, ImageGrab  # noqa: E402

from shotframe.gui import App, MergeDialog  # noqa: E402

from test_fixtures import DATA, ensure_fixtures, make_sample  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
IMG1, IMG9, _DOCX = ensure_fixtures()
IMG3 = os.path.join(DATA, "image_merge3.png")


def main():
    if not os.path.exists(IMG3):
        make_sample(880, 500).save(IMG3)
    for name in os.listdir(os.path.join(DATA, "合并")) \
            if os.path.isdir(os.path.join(DATA, "合并")) else []:
        os.remove(os.path.join(DATA, "合并", name))

    app = App()
    state = {}

    def step_enqueue():
        app.add_paths([IMG1, IMG9, IMG3])
        n_img = sum(1 for it in app.queue if it.kind == "image")
        state["btn"] = app.merge_btn.cget("state")
        print("MERGE-OK enqueued images:", n_img,
              "merge button:", state["btn"])

    def step_open():
        # 少于两张时按钮禁用、提示引导
        app.clear_queue()
        app.add_paths([IMG1])
        print("MERGE-OK single image button:", app.merge_btn.cget("state"))
        app.add_paths([IMG9, IMG3])
        state["items"] = [it for it in app.queue if it.kind == "image"]
        state["dlg"] = MergeDialog(app, state["items"])
        dlg = state["dlg"]
        dlg.layout_var.set("宫格拼接")
        dlg._on_layout()
        dlg.cols_var.set("2")
        dlg.gap_var.set(10)
        dlg.pad_var.set(16)
        dlg.radius_var.set(8)
        dlg.bg_var.set("自定义色")
        dlg._on_bg()
        dlg.custom_bg = (250, 246, 240)
        dlg.frame_var.set(True)
        dlg.maxw_var.set("1600")
        style = dlg.collect_style()
        print("MERGE-OK dialog style:", style.layout, "cols=", style.cols,
              "gap=", style.gap, "pad=", style.pad, "bg=", style.bg,
              "framed:", style.frame_style is not None,
              "maxw=", style.max_width)
        dlg.start()
        print("MERGE-OK merging started, running:", dlg._running)
        app.root.after(200, wait_grid)

    def wait_grid():
        dlg = state["dlg"]
        if dlg._running:
            app.root.after(200, wait_grid)
            return
        out = app.last_image_out
        state["out1"] = out
        exists = bool(out) and os.path.exists(out)
        size = Image.open(out).size if exists else (0, 0)
        print("MERGE-OK grid output:", os.path.basename(out or ""),
              "exists:", exists, "size:", size,
              "copy btn:", app.copy_btn.cget("state"))
        # 宫格两列，宽度应约为两倍宽图
        print("MERGE-OK grid wider than single:", size[0] > 900)
        dlg.close()
        app.root.after(200, step_vertical)

    def step_vertical():
        dlg = MergeDialog(app, state["items"])
        dlg.layout_var.set("纵向拼接")
        dlg._on_layout()
        dlg.unify_var.set(True)
        dlg.frame_var.set(False)
        dlg.bg_var.set("浅灰")
        dlg._on_bg()
        dlg.start()
        state["dlg2"] = dlg
        app.root.after(200, wait_vertical)

    def wait_vertical():
        dlg = state["dlg2"]
        if dlg._running:
            app.root.after(200, wait_vertical)
            return
        out = app.last_image_out
        state["out2"] = out
        exists = bool(out) and os.path.exists(out)
        size = Image.open(out).size if exists else (0, 0)
        same_width = size[0] >= 1000   # 统一宽度后三图同宽
        print("MERGE-OK vertical output exists:", exists, "size:", size,
              "unified width:", same_width)
        # 复制合并结果回剪贴板（真实剪贴板往返）
        app.copy_result()
        back = ImageGrab.grabclipboard()
        ok_copy = back is not None and getattr(back, "size", None) == size
        print("MERGE-OK copy merged to clipboard:", ok_copy,
              "status:", app.status_var.get())
        dlg.close()
        app.root.after(200, finish)

    def finish():
        for path in (state.get("out1"), state.get("out2")):
            if path and os.path.exists(path):
                os.remove(path)
        folder = os.path.join(DATA, "合并")
        if os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
        if os.path.exists(IMG3):
            os.remove(IMG3)
        print("MERGE-OK closing")
        app.on_close()

    app.root.after(400, step_enqueue)
    app.root.after(900, step_open)
    app.run()
    print("MERGE-OK exited cleanly")


if __name__ == "__main__":
    main()
