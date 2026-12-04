# -*- coding: utf-8 -*-
"""ShotFrame 图形界面：办公软件风格（工具栏 + 分组面板 + 状态栏）。"""
import datetime
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import colorchooser, filedialog

from PIL import Image, ImageGrab

from . import __version__
from .core import (BACKDROPS, FRAMES, IMAGE_EXTS, PAD_NAMES, FrameStyle,
                   frame_image, make_sample, process_image_file)
from .clipboard_out import copy_image_to_clipboard
from .docx_frame import process_docx
from .md_frame import process_markdown
from .merge import ALIGNS, BG_PRESETS, LAYOUTS, MergeStyle, merge_files

try:
    import customtkinter as ctk
    _HAS_CTK = True
except ImportError:
    _HAS_CTK = False

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    _HAS_DND = True
except ImportError:
    _HAS_DND = False

# ---------------- 办公风配色 ----------------
ACCENT = "#2468C2"          # 主蓝（按钮/选中）
ACCENT_DARK = "#1D549C"
PAGE_BG = "#ECEEF1"         # 窗体底
PANEL_BG = "#FFFFFF"        # 面板
PANEL_HEAD = "#F3F4F6"      # 面板标题条
TOOLBAR_BG = "#FAFBFC"
BORDER = "#D5D8DE"          # 1px 边框
HAIRLINE = "#EEF0F3"        # 行分隔
TEXT_MAIN = "#333A45"
TEXT_SUB = "#6B7482"
SELECT_BG = "#E8F0FB"       # 选中行
OK_GREEN = "#1E7E45"
ERR_RED = "#C23B3B"
R = 2                       # 全局圆角

REPO_URL = "https://github.com/xiongwenhao112/ShotFrame"

CONFIG_DIR = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "ShotFrame")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

FRAME_SHORT = {"mac": "Mac浅", "mac-dark": "Mac深", "win11": "Win11",
               "browser": "浏览器", "plain": "极简"}
FRAME_BY_SHORT = {v: k for k, v in FRAME_SHORT.items()}
PAD_BY_NAME = {v: k for k, v in PAD_NAMES.items()}
CUSTOM_SOLID = "自定义纯色"
CUSTOM_GRAD = "自定义渐变"
BACKDROP_NAMES = [v["name"] for v in BACKDROPS.values()] + [CUSTOM_SOLID,
                                                            CUSTOM_GRAD]
BACKDROP_BY_NAME = {v["name"]: k for k, v in BACKDROPS.items()}

# 合并对话框的中文名 <-> 内部键
LAYOUT_NAMES = [LAYOUTS[k]["name"] for k in ("vertical", "horizontal", "grid")]
LAYOUT_BY_NAME = {v["name"]: k for k, v in LAYOUTS.items()}
ALIGN_NAMES = [ALIGNS[k]["name"] for k in ("center", "start")]
ALIGN_BY_NAME = {v["name"]: k for k, v in ALIGNS.items()}
MERGE_BG_CUSTOM = "自定义色"
MERGE_BG_NAMES = [BG_PRESETS[k]["name"] for k in
                  ("white", "gray", "dark", "transparent")] + [MERGE_BG_CUSTOM]
MERGE_BG_BY_NAME = {v["name"]: k for k, v in BG_PRESETS.items()}
MERGE_BG_BY_NAME[MERGE_BG_CUSTOM] = "custom"
MERGE_MAXW = ["不限制", "1080", "1200", "1600", "2000"]


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def split_dnd_paths(data):
    paths, buf, brace = [], "", False
    for ch in data:
        if ch == "{":
            brace = True
        elif ch == "}":
            brace = False
            if buf:
                paths.append(buf)
                buf = ""
        elif ch == " " and not brace:
            if buf:
                paths.append(buf)
                buf = ""
        else:
            buf += ch
    if buf:
        paths.append(buf)
    return paths


def hex2rgb(s, default=(36, 104, 194)):
    try:
        s = s.lstrip("#")
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return default


def rgb2hex(c):
    return "#%02X%02X%02X" % tuple(c)


def contrast_text(rgb):
    """按背景亮度返回黑/白文字色，保证色块上的字始终可读。"""
    lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return "#1F242D" if lum > 150 else "#FFFFFF"


if _HAS_CTK and _HAS_DND:
    class _Root(ctk.CTk, TkinterDnD.DnDWrapper):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.TkdndVersion = TkinterDnD._require(self)
elif _HAS_CTK:
    _Root = ctk.CTk
elif _HAS_DND:
    _Root = TkinterDnD.Tk
else:
    _Root = tk.Tk


class QueueItem:
    __slots__ = ("path", "kind", "status", "row", "status_label", "note",
                 "out")

    def __init__(self, path):
        self.path = path
        low = path.lower()
        if low.endswith(".docx"):
            self.kind = "docx"
        elif low.endswith((".md", ".markdown")):
            self.kind = "md"
        else:
            self.kind = "image"
        self.status = "待处理"
        self.note = ""
        self.row = None
        self.status_label = None
        self.out = None                  # 处理结果文件路径


class App:
    def __init__(self):
        if _HAS_CTK:
            ctk.set_appearance_mode("light")
        root = _Root()
        self.root = root
        root.title("ShotFrame · 截图加框")
        root.geometry("1080x700")
        root.minsize(980, 620)
        root.configure(fg_color=PAGE_BG) if _HAS_CTK else None
        self._set_icon()

        cfg = load_config()
        self.f12 = self._mkfont(12)
        self.f12b = self._mkfont(12, "bold")
        self.f11 = self._mkfont(11)

        self.sample = make_sample()
        self.preview_src = self.sample
        self._preview_job = None
        self._fit_job = None
        self._frame_cache = None     # 全尺寸渲染缓存，缩放时只做快速缩略
        self.queue = []
        self.selected = None
        self.busy = False
        self.stop_flag = False
        self.last_output = None
        self.last_image_out = None       # 最近一张加框图，供复制回剪贴板

        self.custom_c1 = hex2rgb(cfg.get("custom_c1", "#2468C2"))
        self.custom_c2 = hex2rgb(cfg.get("custom_c2", "#EC4899"))
        self.presets = dict(cfg.get("presets", {}))   # 名称 -> 样式快照

        self._build_toolbar()
        self._build_body(cfg)
        self._build_statusbar()

        if _HAS_DND:
            for target in (root, self.queue_panel):
                target.drop_target_register(DND_FILES)
                target.dnd_bind("<<Drop>>", self.on_drop)
            self.queue_panel.dnd_bind("<<DropEnter>>", self._drag_on)
            self.queue_panel.dnd_bind("<<DropLeave>>", self._drag_off)

        root.bind("<Control-v>", self.on_paste_key)
        root.bind("<Control-V>", self.on_paste_key)
        root.bind("<Control-c>", self.on_copy_key)
        root.bind("<Control-C>", self.on_copy_key)

        self._refresh_preset_menu()
        self.on_backdrop_change()
        self.schedule_preview()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------------------ 基础

    @staticmethod
    def _mkfont(size, weight="normal"):
        if _HAS_CTK:
            return ctk.CTkFont(family="Microsoft YaHei UI", size=size,
                               weight=weight)
        return ("Microsoft YaHei UI", size, weight)

    def _set_icon(self):
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        ico = os.path.join(base, "assets", "icon.ico")
        if os.path.exists(ico):
            try:
                self.root.iconbitmap(ico)
            except tk.TclError:
                pass

    def _tool_btn(self, parent, text, command, primary=False, width=None):
        kw = dict(text=text, command=command, font=self.f12, height=28,
                  corner_radius=R)
        if width:
            kw["width"] = width
        if primary:
            kw.update(fg_color=ACCENT, hover_color=ACCENT_DARK,
                      text_color="#FFFFFF")
        else:
            kw.update(fg_color="transparent", hover_color="#E9ECF1",
                      text_color=TEXT_MAIN)
        return ctk.CTkButton(parent, **kw)

    @staticmethod
    def _divider(parent):
        f = ctk.CTkFrame(parent, width=1, height=20, fg_color="#D9DCE2",
                         corner_radius=0)
        f.pack(side="left", padx=6, pady=6)
        return f

    def _panel(self, parent, title):
        """带 1px 边框和标题条的分组面板，返回内容容器。"""
        outer = ctk.CTkFrame(parent, fg_color=PANEL_BG, corner_radius=R,
                             border_width=1, border_color=BORDER)
        head = ctk.CTkFrame(outer, fg_color=PANEL_HEAD, corner_radius=0,
                            height=26)
        head.pack(fill="x", padx=1, pady=(1, 0))
        head.pack_propagate(False)
        ctk.CTkLabel(head, text=title, font=self.f12b,
                     text_color=TEXT_MAIN).pack(side="left", padx=8)
        body = ctk.CTkFrame(outer, fg_color=PANEL_BG, corner_radius=0)
        body.pack(fill="both", expand=True, padx=1, pady=(0, 1))
        outer.head = head
        outer.body = body
        return outer

    # ------------------------------------------------------------ 工具栏

    def _build_toolbar(self):
        bar = ctk.CTkFrame(self.root, height=40, corner_radius=0,
                           fg_color=TOOLBAR_BG)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        line = ctk.CTkFrame(self.root, height=1, corner_radius=0,
                            fg_color=BORDER)
        line.pack(fill="x")

        self._tool_btn(bar, "添加文件", self.browse, width=76).pack(
            side="left", padx=(8, 2), pady=6)
        self._tool_btn(bar, "添加文件夹", self.browse_dir, width=88).pack(
            side="left", padx=2, pady=6)
        self._tool_btn(bar, "粘贴截图", self._do_paste, width=76).pack(
            side="left", padx=2, pady=6)
        self.merge_btn = self._tool_btn(bar, "合并图片",
                                        self.open_merge_dialog, width=76)
        self.merge_btn.pack(side="left", padx=2, pady=6)
        self.merge_btn.configure(state="disabled")
        self.clear_btn = self._tool_btn(bar, "清空列表", self.clear_queue,
                                        width=76)
        self.clear_btn.pack(side="left", padx=2, pady=6)
        self._divider(bar)
        self.go_btn = self._tool_btn(bar, "开始处理", self.start_processing,
                                     primary=True, width=92)
        self.go_btn.pack(side="left", padx=2, pady=6)
        self.go_btn.configure(state="disabled")
        self.stop_btn = self._tool_btn(bar, "停止", self.stop_processing,
                                       width=56)
        self.stop_btn.pack(side="left", padx=2, pady=6)
        self.stop_btn.configure(state="disabled")
        self._divider(bar)
        self.open_btn = self._tool_btn(bar, "打开输出位置", self.open_output,
                                       width=100)
        self.open_btn.pack(side="left", padx=2, pady=6)
        self.open_btn.configure(state="disabled")
        self.copy_btn = self._tool_btn(bar, "复制结果", self.copy_result,
                                       width=76)
        self.copy_btn.pack(side="left", padx=2, pady=6)
        self.copy_btn.configure(state="disabled")

        self._tool_btn(bar, "关于", self.show_about, width=52).pack(
            side="right", padx=8, pady=6)

    # ------------------------------------------------------------ 主体

    def _build_body(self, cfg):
        body = ctk.CTkFrame(self.root, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=8, pady=8)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=5)
        body.grid_rowconfigure(1, weight=4)

        self._build_settings(body, cfg)

        pv = self._panel(body, "预览")
        pv.grid(row=0, column=1, sticky="nsew")
        self._build_preview(pv)

        qp = self._panel(body, "文件队列")
        qp.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
        self.queue_panel = qp
        self._build_queue(qp)

    # ---- 设置面板
    def _build_settings(self, body, cfg):
        panel = self._panel(body, "样式设置")
        panel.grid(row=0, column=0, rowspan=2, sticky="nsw", padx=(0, 8))
        wrap = ctk.CTkScrollableFrame(panel.body, width=252,
                                      fg_color=PANEL_BG, corner_radius=0)
        wrap.pack(fill="both", expand=True)

        def caption(text, pady=(12, 3)):
            ctk.CTkLabel(wrap, text=text, font=self.f11,
                         text_color=TEXT_SUB, anchor="w").pack(
                fill="x", padx=10, pady=pady)

        caption("预设方案", pady=(8, 3))
        self.preset_sel = tk.StringVar(value=cfg.get("last_preset", ""))
        self.preset_menu = ctk.CTkOptionMenu(
            wrap, values=["（无预设）"], variable=self.preset_sel,
            command=self.apply_preset, font=self.f12,
            dropdown_font=self.f12, height=28, corner_radius=R,
            fg_color="#F2F3F6", button_color="#DDE1E8",
            button_hover_color="#CFD5DE", text_color=TEXT_MAIN)
        self.preset_menu.pack(fill="x", padx=10)
        prow = ctk.CTkFrame(wrap, fg_color="transparent")
        prow.pack(fill="x", padx=10, pady=(4, 0))
        ctk.CTkButton(prow, text="保存当前为预设", height=24, font=self.f11,
                      corner_radius=R, fg_color="#EEF0F6",
                      text_color=TEXT_MAIN, hover_color="#E2E4EE",
                      command=self.save_preset).pack(
            side="left", fill="x", expand=True, padx=(0, 4))
        ctk.CTkButton(prow, text="删除", width=48, height=24, font=self.f11,
                      corner_radius=R, fg_color="#EEF0F6",
                      text_color=TEXT_MAIN, hover_color="#E2E4EE",
                      command=self.delete_preset).pack(side="left")

        caption("窗口样式")
        self.frame_var = tk.StringVar(
            value=FRAME_SHORT.get(cfg.get("frame", "mac"), "Mac浅"))
        ctk.CTkSegmentedButton(
            wrap, values=list(FRAME_SHORT.values()), variable=self.frame_var,
            command=lambda _v: self.schedule_preview(), font=self.f11,
            height=26, corner_radius=R, border_width=1,
            fg_color="#E4E7EC", selected_color="#CBDDF5",
            selected_hover_color="#BDD3F0", unselected_color="#F2F3F6",
            unselected_hover_color="#E7EAEF",
            text_color=TEXT_MAIN).pack(fill="x", padx=10)

        caption("背景")
        bd_key = cfg.get("backdrop", "gray")
        if bd_key == "custom":
            bd_name = CUSTOM_GRAD if cfg.get("custom_type") == "gradient" \
                else CUSTOM_SOLID
        else:
            bd_name = BACKDROPS.get(bd_key, BACKDROPS["gray"])["name"]
        self.backdrop_var = tk.StringVar(value=bd_name)
        self.backdrop_menu = ctk.CTkOptionMenu(
            wrap, values=BACKDROP_NAMES, variable=self.backdrop_var,
            command=lambda _v: self.on_backdrop_change(), font=self.f12,
            dropdown_font=self.f12, height=28, corner_radius=R,
            fg_color="#F2F3F6", button_color="#DDE1E8",
            button_hover_color="#CFD5DE",
            text_color=TEXT_MAIN)
        self.backdrop_menu.pack(fill="x", padx=10)

        self.color_row = ctk.CTkFrame(wrap, fg_color="transparent")
        self.c1_btn = ctk.CTkButton(
            self.color_row, text="颜色1", width=70, height=24, font=self.f11,
            corner_radius=R, border_width=1, border_color=BORDER,
            fg_color=rgb2hex(self.custom_c1),
            hover_color=rgb2hex(self.custom_c1),
            text_color=contrast_text(self.custom_c1),
            command=lambda: self.pick_color(1))
        self.c1_btn.pack(side="left", padx=(0, 6))
        self.c2_btn = ctk.CTkButton(
            self.color_row, text="颜色2", width=70, height=24, font=self.f11,
            corner_radius=R, border_width=1, border_color=BORDER,
            fg_color=rgb2hex(self.custom_c2),
            hover_color=rgb2hex(self.custom_c2),
            text_color=contrast_text(self.custom_c2),
            command=lambda: self.pick_color(2))
        self.c2_btn.pack(side="left")

        caption("留白")
        self.pad_var = tk.StringVar(
            value=PAD_NAMES.get(cfg.get("pad", "normal"), "标准"))
        ctk.CTkSegmentedButton(
            wrap, values=list(PAD_NAMES.values()), variable=self.pad_var,
            command=lambda _v: self.schedule_preview(), font=self.f11,
            height=26, corner_radius=R, border_width=1,
            fg_color="#E4E7EC", selected_color="#CBDDF5",
            selected_hover_color="#BDD3F0", unselected_color="#F2F3F6",
            unselected_hover_color="#E7EAEF",
            text_color=TEXT_MAIN).pack(fill="x", padx=10)

        self.radius_var = tk.IntVar(value=int(cfg.get("radius", 12)))
        self.shadow_var = tk.IntVar(value=int(cfg.get("shadow", 60)))
        caption("圆角")
        self._slider_row(wrap, self.radius_var, 0, 24, 24)
        caption("阴影")
        self._slider_row(wrap, self.shadow_var, 0, 100, 20)

        caption("标签文字（浏览器样式下为地址栏）")
        self.label_var = tk.StringVar(value=cfg.get("label", "实测截图"))
        ctk.CTkEntry(wrap, textvariable=self.label_var, font=self.f12,
                     height=28, corner_radius=R, border_width=1,
                     border_color=BORDER).pack(fill="x", padx=10)
        self.label_var.trace_add("write", lambda *_: self.schedule_preview())

        self.dots_var = tk.BooleanVar(value=cfg.get("dots", True))
        ctk.CTkCheckBox(
            wrap, text="窗口圆点", variable=self.dots_var,
            command=self.schedule_preview, font=self.f12,
            checkbox_width=16, checkbox_height=16, corner_radius=R,
            border_width=1, border_color="#9AA1AD", fg_color=ACCENT,
            hover_color=ACCENT_DARK).pack(anchor="w", padx=10, pady=(10, 0))

        self.autocopy_var = tk.BooleanVar(value=cfg.get("autocopy", False))
        ctk.CTkCheckBox(
            wrap, text="处理完自动复制最后一张结果", variable=self.autocopy_var,
            font=self.f12, checkbox_width=16, checkbox_height=16,
            corner_radius=R, border_width=1, border_color="#9AA1AD",
            fg_color=ACCENT, hover_color=ACCENT_DARK).pack(
            anchor="w", padx=10, pady=(8, 0))

        caption("水印（右下角署名，留空不加）")
        self.wm_var = tk.StringVar(value=cfg.get("watermark", ""))
        ctk.CTkEntry(wrap, textvariable=self.wm_var, font=self.f12,
                     height=28, corner_radius=R, border_width=1,
                     border_color=BORDER,
                     placeholder_text="例如 公众号 · 笃行其道").pack(
            fill="x", padx=10)
        self.wm_var.trace_add("write", lambda *_: self.schedule_preview())

        caption("输出位置")
        self.out_mode = tk.StringVar(
            value="同目录加框文件夹" if cfg.get("out_mode", "sub") == "sub"
            else "自定义目录")
        ctk.CTkSegmentedButton(
            wrap, values=["同目录加框文件夹", "自定义目录"],
            variable=self.out_mode,
            command=lambda _v: self.on_outmode_change(), font=self.f11,
            height=26, corner_radius=R, border_width=1,
            fg_color="#E4E7EC", selected_color="#CBDDF5",
            selected_hover_color="#BDD3F0", unselected_color="#F2F3F6",
            unselected_hover_color="#E7EAEF",
            text_color=TEXT_MAIN).pack(fill="x", padx=10)
        self.out_dir = cfg.get("out_dir", "")
        self.out_btn = ctk.CTkButton(
            wrap, text=self._out_btn_text(), font=self.f11, height=26,
            corner_radius=R, border_width=1, border_color=BORDER,
            fg_color="#F2F3F6", text_color=TEXT_MAIN,
            hover_color="#E7EAEF", command=self.pick_out_dir)
        self.out_btn.pack(fill="x", padx=10, pady=(6, 10))
        self.on_outmode_change(init=True)

    def _slider_row(self, parent, var, lo, hi, steps):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=10)
        val = ctk.CTkLabel(row, text=str(var.get()), font=self.f11,
                           text_color=TEXT_MAIN, width=28, anchor="e")
        val.pack(side="right")
        # 跟踪变量而不是只挂滑杆回调，应用预设时数值标签同样刷新
        var.trace_add("write",
                      lambda *_: val.configure(text=str(int(var.get()))))
        ctk.CTkSlider(row, from_=lo, to=hi, number_of_steps=steps,
                      variable=var, height=14, corner_radius=R,
                      button_corner_radius=R, border_width=0,
                      progress_color=ACCENT, button_color=ACCENT,
                      button_hover_color=ACCENT_DARK,
                      command=lambda _v: self.schedule_preview()).pack(
            side="left", fill="x", expand=True, padx=(0, 6))

    # ---- 预览面板
    def _build_preview(self, panel):
        self.preview_hint = ctk.CTkLabel(
            panel.head, text="点击队列中的图片可预览实图",
            text_color=TEXT_SUB, font=self.f11)
        self.preview_hint.pack(side="right", padx=8)
        # 固定容器：吸收图片尺寸变化，不把请求尺寸传回布局，
        # 否则「渲染->改变尺寸->触发重排->再渲染」会让面板自己动个不停
        self.preview_holder = ctk.CTkFrame(panel.body, fg_color=PANEL_BG,
                                           corner_radius=0)
        self.preview_holder.pack(fill="both", expand=True, padx=8, pady=8)
        self.preview_holder.pack_propagate(False)
        self.preview_label = ctk.CTkLabel(self.preview_holder, text="")
        self.preview_label.place(relx=0.5, rely=0.5, anchor="center")
        self._last_preview_box = (0, 0)
        self.preview_holder.bind("<Configure>", self._on_preview_resize)

    def _on_preview_resize(self, _e):
        w = self.preview_holder.winfo_width()
        h = self.preview_holder.winfo_height()
        lw, lh = self._last_preview_box
        if abs(w - lw) < 4 and abs(h - lh) < 4:
            return                      # 尺寸没有实质变化，不动
        if self._frame_cache is not None:
            # 缩放只走缓存快速路径：高频平滑跟随，不重跑加框管线
            if self._fit_job:
                self.root.after_cancel(self._fit_job)
            self._fit_job = self.root.after(30, self._fit_from_cache)
        else:
            self.schedule_preview()

    # ---- 队列面板（表格样式）
    def _build_queue(self, panel):
        self.queue_title_panel = panel
        # 表头
        header = ctk.CTkFrame(panel.body, fg_color=PANEL_HEAD,
                              corner_radius=0, height=24)
        header.pack(fill="x")
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="文件名", font=self.f11,
                     text_color=TEXT_SUB, anchor="w").pack(
            side="left", fill="x", expand=True, padx=8)
        ctk.CTkLabel(header, text="状态", font=self.f11,
                     text_color=TEXT_SUB, width=90, anchor="e").pack(
            side="left", padx=4)
        ctk.CTkLabel(header, text="操作", font=self.f11,
                     text_color=TEXT_SUB, width=40, anchor="center").pack(
            side="left", padx=(2, 10))
        ctk.CTkFrame(panel.body, height=1, corner_radius=0,
                     fg_color=BORDER).pack(fill="x")

        self.queue_list = ctk.CTkScrollableFrame(
            panel.body, fg_color=PANEL_BG, corner_radius=0)
        self.queue_list.pack(fill="both", expand=True)
        self.empty_hint = ctk.CTkLabel(
            self.queue_list,
            text="将 图片 / 文件夹 / docx / md 拖入此处\n"
                 "Ctrl+V 可直接粘贴剪贴板里的截图\n"
                 "两张以上图片可点「合并图片」拼成一张",
            text_color="#9AA1AD", font=self.f12)
        self.empty_hint.pack(pady=22)

        self.progress = ctk.CTkProgressBar(
            panel.body, height=6, corner_radius=0, progress_color=ACCENT,
            fg_color="#E4E7EC")
        self.progress.set(0)
        self.progress.pack(fill="x", side="bottom")

    def _build_statusbar(self):
        line = ctk.CTkFrame(self.root, height=1, corner_radius=0,
                            fg_color=BORDER)
        line.pack(fill="x", side="bottom")
        bar = ctk.CTkFrame(self.root, height=24, corner_radius=0,
                           fg_color=PANEL_HEAD)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        self.status_var = tk.StringVar(
            value="就绪。拖入文件或 Ctrl+V 粘贴截图，然后点「开始处理」。")
        ctk.CTkLabel(bar, textvariable=self.status_var, font=self.f11,
                     text_color=TEXT_SUB, anchor="w").pack(
            side="left", fill="x", expand=True, padx=10)
        ctk.CTkLabel(bar, text="ShotFrame v" + __version__, font=self.f11,
                     text_color="#9AA1AD").pack(side="right", padx=10)

    # ------------------------------------------------------------ 设置联动

    def on_backdrop_change(self, *_):
        name = self.backdrop_var.get()
        if name in (CUSTOM_SOLID, CUSTOM_GRAD):
            # 紧跟在背景下拉框后面，而不是掉到面板末尾
            self.color_row.pack(fill="x", padx=10, pady=(6, 0),
                                after=self.backdrop_menu)
            self.c2_btn.configure(
                state="normal" if name == CUSTOM_GRAD else "disabled")
        else:
            self.color_row.pack_forget()
        self.schedule_preview()

    def pick_color(self, which):
        cur = self.custom_c1 if which == 1 else self.custom_c2
        rgb, _hex = colorchooser.askcolor(
            color=rgb2hex(cur), title="选择颜色 %d" % which, parent=self.root)
        if rgb is None:
            return
        rgb = tuple(int(v) for v in rgb)
        if which == 1:
            self.custom_c1 = rgb
            self.c1_btn.configure(fg_color=rgb2hex(rgb),
                                  hover_color=rgb2hex(rgb),
                                  text_color=contrast_text(rgb))
        else:
            self.custom_c2 = rgb
            self.c2_btn.configure(fg_color=rgb2hex(rgb),
                                  hover_color=rgb2hex(rgb),
                                  text_color=contrast_text(rgb))
        self.schedule_preview()

    def on_outmode_change(self, init=False):
        custom = self.out_mode.get() == "自定义目录"
        self.out_btn.configure(state="normal" if custom else "disabled",
                               text=self._out_btn_text())
        if custom and not self.out_dir and not init:
            self.pick_out_dir()

    def _out_btn_text(self):
        if self.out_dir:
            short = self.out_dir
            if len(short) > 30:
                short = "…" + short[-29:]
            return short
        return "点击选择输出目录"

    def pick_out_dir(self):
        d = filedialog.askdirectory(title="选择输出目录", parent=self.root)
        if d:
            self.out_dir = os.path.normpath(d)
            self.out_btn.configure(text=self._out_btn_text())

    def current_style(self, for_preview=False):
        name = self.backdrop_var.get()
        if name == CUSTOM_SOLID:
            backdrop, ctype = "custom", "solid"
        elif name == CUSTOM_GRAD:
            backdrop, ctype = "custom", "gradient"
        else:
            backdrop, ctype = BACKDROP_BY_NAME.get(name, "gray"), "solid"
        return FrameStyle(
            frame=FRAME_BY_SHORT.get(self.frame_var.get(), "mac"),
            backdrop=backdrop,
            custom_type=ctype,
            custom_colors=(self.custom_c1, self.custom_c2),
            label=self.label_var.get().strip(),
            show_dots=self.dots_var.get(),
            pad=PAD_BY_NAME.get(self.pad_var.get(), "normal"),
            radius=self.radius_var.get(),
            shadow=self.shadow_var.get(),
            watermark=self.wm_var.get().strip(),
            min_width=1 if for_preview else 200,
            min_height=1 if for_preview else 100,
        )

    # ------------------------------------------------------------ 预设方案

    def _refresh_preset_menu(self):
        names = list(self.presets) or ["（无预设）"]
        self.preset_menu.configure(values=names)
        if self.preset_sel.get() not in self.presets:
            self.preset_sel.set(names[0] if self.presets else "（无预设）")

    def _collect_style_dict(self):
        return {
            "frame": FRAME_BY_SHORT.get(self.frame_var.get(), "mac"),
            "backdrop_name": self.backdrop_var.get(),
            "custom_c1": rgb2hex(self.custom_c1),
            "custom_c2": rgb2hex(self.custom_c2),
            "label": self.label_var.get(),
            "dots": self.dots_var.get(),
            "pad": PAD_BY_NAME.get(self.pad_var.get(), "normal"),
            "radius": int(self.radius_var.get()),
            "shadow": int(self.shadow_var.get()),
            "watermark": self.wm_var.get(),
        }

    def _apply_style_dict(self, d):
        self.frame_var.set(FRAME_SHORT.get(d.get("frame", "mac"), "Mac浅"))
        self.backdrop_var.set(d.get("backdrop_name", "浅灰"))
        self.custom_c1 = hex2rgb(d.get("custom_c1", "#2468C2"))
        self.custom_c2 = hex2rgb(d.get("custom_c2", "#EC4899"))
        self.c1_btn.configure(fg_color=rgb2hex(self.custom_c1),
                              hover_color=rgb2hex(self.custom_c1),
                              text_color=contrast_text(self.custom_c1))
        self.c2_btn.configure(fg_color=rgb2hex(self.custom_c2),
                              hover_color=rgb2hex(self.custom_c2),
                              text_color=contrast_text(self.custom_c2))
        self.label_var.set(d.get("label", "实测截图"))
        self.dots_var.set(bool(d.get("dots", True)))
        self.pad_var.set(PAD_NAMES.get(d.get("pad", "normal"), "标准"))
        self.radius_var.set(int(d.get("radius", 12)))
        self.shadow_var.set(int(d.get("shadow", 60)))
        self.wm_var.set(d.get("watermark", ""))
        self.on_backdrop_change()        # 含 schedule_preview

    def _ask_preset_name(self):
        dlg = ctk.CTkInputDialog(text="给这套样式起个名字：", title="保存预设")
        return (dlg.get_input() or "").strip()

    def save_preset(self):
        name = self._ask_preset_name()
        if not name:
            return
        exists = name in self.presets
        self.presets[name] = self._collect_style_dict()
        self._refresh_preset_menu()
        self.preset_sel.set(name)
        self.status_var.set("预设「%s」已%s。" % (name,
                                               "更新" if exists else "保存"))

    def apply_preset(self, name=None):
        name = name or self.preset_sel.get()
        d = self.presets.get(name)
        if not d:
            return
        self._apply_style_dict(d)
        self.status_var.set("已应用预设「%s」。" % name)

    def delete_preset(self):
        name = self.preset_sel.get()
        if name not in self.presets:
            self.status_var.set("没有可删除的预设。")
            return
        del self.presets[name]
        self._refresh_preset_menu()
        self.status_var.set("预设「%s」已删除。" % name)

    # ------------------------------------------------------------ 预览

    def schedule_preview(self, *_):
        """样式或图片变化：作废缓存，安排一次完整渲染。"""
        self._frame_cache = None
        if self._preview_job:
            self.root.after_cancel(self._preview_job)
        self._preview_job = self.root.after(120, self.render_preview)

    def render_preview(self):
        self._preview_job = None
        w = self.preview_holder.winfo_width()
        h = self.preview_holder.winfo_height()
        # 窗口尚未完成布局时稍后重试，避免启动瞬间渲染出空白预览
        if w < 60 or h < 60:
            self._preview_job = self.root.after(250, self.render_preview)
            return
        try:
            self._frame_cache = frame_image(
                self.preview_src, self.current_style(for_preview=True))
        except Exception as e:  # noqa: BLE001
            self.status_var.set("预览出错: %r" % (e,))
            return
        self._fit_from_cache()

    def _fit_from_cache(self):
        """从全尺寸缓存快速缩放到当前容器，拖动缩放走这条廉价路径。"""
        self._fit_job = None
        if self._frame_cache is None:
            return
        w = self.preview_holder.winfo_width()
        h = self.preview_holder.winfo_height()
        if w < 60 or h < 60:
            return
        self._last_preview_box = (w, h)
        im = self._frame_cache.copy()
        im.thumbnail((max(120, w - 8), max(120, h - 8)), Image.LANCZOS)
        self._preview_img = ctk.CTkImage(light_image=im, dark_image=im,
                                         size=im.size)
        self.preview_label.configure(image=self._preview_img, text="")

    # ------------------------------------------------------------ 队列

    def _drag_on(self, _e):
        self.queue_panel.configure(border_color=ACCENT)

    def _drag_off(self, _e):
        self.queue_panel.configure(border_color=BORDER)

    def on_drop(self, event):
        self._drag_off(None)
        self.add_paths(split_dnd_paths(event.data))

    # ------------------------------------------------------------ 剪贴板

    @staticmethod
    def _paste_dir():
        pictures = os.path.join(os.path.expanduser("~"), "Pictures")
        base = pictures if os.path.isdir(pictures) \
            else os.path.expanduser("~")
        d = os.path.join(base, "ShotFrame")
        os.makedirs(d, exist_ok=True)
        return d

    def on_paste_key(self, _event=None):
        # 焦点在文字输入框时不抢 Ctrl+V，保持正常文本粘贴
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, tk.Text)):
            return
        self._do_paste()

    def on_copy_key(self, _event=None):
        # 焦点在文字输入框时不抢 Ctrl+C，保持正常文本复制
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, tk.Text)):
            return
        self.copy_result()

    def copy_result(self):
        """把加框结果复制回剪贴板。优先选中项，其次最近一张。"""
        target = None
        if self.selected and self.selected.kind == "image" \
                and self.selected.out:
            target = self.selected.out
        elif self.selected and self.selected.kind != "image" \
                and self.selected.out:
            self.status_var.set(
                "选中的是文稿结果，请用「打开输出位置」查看文件。")
            return
        elif self.last_image_out:
            target = self.last_image_out
        if not target or not os.path.exists(target):
            self.status_var.set("还没有可复制的加框结果，先处理一张图。")
            return
        try:
            im = Image.open(target)
            copy_image_to_clipboard(im)
        except OSError as e:
            self.status_var.set("复制失败: %r" % (e,))
            return
        self.status_var.set(
            "已复制 %s（%dx%d）到剪贴板，直接去粘贴吧。"
            % (os.path.basename(target), im.width, im.height))

    def open_merge_dialog(self):
        """打开「合并图片」对话框：把队列里的多张图片拼成一张。"""
        if self.busy:
            self.status_var.set("处理中，稍后再合并。")
            return
        items = [it for it in self.queue if it.kind == "image"]
        if len(items) < 2:
            self.status_var.set("合并至少需要两张图片，先把图片加入队列。")
            return
        MergeDialog(self, items)

    def _do_paste(self):
        if self.busy:
            self.status_var.set("处理中，稍后再粘贴。")
            return
        try:
            grabbed = ImageGrab.grabclipboard()
        except Exception as e:  # noqa: BLE001
            self.status_var.set("读取剪贴板失败: %r" % (e,))
            return
        if grabbed is None:
            self.status_var.set("剪贴板里没有图片或文件。")
            return
        if isinstance(grabbed, list):
            self.add_paths([p for p in grabbed if isinstance(p, str)])
            return
        # 剪贴板是一张图：落盘到 图片/ShotFrame/ 再入队
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        d = self._paste_dir()
        path = os.path.join(d, "剪贴板-%s.png" % stamp)
        n = 2
        while os.path.exists(path):
            path = os.path.join(d, "剪贴板-%s-%d.png" % (stamp, n))
            n += 1
        try:
            grabbed.save(path, "PNG")
        except OSError as e:
            self.status_var.set("保存剪贴板图片失败: %r" % (e,))
            return
        self.add_paths([path])
        item = next((it for it in self.queue if it.path == path), None)
        if item:
            self.select_item(item)
            self.status_var.set(
                "已粘贴 %dx%d 截图入队，点「开始处理」。" % grabbed.size)

    def browse(self):
        paths = filedialog.askopenfilenames(
            title="选择图片、docx 或 Markdown",
            filetypes=[("图片或文稿",
                       "*.png *.jpg *.jpeg *.webp *.bmp *.docx *.md"),
                       ("所有文件", "*.*")])
        if paths:
            self.add_paths(list(paths))

    def browse_dir(self):
        d = filedialog.askdirectory(title="选择文件夹")
        if d:
            self.add_paths([d])

    def add_paths(self, paths):
        if self.busy:
            self.status_var.set("处理中，稍后再添加。")
            return
        added = 0
        existing = {it.path for it in self.queue}
        for p in paths:
            p = os.path.normpath(p.strip())
            if os.path.isdir(p):
                for f in sorted(os.listdir(p)):
                    ext = os.path.splitext(f)[1].lower()
                    full = os.path.join(p, f)
                    if (ext in IMAGE_EXTS
                            or ext in (".docx", ".md", ".markdown")) \
                            and not f.startswith("~$") \
                            and full not in existing:
                        self._append_item(full)
                        existing.add(full)
                        added += 1
            elif os.path.isfile(p):
                ext = os.path.splitext(p)[1].lower()
                if (ext in IMAGE_EXTS
                        or ext in (".docx", ".md", ".markdown")) \
                        and p not in existing:
                    self._append_item(p)
                    existing.add(p)
                    added += 1
        if added:
            self.status_var.set("已加入 %d 个文件，点工具栏「开始处理」。" % added)
            first_img = next((it for it in self.queue
                              if it.kind == "image"), None)
            if first_img and self.selected is None:
                self.select_item(first_img)
        self._refresh_queue_ui()

    def _append_item(self, path):
        item = QueueItem(path)
        self.queue.append(item)
        row = ctk.CTkFrame(self.queue_list, fg_color=PANEL_BG,
                           corner_radius=0)
        row.pack(fill="x")
        item.row = row
        tag = {"docx": "docx", "md": "md  "}.get(item.kind, "img ")
        name = ctk.CTkLabel(
            row, text=" [%s] %s" % (tag, os.path.basename(path)),
            font=self.f12, text_color=TEXT_MAIN, anchor="w")
        name.pack(side="left", fill="x", expand=True, padx=(8, 4), pady=2)
        item.status_label = ctk.CTkLabel(
            row, text=item.status, font=self.f11, text_color=TEXT_SUB,
            width=90, anchor="e")
        item.status_label.pack(side="left", padx=4)
        rm = ctk.CTkButton(row, text="移除", width=40, height=20,
                           font=self.f11, corner_radius=R,
                           fg_color="transparent", text_color=TEXT_SUB,
                           hover_color="#E9ECF1",
                           command=lambda it=item: self.remove_item(it))
        rm.pack(side="left", padx=(2, 10))
        sep = ctk.CTkFrame(self.queue_list, height=1, corner_radius=0,
                           fg_color=HAIRLINE)
        sep.pack(fill="x")
        item.note = ""
        row.sep = sep
        for widget in (row, name):
            widget.bind("<Button-1>", lambda _e, it=item: self.select_item(it))

    def select_item(self, item):
        self.selected = item
        for it in self.queue:
            if it.row:
                it.row.configure(fg_color=SELECT_BG if it is item
                                 else PANEL_BG)
        if item.kind == "image":
            try:
                self.preview_src = Image.open(item.path).convert("RGB")
                self.preview_hint.configure(
                    text="预览：%s" % os.path.basename(item.path))
            except OSError:
                self.preview_src = self.sample
        else:
            self.preview_src = self.sample
            self.preview_hint.configure(text="文稿将整篇处理，预览为示意图")
        self.schedule_preview()

    def remove_item(self, item):
        if self.busy:
            return
        if item.row:
            if hasattr(item.row, "sep"):
                item.row.sep.destroy()
            item.row.destroy()
        self.queue.remove(item)
        if self.selected is item:
            self.selected = None
            self.preview_src = self.sample
            self.preview_hint.configure(text="点击队列中的图片可预览实图")
            self.schedule_preview()
        self._refresh_queue_ui()

    def clear_queue(self):
        if self.busy:
            return
        for it in self.queue:
            if it.row:
                if hasattr(it.row, "sep"):
                    it.row.sep.destroy()
                it.row.destroy()
        self.queue.clear()
        self.selected = None
        self.preview_src = self.sample
        self.preview_hint.configure(text="点击队列中的图片可预览实图")
        self.progress.set(0)
        self._refresh_queue_ui()
        self.schedule_preview()

    def _refresh_queue_ui(self):
        n = len(self.queue)
        for w in self.queue_title_panel.head.winfo_children():
            if isinstance(w, ctk.CTkLabel):
                w.configure(text="文件队列（%d）" % n)
                break
        if n == 0:
            self.empty_hint.pack(pady=22)
        else:
            self.empty_hint.pack_forget()
        self.go_btn.configure(
            state="normal" if (n and not self.busy) else "disabled")
        if hasattr(self, "merge_btn"):
            self.merge_btn.configure(
                state="normal" if (self._image_count() >= 2 and not self.busy)
                else "disabled")

    def _image_count(self):
        return sum(1 for it in self.queue if it.kind == "image")

    def _set_item_status(self, item, status, color=TEXT_SUB, note=""):
        def _do():
            item.status = status
            item.note = note
            if item.status_label:
                item.status_label.configure(text=status, text_color=color)
        self.root.after(0, _do)

    # ------------------------------------------------------------ 处理

    def start_processing(self):
        if self.busy or not self.queue:
            return
        style = self.current_style()
        out_dir = self.current_out_dir()
        self.stop_flag = False
        self.set_busy(True)
        threading.Thread(target=self.work,
                         args=(list(self.queue), style, out_dir),
                         daemon=True).start()

    def current_out_dir(self):
        """自定义输出目录（未选或选「同目录」时返回 None）。"""
        if self.out_mode.get() == "自定义目录" and self.out_dir:
            return self.out_dir
        return None

    def stop_processing(self):
        self.stop_flag = True
        self.status_var.set("正在停止…完成当前文件后停下。")

    def set_busy(self, busy):
        def _do():
            self.busy = busy
            self.go_btn.configure(
                state="disabled" if (busy or not self.queue) else "normal",
                text="处理中…" if busy else "开始处理")
            self.stop_btn.configure(state="normal" if busy else "disabled")
            self.clear_btn.configure(state="disabled" if busy else "normal")
            if hasattr(self, "merge_btn"):
                self.merge_btn.configure(
                    state="normal" if (not busy and self._image_count() >= 2)
                    else "disabled")
            if not busy and self.last_output:
                self.open_btn.configure(state="normal")
            if not busy and self.last_image_out:
                self.copy_btn.configure(state="normal")
            for it in self.queue:
                if it.row:
                    for child in it.row.winfo_children():
                        if isinstance(child, ctk.CTkButton):
                            child.configure(
                                state="disabled" if busy else "normal")
        self.root.after(0, _do)

    def work(self, items, style, out_dir):
        total = len(items)
        ok = skip = fail = 0
        for i, item in enumerate(items):
            if self.stop_flag:
                self._set_item_status(item, "已取消", TEXT_SUB)
                continue
            self._set_item_status(item, "处理中…", ACCENT_DARK)
            try:
                if item.kind == "image":
                    dst = process_image_file(item.path, out_dir, style)
                    if dst is None:
                        skip += 1
                        self._set_item_status(item, "跳过·小图", TEXT_SUB)
                    else:
                        ok += 1
                        item.out = dst
                        self.last_image_out = dst
                        self.last_output = os.path.dirname(dst)
                        self._set_item_status(item, "完成", OK_GREEN)
                else:
                    out_path = None
                    suffix = ".docx" if item.kind == "docx" else                         os.path.splitext(item.path)[1]
                    if out_dir:
                        os.makedirs(out_dir, exist_ok=True)
                        base = os.path.splitext(
                            os.path.basename(item.path))[0]
                        out_path = os.path.join(out_dir,
                                                base + "-加框" + suffix)
                    proc = process_docx if item.kind == "docx"                         else process_markdown
                    dst, done, skipped = proc(
                        item.path, out_path, style, log=lambda m: None)
                    ok += done
                    skip += skipped
                    item.out = dst
                    self.last_output = dst
                    self._set_item_status(item, "完成 %d张" % done, OK_GREEN,
                                          "跳过%d" % skipped)
            except Exception as e:  # noqa: BLE001
                fail += 1
                self._set_item_status(item, "失败", ERR_RED, repr(e))
                self.root.after(0, lambda err=e, p=item.path:
                                self.status_var.set("失败 %s: %r" % (
                                    os.path.basename(p), err)))
            self.root.after(0, lambda v=(i + 1) / total: self.progress.set(v))
        summary = "完成。加框 %d 张，跳过 %d 张" % (ok, skip)
        if fail:
            summary += "，失败 %d 个" % fail
        if self.stop_flag:
            summary = "已停止。" + summary
        if self.autocopy_var.get() and self.last_image_out \
                and not self.stop_flag:
            try:
                copy_image_to_clipboard(Image.open(self.last_image_out))
                summary += "。最后一张已复制到剪贴板，直接去粘贴吧"
            except OSError as e:
                summary += "。自动复制失败: %r" % (e,)
        self.root.after(0, lambda: self.status_var.set(summary))
        self.set_busy(False)

    # ------------------------------------------------------------ 其他

    def open_output(self):
        if not self.last_output:
            return
        target = self.last_output
        if os.path.isfile(target):
            subprocess.Popen(["explorer", "/select,",
                              os.path.normpath(target)])
        else:
            os.startfile(os.path.normpath(target))  # noqa: S606

    def show_about(self):
        win = ctk.CTkToplevel(self.root)
        win.title("关于 ShotFrame")
        win.geometry("380x220")
        win.resizable(False, False)
        win.transient(self.root)
        win.configure(fg_color=PANEL_BG)
        ctk.CTkLabel(win, text="ShotFrame · 截图加框",
                     font=self._mkfont(15, "bold"),
                     text_color=TEXT_MAIN).pack(pady=(24, 4))
        ctk.CTkLabel(win, text="v%s · MIT 开源 · 离线运行" % __version__,
                     font=self.f11, text_color=TEXT_SUB).pack()
        ctk.CTkLabel(
            win, font=self.f11, text_color=TEXT_SUB, justify="center",
            text="给公众号 / 知乎 / 博客作者的截图美化工具\n"
                 "5 种窗口框 × 预设与自定义背景 × docx/Markdown 整篇处理\n"
                 "多图合并：纵向长图 / 横向对比 / 宫格拼图").pack(pady=8)
        ctk.CTkButton(win, text="打开开源主页", font=self.f12,
                      corner_radius=R, fg_color=ACCENT,
                      hover_color=ACCENT_DARK, height=28,
                      command=lambda: webbrowser.open(REPO_URL)).pack(pady=8)

    def on_close(self):
        name = self.backdrop_var.get()
        if name == CUSTOM_SOLID:
            backdrop, ctype = "custom", "solid"
        elif name == CUSTOM_GRAD:
            backdrop, ctype = "custom", "gradient"
        else:
            backdrop, ctype = BACKDROP_BY_NAME.get(name, "gray"), "solid"
        save_config({
            "frame": FRAME_BY_SHORT.get(self.frame_var.get(), "mac"),
            "backdrop": backdrop,
            "custom_type": ctype,
            "custom_c1": rgb2hex(self.custom_c1),
            "custom_c2": rgb2hex(self.custom_c2),
            "label": self.label_var.get(),
            "dots": self.dots_var.get(),
            "pad": PAD_BY_NAME.get(self.pad_var.get(), "normal"),
            "radius": self.radius_var.get(),
            "shadow": self.shadow_var.get(),
            "watermark": self.wm_var.get(),
            "out_mode": "custom" if self.out_mode.get() == "自定义目录"
                        else "sub",
            "out_dir": self.out_dir,
            "autocopy": self.autocopy_var.get(),
            "presets": self.presets,
            "last_preset": self.preset_sel.get()
                           if self.preset_sel.get() in self.presets else "",
        })
        self.root.destroy()

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------- 合并对话框

class MergeDialog:
    """「合并图片」对话框：把队列里的图片按顺序拼成一张成图。"""

    def __init__(self, app, items):
        self.app = app
        self.items = list(items)
        self._running = False
        self.custom_bg = (255, 255, 255)

        win = ctk.CTkToplevel(app.root)
        self.win = win
        win.title("合并图片 · %d 张" % len(self.items))
        win.geometry("500x742")
        win.minsize(460, 520)
        win.configure(fg_color=PAGE_BG)

        ctk.CTkLabel(win, text="把 %d 张图片拼成一张" % len(self.items),
                     font=app._mkfont(14, "bold"), text_color=TEXT_MAIN,
                     anchor="w").pack(fill="x", padx=14, pady=(12, 2))
        ctk.CTkLabel(win, text="按文件队列顺序排列，宫格排版时按行从左到右填充。",
                     font=app.f11, text_color=TEXT_SUB, anchor="w").pack(
            fill="x", padx=14)

        # 设置项放在可滚动容器里，小屏也能上下滚，按钮始终留在底部
        body = ctk.CTkScrollableFrame(win, fg_color=PANEL_BG, corner_radius=R,
                                      border_width=1, border_color=BORDER,
                                      scrollbar_button_color="#DDE1E8",
                                      scrollbar_button_hover_color="#CFD5DE")
        body.pack(fill="both", expand=True, padx=12, pady=10)

        def caption(text, pady=(8, 3)):
            ctk.CTkLabel(body, text=text, font=app.f11, text_color=TEXT_SUB,
                         anchor="w").pack(fill="x", padx=10, pady=pady)

        def slider(var, lo, hi, steps):
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", padx=10)
            val = ctk.CTkLabel(row, text=str(var.get()), font=app.f11,
                               text_color=TEXT_MAIN, width=30, anchor="e")
            val.pack(side="right")
            var.trace_add("write",
                          lambda *_: val.configure(text=str(int(var.get()))))
            ctk.CTkSlider(row, from_=lo, to=hi, number_of_steps=steps,
                          variable=var, height=14, corner_radius=R,
                          button_corner_radius=R, border_width=0,
                          progress_color=ACCENT, button_color=ACCENT,
                          button_hover_color=ACCENT_DARK).pack(
                side="left", fill="x", expand=True, padx=(0, 6))

        # 排版
        caption("排版")
        self.layout_var = tk.StringVar(value=LAYOUT_NAMES[0])
        ctk.CTkSegmentedButton(
            body, values=LAYOUT_NAMES, variable=self.layout_var,
            command=self._on_layout, font=app.f11, height=26,
            corner_radius=R, border_width=1, fg_color="#E4E7EC",
            selected_color="#CBDDF5", selected_hover_color="#BDD3F0",
            unselected_color="#F2F3F6", unselected_hover_color="#E7EAEF",
            text_color=TEXT_MAIN).pack(fill="x", padx=10)

        # 宫格列数
        caption("宫格列数（仅宫格排版）")
        cols = [str(i) for i in range(2, max(2, min(6, len(self.items))) + 1)]
        self.cols_var = tk.StringVar(value=cols[0])
        self.cols_menu = ctk.CTkOptionMenu(
            body, values=cols, variable=self.cols_var, font=app.f12,
            dropdown_font=app.f12, height=26, corner_radius=R,
            fg_color="#F2F3F6", button_color="#DDE1E8",
            button_hover_color="#CFD5DE", text_color=TEXT_MAIN)
        self.cols_menu.pack(fill="x", padx=10)

        self.gap_var = tk.IntVar(value=16)
        caption("图片间距")
        slider(self.gap_var, 0, 64, 32)

        self.pad_var = tk.IntVar(value=24)
        caption("外边距")
        slider(self.pad_var, 0, 80, 40)

        self.radius_var = tk.IntVar(value=0)
        caption("图片圆角")
        slider(self.radius_var, 0, 24, 24)

        # 背景
        caption("背景")
        brow = ctk.CTkFrame(body, fg_color="transparent")
        brow.pack(fill="x", padx=10)
        self.bg_var = tk.StringVar(value=MERGE_BG_NAMES[0])
        ctk.CTkOptionMenu(
            brow, values=MERGE_BG_NAMES, variable=self.bg_var,
            command=lambda _v: self._on_bg(), font=app.f12,
            dropdown_font=app.f12, height=26, corner_radius=R,
            fg_color="#F2F3F6", button_color="#DDE1E8",
            button_hover_color="#CFD5DE", text_color=TEXT_MAIN).pack(
            side="left", fill="x", expand=True)
        self.bg_btn = ctk.CTkButton(
            brow, text="选色", width=64, height=26, font=app.f11,
            corner_radius=R, border_width=1, border_color=BORDER,
            fg_color=rgb2hex(self.custom_bg),
            hover_color=rgb2hex(self.custom_bg),
            text_color=contrast_text(self.custom_bg),
            command=self._pick_bg)
        self.bg_btn.pack(side="left", padx=(6, 0))

        # 对齐
        caption("对齐")
        self.align_var = tk.StringVar(value=ALIGN_NAMES[0])
        ctk.CTkSegmentedButton(
            body, values=ALIGN_NAMES, variable=self.align_var, font=app.f11,
            height=26, corner_radius=R, border_width=1, fg_color="#E4E7EC",
            selected_color="#CBDDF5", selected_hover_color="#BDD3F0",
            unselected_color="#F2F3F6", unselected_hover_color="#E7EAEF",
            text_color=TEXT_MAIN).pack(fill="x", padx=10)

        # 最大宽度
        caption("成图最大宽度")
        self.maxw_var = tk.StringVar(value=MERGE_MAXW[0])
        ctk.CTkOptionMenu(
            body, values=MERGE_MAXW, variable=self.maxw_var, font=app.f12,
            dropdown_font=app.f12, height=26, corner_radius=R,
            fg_color="#F2F3F6", button_color="#DDE1E8",
            button_hover_color="#CFD5DE", text_color=TEXT_MAIN).pack(
            fill="x", padx=10)

        self.unify_var = tk.BooleanVar(value=False)
        self.unify_box = ctk.CTkCheckBox(
            body, text="统一宽度", variable=self.unify_var, font=app.f12,
            checkbox_width=16, checkbox_height=16, corner_radius=R,
            border_width=1, border_color="#9AA1AD", fg_color=ACCENT,
            hover_color=ACCENT_DARK)
        self.unify_box.pack(anchor="w", padx=10, pady=(10, 0))

        self.frame_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            body, text="先按当前样式给每张图加框，再拼接",
            variable=self.frame_var, font=app.f12, checkbox_width=16,
            checkbox_height=16, corner_radius=R, border_width=1,
            border_color="#9AA1AD", fg_color=ACCENT,
            hover_color=ACCENT_DARK).pack(anchor="w", padx=10,
                                          pady=(6, 10))

        # 底部操作
        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=(0, 12))
        self.go_btn = ctk.CTkButton(
            bar, text="开始合并", font=app.f12, height=30, width=88,
            corner_radius=R, fg_color=ACCENT, hover_color=ACCENT_DARK,
            text_color="#FFFFFF", command=self.start)
        self.go_btn.pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            bar, text="关闭", font=app.f12, height=30, width=64,
            corner_radius=R, fg_color="#EEF0F6", text_color=TEXT_MAIN,
            hover_color="#E2E4EE", command=self.close).pack(side="right")
        self.status = ctk.CTkLabel(bar, text="", font=app.f11,
                                   text_color=TEXT_SUB, anchor="w")
        self.status.pack(side="left", fill="x", expand=True)

        self._on_layout()
        self._on_bg()
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.transient(app.root)
        try:
            win.grab_set()
        except tk.TclError:
            pass

    # ---- 联动

    def _on_layout(self, *_):
        layout = LAYOUT_BY_NAME.get(self.layout_var.get(), "vertical")
        self.cols_menu.configure(
            state="normal" if layout == "grid" else "disabled")
        if layout == "grid":
            self.unify_box.configure(text="统一尺寸（宫格无需）", state="disabled")
        else:
            self.unify_box.configure(
                text="统一宽度" if layout == "vertical" else "统一高度",
                state="normal")

    def _on_bg(self):
        custom = self.bg_var.get() == MERGE_BG_CUSTOM
        self.bg_btn.configure(state="normal" if custom else "disabled")

    def _pick_bg(self):
        rgb, _hex = colorchooser.askcolor(
            color=rgb2hex(self.custom_bg), title="选择合并背景色",
            parent=self.win)
        if rgb is None:
            return
        self.custom_bg = tuple(int(v) for v in rgb)
        self.bg_btn.configure(fg_color=rgb2hex(self.custom_bg),
                              hover_color=rgb2hex(self.custom_bg),
                              text_color=contrast_text(self.custom_bg))

    # ---- 参数与执行

    def collect_style(self):
        bg = MERGE_BG_BY_NAME.get(self.bg_var.get(), "white")
        if bg == "custom":
            bg = self.custom_bg
        mw = self.maxw_var.get()
        return MergeStyle(
            layout=LAYOUT_BY_NAME.get(self.layout_var.get(), "vertical"),
            cols=int(self.cols_var.get()),
            gap=int(self.gap_var.get()),
            pad=int(self.pad_var.get()),
            bg=bg,
            align=ALIGN_BY_NAME.get(self.align_var.get(), "center"),
            radius=int(self.radius_var.get()),
            max_width=0 if mw == "不限制" else int(mw),
            unify=bool(self.unify_var.get()),
            frame_style=self.app.current_style() if self.frame_var.get()
            else None,
        )

    def start(self):
        if self._running:
            return
        paths = [it.path for it in self.items if os.path.exists(it.path)]
        if len(paths) < 2:
            self.status.configure(text="至少要有两张可读的图片。",
                                  text_color=ERR_RED)
            return
        style = self.collect_style()
        out_dir = self.app.current_out_dir()
        self._running = True
        self.go_btn.configure(state="disabled", text="合并中…")
        self.status.configure(text="正在合并 %d 张图片…" % len(paths),
                              text_color=ACCENT_DARK)

        def worker():
            try:
                dst = merge_files(paths, None, style, out_dir=out_dir)
                err = None
            except Exception as e:  # noqa: BLE001
                dst, err = None, e
            self.app.root.after(0, lambda: self._done(dst, err))

        threading.Thread(target=worker, daemon=True).start()

    def _done(self, dst, err):
        self._running = False
        if not self._exists():
            return
        self.go_btn.configure(state="normal", text="开始合并")
        if err is not None:
            self.status.configure(text="合并失败：%r" % (err,),
                                  text_color=ERR_RED)
            self.app.status_var.set("合并失败: %r" % (err,))
            return
        try:
            with Image.open(dst) as im:
                size = im.size
        except OSError:
            size = (0, 0)
        self.app.last_image_out = dst
        self.app.last_output = dst
        self.app.copy_btn.configure(state="normal")
        self.app.open_btn.configure(state="normal")
        msg = "%s（%d×%d）" % (os.path.basename(dst), size[0], size[1])
        self.status.configure(text="已生成 " + msg, text_color=OK_GREEN)
        self.app.status_var.set(
            "合并完成：" + msg + "，点「复制结果」或「打开输出位置」取用。")

    def _exists(self):
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def close(self):
        try:
            self.win.grab_release()
        except tk.TclError:
            pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass


# ---------------------------------------------------------------- 降级

class LegacyApp:
    """customtkinter 缺失时的极简回退界面。"""

    def __init__(self):
        root = _Root()
        root.title("ShotFrame（简化界面，建议 pip install customtkinter）")
        root.geometry("520x300")
        self.root = root
        tk.Label(root, text="把文件路径粘贴到下面，一行一个，点处理",
                 font=("Microsoft YaHei UI", 11)).pack(pady=8)
        self.text = tk.Text(root, height=8)
        self.text.pack(fill="both", expand=True, padx=10)
        tk.Button(root, text="处理", command=self.go).pack(pady=8)

    def go(self):
        from tkinter import messagebox
        style = FrameStyle()
        for p in [ln.strip() for ln in
                  self.text.get("1.0", "end").splitlines() if ln.strip()]:
            ext = os.path.splitext(p)[1].lower()
            if ext == ".docx":
                process_docx(p, None, style)
            elif ext in IMAGE_EXTS:
                process_image_file(p, None, style)
        messagebox.showinfo("ShotFrame", "处理完成")

    def run(self):
        self.root.mainloop()


def main():
    if _HAS_CTK:
        App().run()
    else:
        LegacyApp().run()


if __name__ == "__main__":
    main()
