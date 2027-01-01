# -*- coding: utf-8 -*-
"""
AVS かんたん作成ツール
  ・動画をドラッグ＆ドロップ → 設定 → avsを一括作成
  ・右側のプレビューで、補正のかかり具合を見ながら調整
  ・カット編集（残す区間を複数登録）
  ・色ノイズ除去 CCD（VirtualDubのCCDフィルタを内蔵）
  ・そのまま ffmpeg(HEVC/NVENC) で mp4 にエンコード

必要なもの:
  pip install tkinterdnd2          （ドラッグ＆ドロップ用）
  pip install pillow numpy         （プレビュー・カット編集用）
  ffmpeg / ffprobe                  （PATHに通っていればOK。avs読み込み対応のもの）
どれも入っていなくても動きますが、その機能だけ使えなくなります。
"""
import base64
import hashlib
import io
import json
import math
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from fractions import Fraction
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter import font as tkfont

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAS_DND = True
except ImportError:
    HAS_DND = False

try:
    import numpy as np
    from PIL import Image
    HAS_IMG = True
except Exception:
    HAS_IMG = False
try:
    from PIL import ImageTk
    HAS_TKIMG = True
except Exception:
    HAS_TKIMG = False
HAS_PREVIEW = HAS_IMG and HAS_TKIMG

APP_TITLE = "テープ工房"          # 表示の名前（v1.25.0 までは「AVS かんたん作成ツール」。ファイル名・設定ファイル・リポジトリの名前は変えていない）
APP_VERSION = "1.72.0"

# 更新の確認先（GitHub）。version.json に最新の版番号と変更内容、avs_maker.pyw に本体を置く
UPDATE_REPO = "tatata17/avs-maker"
UPDATE_BRANCH = "main"
UPDATE_RAW = f"https://raw.githubusercontent.com/{UPDATE_REPO}/{UPDATE_BRANCH}/"
UPDATE_PAGE = f"https://github.com/{UPDATE_REPO}"
HELP_PAGE = "https://tatata17.github.io/avs-maker/"     # 使い方のページ（GitHub Pages）
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "avs_maker_settings.json")
VIDEO_EXTS = {".avi", ".mp4", ".mkv", ".m2ts", ".ts", ".mts", ".mov",
              ".wmv", ".mpg", ".mpeg", ".flv", ".webm", ".m2v", ".vob"}
NOCONSOLE = 0x08000000 if os.name == "nt" else 0   # ffmpeg実行時に黒い窓を出さない
PREVIEW_MAX_W, PREVIEW_MAX_H = 480, 360

# ---------------------------------------------------------------- 設定の初期値
DEFAULTS = {
    "source": "自動（拡張子で判断）",
    "deint": True,
    "field": "TFF",
    "levels": False,      # 明るさ補正は初期はオフ
    "in_low": "16",
    "gamma": "1.0",
    "in_high": "235",     # 235 = 白は変えない（v1.6.0 までは 220 だった。保存済みの設定はそのまま）
    "out_low": "16",
    "out_high": "235",
    "tweak": False,       # 色相・彩度も初期はオフ
    "hue": "0",           # ＋で赤寄り、－で緑寄り（v1.6.0 までは -16 だった。保存済みの設定はそのまま）
    "sat": "1.0",         # 1.0 = そのまま
    "cast": False,        # 色かぶり補正も初期はオフ
    "cast_by": "0",       # 青 ↔ 黄（−100 〜 +100。＋で黄色寄り＝青かぶりを取る）
    "cast_gm": "0",       # 緑 ↔ マゼンタ（−100 〜 +100。＋でマゼンタ寄り＝緑かぶりを取る）
    "deint_by": "KFMDeint（NVIDIA が必要）",   # インターレース解除のやり方（v1.41.0 から。もう 1つは QTGMC = NVIDIA なし）
    "anime24": False,     # アニメを24pにする（QTGMC+SRestore）。区間なし＝全体／区間あり＝新しい区間の初期値
    "plug24": r"C:\avs_srestore",   # 24p化に使うプラグインのフォルダ（空ならなし）
    "av_sync": False,     # 映像を音声に合わせる（録画の記録を使って、コマを抜く・足す）。初期はオフ
    "av_sync_mode": "コマを抜く・足す",   # 合わせ方。もう1つは「速さを合わせる（コマはそのまま）」（v1.31.0 から）
    "ccd": False,         # 色ノイズ除去（CCD）も初期はオフ
    "ccd_th": "30",       # VirtualDubのCCDの初期値と同じ
    "resize": True,
    "width": "1440",
    "height": "1056",
    "color": True,
    "out_mode": "same",   # same = 動画と同じ場所 / folder = 指定フォルダ
    "out_dir": "",
    "cq": "20",           # エンコードの画質（小さいほど高画質）
    "del_avs": False,     # エンコードがうまく終わったら、その avs を消す（v1.47.0 から。初期はオフ＝今までどおり残す）
    "encoder": "自動（使えるものを選ぶ）",   # 映像の圧縮に使うもの（v1.40.0 から。NVIDIA のときのコマンドは今までと同じ）
    "cut_disp": "both",   # 残す区間の表示（time = 時間 / frame = フレーム番号 / both = 両方）
    "show_enc": False,    # ③④（保存先・エンコード）の欄を開いておくか（ffmpeg が見つからないときは自動で開く）
    # ffmpegの場所の初期値（初回起動時だけ使う。変えると、次からは変えた場所が使われる）
    "ffmpeg": r"C:\ffmpeg\neo\ffmpeg.exe",     # 通常用（AviSynth Neo を読む側）
    "ffmpeg24": r"C:\ffmpeg\avs375\ffmpeg.exe",  # 24p用（AviSynth+ 3.7.5 の avisynth.dll と同じフォルダ）
}

# 動画ごとに別々に持つ設定（それ以外の ffmpeg の場所・保存先・画質などは全部の動画で共通）
DEINT_BYS = ["KFMDeint（NVIDIA が必要）", "QTGMC（NVIDIA なしでも動く）"]


def cpu_deint(o):
    """インターレース解除を、NVIDIA を使わない QTGMC（AviSynth+ 3.7.5 側）でするか"""
    return bool(o.get("deint")) and str(o.get("deint_by", "")).startswith("QTGMC")


FILE_KEYS = ["source", "deint", "deint_by", "field", "anime24", "levels", "in_low", "gamma", "in_high",
             "out_low", "out_high", "tweak", "hue", "sat", "ccd", "ccd_th",
             "resize", "width", "height", "color", "cast", "cast_by", "cast_gm", "av_sync", "av_sync_mode"]

# 動画を追加したとき、色相・彩度が前の動画から引き継いだまま（この動画では決めていない）という印
INHERIT_KEY = "tweak_inherited"
TWEAK_KEYS = ("tweak", "hue", "sat")
CAST_KEYS = ("cast", "cast_by", "cast_gm")      # 色かぶり補正（v1.6.0 から。古い記録・プリセットには無い）
CAST_STRENGTH = 0.5                             # 値が ±100 のときの強さ（色どうしの比で、およそ 0.6 倍〜1.65 倍）
WARN_COLOR = "#b25e00"          # 古い名前（今は ui_color("note") を使う）


# ---------- 見た目（色）。m2ts エンコーダーと同じ作り（v1.39.0 から）。avs・録画・エンコードには関係しない
# 見た目(色)
# ----------------------------------------------------------------------
# 「設定」→「見た目(色)」で選ぶ。色のちがいだけに頼らないように、一覧には ○・× や言葉も、これまでどおり出す。
#   light_blue  … 白地に青(はじめの設定)
#   light_green … 生成りの地に緑
#   dark        … 暗い背景
#   universal   … 色の見え方がちがっても区別しやすい色(青とオレンジ。赤と緑の組み合わせを使わない)
#   classic     … これまでの見た目(Windows の標準の部品のまま)
UI_THEME_SETTING = "ui_theme"
UI_THEME_DEFAULT = "light_blue"
UI_THEME_CLASSIC = "classic"
_WIN = sys.platform == "win32"

UI_THEMES: dict = {
    "light_blue": dict(
        bad="#c0392b", good="#1d6b3f", note="#8a5a00", faint="#8590a2",
        label="ライト(青)", bg="#f3f5f9", card="#ffffff", text="#1f2733", muted="#5f6b7c", line="#d5dbe5",
        accent="#2863d9", accent_hover="#1f54c2", accent_text="#ffffff", button="#ffffff", button_hover="#eaf0fb",
        head="#e6ebf3", select="#2863d9", select_text="#ffffff", field="#ffffff", danger="#c93a32",
        ok_bg="#e7f5ec", ok_fg="#1d6b3f", ng_bg="#fde8e6", ng_fg="#a3261f", warn_bg="#fff3d1", warn_fg="#7a5300",
        todo_bg="#ffffff", todo_fg="#1f2733", busy="#1f5fd6", title="#1f5fd6", tip_bg="#fffbe6", tip_fg="#1f2733"),
    "light_green": dict(
        bad="#b8452f", good="#2c6a36", note="#7d5800", faint="#8f897d",
        label="ライト(緑)", bg="#f6f4ef", card="#ffffff", text="#2b2a27", muted="#6b665c", line="#ddd7cb",
        accent="#17755b", accent_hover="#125f4a", accent_text="#ffffff", button="#ffffff", button_hover="#e9f4f0",
        head="#ece8df", select="#17755b", select_text="#ffffff", field="#ffffff", danger="#b8452f",
        ok_bg="#e9f4ea", ok_fg="#2c6a36", ng_bg="#fbe9e4", ng_fg="#9c3520", warn_bg="#fdf1cf", warn_fg="#755200",
        todo_bg="#ffffff", todo_fg="#2b2a27", busy="#17755b", title="#17755b", tip_bg="#fffbe6", tip_fg="#2b2a27"),
    "dark": dict(
        bad="#ff8a80", good="#8fe0ad", note="#f2cd7a", faint="#8b95a6",
        label="ダーク", bg="#1e2229", card="#262b34", text="#e4e8ef", muted="#a3adbd", line="#3b4350",
        accent="#2f66c9", accent_hover="#3b74d8", accent_text="#ffffff", button="#2f3642", button_hover="#3a4352",
        head="#2a303a", select="#2f66c9", select_text="#ffffff", field="#171a20", danger="#ff7a70",
        ok_bg="#20352a", ok_fg="#8fe0ad", ng_bg="#40262a", ng_fg="#ffa39b", warn_bg="#3d3420", warn_fg="#f2cd7a",
        todo_bg="#262b34", todo_fg="#e4e8ef", busy="#8ab4ff", title="#8ab4ff", tip_bg="#3a4352", tip_fg="#e4e8ef"),
    "universal": dict(
        bad="#b84a00", good="#00507d", note="#5c4a00", faint="#808080",
        label="色覚にやさしい(青とオレンジ)", bg="#f4f5f7", card="#ffffff", text="#1a1a1a", muted="#5c5c5c", line="#cfd4da",
        accent="#0072b2", accent_hover="#005f95", accent_text="#ffffff", button="#ffffff", button_hover="#e6f1f8",
        head="#e4e8ed", select="#0072b2", select_text="#ffffff", field="#ffffff", danger="#b84a00",
        ok_bg="#e3f0f9", ok_fg="#00507d", ng_bg="#fde9dc", ng_fg="#9a3d00", warn_bg="#fff4c2", warn_fg="#5c4a00",
        todo_bg="#ffffff", todo_fg="#1a1a1a", busy="#0072b2", title="#0072b2", tip_bg="#fffbe6", tip_fg="#1a1a1a"),
    # これまでの見た目: ttk の部品には手を付けない。下の色は、これまでアプリの中に直接書いてあった色と、Windows の標準の色
    UI_THEME_CLASSIC: dict(
        bad="#b00020", good="#2e7d32", note="#b25e00", faint="#888888",
        label="これまでの見た目", bg="SystemButtonFace" if _WIN else "#d9d9d9", card="SystemWindow" if _WIN else "#ffffff",
        text="SystemWindowText" if _WIN else "#000000", muted="#666666", line="#a0a0a0",
        accent="#0050c8", accent_hover="#0050c8", accent_text="#ffffff", button="#e1e1e1", button_hover="#e5f1fb",
        head="#f0f0f0", select="SystemHighlight" if _WIN else "#4a6984", select_text="SystemHighlightText" if _WIN else "#ffffff",
        field="SystemWindow" if _WIN else "#ffffff", danger="#9c0006",
        ok_bg="#c6efce", ok_fg="#006100", ng_bg="#ffc7ce", ng_fg="#9c0006", warn_bg="#fff2cc", warn_fg="#7f6000",
        todo_bg="#ffc7ce", todo_fg="#9c0006", busy="#0050c8", title="#0050c8", tip_bg="#ffffe1", tip_fg="#000000"),
}
UI_THEME_ORDER = ["light_blue", "light_green", "dark", "universal", UI_THEME_CLASSIC]
_ui_state = {"key": UI_THEME_CLASSIC, "native": None, "images": {}, "bound": False, "bold": None}



def normalize_ui_theme(value):
    """設定に入っている見た目の名前を、使える名前にする(知らない名前や、形のおかしい値は、はじめの設定に)"""
    return value if isinstance(value, str) and value in UI_THEMES else UI_THEME_DEFAULT


def ui_theme_key():
    return _ui_state["key"]


def ui_color(role):
    """いまの見た目での、役目ごとの色(ok_bg・ng_fg・muted など)。部品を作るときに、色を直接書かずに、これで聞く"""
    return UI_THEMES[_ui_state["key"]][role]


def _hex_rgb(color):
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def mix_color(a, b, t):
    """a と b を、t(0〜1)の割合でまぜた色"""
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(_hex_rgb(a), _hex_rgb(b)))


def color_contrast(a, b):
    """2つの色の、明るさの比(1〜21。文字と背景なら、4.5 以上あると読みやすい)"""
    def luminance(color):
        parts = []
        for value in _hex_rgb(color):
            c = value / 255
            parts.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _segment_distance(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def _rounded_pixels(size, radius, fill, border, outside, check = None):
    """角の丸い四角の、点ごとの色(ボタンやチェックボックスの下地)。check があれば、その色でチェックの印を重ねる"""
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            cx, cy = min(max(px, radius), size - radius), min(max(py, radius), size - radius)
            corner = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5
            edge = min(px, py, size - px, size - py) if corner == 0 else radius - corner
            if edge <= -0.5:
                color = outside
            elif edge < 0.5:
                color = mix_color(outside, border, edge + 0.5)
            elif edge < 1.5:
                color = mix_color(border, fill, edge - 0.5)
            else:
                color = fill
            if check is not None:
                s = size / 16.0
                d = min(_segment_distance(px, py, 4.0 * s, 8.4 * s, 6.8 * s, 11.2 * s),
                        _segment_distance(px, py, 6.8 * s, 11.2 * s, 12.2 * s, 5.0 * s))
                cover = max(0.0, min(1.0, 1.4 * s - d))
                if cover > 0:
                    color = mix_color(color, check, cover)
            row.append(color)
        rows.append(row)
    return rows


def _ui_image(root, name, *args):
    """角丸の絵を作る(同じものは、1回だけ作って使いまわす。絵は、どこかで持っていないと消えるので、ここで持つ)"""
    images = _ui_state["images"]
    if name not in images:
        pixels = _rounded_pixels(*args)
        image = tk.PhotoImage(master=root, width=len(pixels), height=len(pixels))
        image.put(" ".join("{" + " ".join(row) + "}" for row in pixels))
        images[name] = image
    return images[name]


# tk の部品(ttk でないもの)の色。部品の種類ごとに、どの項目を、どの役目の色にするか
_TK_PLAIN = {"background": "bg", "foreground": "text", "highlightbackground": "bg", "activebackground": "bg",
             "activeforeground": "text"}
_TK_FIELD = {"background": "field", "foreground": "text", "insertbackground": "text", "selectbackground": "select",
             "selectforeground": "select_text", "highlightbackground": "bg"}
_TK_CLASS_ROLES = {"Tk": _TK_PLAIN, "Toplevel": _TK_PLAIN, "Frame": _TK_PLAIN, "Labelframe": _TK_PLAIN, "Label": _TK_PLAIN,
                   "Message": _TK_PLAIN, "Checkbutton": _TK_PLAIN, "Radiobutton": _TK_PLAIN, "Canvas": _TK_PLAIN,
                   "Text": _TK_FIELD, "Listbox": _TK_FIELD, "Entry": _TK_FIELD}
_TK_OPTION_NAMES = {"background": "background", "foreground": "foreground", "highlightbackground": "highlightBackground",
                    "activebackground": "activeBackground", "activeforeground": "activeForeground",
                    "insertbackground": "insertBackground", "selectbackground": "selectBackground",
                    "selectforeground": "selectForeground"}


def _recolor_tk_widgets(widget, old, new):
    """
    すでにある tk の部品(ログの欄、ウインドウの地など)の色を、新しい見た目に合わせる。
    前の見た目の色のままになっている項目だけを変える(プラグインなどが、わざわざ決めた色は、そのままにする)。
    """
    try:
        roles = _TK_CLASS_ROLES.get(widget.winfo_class())
        if roles:
            for option, role in roles.items():
                try:
                    if widget.winfo_rgb(widget.cget(option)) == widget.winfo_rgb(old[role]):
                        widget.configure(**{option: new[role]})
                except tk.TclError:
                    pass                     # この部品には、その項目が無い
        for child in widget.winfo_children():
            _recolor_tk_widgets(child, old, new)
    except tk.TclError:
        pass


def _dark_title_bar(window, dark):
    """Windows: タイトルバーを、暗い見た目に合わせる(できない Windows では、何もしない)"""
    if not _WIN:
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):           # DWMWA_USE_IMMERSIVE_DARK_MODE(新しい Windows は 20、古い Windows 10 は 19)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def _configure_ttk(root, style, key):
    """ttk の部品の見た目を、key の色で作る(classic 以外)"""
    import tkinter.font as tkfont
    p = UI_THEMES[key]
    if _ui_state.get("bold") is None:            # 太字(見出し・目立たせるボタン)。ふつうの字と同じ書体で、太さだけ変える
        _ui_state["bold"] = tkfont.Font(root=root, name="ui_bold_font", exists=False,
                                        **dict(tkfont.nametofont("TkDefaultFont").actual(), weight="bold"))
    bold = "ui_bold_font"
    bg = p["bg"]
    style.configure(".", background=bg, foreground=p["text"], bordercolor=p["line"], darkcolor=p["line"], lightcolor=p["line"],
                    troughcolor=bg, focuscolor=p["accent"], insertcolor=p["text"], fieldbackground=p["field"],
                    selectbackground=p["select"], selectforeground=p["select_text"])
    style.map(".", foreground=[("disabled", mix_color(p["muted"], bg, 0.35))])
    style.configure("TFrame", background=bg)
    style.configure("TLabel", background=bg, foreground=p["text"])
    style.configure("TPanedwindow", background=bg)
    style.configure("TSeparator", background=p["line"])
    style.configure("TSizegrip", background=bg)

    # ---- ボタン: 角の丸い絵を、下地にする
    def button(name, fill, hover, border, text, bold_text=False):
        off_fill, off_border = mix_color(fill, bg, 0.65), mix_color(border, bg, 0.55)
        prefix = f"{key}.{name}"
        normal = _ui_image(root, prefix + ".n", 24, 6, fill, border, bg)
        element = prefix + ".bg"
        if element not in style.element_names():
            style.element_create(
                element, "image", normal,
                ("disabled", _ui_image(root, prefix + ".d", 24, 6, off_fill, off_border, bg)),
                ("pressed", _ui_image(root, prefix + ".p", 24, 6, mix_color(hover, p["text"], 0.10), border, bg)),
                ("active", _ui_image(root, prefix + ".a", 24, 6, hover, border, bg)),
                ("focus", _ui_image(root, prefix + ".f", 24, 6, fill, p["accent"] if border != p["accent"] else p["text"], bg)),
                border=8, sticky="nsew")
        style.layout(name, [(element, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
        style.configure(name, foreground=text, background=bg, padding=(10, 1), width=0, anchor="center",
                        font=bold if bold_text else "TkDefaultFont")
        style.map(name, foreground=[("disabled", mix_color(p["muted"], bg, 0.35))])

    button("TButton", p["button"], p["button_hover"], p["line"], p["text"])
    button("Accent.TButton", p["accent"], p["accent_hover"], p["accent"], p["accent_text"], bold_text=True)
    button("Danger.TButton", p["button"], mix_color(p["danger"], p["button"], 0.85), mix_color(p["danger"], bg, 0.4), p["danger"])

    # ---- チェックボックス: ✓ の印
    check = f"{key}.check"
    if check not in style.element_names():
        off_border = mix_color(p["muted"], bg, 0.5)
        style.element_create(
            check, "image", _ui_image(root, check + ".n", 16, 3.5, p["field"], p["muted"], bg),
            ("disabled", "selected", _ui_image(root, check + ".ds", 16, 3.5, off_border, off_border, bg, p["field"])),
            ("disabled", _ui_image(root, check + ".d", 16, 3.5, mix_color(p["field"], bg, 0.6), off_border, bg)),
            ("selected", _ui_image(root, check + ".s", 16, 3.5, p["accent"], p["accent"], bg, p["accent_text"])),
            ("active", _ui_image(root, check + ".a", 16, 3.5, p["button_hover"], p["accent"], bg)),
            sticky="w", width=23)                # 絵は16。右の残りが、文字とのすき間になる
    style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nsew", "children": [
        (check, {"side": "left", "sticky": "w"}),
        ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [("Checkbutton.label", {"sticky": "nsew"})]})]})])
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, background=bg, foreground=p["text"], indicatorbackground=p["field"], indicatorforeground=p["accent"],
                        upperbordercolor=p["muted"], lowerbordercolor=p["muted"], indicatormargin=(2, 2, 6, 2), focuscolor=p["accent"])
        style.map(name, background=[("active", bg)], foreground=[("disabled", mix_color(p["muted"], bg, 0.35))],
                  indicatorbackground=[("pressed", p["button_hover"])],
                  upperbordercolor=[("selected", p["accent"])], lowerbordercolor=[("selected", p["accent"])])

    # ---- 入力欄
    style.configure("TEntry", fieldbackground=p["field"], foreground=p["text"], bordercolor=p["line"], lightcolor=p["field"],
                    darkcolor=p["field"], padding=3)
    style.map("TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])], darkcolor=[("focus", p["accent"])],
              fieldbackground=[("readonly", bg), ("disabled", bg)])
    for name in ("TCombobox", "TSpinbox"):
        style.configure(name, fieldbackground=p["field"], background=p["button"], foreground=p["text"], arrowcolor=p["muted"],
                        bordercolor=p["line"], lightcolor=p["field"], darkcolor=p["field"], padding=3, arrowsize=14)
        style.map(name, fieldbackground=[("readonly", p["field"]), ("disabled", bg)], foreground=[("readonly", p["text"])],
                  selectbackground=[("readonly", p["field"])], selectforeground=[("readonly", p["text"])],
                  bordercolor=[("focus", p["accent"])], background=[("active", p["button_hover"])],
                  arrowcolor=[("disabled", mix_color(p["muted"], bg, 0.5))])

    # ---- 枠・タブ
    style.configure("TLabelframe", background=bg, bordercolor=p["line"], lightcolor=bg, darkcolor=bg, relief="solid", borderwidth=1)
    style.configure("TLabelframe.Label", background=bg, foreground=p["title"], font=bold)
    style.configure("TNotebook", background=bg, bordercolor=p["line"], lightcolor=bg, darkcolor=bg, tabmargins=(8, 6, 8, 0))
    style.configure("TNotebook.Tab", background=bg, foreground=p["muted"], padding=(14, 5), bordercolor=bg, lightcolor=bg,
                    darkcolor=bg, focuscolor=bg)
    style.map("TNotebook.Tab", background=[("selected", p["card"]), ("active", p["button_hover"])],
              foreground=[("selected", p["title"])], bordercolor=[("selected", p["line"])],
              lightcolor=[("selected", p["card"])], font=[("selected", bold)], expand=[("selected", (0, 0, 0, 0))])

    # ---- 一覧
    try:
        row_height = int(tkfont.nametofont("TkDefaultFont").metrics("linespace")) + 9      # 字の大きさ(画面の拡大率)に合わせる
    except (tk.TclError, TypeError, ValueError):
        row_height = 25
    style.configure("Treeview", background=p["card"], fieldbackground=p["card"], foreground=p["text"], rowheight=max(22, row_height),
                    bordercolor=p["line"], lightcolor=p["card"], darkcolor=p["card"], borderwidth=1)
    style.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", p["select_text"])])
    style.configure("Treeview.Heading", background=p["head"], foreground=p["text"], font=bold, relief="flat", padding=(6, 5),
                    bordercolor=p["line"], lightcolor=p["head"], darkcolor=p["head"])
    style.map("Treeview.Heading", background=[("active", mix_color(p["head"], p["accent"], 0.14))])

    # ---- スクロールバー(細く、矢印なし)・進み具合
    thumb = mix_color(p["muted"], bg, 0.45)
    for orient in ("Vertical", "Horizontal"):
        style.layout(f"{orient}.TScrollbar", [(f"{orient}.Scrollbar.trough", {"sticky": "nsew", "children": [
            (f"{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nsew"})]})])
    style.configure("TScrollbar", background=thumb, troughcolor=bg, bordercolor=bg, lightcolor=thumb, darkcolor=thumb,
                    arrowsize=12, gripcount=0)
    style.map("TScrollbar", background=[("active", p["muted"])], lightcolor=[("active", p["muted"])], darkcolor=[("active", p["muted"])])
    style.configure("TProgressbar", background=p["accent"], troughcolor=p["head"], bordercolor=p["head"], lightcolor=p["accent"],
                    darkcolor=p["accent"])
    style.configure("TScale", background=bg, troughcolor=p["head"])


def apply_ui_theme(root, key):
    """
    見た目を key に切りかえる(起動のときと、「設定」→「見た目(色)」で選んだとき)。
    ttk の部品は、その場で変わる。tk の部品は、すでにあるものは色を合わせなおし、これから作るものは、はじめからその色になる。
    """
    key = normalize_ui_theme(key)
    old, new = UI_THEMES[_ui_state["key"]], UI_THEMES[key]
    style = ttk.Style(root)
    if _ui_state["native"] is None:
        _ui_state["native"] = style.theme_use()          # もともとの見た目(Windows なら vista)
    if key == UI_THEME_CLASSIC:
        style.theme_use(_ui_state["native"])
    else:
        style.theme_use("clam")
        _configure_ttk(root, style, key)
    for widget_class, roles in _TK_CLASS_ROLES.items():
        if widget_class == "Tk":
            continue
        for option, role in roles.items():
            root.option_add(f"*{widget_class}.{_TK_OPTION_NAMES[option]}", new[role])
    for option, role in (("background", "field"), ("foreground", "text"), ("selectBackground", "select"),
                         ("selectForeground", "select_text")):
        root.option_add(f"*TCombobox*Listbox.{option}", new[role])
    _recolor_tk_widgets(root, old, new)
    _ui_state["key"] = key
    dark = key == "dark"
    if not _ui_state["bound"]:
        _ui_state["bound"] = True

        def on_map(event):
            try:
                if _ui_state["key"] == "dark" and event.widget.winfo_class() in ("Toplevel", "Tk"):
                    _dark_title_bar(event.widget, True)
            except Exception:
                pass                         # tkinter の知らない部品(メニューなど)
        root.bind_all("<Map>", on_map, add="+")
    for window in [root] + [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]:
        _dark_title_bar(window, dark)




def _recolor_ttk_text(widget, old, new):
    """ttk の文字のうち、役目の色（うすい字・知らせの色）で出しているものを、新しい見た目の色に合わせる"""
    try:
        if widget.winfo_class() in ("TLabel", "TCheckbutton", "TRadiobutton"):
            try:
                cur = str(widget.cget("foreground"))
                if cur:
                    rgb = widget.winfo_rgb(cur)
                    for role in ("muted", "faint", "bad", "good", "note"):
                        if rgb == widget.winfo_rgb(old[role]):
                            widget.configure(foreground=new[role])
                            break
            except tk.TclError:
                pass
        for child in widget.winfo_children():
            _recolor_ttk_text(child, old, new)
    except tk.TclError:
        pass


def read_ui_theme():
    """設定ファイルに入っている見た目の名前（無ければ、はじめの見た目）"""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return normalize_ui_theme(json.load(f).get(UI_THEME_SETTING))
    except (OSError, ValueError, AttributeError):
        return UI_THEME_DEFAULT

def read_panes():
    """設定ファイルに入っている、列の境目の位置（右の列の幅, プレビューの枠の高さ）。無ければ 0 ＝ 自動"""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return max(0, int(d.get("pane_right_w") or 0)), max(0, int(d.get("pane_top_h") or 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0, 0


PANE_PAD_L, PANE_PAD_R = 2, 10     # 右の列の左右の余白
PANE_LEFT_MIN = 600                # 境目を動かしても、左の列（設定）に残す幅
PANE_TABS_MIN = 150                # 同じく、下のタブに残す高さ（収まらない分は、スクロールで見る）
PANE_IMG_MIN_H = 150               # 同じく、プレビューの絵の高さ
PANE_IMG_MAX_W = 1440              # プレビューの絵は、ここまで（幅）

# 動画ごとの設定とプリセットをまとめて保存するファイル（ツールと同じフォルダに1つだけ）
RECORD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "avs_maker_動画ごとの設定とプリセット.json")
RECORD_MAX_FILES = 2000          # 覚えておく動画の数の上限（古いものから忘れる）

# 「値が違う項目」の表示用に、設定をまとまりごとに名前を付ける
KEY_GROUPS = [
    ("読み込み方法", ["source"]),
    ("インターレース解除", ["deint", "deint_by", "field"]),
    ("24p化", ["anime24"]),
    ("明るさ補正", ["levels", "in_low", "gamma", "in_high", "out_low", "out_high"]),
    ("色相・彩度", ["tweak", "hue", "sat"]),
    ("色かぶり", ["cast", "cast_by", "cast_gm"]),
    ("CCD", ["ccd", "ccd_th"]),
    ("リサイズ", ["resize", "width", "height"]),
    ("色空間変換", ["color"]),
]


def settings_row(s, cuts):
    """一覧に出す、動画1本ぶんの設定の要約（処理 / 明るさ / 色 / CCD）"""
    n24 = sum(1 for c in (cuts or []) if len(c) > 2 and c[2])
    if cuts:
        mode = f"区間{len(cuts)}" + (f"（24p {n24}）" if n24 else "")
        if not n24:
            mode += ("・QTGMC" if cpu_deint(s) else "・KFM") if s.get("deint") else ""
    elif s.get("anime24"):
        mode = "24p化"
    else:
        mode = ("QTGMC" if cpu_deint(s) else "KFM") if s.get("deint") else "解除なし"
    if s.get("levels"):
        lv = f"{s.get('in_low')}〜{s.get('in_high')}"
        if str(s.get("gamma")) not in ("1", "1.0"):
            lv += f" γ{s.get('gamma')}"
    else:
        lv = "なし"
    if s.get("tweak"):
        parts = []
        if str(s.get("hue")) not in ("0", "0.0"):
            parts.append(f"色相{s.get('hue')}")
        if str(s.get("sat")) not in ("1", "1.0"):
            parts.append(f"彩度{s.get('sat')}")
        tw = " ".join(parts) or "なし"
    else:
        tw = "なし"
    if cast_active(s):
        tw = ("" if tw == "なし" else tw + " ") + f"かぶり{s.get('cast_by')}/{s.get('cast_gm')}"
    ccd = str(s.get("ccd_th")) if s.get("ccd") else "なし"
    return mode, lv, tw, ccd


SOURCE_CHOICES = [
    "自動（拡張子で判断）",
    "AviSource",
    "LWLibavVideoSource",
    "FFVideoSource",
]

# ---------------------------------------------------------------- 内蔵CCDフィルタ（VirtualDub用 .vdf, 64bit）
# Camcorder Color Denoise 1.9 (Stolyarevskiy Sergey) をそのまま圧縮して埋め込んでいます。
CCD_VDF_ZB64 = (
    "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"
    "WC1l6dudF1kZyhY+lRmmyQnnKSGbtp7ismLJ3xugbYyl251X9Y/RrLf4GixL5vEgliVnmZao2NMKHoOyZCMvy5JNHIslm03Vsacw"
    "R2TJG3l1LPlxjsWSj3IslvwPjsWSfuepy59oy3P5hDFGkx/koCM0+QAHsSg8lc/L2GJXKQctoMn1HFRPkx3OE7q7LeoAu2LpYmPy"
    "4X3bUMcJAfGERTQYkT3obo7I0oxtjMgeNgiILF0vIrKHTgGRpf0i4mQaZzUrgDHbGBJgQxbjgM7L0ncJeI9aFG/XodlfGQ+aWHKZ"
    "MpkQhxdstyvYPomCfruC8tBcQX87OKssebGJVfYU44gseaMJ8Ubn0PLjCRsvs9Jux0q7DSvtdqy027DSbsdK+yRY8dux4rdhxW/H"
    "it+GFb8dK7KCJi13p4I3Ks4rJ5Nm31qQYX2AzzVZ8rAiLGE4ERyiv2mK1nSa7vQaslRg41LZXzYXRrbz7PgWk3zY02c4Ikt+NqEg"
    "WXUhHqiELO/MUV03SxN5yfeeoL+PcO4fsbx0T+wWUnlBlpydsGAp/V3OC7Lkir9NwWpLWAizO5q8OmFBhtXFC3ZZCuZCwXlrb3br"
    "pWV66QL0MNdxU8dBZzUwSgNKghfR9PcI54Yln+DLBSx50tSyk9LSfRdLfseEyJ6W8MUClixPOBP+Of09y/2aFYXtHz+Xv+U411K3"
    "jWh+bnnxYSeaCraDlM/fWXKLiWv2tI0jsuQu3mKWjCVsMVsOeZnX9bJluwhqIUu+aqqLPb3Oy7Lkar6szbYlbHY5ep+3aKkqHn+z"
    "Ui3OITkrVTCJfQ+f4XEzS95n2uTAnr7EEVny65wFlnzVlUim7IX8D/nE4GfSpgbJRM5aXtAjDliSh/hdLFloisnZ0zxeliUP8bIf"
    "oclPao4y3UKz2uhvijKOhqS5R9nzdh67s+QRzbGvNEmlpFavpll1vBaW3MjiX8RDRJk777C60cKdjSnNsIyDNiir6W8V92RVko90"
    "fGPLB+YOlvyQyfmwp6MckSV/YYC6WfJ1U1n29BvF8Y2CzEe7HR/tBh98yaedJV/jzXzNho92Gz4kedwjee02lnyVy55V9B8c6z+k"
    "uiUNMfc7jTsWlryQOyWW3GFySuzpo85voWfTrJWCM14pLZ62s5p2c9B+S+V2LmeBpXZUjCXX8wFivfN6JmehbYe8SDMkrUR17Jea"
    "LPVEtmhzDy/Fkg+ZxMeenuCIT1jGA4L4b5a1FYTIkorZO9KnVO5ZWTLbhMie8jkiSxaZENlTGUdkyYUJHbMshXY7KbTbSKHdTgrt"
    "NlJot5NCuyGFDL5ZLcNGCu02Umi3k0K7jRTa7aTQPgkp+O2k4LeRgt9OCn4bKfjtpOC3kYLfTgp+Gyn47aTgt5GC304Kzkvn//z7"
    "3/F3Bf09QH/Z3p4n2QopNbg01zsr/xH6+0n6e6cDfWOftMWdOdFjG4w/QMuVWvb/Wv/YdmeF4dPfRQ4HEVxumY9dy+IDy3at5x3K"
    "r6J81NPfi9guYsuuSus7erYRxfr3LC1/mv6eT/HW0t8u+nuRZR/Sbof6fJZAdwb9nWvZK8V2jFj/2Baif7PsCfmtA/5LFvz/TILv"
    "cZtXZ2fT30WWnVmrHNr3AQq/iv5+jP4es2yxut+hfDI9SUu4lndH91vemrH3sy862P8qy+y00xKQWf+utmzVv57+3qKa++txh/Ls"
    "U4fn6O/3LRNVNvn8D4fy2yx2HaC/g/Q3Ynl7Y/27lcLvoL9HLTPJB+nvYw7l2euZt9luLs08vSulv4sc7OuYZZT2ucx+xPpnHaxL"
    "LaPg//a/8sHQCCwYwvfJf34bQmLj2GPT3yWGGy1VNAfbGFfwDSL4W15N1bnT5fEKXqYtTYJzH10XA1oExnbFpCjsS+FvwnzGnbge"
    "vKaUhFYuAp1IUs/5KvnmPhFOKwK1JcEJIlB1EpzLEKgiCQ5sqIUVGKwL4oUQ5EySVjyrkv3rXKo/gfM6EtAqh081heFTU2Hv+mKz"
    "/Qz0xfuEMna2Ub4rxtbfiQZV2ZmWT/CKPBinUsaJcBw3xoH3HhkSHrz4hWPrvTbtMvigYsnCOG0IXdqQh29FZqv3mvqCrUdh/iAP"
    "41zvtcM5l+JkGjzLzoMtzOVjHJ9tD2ti254xzr+67NrVxV7iYpwttv0UfPYBQ+85tjiX0HpyMA6cSKPb+o1G0W/gz4i552D2A3sn"
    "VSfbeAf24zPsR3Fs17EE7WI8+w2eO8bDbVE4qzoSEfD2uhjPpcbKsvXvATh7xp287/C2L0OcFf1N2s76TqXRd/Id+06F0XcyFH7q"
    "glmGJw0ZFjjK8BJDhji6kQz62wiy0+ssQyYfggO0skoUy47Xv7Z8mgz5VDvKZ20C+ZRHOUNEPscc7fDMJGR4uSFDuN8dPjA3G+Kv"
    "wcbmJZchwQFaN//NbezQJGTYNAkZHpuEDIGZZDK8zZAhOUzc1JGhV8IZR+ckjluq4fymc8SRcQJBSs8VIbcgSHW5CIGx9IAJMgvO"
    "ETIg9SMjWxBLyhkTDt6GsUyExN2CdnDqSgSpNuEcRZA2A8L0TtoF8mlN4VspnPQO78Eyk+jd56j3U4bemxz13mXoHTZAz7LVe7XK"
    "dAr8pNrqvXQSer/H0HtseGxvIDwWigVF7X8eMbJz2ST8zzImQz2Fn4JglmG1mrzvlE6i78ConqzvPDuJvgNzLCKfE459p3oSMnyK"
    "9x3LrRTk7yk4P+u8xOPgDxHOgfOslklKOYxEU5Kqc8TYZkhVd5Tqi4ZUixW7M24gGoQYkESDr7jtcCAahBiQRIMfVJwivYokkR5E"
    "cRC7kSjux7bRKWhwZ0ryCA3ishyjV7pttfyGoWXL9RzstRIqdvi8xB7yTah6lTjjSPOQeIPMyOLDwUAs2B+rMs3RCuEcrtWiH4OZ"
    "TYUJZwOCHE4yc4E5yrEkOHd4yPlryeKxw4ZlvuQ4l5mMZVYk8pm0n8JaBOFH7j3Mev2G9VY5Wu9Zw3rL6KxGtt7Kmcx6v5ajyJ9s"
    "YuuFNUJivXMd5zIwgyFzmZDuZOE7JzGXAV9H5jIVLqe5zCMa6wVLHecyW4y5jNd5LjOJnnLc6ClvSR6A9ZR8lfUUfjeJ+PcY2PMF"
    "zv4wUr565YqKKm4/GPodOFXuArEX/BTOcUtgq4EAEEeyWSOW+qOH7FYifcfwtBcwe4Yd3qlJ7FmeCzN7rp6Epz1s2Gqxo62CDJPZ"
    "6n+VM1s97rHGJMxW96cyW81XnWz1dznMVj/r6I0PT8Ibv+phdjhddfLGxyZhY7CbnNjYIUcbW8ttTLzkxfiDKKRiTeIxd3YKeR/h"
    "shn1WAtXp5BP3hPh9CIc31rRxkZTyJsc7p+vSCFrBRxyQwqZ1WomOyQ843UJVYr9qB22TcKvGtTV2zxOdnjcsMNSRzusUp1HfOaf"
    "jVZgH+6ytdU7Kpmt7kM/M21t9Sad2er3HG31SC6z1TO2Nga2enIStgpdnNhqperkM7cZPnOao888OQl7hjV0Ys+POEYXfaqw/iNc"
    "wMP+PgM2ti6xPQMvJ9eLdvgCgjSliFb3Kthhqgj5TQrx/Bzye5Q8sUGaJa1jlglzr5lTtsxqRks96XKcJU3CMtsSeEhjlmRYZqqt"
    "xMAyC+uYZW4t4PtYzZY5kMYsc8DlZJlX5DPL/KDj6uXZSVhmpc4s80+OljlmWGal88rJJCzzjGGZZxw97bhhmcJVPtaVk5rkK5Nt"
    "Dl7UtLLtTbwyCfoa8DN9wUqgbquvUxlMX1c6jmilKtNFqe3cAXSxPI3pwmPLEejiTkMXxc4rMKnJV1PvM+RsXEBkfuOcyuTsPL+Y"
    "jXCO1YgeoBxBdiaMkSYGAnStCa/zE8il5M2R1/AJDeAva6X5qaH3O+m6hqz3nZPwCVzvzisnr08iaoon8gl1HV1l/pb6qgRvNChO"
    "XUUiHOpb2hykyuup720z1aPY4dQ0JcJBpsDm72kYZ5E8ghCee6uT0mqpWZSEVllvb+9Og5YDTk0NPtHSCYf105suYv30X5Fqz7Ht"
    "p5syWT+92XHE98xifrVHcxrxq9XkfnVVOuvLmY5+9TGjL8927Mulqcn9Ksygc4xVWXu/+k0+4vObuix+tbQ2uV+dTP/yJfCrxDbq"
    "evWk9lNXoyTFae4tTY5T40uAw+wnPMDs54uq0zrST7KY/fQ4+vnIJPx8XQazjYudVwIn4cNfM3QqXFEm/LWnMp06R3EXI5zTCTx2"
    "XxzqRTiSN+bW8gx9I/s3sBb2ftnFvLHP0RvfpiZfLSwdZFp+MYWsdMhaXp3NtHyZo5e4eA7zEr9znsNOwkt8yrCEBsc57M5JeADY"
    "50A8QMQx5oddpHRFkV3hZvq7DNE5W5t4xL8FxuU6ccQ/jiAVJsiXEeSACfIs2GG9CPklRBcmCJjeCRMkH0GqG0RImQ43rIiQGgQ5"
    "02C1zLOGZcLnGN6/qWX6DMvc6WiZJ1TnNyzMMt8aYZYZRUPCLlvL/KKPWWaH47ygey6zzOc9TpZ5Uk2+Eghv18hK4AnHXQ2vZTLr"
    "fcNxjHvZGOO6nFcCJ2Hhpw0Lhz00+bYWPsclvt3u1+3eHB1u/GuPcS7HMeWS/UynmmrtlUyn7jym08WOnuTsJMaUF7OZLoacd1lM"
    "YkxZa8hQuNWP1TGID2yPExnajykURTFwbCSv/UWSL51Er4wYvdLt2CsXuRLvqQANjh5gGnxCcdJg+SQ0CF4i2Viwwcc0GHV8u3Ry"
    "MmOBznqKTItpeadLmP3ROxDFv71wZ0dj4rHgY+CfveJKzt26oB0MeRBWFzaKHvs0giwy4fwc7uEw4Wgov6LJaj/HDPuBXZzz/gr2"
    "0+RoP3HDfpY42k+lK/F+NrCfcz/A7Od61MqVtvbjN+znYcd4Y+Ei5tXPSXGysWpXcq8Oey/zHUYrZodfMOxwwjEmOTMJOzxs2KHP"
    "cR9aVLRDerOk1WOfbnonHtvtvEY9idWef/kQ09cDtj4B9JVZkLy/R1zJPfY5uUzOFzmv5OjJPfZVhgwH+3YH7ds1/GHWrnsc/dhq"
    "o135jrZxjcHzZfIqhKSvFY76ikzmnUISfeEYO4nN4/c7XvFtu70/vNWQIb/X09ouX3NyO/xrtAv0lfsRpq83M5z0tdnQV8xRPicn"
    "YYdqHtPpEedVCD35vhT4UpnIULhpVPgr8jIZJt7bw+Wc8jeTM/PzxyYRJwxMIk5IuY3pq9DlpK8nDH0NOerrzCTihKOGvp53jBOq"
    "9eT++XVvgjiBzfGZLmTJy3JWykOAVLa6Syf+3oCcN6xZIJWHVQtk1f0pBoRSXzQl6mUSdV2iXiFRXyBRr5gS9RaJul+ifkCifrtE"
    "vWpK1Csk6qUS9SaJ+jaJevWUqC+SqPsk6lUS9UqJetOUqC+RqBdL1Ksl6o0S9bYpUV8rUa+SqO+UqMcl6v4pUd8pUT8gUT8uUX9W"
    "or5zStRLJeqKRH2RRL1Yoj48JeptEvWdEvVDEvW7JOqRKVEfkajfJlE/KVH/d4n6xJSo10vUmyTqEYn6hyXqB6ZE3S9Rj0jUb5Oo"
    "PyJRPzQl6jsk6hMS9WMS9a9L1A9PiXqlRH2RRL1Nor5Lon7blKjPkKjDF5Zm6qUS9TSJ+rEpUa+WqFdLbR+WqB+QqB+fEvUqiXqF"
    "RN0vUb9Eon5iStQHJOqHJOonJOovSNQfmRL1YYn6YYn6IxL1MxL1k1Oi3iRRb5OoT0jUb+TU6UyhXXOesQ6H+0YBxK13MD48Ht5N"
    "viE2t+L032FGRluxIl+h1PHsWLPDkXuc2Ctp2+9O0PZ3oV2VpxjPdu9PaSuOaUlxVkeYbajpjjO701OyusOS1Z2WrO4tyerqU63W"
    "8uKUqB+TqJ+VqBdbfe+qmyXqZ6ZE/TaJ+hmJui5RD0vUX58S9csl6scl6qclyf+35G3OTon6tRL1UxL1sxL1VVLb35oS9dsl6q9L"
    "1H2S5K+SqCubpkL9Zon6ixJ1RaLul6jrU6J+SKJ+UqL+uiT5xRJ135SoXyVRf0SifkaiXiJRL54S9QMS9RMS9Rcl6nqq1c8/OIkx"
    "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"
)

_ccd_cache = None


def ccd_vdf_path():
    """内蔵のCCDをツールと同じフォルダに書き出して、そのパスを返す"""
    global _ccd_cache
    if _ccd_cache and os.path.isfile(_ccd_cache):
        return _ccd_cache
    data = zlib.decompress(base64.b64decode(CCD_VDF_ZB64))
    digest = hashlib.sha256(data).hexdigest()
    dirs = [os.path.dirname(os.path.abspath(__file__))]
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(os.path.join(os.environ["LOCALAPPDATA"], "AVS_Maker"))
    last = None
    for d in dirs:
        path = os.path.join(d, "ccd_64bit.vdf")
        try:
            ok = False
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    ok = hashlib.sha256(f.read()).hexdigest() == digest
            if not ok:
                os.makedirs(d, exist_ok=True)
                with open(path, "wb") as f:
                    f.write(data)
            _ccd_cache = path
            return path
        except OSError as e:
            last = e
    raise ValueError(f"CCDフィルタの書き出しに失敗しました: {last}")


# ---------------------------------------------------------------- 数字・時間の整形
def _num(text, name, as_int=False):
    text = str(text).strip()
    try:
        if as_int:
            return str(int(text))
        float(text)
        return text
    except ValueError:
        raise ValueError(f"「{name}」には数字を入れてください（今の値: {text!r}）")


def fmt_tc(frame, fps):
    tenths = int(round((frame / fps if fps else 0.0) * 10))   # 先に 0.1秒単位に丸める（59.96秒が「60.0」にならないように）
    h, rest = divmod(tenths, 36000)
    m, rest = divmod(rest, 600)
    return f"{h}:{m:02d}:{rest // 10:02d}.{rest % 10}"


def fmt_dur(sec):
    sec = max(0, int(sec))
    h, rest = divmod(sec, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f"{h}時間{m:02d}分"
    return f"{m}分{s:02d}秒"


def fmt_num(x, decimals):
    """増減した数字を見やすく整える（-16 / 1.05 / 1.0 のように）"""
    s = f"{round(x, decimals):.{decimals}f}"
    if decimals > 0:
        s = s.rstrip("0")
        if s.endswith("."):
            s += "0"
    if s in ("-0", "-0.0"):
        s = s[1:]
    return s


def bump_value(text, sign, step, lo, hi, decimals, big=False):
    """入力欄の文字を数値として step だけ増減して返す。数字でなければ None"""
    try:
        x = float(str(text).strip())
    except ValueError:
        return None
    x += sign * step * (5 if big else 1)
    x = min(max(x, lo), hi)
    return fmt_num(x, decimals)


def make_cast_scale(parent, var, length=120):
    """色かぶり補正のつまみ（−100〜+100）。横の数字の欄と同じ変数につながっていて、どちらを動かしても同じ値になる"""
    state = {"busy": False}

    def from_scale(val):
        if state["busy"]:
            return
        new = str(int(round(float(val))))
        if var.get() != new:
            state["busy"] = True
            try:
                var.set(new)
            finally:
                state["busy"] = False

    sc = ttk.Scale(parent, from_=-100, to=100, orient="horizontal", length=length, command=from_scale)

    def from_var(*_):
        if state["busy"]:
            return
        try:
            val = max(-100.0, min(100.0, float(var.get())))
        except (ValueError, tk.TclError):
            return
        state["busy"] = True
        try:
            sc.configure(value=val)      # set() は、欄が無効（チェックなし）のときに効かないので、値を直接入れる
        finally:
            state["busy"] = False

    var.trace_add("write", from_var)
    from_var()
    return sc


def make_spin(parent, var, step, lo, hi, decimals=0, width=6):
    """↑↓キー（Shiftで5倍）・マウスホイール・▲▼ボタンで値を増減できる入力欄"""
    def bump(sign, big=False):
        new = bump_value(var.get(), sign, step, lo, hi, decimals, big)
        if new is not None:
            var.set(new)
        return "break"

    def tidy():   # ▲▼ボタンで増減したあとの桁そろえ
        new = bump_value(var.get(), 0, step, lo, hi, decimals)
        if new is not None:
            var.set(new)

    if hasattr(ttk, "Spinbox"):
        w = ttk.Spinbox(parent, textvariable=var, width=width, from_=lo, to=hi,
                        increment=step, command=tidy)
    else:                       # 古いPythonではSpinboxがないので普通の入力欄＋キー操作
        w = ttk.Entry(parent, textvariable=var, width=width)
    w.bind("<Up>", lambda e: bump(+1))
    w.bind("<Down>", lambda e: bump(-1))
    w.bind("<Shift-Up>", lambda e: bump(+1, True))
    w.bind("<Shift-Down>", lambda e: bump(-1, True))
    w.bind("<MouseWheel>", lambda e: bump(1 if e.delta > 0 else -1, bool(e.state & 0x1)))
    return w


# ---------------------------------------------------------------- カット（残す区間）
# 残す区間の帯（プレビューの下）の色。区間ごとに順番に使う（見た目によらず同じ）
SEG_COLORS = ("#4e9af1", "#f28e2b", "#59c36a", "#ef6f6c", "#b58ad6", "#e6c229", "#4fc4c4", "#ff9da7")
SEG_BAR_H = 20
SEG_BAR_BG = "#222222"
SEG_BAR_CUT = "#4a4a4a"      # カットされる所
SEG_BAR_ALL = "#6f7f8f"      # 区間なし（全部が残る）
SEG_BAR_PEND = "#ffe14d"     # 選んでいる途中の開始点・終了点


def normalize_cuts(cuts):
    """開始順に並べて、重なりを整理する。区間は (開始, 終了, 24p化するか)（両端を含むフレーム番号）。
    区間は自動では結合しない（利用者が分けた区間はそのまま残す）。
    前の区間と一部が重なるときは、あとの区間の開始を前の区間の次のフレームにずらす（同じコマを2回使わないため）。
    前の区間に完全に含まれる区間は取り除く"""
    items = []
    for c in cuts:
        s, e = int(c[0]), int(c[1])
        f = bool(c[2]) if len(c) > 2 else False
        if e >= s:
            items.append((s, e, f))
    items.sort(key=lambda x: (x[0], -x[1]))
    out = []
    for s, e, f in items:
        if out:
            pe = out[-1][1]
            if e <= pe:
                continue
            if s <= pe:
                s = pe + 1
        out.append((s, e, f))
    return out


def trim_expr(s, e, nframes=0):
    """1区間ぶんの Trim(…)"""
    if nframes and e >= nframes - 1:
        return f"Trim({s}, 0)"            # 最後まで
    if e == 0:
        return f"Trim({s}, -1)"           # 0フレーム目だけ（Trim(0,0)は全体になるため）
    return f"Trim({s}, {e})"


def cut_expression(cuts, nframes=0):
    """avsの Trim(…) ++ Trim(…) の1行を作る。区間がなければ空文字"""
    cuts = normalize_cuts(cuts or [])
    return " ++ ".join(trim_expr(s, e, nframes) for s, e, _ in cuts)


# ---------------------------------------------------------------- 映像を音声に合わせる（v1.16.0 から）
# 録画は、音声を機器から届いたまま保存する。機器の時刻と音声の量のずれは、映像と音声のずれとしてファイルに残る。
# それを、avs の中で映像のコマを抜く・足すことで合わせる（音声は変えない。録ったファイルも変えない）。
# 元になるのは、録画ファイルの横の「(名前).録画の記録.json」に入っている、ずれの変わり方（audio_sync_curve）。
SYNC_STEP = 0.75        # ずれがこのコマ数を超えたら、1コマ調整する（行ったり来たりしないよう、半コマより大きくしてある）
SYNC_SUFFIX = ".録画の記録.json"


def sync_plan_from_curve(curve, fps, nframes=0):
    """ずれの変わり方 [(時刻, ずれの秒数)…] から、調整の一覧 [(コマ番号, -1 か +1)…] を作る（コマ番号の小さい順）。
    ずれがプラス（時刻のわりに音が足りない＝音声が先に進む）なら、映像のコマを抜く（-1）。マイナスなら足す（+1）。
    コマ番号は、取り込んだままの番号"""
    plan, used, cur = [], set(), 0
    for item in curve or []:
        try:
            t, y = float(item[0]), float(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        v = y * fps
        while v > cur + SYNC_STEP or v < cur - SYNC_STEP:
            d = -1 if v > cur else 1
            cur += 1 if d < 0 else -1
            f = max(1, int(round(t * fps)))
            while f in used:
                f += 1
            if nframes and f >= nframes - 1:
                continue                       # 動画の終わりより後ろは、調整しない
            used.add(f)
            plan.append((f, d))
    return sorted(plan)


END_CUT_KEEP = 2.0        # 終わりの候補からカット区間を作るとき、候補より後ろに残す秒数（候補の位置は 1〜2 秒の誤差がある目安なので、多めに残す）


def end_cut_from_record(path):
    """動画の横の録画の記録に「終わりの候補」があれば、頭からそこまでを残すカット区間を返す。無ければ None。
    戻り値：((0, 最後に残すコマ, False), 候補の秒)。動画も記録も変えない"""
    try:
        with open(os.path.splitext(path)[0] + SYNC_SUFFIX, encoding="utf-8") as f:
            data = json.load(f)
        sec, frames = data.get("end_candidate_seconds"), data.get("file_frames")
        if not isinstance(sec, (int, float)) or not isinstance(frames, int) or sec <= 0:
            return None
        last = int(round((sec + END_CUT_KEEP) * 30000 / 1001)) - 1
        if last < 30 or last >= frames - 1:         # 短すぎる・動画の終わりより後ろ：入れない
            return None
        return (0, last, False), float(sec)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


# ---------- 明るさの揺れをならす（v1.52.0。地が 1色の場面だけ。元の動画は変えず、直した範囲を別の動画にして、avs で差しかえる）
FLICK_MAX_SEC = 60.0             # 1回にならせる長さ
FLICK_MARGIN = 60                # 範囲の前後に、手がかりとして読むコマ数（揺れていない所の明るさを知るため）
FLICK_CALM_SPAN = 15             # 「落ち着いている」と見る幅（前後のフィールド数）
FLICK_CALM_RANGE = 1.5           # その間の明るさの動きがこれ未満なら、落ち着いている
FLICK_GAIN_MIN, FLICK_GAIN_MAX = 0.5, 2.0
FLICK_PV_W = 360                 # 確かめる窓の絵の幅（前・後それぞれ）
# 直し方（v1.55.0）。"flat" ＝ 今までの「地が 1色の場面」。"picture" ＝ 絵のある場面で、画面全体が一瞬暗く・明るくなる揺れ
FLICK_MODES = (("flat", "地が 1色の場面（白い地に字が流れる など。行ごとに整える）"),
               ("picture", "絵のある場面（画面全体が、一瞬暗く・明るくなる）"),
               ("lift", "動く場面の頭の浮き（場面が変わった直後、全体が浮いて・沈んで、すぐ落ちつく）"))
# 「動く場面の頭の浮き」（v1.69.0）。今までの 2つの直し方には触らない（別の関数 flick_make_lift）
FLICK_U_SD = 4.0                 # 平らな所：区画（縦 8 行 × 横 16 画素）の中のばらつきが、範囲の間ずっとこれ未満
FLICK_U_MIN = 28.0               # 平らな所：黒い縁ではない（いちばん暗いときでも、これより明るい）
FLICK_U_SAME = 6.0               # 平らな所：ほかの平らな所と、動きがこれより違う区画は外す（同じ物が映り続けていない）
FLICK_U_NEED = 12                # 平らな区画が、これより少なければ直さない（画面の 2% にも足りないときも）
FLICK_U_REF = 5                  # 基準にする、範囲の終わりのフィールド数（上の行・下の行のフィールドごとに）
FLICK_U_DEAD = 0.5               # 差がこれより小さいフィールドは触らない
FLICK_U_KEEP = 4                 # 下の端の、触らない行の数（フィールドの行。ヘッドの切りかわりの乱れ）
FLICK_U_FAR = 50.0               # 明るさの違う所（足し算か掛け算かを確かめる所）：平らな所の明るさから、これより離れている
FLICK_U_DITHER = ((np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) + 0.5) / 16.0) if HAS_IMG else None
FLICK_P_WIN = 90                 # 「ふだんの絵」を作る幅（前後のフィールド数。約 1.5 秒）
FLICK_P_STEP = 6                 # 「ふだんの絵」を作り直す間隔（フィールド数）
FLICK_P_CUT = 0.6                # 色が変わった区画がこの割合を超えたら、場面の切りかわり
FLICK_P_KNEE = 110.0             # これより明るい所は、白い字の明るさに合わせて別に戻す
FLICK_P_MIN_A, FLICK_P_MIN_B = 0.03, 2.0   # 倍率が 3%・ずれが 2 より小さいフィールドは、そのままにする（動く絵での誤りを減らす）
FLICK_P_NEAR = 45                 # 揺れたフィールドの前後このフィールド数（約 0.75 秒）は、小さなずれも続けて戻す（v1.56.1）
FLICK_P_FADE = 15                 # そのうち、端のこのフィールド数で、だんだん弱める
FLICK_P_TRUST = 8                # 直しの強さを決めるときに見る、前後のフィールド数（v1.60.0。v1.62.1 で 4 → 8）
FLICK_P_LOW, FLICK_P_FULL = 0.55, 0.65   # 合った割合がこれより低ければ直さない・これ以上なら全部戻す（v1.62.1。前は 0.6・0.8 で、戻し方が半分になる所があった）
FLICK_P_LEVEL = 0.10             # 明るさがこの割合より大きく変わったまま戻らない所だけを「段」と見る（v1.62.1。前は 0.05 で、ゆっくり動く揺れまで段と見ていた）
FLICK_M_PIVOT = 28.0             # 動く絵：明るさの落ちこみの軸（実物では、これより暗い所はほとんど変わらない。v1.61.0）
FLICK_M_JUMP = 0.05              # 動く絵：止まっている所が 2 フィールドの間にこの割合より大きく変わったら、揺れと見る
FLICK_M_LAGS = (1, 2, 3, 4, 6, 8)    # 動く絵：何フィールド前と比べるか
# 横の線（1枚のフィールドの途中の行を境に、明るさがわずかに変わっている所）を消す（v1.63.0）。値を変えるときは、別のテープで確かめてから
FLICK_L_ON = True                # False にすると、横の線を消す処理をまるごと使わない（v1.62.1 と同じ仕上がり）
FLICK_L_GATE = 0.02              # 1枚の中の直し量の、上下の差がこれより小さい枚は調べない
FLICK_L_MIN, FLICK_L_MAX = 0.012, 0.06      # 線と見る段の大きさ（明るさの比）
FLICK_L_NEAR, FLICK_L_REFS, FLICK_L_NEED = 30, 12, 6      # 手本：同じ場面・同じ側の、前後 30 枚までの近い 12 枚（6 枚取れなければ触らない）
FLICK_L_SIGMA, FLICK_L_ROWS = 14.0, 25      # 広い範囲の明るさは残して、段の前後 25 行の急な変わり目だけを戻す
FLICK_M_EDGE = 0.025             # 動く絵：1フィールドの中で、区画 3つ（12 行）の間にこれより大きく変わったら、そこは 1行ずつ測り直す
FLICK_P_BLACK = 32.0             # 行ごとの明るさの違いを出すとき、これより暗い所（黒い地 など）は見ない（v1.63.1）
FLICK_P_LIFT = 30.0                # 合わせた式で、真っ黒がこれより大きく浮く状態が続く所は、合わせ方のまちがいと見て使わない（v1.63.3）
FLICK_P_PLAIN = 0.75              # 区画のこの割合以上が同じ明るさ（まん中の値 ±10）なら、「ほとんど 1色の絵」として合わせる（v1.63.4）
FLICK_P_JUMP = 0.025              # 帯ごとの合わせ方を使うのは、画面全体の明るさが、となりのフィールドからこの割合より大きく変わった所の前後だけ（v1.66.0）
FLICK_P_JUMP_NEAR = 2             # その前後のフィールド数
FLICK_P_MID = 0.05                # 帯ごとの合わせ方を使うのは、となりのフィールドとの比が、上下の帯どうしでこの割合より違うフィールドだけ（v1.66.2。0 で切れる）
FLICK_P_SLOPE = 0.03              # 「傾きの手がかりがある」と見るのは、暗い所と明るい所で、となりのフィールドからの変わり方が、この割合より違うとき（v1.66.2）
FLICK_P_SURE = 0.8                # 合った割合がこれより低いフィールドは、式の傾きを使わず、主な明るさでの倍率 1つで戻す（v1.66.2。0 で切れる）
FLICK_P_BANDS = 8                # 1フィールドの途中で明るさが変わっているとき、上下に分ける帯の高さ（区画の行数）


# 直し方の計算の版。ならした動画の中のコメントに書いておき、「まとめてやり直す」で、作り直しが要るかを見分ける（v1.62.0）。
# 計算を変えて仕上がりが変わったら、その直し方のほうだけ、アプリの版に上げる（上げ忘れると、やり直しの対象にならない）
FLICK_ALGO = {"flat": "1.72.0", "picture": "1.66.2", "lift": "1.69.0"}
FLICK_TAG = "flickfix"


def flick_tag(mode, rect=None, fade=0):
    """ならした動画の中に書く印：直し方・計算の版・作った日時（日時は v1.67.0 から）・測る場所を決めたときは、その四角（v1.69.0）・
    範囲の終わりで引く量を 0 に近づけたときは、そのコマ数（v1.69.1）"""
    return (f"{FLICK_TAG} {mode} {FLICK_ALGO[mode]} {time.strftime('%Y-%m-%dT%H:%M')}"
            + (" rect=" + ",".join(str(int(v)) for v in rect) if rect else "") + (f" fade={int(fade)}" if fade else ""))


def flick_fade(path):
    """ならした動画に書いてある、範囲の終わりで引く量を 0 に近づけるコマ数。書いていなければ 0"""
    for t in avi_comment(path).split()[4:6]:
        m = re.fullmatch(r"fade=(\d+)", t)
        if m:
            return int(m.group(1))
    return 0


def flick_rect(path):
    """ならした動画に書いてある、測る場所の四角 (x0, y0, x1, y1)。書いていなければ None"""
    for t in avi_comment(path).split()[4:6]:
        m = re.fullmatch(r"rect=(\d+),(\d+),(\d+),(\d+)", t)
        if m:
            return tuple(int(v) for v in m.groups())
    return None


def flick_made(path):
    """ならした動画に書いてある (直し方, 計算の版)。書いていない（v1.61.1 までに作った）ものは None"""
    t = avi_comment(path).split()
    return (t[1], t[2]) if len(t) in (3, 4, 5, 6) and t[0] == FLICK_TAG and t[1] in FLICK_ALGO else None


FLICK_MODE_NAMES = {"flat": "地が 1色の場面", "picture": "絵のある場面", "lift": "動く場面の頭の浮き"}


def flick_info(path):
    """ならした動画 1つの記録（v1.67.0）：直し方・計算の版・作った日時・今の版の計算か。
    日時は、動画の中の印から。印に無い（v1.66.2 までに作った）ものは、ファイルの更新日時（at_file が True）"""
    t = avi_comment(path).split()
    made = (t[1], t[2]) if len(t) in (3, 4, 5, 6) and t[0] == FLICK_TAG and t[1] in FLICK_ALGO else None
    at, at_file = "", False
    if made and len(t) >= 4 and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", t[3]):
        at = t[3].replace("T", " ")
    else:
        m = file_mtime(path)
        if m is not None:
            at, at_file = time.strftime("%Y-%m-%d %H:%M", time.localtime(m)), True
    if made is None:
        how, old = "古い計算かもしれません（版の記録なし）", True
    else:
        old = made[1] != FLICK_ALGO[made[0]]
        how = FLICK_MODE_NAMES.get(made[0], made[0]) + (f"・古い計算のまま（v{made[1]}。今は v{FLICK_ALGO[made[0]]}）" if old else f"（v{made[1]}）")
    return {"mode": made[0] if made else None, "ver": made[1] if made else None, "at": at, "at_file": at_file, "old": old, "how": how}


def flick_info_text(path):
    """AI連携の文に足す 1言"""
    r = flick_info(path)
    return f"{r['how']}・作った日時 {r['at'] or '不明'}" + ("（ファイルの更新日時）" if r["at_file"] and r["at"] else "")


def flick_old(path, s, e):
    """「まとめてやり直す」で入れかえる前の、ならした動画の置き場所（戻せるように、窓を閉じるまで残す）"""
    return flick_path(path, s, e) + ".前"


def file_mtime(path):
    """ファイルの更新日時（秒。読めなければ None）"""
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return None


def flick_wob(x):
    """明るさの細かい動き（最大）：前後 4 フィールドのまん中の値から、どれだけ離れるか"""
    x, k = np.asarray(x, np.float64), 9
    p = np.pad(x, k // 2, mode="edge")
    return float(np.abs(x - np.median(np.stack([p[i:i + len(x)] for i in range(k)]), axis=0)).max())


FLICK_DIR = "明るさ直し"                   # 直しの動画を入れるフォルダ（録画の横。その中に、作品ごとのフォルダ。v1.72.0）
FLICK_FILE = re.compile(r"\.明るさ直し_(\d+)-(\d+)\.avi(\.前(?:\.\d+)?)?")
FLICK_NOTE = "直しの記録.json"            # 片づけた直しの、範囲と直し方の記録（作り直せるように。作品ごとのフォルダの中）
FLICK_OLD_KEEPS = [("none", "残さない"), ("one", "1つ前だけ"), ("all", "全部")]


def flick_home(path):
    """その作品の、直しの動画を入れるフォルダ（録画の横の「明るさ直し」の中）"""
    stem = os.path.splitext(os.path.basename(path))[0].rstrip(" .") or "_"      # Windows は、終わりが「.」や空白のフォルダを作れない
    return os.path.join(os.path.dirname(path), FLICK_DIR, stem)


def flick_path(path, s, e):
    """直した範囲を入れておく動画の場所。新しく作るものは、録画の横の「明るさ直し」フォルダの中（v1.72.0）。
    前の版で録画の横に作ったものが残っていれば、そこを返す（移すまでは、そのまま使える）"""
    name = os.path.splitext(os.path.basename(path))[0] + f".明るさ直し_{int(s)}-{int(e)}.avi"
    new, beside = os.path.join(flick_home(path), name), os.path.join(os.path.dirname(path), name)
    if not os.path.exists(new) and (os.path.exists(beside) or os.path.exists(beside + ".前")):
        return beside
    return new


def flick_files(path, marks):
    """その作品の、直しの動画を全部ならべる（「明るさ直し」フォルダの中と、録画の横）。
    戻り値：[{"file", "s", "e", "kind", "size", "beside"}]。kind ＝ use（使用中）・old（前の直し）・off（一覧から外した直し）。
    名前の形が合わないファイル・録画そのものは、入らない"""
    stem = os.path.splitext(os.path.basename(path))[0]
    marks = {(int(a), int(b)) for a, b in marks}
    out = []
    for d, beside in ((flick_home(path), False), (os.path.dirname(path), True)):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            m = FLICK_FILE.fullmatch(n[len(stem):]) if n.startswith(stem + ".明るさ直し_") else None
            f = os.path.join(d, n)
            if not m or not os.path.isfile(f):
                continue
            a, b = int(m.group(1)), int(m.group(2))
            try:
                size = os.path.getsize(f)
            except OSError:
                size = 0
            out.append({"file": f, "s": a, "e": b, "size": size, "beside": beside,
                        "kind": "old" if m.group(3) else "use" if (a, b) in marks else "off"})
    inside = {(r["s"], r["e"]) for r in out if not r["beside"] and r["kind"] == "use"}
    for r in out:                             # 同じ範囲のものが「明るさ直し」フォルダにもあるとき：使うのはフォルダの中のほう。横のものは、使っていない
        if r["beside"] and r["kind"] == "use" and (r["s"], r["e"]) in inside:
            r["kind"], r["twin"] = "off", True
    return out


def flick_move_in(path):
    """録画の横にある直しの動画を、「明るさ直し」フォルダへ移す（名前はそのまま）。戻り値：(移した [(前の場所, 新しい場所)], 失敗の文か "")。
    1本ずつ移す。途中で失敗しても、移したものは新しい場所・残りは前の場所で、そのまま使える（flick_path が両方を見る）"""
    moved, errs = [], []
    for r in flick_files(path, ()):
        if not r["beside"]:
            continue
        to = os.path.join(flick_home(path), os.path.basename(r["file"]))
        try:
            os.makedirs(os.path.dirname(to), exist_ok=True)
            if os.path.exists(to):                # 上書きしない（横のものは、そのまま残す）
                errs.append(f"移す先に、同じ名前のものがもうあります：{os.path.basename(to)}")
                continue
            os.replace(r["file"], to)
            moved.append((r["file"], to))
        except OSError as ex:
            errs.append(f"{os.path.basename(r['file'])} を移せませんでした：{ex}")
    return moved, "\n".join(errs)


def trash_files(files):
    """直しの動画を、ごみ箱へ入れる（完全には消さない）。戻り値：入れられなかったファイルの一覧。
    名前が直しの動画の形でないものは、受け付けない（録画を消さないため）"""
    files = [f for f in files if os.path.isfile(f)]
    bad = [f for f in files if not FLICK_FILE.search(os.path.basename(f)) or not re.search(r"\.avi(\.前(\.\d+)?)?$", f)]
    files = [f for f in files if f not in bad]
    if not files:
        return bad
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class Op(ctypes.Structure):
                _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                            ("fFlags", wintypes.WORD), ("fAnyOperationsAborted", wintypes.BOOL),
                            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
            buf = ctypes.create_unicode_buffer("\0".join(os.path.abspath(f) for f in files) + "\0")
            # FO_DELETE ＋ ごみ箱へ（ALLOWUNDO）。ごみ箱に入らず完全に消えるときは、Windows が聞く（WANTNUKEWARNING）
            op = Op(None, 3, ctypes.addressof(buf), None, 0x0040 | 0x0010 | 0x4000, False, None, None)
            ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        except Exception:
            pass
    else:                                     # Windows でないとき（確かめ用）：「明るさ直し」の中の「_ごみ箱」へ移す
        for f in files:
            try:
                d = os.path.join(os.path.dirname(f), "_ごみ箱")
                os.makedirs(d, exist_ok=True)
                os.replace(f, os.path.join(d, f"{int(time.time() * 1000)}-{os.path.basename(f)}"))
            except OSError:
                pass
    return bad + [f for f in files if os.path.exists(f)]


def flick_note_read(path):
    """片づけた直しの記録 {"開始-終了": {"mode", "ver", "at", "rect", "fade"}}（無ければ空）"""
    try:
        with open(os.path.join(flick_home(path), FLICK_NOTE), encoding="utf-8") as f:
            d = json.load(f).get("ranges")
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def flick_note_add(path, ranges):
    """片づける前に、範囲と直し方を記録に足す（ranges ＝ [(開始, 終了, ならした動画)]）"""
    d = flick_note_read(path)
    for a, b, f in ranges:
        i = flick_info(f)
        if i["mode"]:
            d[f"{int(a)}-{int(b)}"] = {"mode": i["mode"], "ver": i["ver"], "at": i["at"], "rect": flick_rect(f), "fade": flick_fade(f)}
    os.makedirs(flick_home(path), exist_ok=True)
    tmp = os.path.join(flick_home(path), FLICK_NOTE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"video": os.path.basename(path), "ranges": d}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(flick_home(path), FLICK_NOTE))


def flick_files_text(rows_by_video):
    """片づける候補の一覧の文（AI連携用。見るだけ）。rows_by_video ＝ [(動画, flick_files の結果, 記録)]"""
    word = {"use": "使用中", "old": "前の直し（.前）", "off": "一覧から外した直し"}
    mb = lambda n: f"{n / 1e6:,.0f}MB"
    out = []
    for p, rows, note in rows_by_video:
        out.append(f"動画：{os.path.basename(p)}　" + "・".join(
            f"{word[k]} {sum(1 for r in rows if r['kind'] == k)} 本（{mb(sum(r['size'] for r in rows if r['kind'] == k))}）" for k in ("use", "old", "off")))
        for r in rows:
            out.append(f"  {word[r['kind']]}　#{r['s']} 〜 #{r['e']}　{mb(r['size'])}　{os.path.basename(r['file'])}"
                       + ("　（録画の横。まだ「明るさ直し」フォルダへ移していない）" if r["beside"] else ""))
        if note:
            out.append("  片づけたあとの記録（範囲と直し方）：" + "、".join(f"#{k.replace('-', ' 〜 #')}（{FLICK_MODE_NAMES.get(v.get('mode'), '?')}）" for k, v in sorted(note.items(), key=lambda x: int(x[0].split('-')[0]))))
    return "\n".join(out)


def avi_total_frames(path):
    """AVI の頭に書いてあるコマ数（読めなければ 0）"""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
        if head[:4] != b"RIFF" or head[8:12] != b"AVI " or head[24:28] != b"avih":
            return 0
        return int.from_bytes(head[48:52], "little")
    except OSError:
        return 0


def flick_ready(path, s, e):
    """直した動画が出来ていて、コマ数が区間と同じか"""
    return avi_total_frames(flick_path(path, s, e)) == int(e) - int(s) + 1


def flick_stream(ffprobe, path):
    """ならせる動画か（Ut Video の 4:2:2 だけ）。戻り値：(幅, 高さ, 速さの文字列) か、使えない理由の文字列"""
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate", "-of", "json", path],
                           capture_output=True, timeout=30, creationflags=NOCONSOLE)
        st = json.loads(r.stdout.decode("utf-8", "replace"))["streams"][0]
    except Exception:
        return "動画の形式を調べられませんでした（ffprobe が要ります）"
    if st.get("codec_name") != "utvideo" or st.get("pix_fmt") != "yuv422p":
        return ("この機能は、Ut Video（4:2:2）の動画だけで使えます（このアプリで録った動画）。\n"
                f"この動画：{st.get('codec_name')}・{st.get('pix_fmt')}")
    return int(st["width"]), int(st["height"]), str(st.get("r_frame_rate") or "30000/1001")


def _flick_median(a, k, axis):
    """まん中の値でならす（端は、端の値をくり返す）"""
    from numpy.lib.stride_tricks import sliding_window_view
    pad = [(0, 0)] * a.ndim
    pad[axis] = (k // 2, k // 2)
    return np.median(sliding_window_view(np.pad(a, pad, mode="edge"), k, axis=axis), axis=-1).astype(np.float32)


def _flick_blur(a, sigma, axis):
    """ぼかす（端は、端の値をくり返す）"""
    r = max(1, int(sigma * 3))
    x = np.arange(-r, r + 1, dtype=np.float32)
    w = np.exp(-x * x / (2.0 * sigma * sigma)); w /= w.sum()
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r, r)
    p = np.pad(a, pad, mode="edge")
    return np.apply_along_axis(lambda v: np.convolve(v, w, mode="valid"), axis, p).astype(np.float32)


def flick_gains(rm):
    """行ごとの地の明るさ（フィールド × 行）から、行ごとの倍率を出す。
    揺れていない所（前後の明るさがほとんど動かない所）の明るさを、時間でなめらかにつないだものに合わせる。
    戻り値：(倍率[フィールド × 行], 落ち着いているフィールドの数)。手がかりが足りなければ ValueError"""
    rm = _flick_blur(_flick_median(np.asarray(rm, np.float32), 9, 1), 4.0, 1)
    nf, rows = rm.shape
    m = rm[:, 6:rows - 6].mean(1)
    k = FLICK_CALM_SPAN
    calm = np.array([m[max(0, i - k):i + k + 1].max() - m[max(0, i - k):i + k + 1].min() < FLICK_CALM_RANGE
                     for i in range(nf)])
    if int(calm.sum()) < 10:
        raise ValueError("揺れていない所が見つかりませんでした。\n区間の前後に、明るさが落ち着いている所が入るようにしてください"
                         "（絵が動いている場面には、この機能は使えません）。")
    idx = np.arange(nf)
    want = np.empty_like(rm)
    for r in range(rows):
        want[:, r] = np.interp(idx, idx[calm], rm[calm, r])
    want = _flick_blur(want, 20.0, 0)
    g = (want - 16.0) / np.maximum(rm - 16.0, 1.0)
    g[:, :4] = g[:, 4:5]
    g[:, rows - 4:] = g[:, rows - 5:rows - 4]
    return np.clip(g, FLICK_GAIN_MIN, FLICK_GAIN_MAX).astype(np.float32), int(calm.sum())


def _flat_cells(buf, w, h):
    """1コマ（yuv422p）から、フィールドごとの粗い絵（12 × 16 区画の Y・U・V）を出す。「地が 1色」で、範囲の前後の場面の切りかわりを見るため（v1.72.0）"""
    y = np.frombuffer(buf, np.uint8, w * h).reshape(h, w)
    c = np.frombuffer(buf, np.uint8, (w // 2) * h * 2, w * h).reshape(2, h, w // 2)
    out = []
    for k in (0, 1):
        fy = y[k::2]
        bh, bw, cw = fy.shape[0] // 12, w // 16, (w // 2) // 16
        out.append([fy[:bh * 12, :bw * 16].reshape(12, bh, 16, bw).mean((1, 3), dtype=np.float32)]
                   + [c[p][k::2][:bh * 12, :cw * 16].reshape(12, bh, 16, cw).mean((1, 3), dtype=np.float32) for p in (0, 1)])
    return out


def flat_cuts(cells):
    """粗い絵の列 [(Y, U, V)] から、場面の切りかわり（新しい場面が始まるフィールドの番号）を出す（v1.72.0）。
    明るさの揺れは、色が変わらず、画面全体がほぼ同じ倍率で変わる。切りかわりは、色が変わるか、倍率をそろえても絵が合わないか、
    明るさが大きく変わったまま戻らない"""
    Y = np.array([c[0] for c in cells]); U = np.array([c[1] for c in cells]); V = np.array([c[2] for c in cells])
    m = np.median(Y.reshape(len(Y), -1), axis=1)
    cuts = []
    for i in range(1, len(Y)):
        a, b = Y[i - 1], Y[i]
        lit = (a > 40.0) | (b > 40.0)
        n = int(lit.sum())
        if n < 20:
            continue
        col = (np.abs(U[i] - U[i - 1]) > 4.0) | (np.abs(V[i] - V[i - 1]) > 4.0)
        ok = a > 40.0
        med = float(np.median((b[ok] - 16.0) / (a[ok] - 16.0))) if int(ok.sum()) >= 20 else 1.0
        off = np.abs(b - (16.0 + med * (a - 16.0))) > 10.0
        step = (m[i] - 16.0) / max(m[i - 1] - 16.0, 1.0)
        far = (np.median(m[i:i + 10]) - 16.0) / max(float(np.median(m[max(0, i - 10):i])) - 16.0, 1.0)
        stay = (step < 0.8 and far < 0.65) or (step > 1.25 and far > 1.55)
        if int((col & lit).sum()) > 0.5 * n or int((off & lit).sum()) > 0.5 * n or stay:
            cuts.append(i)
    return cuts


def _flick_fit(x, y):
    """y ≒ a·x + b を、外れ（字の出入り・動いている所）に引きずられない形で合わせる。戻り値：(a, b, 合った区画の割合)"""
    m = y < 245.0                       # 白で頭打ちの所は、当てにしない
    if int(m.sum()) < 50:
        return 1.0, 0.0, 0.0
    x, y = x[m], y[m]
    w = np.ones_like(x)
    a, b = 1.0, 0.0
    r = y - x
    for _ in range(8):
        sw = w.sum()
        mx, my = (w * x).sum() / sw, (w * y).sum() / sw
        vx = (w * (x - mx) ** 2).sum() / sw
        if vx < 4.0:                    # 明るさの幅が無い絵：ずれだけを合わせる
            a, b = 1.0, my - mx
        else:
            a = (w * (x - mx) * (y - my)).sum() / sw / vx
            b = my - a * mx
        r = y - (a * x + b)
        sc = min(1.4826 * float(np.median(np.abs(r))) + 0.5, 2.0)
        w = 1.0 / (1.0 + (r / (2.5 * sc)) ** 2) ** 2
    return float(a), float(b), float((np.abs(r) < 4.0).mean())


def _flick_weak(x, y, slope=None, force=False):
    """ほとんど 1色の絵（区画の FLICK_P_PLAIN 以上が、まん中の明るさ ±10 に入る）の合わせ方（v1.63.4）。戻り値：(a, b, 合った割合)。幅のある絵では None（今までの合わせ方を使う）。
    1色の絵では、その色の中のわずかなむら（左右の陰り など）だけで傾きが決まり、髪などの暗い所を 10〜20 も動かしたり、
    絵の無い黒い行を灰色にしたりしていた。こういう絵では、主な明るさ（まん中の値の近く）は必ず合わせ、傾きは
    ・slope（画面全体の傾き）があれば、それ（force ＝ 画面全体が 1色の絵だったとき。帯の中に幅があっても、帯だけでは傾きを決めない）
    ・無ければ、暗い所はほとんど変わらないものとして決める（軸 FLICK_M_PIVOT）。ただし、主な明るさか暗い所がはっきり動いたフィールドで、
      暗い所の集まり（主な明るさより 60 以上暗く、真っ黒ではない区画）がそろって動いていれば、その 2点を通る式に寄せる"""
    m = y < 245.0
    x, y = x[m], y[m]
    if len(x) < 50:
        return None
    mid = float(np.median(x))
    hi = np.abs(x - mid) <= 10.0
    if int(hi.sum()) < 50 or mid < FLICK_M_PIVOT + 40.0 or not force and float(hi.mean()) < FLICK_P_PLAIN:
        return None
    xh, yh = float(np.median(x[hi])), float(np.median(y[hi]))
    if slope is not None:
        a, b = slope, yh - slope * xh
    else:
        a = (yh - FLICK_M_PIVOT) / (xh - FLICK_M_PIVOT)
        b = FLICK_M_PIVOT * (1.0 - a)
    d = (x > FLICK_P_BLACK) & (x < mid - 60.0)
    if slope is None and int(d.sum()) >= 40:
        lo = d & (x <= float(np.percentile(x[d], 25)) + 10.0)
        r = (y - x)[lo]
        if len(r) >= 20 and float((np.abs(r - np.median(r)) <= 4.0).mean()) >= 0.6:
            xl, yl = float(np.median(x[lo])), float(np.median(y[lo]))
            # 暗い所も動かすのは、主な明るさが 2〜4% より大きく動いたか、暗い集まりが 6〜12 より大きく動いたフィールドだけ
            t = max((abs(yh - xh) / (xh - 16.0) - 0.02) / 0.02, (abs(yl - (a * xl + b)) - 6.0) / 6.0)
            t = min(max(t, 0.0), 1.0)
            a2 = (yh - yl) / (xh - xl)
            a, b = a + (a2 - a) * t, b + (yl - a2 * xl - b) * t
    return float(a), float(b), float((np.abs(y - (a * x + b)) < 4.0).mean())


def _flick_rows(pred, y):
    """合わせた絵（pred）と実際の絵（y）の、行ごとの明るさの比（黒 16 を軸に）。1フィールドの途中で明るさが変わった分を拾う。
    黒い所は、比が出せない（0 ÷ 0 に近い）ので手がかりにしない。前は、半分より多くが真っ黒な行（黒い地に字と絵 など）を
    「2 割暗い」と取りちがえて、暗めの色を持ち上げていた（v1.63.1）"""
    q = (y - 16.0) / np.maximum(pred - 16.0, 8.0)
    m = pred > FLICK_P_BLACK
    ok = np.nonzero(m.sum(1) >= 8)[0]
    if len(ok) < 8:
        return np.ones(len(q), np.float32)
    g = np.interp(np.arange(len(q)), ok, [np.median(q[k][m[k]]) for k in ok])
    g = _flick_blur(_flick_median(g[None].astype(np.float32), 5, 1), 1.0, 1)[0]
    return np.clip(g, 0.8, 1.25)


def _flick_white(ref, y):
    """明るい所（白い服 など）の、行ごとの明るさの比（黒 16 を軸に。ふだんの絵の何倍か）。
    絵が動いた所（比が全体から離れた区画）は手がかりにせず、行の向きになめらかにする（その行だけ強く直すと、横の線になるため。
    v1.56.2）。手がかりが足りないときは None"""
    nr = len(ref)
    m = ref > FLICK_P_KNEE + 30
    if int(m.sum()) < 60:
        return None
    q = (y - 16.0) / np.maximum(ref - 16.0, 8.0)
    mid = float(np.median(q[m]))
    m &= np.abs(q - mid) < 0.15
    rows, val = [], []
    for r in range(nr):
        lo, hi = max(0, r - 2), min(nr, r + 3)
        k = q[lo:hi][m[lo:hi]]
        if len(k) >= 20 and float(np.percentile(k, 75) - np.percentile(k, 25)) < 0.05:
            rows.append(r)
            val.append(float(np.median(k)))
    if len(rows) < 8:
        return None
    g = np.interp(np.arange(nr), rows, val)[None].astype(np.float32)
    return _flick_blur(_flick_median(g, 9, 1), 2.0, 1)[0]


def flick_jumps(c, edges, c3=None):
    """画面全体の明るさが急に変わったフィールドと、その前後（同じ場面の中）を True にして返す（v1.66.0）。
    「帯ごとの合わせ方」を使ってよい所。1フィールドの途中で明るさが変わるのは、揺れの始まりと終わりの 1〜2 枚だけなので、
    帯ごとの合わせ方は、そこだけで使う。前は、画面全体の式が合いにくい所（絵が重なって切りかわる終わり など）で何枚も続けて使われ、
    明暗の幅が小さい帯が、ばらばらの式を出して、元には無いちらつきを作っていた。
    急に変わったかは、傾きを決めなくても測れるもの ＝ 黒くない区画の、となり（1 つ前・2 つ前）のフィールドとの比のまん中の値で見る"""
    n = len(c)
    lv = np.log(np.maximum(c - 16.0, 8.0))
    lit = c > FLICK_P_BLACK
    d = np.zeros(n)
    head = np.zeros(n, int)                            # そのフィールドが入っている場面の頭
    for s0, s1 in zip(edges[:-1], edges[1:]):
        head[s0:s1] = s0
    for lag in (1, 2):
        for i in range(lag, n):
            if i - lag < head[i]:                      # 前の場面とは比べない（v1.66.2。前は、場面の頭をいつも「急に変わった所」にしていた。
                continue                               # 場面の頭で明るさが動いていれば、同じ場面の次のフィールドとの比に出る）
            m = lit[i] & lit[i - lag]
            if int(m.sum()) >= 50:
                d[i] = max(d[i], abs(float(np.median((lv[i] - lv[i - lag])[m]))))
    hot = d > FLICK_P_JUMP
    out = np.zeros(n, bool)
    k = FLICK_P_JUMP_NEAR
    for s0, s1 in zip(edges[:-1], edges[1:]):
        for j in np.nonzero(hot[s0:s1])[0] + s0:
            out[max(s0, j - k):min(s1, j + k + 1)] = True
    if c3 is not None and FLICK_P_MID > 0.0:
        # そのうち、本当に「1フィールドの途中で明るさが変わっている」ものだけを残す（v1.66.2）：
        # となり（前後 1・2 つ）のフィールドとの比を、上下の帯ごとに出して、帯どうしで違っているか。
        # 画面全体が同じだけ変わっているフィールド（場面の頭で、全体が少し明るい など）では、帯ごとの式は要らない
        nr = c3.shape[1]
        hb = FLICK_P_BANDS
        nb = max(1, nr // hb)
        l3, t3 = np.log(np.maximum(c3 - 16.0, 8.0)), c3 > FLICK_P_BLACK
        for i in np.nonzero(out)[0].tolist():
            worst = 0.0
            for j in (i - 2, i - 1, i + 1, i + 2):
                if j < head[i] or j >= n or head[j] != head[i]:
                    continue
                r = []
                for b in range(nb):
                    lo, hi = b * hb, (nr if b == nb - 1 else (b + 1) * hb)
                    m = t3[i, lo:hi] & t3[j, lo:hi]
                    if int(m.sum()) >= 20:
                        r.append(float(np.median((l3[i, lo:hi] - l3[j, lo:hi])[m])))
                if len(r) >= 3:
                    worst = max(worst, max(r) - min(r))
            out[i] = worst > FLICK_P_MID
    return out


def flick_steps(c, edges):
    """同じ場面の途中で、明るさが一段変わったまま戻らない所（フィールドの番号）を探す（v1.60.1）。
    揺れ（しばらくすると元に戻る）とは分ける。一段変わった所をまたいで「ふだんの絵」を作ると、段の前の明るさに合わせてしまうため"""
    out = []
    for s0, s1 in zip(edges[:-1], edges[1:]):
        if s1 - s0 < 90:
            continue
        ref = np.maximum(np.median(c[s0:s1:3], axis=0) - 16.0, 8.0)
        lv = np.log(np.maximum(np.median((c[s0:s1] - 16.0) / ref, axis=1), 0.02))
        n, last = s1 - s0, -99
        for i in range(30, n - 45):
            jump = lv[i:i + 3] - lv[i - 1]
            if i - last < 45 or abs(lv[i] - lv[i - 1]) < 0.03 or np.abs(jump).max() < 0.05:
                continue
            if abs(lv[i - 1] - np.median(lv[i - 10:i])) > 0.04:                   # 一瞬の光・落ちこみの戻りは、段ではない
                continue
            before = [np.median(lv[max(0, i - k):i]) for k in (10, 45, 90)]
            after = [np.median(lv[i + 30:i + 60]), np.median(lv[i + 45:i + 90])]
            settle = np.median(lv[i + 18:i + 30])                               # 0.5 秒以内に、新しい明るさに落ちつくか
            slope = abs(np.median(lv[i - 10:i]) - np.median(lv[max(0, i - 40):i - 30])) if i >= 34 else 0.0
            d = np.array([a - b for a in after for b in before]) * np.sign(jump[np.abs(jump).argmax()])
            if d.min() >= max(FLICK_P_LEVEL, 1.5 * slope) and abs(after[0] - after[1]) < 0.03 and abs(settle - after[0]) < 0.03:
                out.append(s0 + i)
                last = i
    return out


def flick_curves(yg, ug, vg, pw, progress=None, stop=None):
    """絵のある場面の、明るさの揺れの戻し方を出す（v1.55.0）。
    yg ＝ 区画ごとの明るさ[フィールド × 行 × 列]、ug・vg ＝ 区画ごとの色、pw ＝ フィールドごとの白い所の明るさ。
    同じ場面の前後から「ふだんの絵」を作り、各フィールドがそれの何倍・どれだけずれているか（a, b）を、上下の帯ごとに出す。
    場面の切りかわりは、色の変わり方で見つける（明るさの揺れでは、色は変わらないので）。
    戻り値：(A[フィールド × 帯], B[同じ], ふだんの白の明るさ[フィールド], 合った割合[フィールド], 場面の境目の一覧, 残った行ごとの倍率[フィールド × 行], 明るい所の行ごとの明るさの比,
    今までの合わせ方での真っ黒の浮き[フィールド], ほとんど 1色の絵として合わせたか[フィールド])"""
    n, nr, nc = yg.shape
    c3 = yg.astype(np.float64)
    c = c3.reshape(n, -1)
    u, v = ug.reshape(n, -1).astype(np.float32), vg.reshape(n, -1).astype(np.float32)
    fr = np.zeros(n)
    if n > 2:
        # 同じ側のフィールドどうしで比べる。割合は、黒くない所の中で数える（画面の半分が真っ黒だと、全体では 6 割に届かず見のがす。v1.63.1）
        ri = np.minimum(((np.arange(ug.shape[1]) + 0.5) * nr / ug.shape[1]).astype(int), nr - 1)
        ci = np.minimum(((np.arange(ug.shape[2]) + 0.5) * nc / ug.shape[2]).astype(int), nc - 1)
        lit = yg[:, ri][:, :, ci].reshape(n, -1) > FLICK_P_BLACK
        lit = lit[2:] | lit[:-2]
        moved = (np.abs(u[2:] - u[:-2]) + np.abs(v[2:] - v[:-2])) > 4.0
        fr[2:] = np.where(lit.mean(1) > 0.7, moved.mean(1), (moved & lit).sum(1) / np.maximum(lit.sum(1), 0.3 * u.shape[1]))
    cut = np.zeros(n, bool)
    cut[1:] = (fr[1:] > FLICK_P_CUT) & (fr[:-1] <= FLICK_P_CUT)
    edges = [0] + [int(i) for i in np.where(cut)[0]] + [n]
    steps = set(flick_steps(c, edges))
    edges = sorted(set(edges) | steps)

    def window(i, s0, s1):
        """「ふだんの絵」を作る範囲。一段変わる手前では、前後を同じ長さにする（じわじわ変わっている途中の明るさを、前へ引きもどさない）"""
        k = min(FLICK_P_WIN, max(s1 - 1 - i, 0)) if s1 in steps else FLICK_P_WIN
        return max(s0, i - k), min(s1, i + k + 1)
    hb = FLICK_P_BANDS
    nb = max(1, nr // hb)
    A, B, Q = np.ones((n, nb)), np.zeros((n, nb)), np.zeros(n)
    G = np.ones((n, nr))                 # 合わせたあとに残る、行ごとの違い（v1.56.1）
    Wt = [None] * n                      # 明るい所の、行ごとの明るさの比（同じ）
    lift = np.zeros(n)                   # 今までの合わせ方で、真っ黒がどれだけ浮くことになるか（flick_doubt 用。v1.63.4）
    one = np.zeros(n, bool)              # ほとんど 1色の絵として合わせたフィールド（v1.63.4）
    rows = (np.arange(nr) + 0.5) / hb - 0.5
    banded = flick_jumps(c, edges, c3)   # 帯ごとの合わせ方を使ってよいフィールド（v1.66.0）
    whole = np.zeros((n, 2))             # 画面全体の式（倍率・ずれ。使えないときは 0）

    def corrected():
        out = np.empty_like(c3)
        for i in range(n):
            a = np.interp(rows, np.arange(nb), A[i])
            b = np.interp(rows, np.arange(nb), B[i])
            out[i] = (c3[i] - b[:, None]) / a[:, None]
        return out.reshape(n, -1)

    cc = c
    rounds = 2
    for rnd in range(rounds):
        for s0, s1 in zip(edges[:-1], edges[1:]):
            if s1 - s0 < 30:                 # 短すぎる場面は、手がかりが無いので触らない
                continue
            ref = None
            for i in range(s0, s1):
                if stop and stop():
                    raise InterruptedError
                if progress and i % 50 == 0:
                    progress((rnd + i / n) / rounds)
                if ref is None or (i - s0) % FLICK_P_STEP == 0 or s1 in steps and s1 - i <= FLICK_P_WIN:
                    w0, w1 = window(i, s0, s1)
                    ref = np.median(cc[w0:w1], axis=0)
                a, b, q = _flick_fit(ref, c[i])
                whole[i] = (a, b) if 0.4 < a < 2.5 else (0.0, 0.0)
                lift[i] = a * 16.0 + b - 16.0
                weak = _flick_weak(ref, c[i])
                one[i] = weak is not None
                if weak is not None:
                    a, b, q = weak[0], weak[1], max(q, weak[2])
                Wt[i] = _flick_white(ref.reshape(nr, nc), c3[i])
                if q >= 0.8 and 0.4 < a < 2.5:
                    A[i], B[i], Q[i] = a, b, q
                    G[i] = _flick_rows(ref.reshape(nr, nc) * a + b, c3[i])
                    continue
                r3, qs = ref.reshape(nr, nc), []          # 1フィールドの途中で変わっている：上下の帯ごとに合わせる
                for k in range(nb):
                    lo, hi = k * hb, (nr if k == nb - 1 else (k + 1) * hb)
                    ak, bk, qk = (_flick_weak(r3[lo:hi].ravel(), c3[i, lo:hi].ravel(), a if 0.4 < a < 2.5 else None, weak is not None)
                                  or _flick_fit(r3[lo:hi].ravel(), c3[i, lo:hi].ravel()))
                    if not 0.4 < ak < 2.5:
                        ak, bk, qk = 1.0, 0.0, 0.0
                    if qk < FLICK_P_LOW and 0.4 < a < 2.5 and q >= FLICK_P_LOW:      # この帯だけ合わない（帯の中で絵が動いた など）：画面全体の式を使う（v1.63.4）
                        ak, bk = a, b
                    A[i, k], B[i, k] = ak, bk
                    qs.append(qk)
                Q[i] = float(np.mean(qs))
                lift[i] = float(np.median(A[i] * 16.0 + B[i])) - 16.0
                if not banded[i]:            # 画面全体の明るさが急に変わった所の近くではない：帯ごとの式は使わず、画面全体の式 1つで戻す（v1.66.0）。
                    # 絵の一部だけがゆっくり変わる場面（溶け込みの終わり・夕焼けが明るくなる など）で、帯ごとの式がその変化を揺れと読み、元に無いちらつきを作っていた。
                    # 合った割合は、今までどおり帯ごとのものを使う（切りかえの前後で、直す・直さないが変わらないように）
                    if Q[i] >= FLICK_P_LOW and 0.4 < a < 2.5:
                        A[i], B[i] = a, b
                        G[i] = 1.0
                    else:
                        A[i], B[i], Q[i] = 1.0, 0.0, min(Q[i], FLICK_P_LOW - 0.01)
                    continue
                if Q[i] < FLICK_P_LOW:                # 合わない（字が消えている間・動きの大きい所 など）：そのままにする
                    A[i], B[i] = 1.0, 0.0
                elif Q[i] >= 0.8:
                    aa, bb = np.interp(rows, np.arange(nb), A[i]), np.interp(rows, np.arange(nb), B[i])
                    G[i] = _flick_rows(r3 * aa[:, None] + bb[:, None], c3[i])
                else:
                    G[i] = 1.0
        if rnd + 1 < rounds:
            cc = corrected()
    if FLICK_P_SURE > 0.0:
        # よく合っていないフィールド（絵が動いている・場面の頭で絵が寄っていく など）：式の「傾き」は当てにならない（v1.66.2）。
        # 画面全体の明るさが急に変わった所の近く（banded）でなければ、主な明るさでの倍率だけを使い、暗い所を軸にした 1つの倍率で戻す
        # （行ごとの違い・白の行ごとの比は使わない）。
        # 前は、場面の頭から絵が動く場面で、ばらばらの傾きが出て、平らな色の中に縦の明るさの差ができていた
        pv = FLICK_M_PIVOT
        lvl, litc = np.log(np.maximum(c - 16.0, 8.0)), c > FLICK_P_BLACK
        first = np.zeros(n, int)
        for s0, s1 in zip(edges[:-1], edges[1:]):
            first[s0:s1] = s0

        def sloped(i):
            """暗い所と明るい所で、となり（前後 1・2 つ。同じ場面）のフィールドからの変わり方が違うか ＝ 傾きの手がかりがあるか"""
            for j in (i - 2, i - 1, i + 1, i + 2):
                if j < first[i] or j >= n or first[j] != first[i]:
                    continue
                m = litc[i] & litc[j]
                if int(m.sum()) < 50:
                    continue
                md = float(np.median(c[i][m]))
                hi, lo = m & (c[i] > md) & (c[j] > md), m & (c[i] <= md) & (c[j] <= md)
                if int(hi.sum()) >= 25 and int(lo.sum()) >= 25:
                    dd = lvl[i] - lvl[j]
                    if abs(float(np.median(dd[hi]) - np.median(dd[lo]))) > FLICK_P_SLOPE:
                        return True
            return False
        for i in np.nonzero((Q < FLICK_P_SURE) & ~banded & ((np.abs(A - 1.0).max(1) > 1e-6) | (np.abs(B).max(1) > 1e-6)) & ~one)[0].tolist():
            if sloped(i):                # 傾きの手がかりがある（暗い所と明るい所で、変わり方が違う）：今までどおり、式をそのまま使う
                continue
            lit = c[i] > FLICK_P_BLACK
            ga, gb = whole[i]
            if ga <= 0.0 or int(lit.sum()) < 50:
                A[i], B[i], G[i], Wt[i] = 1.0, 0.0, 1.0, None
                continue
            mid = float(np.median(c[i][lit]))
            k = (mid - pv) / max((mid - gb) / ga - pv, 8.0) if mid > pv + 8.0 else 1.0
            k = min(max(k, 0.4), 2.5)
            A[i], B[i], G[i], Wt[i] = k, pv * (1.0 - k), 1.0, None
    refw = np.zeros(n)
    for s0, s1 in zip(edges[:-1], edges[1:]):
        for i in range(s0, s1):
            w0, w1 = window(i, s0, s1)
            refw[i] = np.median(pw[w0:w1])
    return A, B, refw, Q, edges, G, Wt, lift, one


def flick_doubt(A, B, Q, edges, lift):
    """合わせ方のまちがいを外す（v1.63.3）。画面のほとんどが 1色の場面では、その色の中のわずかな濃淡だけで式が決まり、
    暗い所を真っ黒にすることがある。一瞬の光でも黒は浮くが、数フィールドで終わる。場面の中で長く続くものだけを、まちがいと見る"""
    odd = lift > FLICK_P_LIFT
    for s0, s1 in zip(edges[:-1], edges[1:]):
        idx = np.nonzero(odd[s0:s1])[0] + s0
        for run in np.split(idx, np.nonzero(np.diff(idx) > 4)[0] + 1):       # 4 フィールドまでのとぎれは、続きと見る
            if len(run) >= 8:
                A[run], B[run], Q[run] = 1.0, 0.0, 0.0


def flick_near(A, B, Q, edges):
    """揺れたフィールドの近く（同じ場面の中）で、小さなずれも戻す強さ（0〜1）と、行ごとの違いも戻すかを、フィールドごとに出す（v1.56.1）。
    3% を境に「直す・直さない」が入れかわって段差が残るのを防ぐ。揺れから離れた所は 0（今までどおり触らない）"""
    n = len(A)
    seed = (np.abs(A - 1.0).max(1) > FLICK_P_MIN_A) | (np.abs(B).max(1) > FLICK_P_MIN_B)
    w = np.zeros(n)
    for s0, s1 in zip(edges[:-1], edges[1:]):
        idx = np.where(seed[s0:s1])[0] + s0
        if len(idx):
            i = np.arange(s0, s1)
            k = np.searchsorted(idx, i)
            d = np.minimum(np.abs(i - idx[np.minimum(k, len(idx) - 1)]), np.abs(i - idx[np.maximum(k - 1, 0)]))
            w[s0:s1] = np.clip((FLICK_P_NEAR - d) / FLICK_P_FADE, 0.0, 1.0)
    hit = np.convolve(seed, np.ones(5), "same") > 0          # 揺れたフィールドと、その前後 2 フィールド
    w[Q < 0.8] = 0.0                     # 合い方のよくない所（動きの大きい所 など）へは広げない
    w[seed] = 1.0
    return w, hit & (w > 0.0) & (Q >= 0.8)


def flick_trust(Q, edges):
    """直しの強さ（0〜1）をフィールドごとに出す（v1.60.0）。まわり（前後 FLICK_P_TRUST フィールド）の「合った割合」のまん中の値で決める。
    前は 0.6 を境に、入れる・入れないを 1フィールドごとに決めていて、境目の前後では、直しそのものがちらつきになっていた"""
    s = np.ones(len(Q))
    k = FLICK_P_TRUST
    for s0, s1 in zip(edges[:-1], edges[1:]):
        if s1 <= s0:
            continue
        m = np.array([np.median(Q[max(s0, i - k):min(s1, i + k + 1)]) for i in range(s0, s1)])
        m = np.clip((m - FLICK_P_LOW) / (FLICK_P_FULL - FLICK_P_LOW), 0.0, 1.0)
        m = np.convolve(np.pad(m, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")      # 入り・切れをなだらかに
        s[s0:s1] = m
    s[Q >= 0.8] = 1.0                    # よく合っているフィールドは、まわりによらず全部戻す（場面の頭や、字が出た直後に始まる揺れを弱めない）
    return np.clip(s, 0.0, 1.0)


def flick_soften(A, B, refw, pw, Wt, near, hit, trust):
    """flick_trust の強さを、直しの値に掛ける。1.0 のフィールドは 1つも変えない"""
    for j in np.nonzero(trust < 0.999)[0].tolist():
        t = float(trust[j])
        if t < 0.02:
            A[j], B[j], refw[j], near[j], hit[j], Wt[j] = 1.0, 0.0, pw[j], 0.0, False, None
        elif near[j] > 0.0:
            near[j] *= t
            Wt[j] = None if Wt[j] is None else 1.0 + (np.asarray(Wt[j]) - 1.0) * t
        else:
            A[j], B[j], refw[j] = 1.0 + (A[j] - 1.0) * t, B[j] * t, pw[j] + (refw[j] - pw[j]) * t


def _flick_tone(c, ref):
    """落ちついた絵（ref）の明るさごとに、このフィールドでは明るさがいくつになっているかを出す。
    戻り値：(行ごとの黒のずれ, 明るさの目もり, そのときの明るさ, 黒くない所の合った割合)。手がかりが足りなければ None"""
    nr = len(ref)
    black = ref < 24.0
    ped = np.zeros(nr)
    ok = black.sum(1) >= 12
    if int(ok.sum()) >= nr * 2 // 3:         # 画面の途中で黒が浮いている分（上下で違う）は、先に引く
        v = np.interp(np.arange(nr), np.nonzero(ok)[0], [np.median(c[r][black[r]]) for r in np.nonzero(ok)[0]])
        v = np.convolve(np.pad(v, 1, mode="edge"), np.ones(3) / 3.0, mode="valid")
        ped = v - np.median(v)
    y = c - ped[:, None]
    xs, groups = [], []
    for a in range(16, 241, 8):
        m = np.abs(ref - a) < 6.0
        if int(m.sum()) >= 12:
            xs.append(float(np.median(ref[m])))
            groups.append([float(np.median(y[m])), float(m.sum()) ** 0.5, 1])
            while len(groups) > 1 and groups[-2][0] > groups[-1][0]:      # 明るい所ほど明るい、の順は守る
                p, q = groups.pop(), groups.pop()
                w = p[1] + q[1]
                groups.append([(p[0] * p[1] + q[0] * q[1]) / w, w, p[2] + q[2]])
    if len(xs) < 6:
        return None
    vs = np.concatenate([[g[0]] * g[2] for g in groups])
    m = ref > FLICK_P_BLACK
    return ped, np.array(xs), vs, float((np.abs(y - np.interp(ref, xs, vs))[m] < 8.0).mean())


def flick_plain(yg, ug, vg, Q, edges):
    """絵は動くが、画面の半分近くより多くが、同じ色で塗られた明るい面（空・壁 など）の場面の、明るさの揺れの戻し方（v1.63.3）。
    その面の明るさはいつも同じはずなので、物差しにする。だんだん明るく・暗くなるだけの所（行って戻らない）は、演出かもしれないので触らない。
    戻り値：{フィールド: 行ごとの明るさの比（対数）}"""
    n, nr, nc = yg.shape
    out = {}
    ri = np.minimum(((np.arange(nr) + 0.5) * ug.shape[1] / nr).astype(int), ug.shape[1] - 1)
    ci = np.minimum(((np.arange(nc) + 0.5) * ug.shape[2] / nc).astype(int), ug.shape[2] - 1)
    for s0, s1 in zip(edges[:-1], edges[1:]):
        m = s1 - s0
        if m < 16 or float((Q[s0:s1] < 0.8).mean()) < 0.5:          # 今までの直し方で合っている場面は、そのまま
            continue
        y, u, v = yg[s0:s1], ug[s0:s1][:, ri][:, :, ci], vg[s0:s1][:, ri][:, :, ci]
        even = np.zeros(y.shape, bool)
        even[:, :, 1:-1] = (np.abs(y[:, :, 1:-1] - y[:, :, :-2]) < 3.0) & (np.abs(y[:, :, 1:-1] - y[:, :, 2:]) < 3.0)
        even &= (y > 120.0) & (y < 235.0)
        if float(even.mean()) < 0.4:
            continue
        even &= (np.abs(u - np.median(u[even])) < 4.0) & (np.abs(v - np.median(v[even])) < 4.0)
        if float(even.mean((1, 2)).min()) < 0.4:
            continue
        L = np.full((m, nr), np.nan)
        one = np.zeros(m)
        for i in range(m):
            for k in range(nr):
                a = y[i, max(0, k - 2):k + 3][even[i, max(0, k - 2):k + 3]]
                if len(a) >= 30:
                    L[i, k] = np.median(a)
            d = (y[i] - L[i][:, None])[even[i]]
            one[i] = float((np.abs(d) < 5.0).mean())                # 塗りが 1色だけか
        good = np.isfinite(L)
        rows = np.nonzero(good.mean(0) > 0.5)[0]
        if float(one.min()) < 0.8 or len(rows) < nr // 2:
            continue
        T = np.array([np.median(L[good[:, k], k]) for k in rows])
        D = np.full((m, nr), np.nan)
        D[:, rows] = np.log((L[:, rows] - FLICK_M_PIVOT) / (T - FLICK_M_PIVOT))
        mid = np.array([np.median(x[np.isfinite(x)]) if np.isfinite(x).any() else 0.0 for x in D])
        line = np.linspace(float(np.median(mid[:3])), float(np.median(mid[-3:])), m)
        if not 0.03 < float(np.abs(mid - line).max()) or float(np.abs(mid).max()) > 0.25 or abs(line[0] - line[-1]) > 0.06:
            continue
        for i in range(m):
            k = np.nonzero(np.isfinite(D[i]))[0]
            x = np.interp(np.arange(nr), k, D[i, k]) if len(k) >= nr // 3 else np.full(nr, mid[i])
            out[s0 + i] = _flick_blur(_flick_median(x[None].astype(np.float32), 5, 1), 1.5, 1)[0]
    return out


def flick_settle(yg, Q, edges, stop=None):
    """場面が変わった直後に、暗い色ほど大きく沈み、約 1 秒かけて落ちつく所の戻し方（v1.63.2）。
    長く明るい画面のすぐあとに起きる。「何倍・いくつずれた」では合わないので、落ちついたあとの絵と比べて、明るさの段ごとに戻す。
    使うのは、絵が止まっていて、今までの合わせ方では合わない所だけ。戻り値：{フィールド: (行ごとの黒のずれ, 読みかえ表[-40〜299], 混ぜる割合)}"""
    out = {}
    for s0, s1 in zip(edges[:-1], edges[1:]):
        if s0 <= 0 or s1 - s0 < 64:
            continue
        for at in range(s0 + 40, min(s0 + 106, s1 - 23)):        # 手本：明るさが落ちついていて、絵もまだ動き出していない、はじめの所
            m = yg[at] > FLICK_P_BLACK
            if int(m.sum()) >= 200 and float(np.median(np.abs(yg[at + 16] - yg[at])[m])) < 1.2 and float((np.abs(yg[at + 16] - yg[at])[m] < 8.0).mean()) > 0.9:
                break
        else:
            continue
        ref = np.median(yg[at:at + 24], axis=0)
        m = ref > FLICK_P_BLACK
        if int(m.sum()) < 200:
            continue
        ratio = np.array([np.median((yg[i][m] - 16.0) / (ref[m] - 16.0)) for i in range(s0, s0 + 10)])
        if not 0.3 < float(ratio.min()) < 0.85 or int((Q[s0:at] < 0.85).sum()) < 10:
            continue
        tones, quiet = [], 0
        for i in range(s0, at + 16):
            if stop and stop():
                raise InterruptedError
            t = _flick_tone(yg[i], ref)
            if t is None or t[3] < (0.5 if i < s0 + 5 else 0.75):       # 絵が動いている
                tones = None
                break
            tones.append(t)
            quiet = quiet + 1 if float(np.abs(t[2] - t[1]).max()) < 3.0 else 0
            if quiet >= 5:
                break
        if not tones:
            continue
        lv = np.arange(-40.0, 300.0)
        for k, (ped, xs, vs, _q) in enumerate(tones):
            v = vs + np.arange(len(vs)) * 1e-3
            x = np.interp(lv, v, xs)
            up = min(max((xs[-1] - xs[-4]) / max(v[-1] - v[-4], 1.0), 1.0), 2.0)
            x = np.where(lv > v[-1], xs[-1] + (lv - v[-1]) * up, x)
            low = xs[0] + 0.5 * (lv - v[0])
            x = np.where(lv <= v[0], low, np.minimum(x, np.maximum(low, xs[0] + 4.0 * (lv - v[0] - 2.0))))      # つぶれた暗い色を、ざらつくほど持ち上げない
            out[s0 + k] = (ped, np.clip(x, 0.0, 255.0), min(1.0, (len(tones) - k) / 10.0))
    return out


def _flick_mode(r, part=0.35):
    """いちばん集まっている値と、その近く（±0.02）にある割合。動いた所は値がばらばらになるので、止まっている所の値が出る"""
    k = int(len(r) * part)
    if k < 12:
        return 0.0, 0.0
    r = np.sort(r)
    j = int((r[k:] - r[:-k]).argmin())
    m = float(np.median(r[j:j + k]))
    return m, float((np.abs(r - m) < 0.02).mean())


def flick_motion(yg, Q, edges, progress=None, stop=None):
    """絵が動く場面の、明るさの揺れの戻し方（v1.61.0）。
    「ふだんの絵」（前後 1.5 秒）には合わない所でも、すぐ隣のフィールドとなら、空や壁のような動かない所を比べられる。
    その比をつないで、場面の中の明るさの動きを出し、急に変わった所の前後だけを、ふだんの明るさに戻す。
    戻り値：(行ごとの明るさの比[フィールド × 行], この直し方を混ぜる割合[フィールド]。0 ＝ 今までの直し方のまま)"""
    n, nr, nc = yg.shape
    ly = np.log(np.maximum(yg.astype(np.float32) - FLICK_M_PIVOT, 1.0))
    ok = (yg > 50.0) & (yg < 240.0)
    M, use = np.zeros((n, nr)), np.zeros(n)
    for s0, s1 in zip(edges[:-1], edges[1:]):
        m = s1 - s0
        if m < 30:
            continue
        # まわりの半分より多くが「ふだんの絵」に合わない所だけで使う（たまに合わないだけの所は、今までの直し方のほうがよい）。
        # 1フィールドずつではなく、かたまりで決める（入れかわると、直しそのものがちらつきになる）
        bad = Q[s0:s1] < 0.8
        many = np.array([bad[max(0, i - 12):i + 13].mean() > 0.5 for i in range(m)])
        if not many.any() or float(ok[s0:s1].mean()) < 0.4:          # 暗くて手がかりの少ない場面も、今までどおり
            continue
        H, g = np.eye(m) * 1e-6, np.zeros(m)
        d2, q2 = np.zeros(m), np.zeros(m)
        for i in range(m):
            if stop and stop():
                raise InterruptedError
            if progress and i % 50 == 0:
                progress((s0 + i) / n)
            for k in FLICK_M_LAGS:
                if i < k:
                    break
                c = ok[s0 + i] & ok[s0 + i - k]
                d, q = _flick_mode((ly[s0 + i] - ly[s0 + i - k])[c])
                if k <= 2 and abs(d) > abs(d2[i]) and q >= 0.3:
                    d2[i], q2[i] = d, q
                w = max(q - 0.2, 0.01) ** 2
                j = i - k
                H[i, i] += w; H[j, j] += w; H[i, j] -= w; H[j, i] -= w
                g[i] += w * d; g[j] -= w * d
        L = np.linalg.solve(H, g)
        seed = np.nonzero(np.abs(d2) > FLICK_M_JUMP)[0]
        if not len(seed):
            continue
        T = np.array([np.median(L[max(0, i - FLICK_P_WIN):i + FLICK_P_WIN + 1]) for i in range(m)])
        T = np.convolve(np.pad(T, 10, mode="edge"), np.ones(21) / 21.0, mode="valid")
        D = L - T
        off = np.abs(D) >= 0.03              # 変わったまま戻らない間は、続けて戻す（途中でやめると、そこが新しい段になる）
        reach = np.zeros(m, bool)
        reach[seed] = True
        for order in (range(1, m), range(m - 2, -1, -1)):
            step = order.step
            for i in order:
                if off[i] and reach[i - step]:
                    reach[i] = True
        seed = np.nonzero(reach)[0]
        dist = np.abs(np.arange(m)[:, None] - seed[None]).min(1)
        near = np.clip((FLICK_P_NEAR - dist) / FLICK_P_FADE, 0.0, 1.0)
        calm = np.nonzero(np.abs(D) < 0.03)[0]
        R = np.zeros((m, nr))
        conf = np.ones(m)
        for i in np.nonzero(near > 0.0)[0].tolist():
            if stop and stop():
                raise InterruptedError
            a, b = calm[calm < i][-3:], calm[calm > i][:3]          # 手本：すぐ前と後ろの、明るさが落ちついているフィールド
            js = [int(j) for j in (*a, *b)]
            js = [j for j in js if abs(j - i) <= 24] or js
            if not js:
                conf[i] = 0.0
                continue
            r = np.stack([ly[s0 + i] - D[i] - ly[s0 + j] + D[j] for j in js], 1)          # [行 × 手本 × 列]
            c = np.stack([ok[s0 + i] & ok[s0 + j] for j in js], 1)
            m0, conf[i] = _flick_mode(r[c])
            c &= np.abs(r - m0) < 0.35
            v = np.full(nr, np.nan)
            for y in range(nr):                                     # 1フィールドの途中で変わった分（上下で違う分）
                rr = r[max(0, y - 1):y + 2][c[max(0, y - 1):y + 2]]
                if len(rr) >= 60:
                    x, qx = _flick_mode(rr)
                    if qx >= 0.3:
                        v[y] = x
            k = np.isfinite(v)
            if int(k.sum()) >= nr // 3:
                v = np.interp(np.arange(nr), np.nonzero(k)[0], v[k])
                R[i] = _flick_median(v[None].astype(np.float32), 5, 1)[0]
            else:
                R[i] = m0
        t = np.array([np.median(conf[max(0, i - 2):i + 3]) for i in range(m)])
        t = near * np.clip((t - 0.2) / 0.15, 0.0, 1.0)
        M[s0:s1] = D[:, None] + R
        use[s0:s1] = t * np.convolve(np.pad(many.astype(float), 4, mode="edge"), np.ones(9) / 9.0, mode="valid")
    return np.clip(M, -0.7, 0.7), use


def flick_edges(yr, M, use, edges, rg, stop=None):
    """1フィールドの途中で明るさが急に変わった所の、横の線を消す（v1.61.1）。
    flick_motion の比は、縦 4 行の区画から出してなめらかにしているので、急な変わり目では前後十数行がずれ、そこが横の線に見える。
    変わり目の近くだけ、前後のフィールドの同じ行と 1行ずつ比べて、比を出し直す（ほかの行は、なめらかなまま）。
    yr ＝ 1行ごとの明るさ[フィールド × 行 × 列]。戻り値：{フィールド: 1行ごとの比}"""
    out, nr, fh = {}, M.shape[1], yr.shape[1]
    level = np.abs(M.mean(1))
    for s0, s1 in zip(edges[:-1], edges[1:]):
        flat = np.abs(M[s0:s1, 3:] - M[s0:s1, :-3]).max(1) if s1 > s0 else np.zeros(0)
        for i in (np.nonzero((use[s0:s1] > 0.01) & (flat > FLICK_M_EDGE))[0] + s0).tolist():
            if stop and stop():
                raise InterruptedError
            k = np.nonzero(np.abs(M[i, 3:] - M[i, :-3]) > FLICK_M_EDGE)[0]
            near = np.zeros(nr, bool)
            for a in k.tolist():
                near[max(0, a - 2):a + 6] = True
            # 手本：近くの同じ側のフィールドのうち、上下でそろっていて、明るさの戻しが小さいもの
            js = [j for j in range(max(s0, i - 24), min(s1, i + 25)) if (j - i) % 2 == 0 and flat[j - s0] < 0.02 and level[j] < 0.1]
            js = sorted(js, key=lambda j: abs(j - i))[:6]
            if len(js) < 2:
                continue
            base = np.interp(rg, np.arange(nr), M[i])
            w = np.clip(np.interp(rg, np.arange(nr), np.convolve(near.astype(float), np.ones(3) / 3.0, mode="same")), 0.0, 1.0)
            v = base.copy()
            y = np.maximum(yr[i].astype(np.float32) - FLICK_M_PIVOT, 1.0)
            for q in np.nonzero(w > 0.0)[0].tolist():
                d = []
                for j in js:
                    c = (yr[i, q] > 50) & (yr[j, q] > 50) & (yr[i, q] < 240) & (yr[j, q] < 240)
                    d.append((np.log(y[q] / np.maximum(yr[j, q].astype(np.float32) - FLICK_M_PIVOT, 1.0))
                              + np.interp(rg[q], np.arange(nr), M[j]))[c])
                d = np.concatenate(d)
                d = d[np.abs(d - base[q]) < 0.15]                   # 絵が動いた所は手がかりにしない
                if len(d) >= 80:
                    v[q] = float(np.median(d))
            v = np.median(np.stack([np.pad(v, 2, mode="edge")[a:a + fh] for a in range(5)]), axis=0)      # 段は残して、細かいばらつきだけならす
            out[i] = base * (1.0 - w) + v * w
    return out


def _flick_mlut(v):
    """flick_motion の比（1フィールドぶん・行ごと）から、行ごとの読みかえ表[行 × 256]。軸より暗い所は変えない"""
    lv = np.arange(256, dtype=np.float32)[None, :]
    t = np.where(lv > FLICK_M_PIVOT, FLICK_M_PIVOT + (lv - FLICK_M_PIVOT) * np.exp(-v)[:, None], lv)
    return np.clip(t + 0.5, 0, 255).astype(np.uint8)


def _flick_lut(a, b, cw, rw, near=0.0, white=None):
    """1フィールドぶんの、行ごとの読みかえ表[行 × 256]（変えなくてよいフィールドは None）。
    a・b ＝ 行ごとの倍率とずれ、cw ＝ このフィールドの白い所の明るさ、rw ＝ ふだんの白の明るさ、near ＝ flick_near の強さ、
    white ＝ 明るい所の明るさの比[行]（あれば、白の戻し方も行ごとにする）"""
    if white is None and not (cw >= 250 and rw < 240):
        # ふだんの白（rw）は、白い物が画面に出入りするだけでも変わる。揺れで動いた分だけを戻すように、
        # 「白は落ちなかった（cw）」と「ほかの所と同じだけ落ちた（lin）」の間に収める（v1.58.3。前は、白い物が出てくる手前で明るくなった）
        lin = (cw - float(np.mean(b))) / float(np.mean(a))
        rw = min(max(rw, min(cw, lin) - 1.0), max(cw, lin) + 1.0)
    if near > 0.0:                       # 揺れの近く：小さなずれも戻す（端では弱めて、つなぎ目を作らない）
        a, b, rw = 1.0 + (a - 1.0) * near, b * near, cw + (rw - cw) * near
    elif np.abs(a - 1.0).max() <= FLICK_P_MIN_A and np.abs(b).max() <= FLICK_P_MIN_B:      # 小さなずれは触らない
        return None
    lv = np.arange(256, dtype=np.float32)[None, :]
    a, b = a[:, None].astype(np.float32), b[:, None].astype(np.float32)
    t = (lv - b) / a
    cm = a * FLICK_P_KNEE + b
    sat = cw >= 250 and rw < 240
    if sat:                              # 白で頭打ちになったフィールド：頭打ちの所を、ふだんの白に
        cm, cw, white = np.minimum(cm, 225.0), 245.0, None
    if white is not None:
        cw = np.maximum(16.0 + (rw - 16.0) * np.asarray(white, np.float32)[:, None], cm + 20.0)
    if rw > FLICK_P_KNEE + 30 and float(np.min(cw - cm)) >= 20:
        hi = FLICK_P_KNEE + (lv - cm) * (rw - FLICK_P_KNEE) / (cw - cm)
        if sat:
            hi = np.minimum(hi, rw + 3.0)
        else:
            # 「白」（cw ＝ 明るいほうから 0.2% の所）より明るい所：白と同じ割合で戻す（v1.66.2）。
            # 前は「ふだんの白 + 3」で頭打ちにしていて、暗い場面の小さな明るい物（月・牙 など。画面の 0.2% より小さい）が暗くなっていた
            k = np.clip((rw - 16.0) / np.maximum(cw - 16.0, 8.0), 0.8, 1.25)
            hi = np.where(lv > cw, rw + (lv - cw) * k, hi)
        t = np.where(lv > cm, hi, t)
    return np.clip(t + 0.5, 0, 255).astype(np.uint8)


def _flick_frames(ffmpeg, path, first, count, w, h, fps):
    """動画の first コマ目から count コマを、入っている値のまま（yuv422p）順に取り出す"""
    num, den = (fps.split("/") + ["1"])[:2]
    t = (first - 0.5) * float(den) / float(num)
    size = w * h * 2
    # 時刻だけで頭出しすると 1コマずれることがある（ffmpeg 6.1.1 で確認）ので、
    # 1 秒手前から読み、コマの時刻を見て、ちょうどのコマから取り出す
    p = subprocess.Popen([ffmpeg, "-v", "error", "-ss", f"{max(0.0, t - 1.0):.6f}", "-copyts", "-i", path, "-an",
                          "-vf", f"select='gte(t,{t:.6f})'", "-fps_mode", "passthrough", "-frames:v", str(count),
                          "-pix_fmt", "yuv422p", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOCONSOLE)
    try:
        for _ in range(count):
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield buf
    finally:
        try:
            p.stdout.close()
            p.kill()
        except OSError:
            pass
        p.wait()


def _flick_small(buf, w, h):
    """確かめる窓に出す小さな絵（上のフィールドだけ・横は 1つおき）を RGB で作る"""
    a = np.frombuffer(buf, np.uint8)
    y = a[:w * h].reshape(h, w)[0::2, 0::2].astype(np.float32)
    u = a[w * h:w * h + w * h // 2].reshape(h, w // 2)[0::2].astype(np.float32) - 128.0
    v = a[w * h + w * h // 2:].reshape(h, w // 2)[0::2].astype(np.float32) - 128.0
    y = (y - 16.0) * 1.164
    rgb = np.stack([y + 1.596 * v, y - 0.392 * u - 0.813 * v, y + 2.017 * u], -1)
    return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)


def _head_small(buf, w, h, side):
    """確かめる窓に出す小さな絵（side 側のフィールドだけ）"""
    a = np.frombuffer(buf, np.uint8)
    y, uv = a[:w * h].reshape(h, w), a[w * h:].reshape(2, h, w // 2)
    return _flick_small(np.concatenate([np.roll(y, -side, 0).ravel(), np.roll(uv, -side, 1).ravel()]).tobytes(), w, h)


def _nanmed(a):
    """np.nanmedian(a, axis=1) と同じ値（速い形）。戻り値：(まん中の値, 使えた数)"""
    b = np.sort(a, axis=1)                                 # NaN は後ろに集まる
    n = np.isfinite(a).sum(1)
    i, k = np.arange(len(a)), np.maximum(n, 1)
    m = (b[i, (k - 1) // 2] + b[i, k // 2]) / a.dtype.type(2)
    return np.where(n > 0, m, np.nan), n


def _line_steps(v, g=6):
    """行ごとの明るさの比 v から、行と行の間の段（下 6 行のまん中の値 − 上 6 行のまん中の値）"""
    h, out = len(v), np.full(len(v), np.nan)
    m, n = _nanmed(np.lib.stride_tricks.sliding_window_view(v, g))
    ok = n >= g - 1
    k = np.arange(g, h - g)
    good = ok[k - g] & ok[k]
    out[k[good]] = m[k[good]] - m[k[good] - g]
    return out


class FlickLines:
    """ならしたあとに残る横の線を消す（v1.63.0）。線は、1枚のフィールドの途中の行を境に、明るさが 1〜6% 変わっている所。
    同じ場面・同じ側の近くのフィールドと行ごとに比べ、次の全部がそろう段だけを、その前後の行だけなだらかに戻す：
    1枚の中で直し量が上下で違う・横の 5 区画のうち 4 つ以上で同じ行に出る・反対側のフィールドに出ない・次の同じ側にも出ない・色は変わらない。
    控えめなので、残る線もある。場面の切りかわりの直後など、手本が 6 枚取れない所は触らない。明るさだけを変える。
    push にコマを順に渡し、手がかりがそろったコマから順に返す（全部をためない）"""

    HOLD = (FLICK_L_NEAR + 5) // 2                         # 何コマ先まで見てから決めるか

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.ok = FLICK_L_ON and w == 720 and h // 2 >= 240
        self.fr, self.cuts, self.jump = {}, [], 0.0        # コマ番号 → 絵、場面の切れ目（フィールド番号）
        self.got = self.sent = 0
        self.lines = 0
        self.prof = {}                                     # フィールド → 段（隣を何度も計算しない）

    @staticmethod
    def _cells(y):
        return (y[:240].reshape(30, 8, 45, 16).mean((1, 3), dtype=np.float32) + 0.5).astype(np.uint8)

    def _field(self, i):
        return self.fr[i // 2]["y"][i % 2]

    def push(self, before, arr, keep):
        """before ＝ ならす前のコマ、arr ＝ ならしたあとのコマ（ここで書きかえる）、keep ＝ 一緒に返すもの"""
        t, size, w, h = self.got, self.w * self.h, self.w, self.h
        self.got += 1
        f = {"arr": arr, "keep": keep}
        self.fr[t] = f
        if self.ok:
            y = arr[:size].reshape(h, w)
            o = np.frombuffer(before, np.uint8, size).reshape(h, w)
            f["y"] = [y[k::2][:240].copy() for k in (0, 1)]          # 手本は、線を消す前の絵から取る
            f["small"] = [a[:, 40:680].reshape(20, 12, 640)[:, ::3, ::8].astype(np.int16) for a in f["y"]]
            f["gate"] = [self._gate(o[k::2], f["y"][k]) for k in (0, 1)]
            for k in (0, 1):
                i = 2 * t + k
                d = float(np.mean(np.abs(f["small"][k] - self.fr[t - 1]["small"][k]) > 12)) if t else 0.0
                if i >= 3 and d > 0.45 and self.jump <= 0.45:
                    self.cuts.append(i)
                self.jump = d
        return self._out(False)

    def flush(self):
        return self._out(True)

    def _out(self, end):
        out = []
        while self.sent < self.got and (end or self.got - self.sent > self.HOLD or not self.ok):
            t = self.sent
            f = self.fr[t]
            if self.ok:
                for k in (0, 1):
                    if f["gate"][k]:
                        self._fix(2 * t + k)
            out.append((f["arr"], f["keep"]))
            f["keep"] = None
            self.sent += 1
            old = self.sent - self.HOLD - 1
            for j in [j for j in self.fr if j < old]:
                del self.fr[j]
            for j in [j for j in self.prof if j < 2 * old]:
                del self.prof[j]
        return out

    def _gate(self, o, b):
        """1枚の中の、直し量（ならしたあと ÷ ならす前）の上下の差が大きいか"""
        o, b = (self._cells(a)[1:29, 3:42].astype(np.float32) for a in (o, b))
        q = np.log(np.maximum(b - 28, 1) / np.maximum(o - 28, 1))
        q[(o < 50) | (o > 240) | (b > 240)] = np.nan
        m, n = _nanmed(q)
        m = m[n >= 10]
        return len(m) > 0 and float(m.max() - m.min()) >= FLICK_L_GATE

    def _refs(self, i):
        s0 = max([c for c in self.cuts if c <= i], default=0)
        s1 = min([c for c in self.cuts if c > i], default=2 * self.got)
        js = [j for d in range(2, FLICK_L_NEAR + 1, 2) for j in (i - d, i + d) if s0 <= j < s1][:FLICK_L_REFS]
        return js if len(js) >= FLICK_L_NEED else None

    @staticmethod
    def _middle(x):
        """手本のまん中の値の 2倍（整数のまま）"""
        x = np.sort(x, axis=0)
        n = len(x)
        return x[(n - 1) // 2].astype(np.int16) + x[n // 2]

    def _ratio(self, i, js):
        """手本との明るさの比[行 × 列]。動いた所・暗い所・白い所は NaN"""
        x = np.stack([self._field(j)[:, 40:680] for j in js])
        r2 = self._middle(x)
        dev = self._middle(np.abs(2 * x.astype(np.int16) - r2))                 # 手本どうしのばらつきの 4倍
        ref, y = r2.astype(np.float32) / 2, self._field(i)[:, 40:680].astype(np.float32)
        q = np.log(np.maximum(y - 28, 1) / np.maximum(ref - 28, 1))
        q[~((ref > 50) & (ref < 240) & (dev < 20) & (y > 40)) | (np.abs(q) > 0.2)] = np.nan
        return q

    @staticmethod
    def _rows(q, need):
        m, n = _nanmed(q)
        return np.where(n >= need, m, np.nan)

    def _steps(self, i):
        if i not in self.prof:
            js = self._refs(i) if 0 <= i < 2 * self.got else None
            self.prof[i] = None if js is None else _line_steps(self._rows(self._ratio(i, js), 120))
        return self.prof[i]

    def _also(self, i, k, z):
        """フィールド i の同じ行（±2）にも、同じ向きの段があるか（z の何倍か）"""
        s = self._steps(i)
        if s is None or not np.isfinite(s[max(0, k - 2):k + 3]).any():
            return 0.0
        return float(np.nanmax(s[max(0, k - 2):k + 3] * np.sign(z)) / abs(z))

    def _color(self, i, js, k):
        """同じ行の、色の段の大きさ"""
        w2, h, size = self.w // 2, self.h, self.w * self.h
        m, top = self._field(i)[:, 40:680:2] > 50, 0.0
        for p in (size, size + size // 2):
            a = lambda j: self.fr[j // 2]["arr"][p:p + size // 2].reshape(h, w2)[j % 2::2][:240, 20:340]
            d = a(i).astype(np.float32) - self._middle(np.stack([a(j) for j in js])).astype(np.float32) / 2
            d[~m] = np.nan
            c = np.abs(_line_steps(self._rows(d, 60))[max(0, k - 2):k + 3])
            if np.isfinite(c).any():
                top = max(top, float(np.nanmax(c)))
        return top

    def _find(self, i, js, q, v):
        """線と見てよい段の行の一覧"""
        a = np.nan_to_num(np.abs(_line_steps(v)))
        s = _line_steps(v)
        a[:10] = a[-10:] = 0.0
        blocks, out = None, []
        while True:
            k = int(a.argmax())
            if a[k] < FLICK_L_MIN:
                return out
            z = float(s[k])
            a[max(0, k - 8):k + 9] = 0.0
            if abs(z) > FLICK_L_MAX:
                continue
            if blocks is None:
                blocks = [_line_steps(self._rows(q[:, x:x + 128], 30)) for x in range(0, 640, 128)]
            same = 0
            for b in blocks:
                c = b[max(0, k - 8):k + 9]
                if np.isfinite(c).sum() >= 12:
                    c = c * np.sign(z)
                    j = int(np.nanargmax(c))
                    same += abs(j + max(0, k - 8) - k) <= 2 and 0.5 <= float(c[j] / abs(z)) <= 2
            if (same >= 4 and max(self._also(i - 1, k, z), self._also(i + 1, k, z)) < 0.5
                    and max(self._also(i - 2, k, z), self._also(i + 2, k, z)) < 0.5 and self._color(i, js, k) < 2):
                out.append(k)

    def _fix(self, i):
        js = self._refs(i)
        if js is None:
            return
        q = self._ratio(i, js)
        v = self._rows(q, 120)
        ks = self._find(i, js, q, v)
        if not ks:
            return
        n, g = len(v), np.isfinite(v)
        rows = np.arange(n)
        p = np.interp(rows, np.nonzero(g)[0], v[g])
        p = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(p, 2, mode="edge"), 5), axis=1)
        m = int(4 * FLICK_L_SIGMA + 0.5)
        c = np.exp(-0.5 * (np.arange(-m, m + 1) / FLICK_L_SIGMA) ** 2)
        c = p - np.convolve(np.pad(p, m, mode="edge"), c / c.sum(), mode="valid")          # 急な変わり目だけ
        near = np.max([np.clip((FLICK_L_ROWS - np.abs(rows - k + 0.5)) / 10, 0.0, 1.0) for k in ks], axis=0)
        c = (c * near * g).astype(np.float32)
        lv = np.arange(256, dtype=np.float32)[None, :]
        t = np.where(lv > 28, 28 + (lv - 28) * np.exp(-c)[:, None], lv)
        t = np.clip(t + 0.5, 0, 255).astype(np.uint8)
        y = self.fr[i // 2]["arr"][:self.w * self.h].reshape(self.h, self.w)[i % 2::2][:n]
        y[:] = t[rows[:, None], y]
        self.lines += 1


def flick_lift_plan(ffmpeg, path, s, e, w, h, fps, rect=None, progress=None, stop=None):
    """「動く場面の頭の浮き」の下調べ（v1.69.0）：範囲の中の、ずっと同じ物が映っている平らな所で、フィールドごとの明るさを測り、
    範囲の終わりの落ちついた明るさとの差を出す。戻り値：dict（r0 ＝ 読み始めたコマ・cut ＝ 直し始めるフィールド・d ＝ フィールドごとの差 など）。
    平らな所が見つからないときは RuntimeError（無理に直さない）"""
    r0 = max(0, s - 2)                                         # 範囲の頭が切りかわりかを見るため、少し手前から読む
    total = e - r0 + 1
    size_y, fh = w * h, h // 2
    nr, nc = fh // 8, w // 16
    nr4 = fh // 4
    if nr < 8 or nc < 8:
        raise RuntimeError("この大きさの動画には使えません")
    M, S, U, V, L4, S4 = [], [], [], [], [], []
    blank = np.ones((2, fh), bool)
    blankc = np.ones((2, w), bool)
    for i, buf in enumerate(_flick_frames(ffmpeg, path, r0, total, w, h, fps)):
        if stop and stop():
            raise InterruptedError
        arr = np.frombuffer(buf, np.uint8)
        y = arr[:size_y].reshape(h, w)
        u = arr[size_y:size_y + size_y // 2].reshape(h, w // 2)
        v = arr[size_y + size_y // 2:].reshape(h, w // 2)
        for k in (0, 1):
            f = y[k::2].astype(np.float32)
            b8 = f[:nr * 8, :nc * 16].reshape(nr, 8, nc, 16)
            M.append(b8.mean((1, 3)))
            S.append(b8.std((1, 3)))
            b4 = f[:nr4 * 4, :nc * 16].reshape(nr4, 4, nc, 16)
            L4.append(b4.mean((1, 3)))
            S4.append(b4.std((1, 3)))
            U.append(u[k::2][:nr * 8, :nc * 8].reshape(nr, 8, nc, 8).mean((1, 3), dtype=np.float32))
            V.append(v[k::2][:nr * 8, :nc * 8].reshape(nr, 8, nc, 8).mean((1, 3), dtype=np.float32))
            blank[k] &= y[k::2].max(1) <= FLICK_P_BLACK
            blankc[k] &= y[k::2].max(0) <= FLICK_P_BLACK
        if progress and i % 10 == 0:
            progress(0.5 * i / total, "明るさを測っています…")
    if len(M) < 2 * total:
        raise RuntimeError("動画を最後まで読めませんでした")
    M, S, U, V, L4, S4 = (np.array(x, np.float32) for x in (M, S, U, V, L4, S4))
    n = len(M)
    # 場面の切りかわり：色が変わった区画が半分より多い・または、全体の浮き沈みを引いても、明るさが変わった区画が半分より多い
    inr = None
    if rect:                                                   # 測る場所を決めたとき：切りかわりも、その四角の中だけで見る（v1.69.1。
        x0, y0, x1, y1 = rect                                  # 背景は同じで、人物の絵だけが急に変わる所を、切りかわりと見ないため）
        inr = np.zeros((nr, nc), bool)
        inr[max(0, -(-y0 // 16)):max(0, (y1 + 1) // 16), max(0, -(-x0 // 16)):max(0, (x1 + 1) // 16)] = True
        if not inr.any():
            raise RuntimeError("四角が小さすぎるか、絵の外です。")
    dy = M[1:] - M[:-1]
    base_dy = np.median(dy.reshape(n - 1, -1), axis=1) if inr is None else np.median(dy[:, inr], axis=1)
    dy = np.abs(dy - base_dy[:, None, None]) > 10.0
    dc = (np.abs(U[1:] - U[:-1]) > 4.0) | (np.abs(V[1:] - V[:-1]) > 4.0)
    lit = np.maximum(M[1:], M[:-1]) > FLICK_P_BLACK
    if inr is not None:
        lit = lit & inr[None]
    few = 20 if inr is None else max(2, min(20, int(inr.sum()) // 2))
    cuts = [j + 1 for j in range(n - 1) if lit[j].sum() > few and (float((dy[j] & lit[j]).sum()) > 0.5 * lit[j].sum()
                                                                   or float((dc[j] & lit[j]).sum()) > 0.5 * lit[j].sum())]
    first = 2 * (s - r0)                                       # 範囲の頭のフィールド
    cut = max([c for c in cuts if c <= n - 2 * FLICK_U_REF - 2] or [0])
    late = [c for c in cuts if c > cut]
    if late:
        raise RuntimeError("範囲の終わりの近くで、場面が切りかわっています。範囲の終わりを、同じ場面の落ちついた所にしてください。")
    seg = slice(cut, n)
    if n - max(cut, first) < 2 * FLICK_U_REF + 4:         # 直す所（切りかわりか範囲の頭から、範囲の終わりまで）が 7 コマに足りない
        raise RuntimeError("範囲が短すぎます。浮きが落ちついたあとまで、範囲を広げてください。")
    # 平らな所：範囲の間ずっと、区画の中のばらつきが小さく、黒い縁でも下の端でもない所
    flat = (S[seg].max(0) < FLICK_U_SD) & (M[seg].min(0) > FLICK_U_MIN)
    rows_ok = ~(blank[0] | blank[1])
    rows_ok[fh - max(FLICK_U_KEEP, 6):] = False
    cols_ok = ~(blankc[0] | blankc[1])
    flat &= rows_ok[:nr * 8].reshape(nr, 8).all(1)[:, None] & cols_ok[:nc * 16].reshape(nc, 16).all(1)[None, :]
    if inr is not None:
        flat &= inr
    ref = np.stack([np.median(M[[j for j in range(cut, n) if j % 2 == k][-FLICK_U_REF:]], axis=0) for k in (0, 1)])
    D = M[seg] - ref[(np.arange(cut, n) % 2)]                  # 区画ごとの、範囲の終わりとの差
    need = max(FLICK_U_NEED, int(0.02 * nr * nc)) if not rect else 4
    for _ in range(2):                                         # ほかの平らな所と動きが違う区画（途中で別の物に変わった所）を外す
        if int(flat.sum()) < need:
            break
        med = np.median(D[:, flat], axis=1)
        flat &= np.abs(D - med[:, None, None]).max(0) < FLICK_U_SAME
    if int(flat.sum()) < need:
        raise RuntimeError("平らな所が見つかりませんでした（範囲の間ずっと同じ物が映っている、むらの無い所が要ります）。"
                           "無理には直していません。" + ("四角の場所を変えるか、" if rect else "") + "範囲を短くしてみてください。")
    d = np.zeros(n, np.float32)
    d[seg] = np.median(D[:, flat], axis=1)
    base = float(np.median(ref[:, flat]))                      # 平らな所の、落ちついた明るさ
    # 足し算（黒の浮き）か、掛け算か：明るさの違う平らな所（フィールドごとに探す。動いていてもよい）の動きと比べる
    ok4 = (S4 < 3.0) & (np.abs(L4 - base) > FLICK_U_FAR)
    ok4[:, nr4 - 3:] = False
    kind, slope, want = "add?", None, None                     # 確かめられないときは、足し算（黒の浮き）として直す
    # 近いフィールドどうし（動きで絵が変わらないうち）で、平らな所の差が 3 以上違う組を集め、
    # 明るさの違う平らな所（両方のフィールドで、同じ位置が平ら）が、その何倍動いたかを見る
    rat, levs = [], []
    for a in range(cut, n):
        for b in range(a + 1, min(n, a + 17)):
            dd = float(d[a] - d[b])
            if abs(dd) < 3.0:
                continue
            both = ok4[a] & ok4[b] & (np.abs(L4[a] - L4[b] - dd) < 25.0)
            if int(both.sum()) >= 8:
                rat.append(float(np.median(L4[a][both] - L4[b][both])) / dd)
                levs.append(float(np.median(L4[b][both])))
    if len(rat) >= 6:
        slope = float(np.median(rat))
        want = (float(np.median(levs)) - 16.0) / max(base - 16.0, 4.0)       # 掛け算（黒 16 が軸）なら、このくらいの比になる
        if want > 0 and abs(math.log(want)) > math.log(1.5) and slope > 0:
            kind = "mul" if abs(math.log(slope / want)) < abs(math.log(slope)) else "add"
    tail = d[n - 2 * FLICK_U_REF:]
    return {"r0": r0, "n": n, "cut": cut, "first": first, "d": d, "base": base, "kind": kind, "slope": slope, "want": want,
            "blocks": int(flat.sum()), "of": int(nr * nc), "flat": flat, "blank": blank, "blankc": blankc,
            "calm": float(tail.max() - tail.min())}


def flick_make_lift(ffmpeg, path, s, e, nframes, w, h, fps, out, progress=None, stop=None, want_shots=True, rect=None, fade=0):
    """「動く場面の頭の浮き」（v1.69.0）で、区間 s〜e をならした動画を out に書く。
    平らな所で測った差を、そのフィールドの画面全体から引く（掛け算に近いときは、黒 16 を軸にした倍率で戻す）。
    黒い縁（上下・左右）と、下の端の乱れの行は変えない。色・コマ数は変えない。
    fade ＝ 範囲の終わりの このコマ数で、引く量を少しずつ 0 に近づける（落ちつく前で範囲を終えるしかないとき用。v1.69.1）"""
    fade = max(0, min(int(fade or 0), (e - s + 1) // 2))
    plan = flick_lift_plan(ffmpeg, path, s, e, w, h, fps, rect,
                           progress=progress, stop=stop)
    r0, d, cut, base, mul = plan["r0"], plan["d"], plan["cut"], plan["base"], plan["kind"] == "mul"
    size_y, fh = w * h, h // 2
    x0, x1 = int(w * 0.08), int(w * 0.92)
    dith = np.tile(FLICK_U_DITHER, (fh // 4 + 1, w // 4 + 1))[:fh, :w]
    keep_r = plan["blank"].copy()
    keep_r[:, fh - FLICK_U_KEEP:] = True
    enc = subprocess.Popen([ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "yuv422p",
                            "-video_size", f"{w}x{h}", "-framerate", fps, "-i", "pipe:0",
                            "-c:v", "utvideo", "-pix_fmt", "yuv422p", "-an", "-metadata", "comment=" + flick_tag("lift", rect, fade), "-f", "avi", out],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOCONSOLE)
    before, after, shots = [], [], []
    touched, dmin, dmax = 0, 0.0, 0.0
    total = e - s + 1
    try:
        for i, buf in enumerate(_flick_frames(ffmpeg, path, s, total, w, h, fps)):
            if stop and stop():
                raise InterruptedError
            arr = np.frombuffer(buf, np.uint8).copy()
            y = arr[:size_y].reshape(h, w)
            for k in (0, 1):
                j = 2 * (s + i - r0) + k
                before.append(float(y[k::2, x0:x1].mean()))
                dj = float(d[j]) if j >= cut else 0.0
                if fade:                 # 範囲の終わり：残りのフィールドの数に合わせて、引く量を 0 に近づける
                    dj *= min(1.0, (2 * (total - 1 - i) + (1 - k) + 1) / (2.0 * fade + 1.0))
                if abs(dj) >= FLICK_U_DEAD:
                    f = y[k::2].astype(np.float32)
                    if mul:
                        new = 16.0 + (f - 16.0) * ((base - 16.0) / max(base - 16.0 + dj, 4.0))
                    else:
                        new = f - dj
                    # 黒より下・白より上へは、押し出さない（もとからそこにある値は、そのまま）
                    new = np.maximum(new, np.minimum(f, 16.0)) if dj > 0 else np.minimum(new, np.maximum(f, 235.0))
                    new = np.floor(new + dith).clip(0, 255).astype(np.uint8)
                    new[keep_r[k]] = y[k::2][keep_r[k]]
                    new[:, plan["blankc"][k]] = y[k::2][:, plan["blankc"][k]]
                    y[k::2] = new
                    touched += 1
                    dmin, dmax = min(dmin, dj), max(dmax, dj)
                after.append(float(y[k::2, x0:x1].mean()))
            new = arr.tobytes()
            enc.stdin.write(new)
            if HAS_PREVIEW and want_shots:
                both = np.concatenate([_flick_small(buf, w, h), _flick_small(new, w, h)], axis=1)
                bio = io.BytesIO()
                Image.fromarray(both).save(bio, "JPEG", quality=88)
                shots.append(bio.getvalue())
            if progress and i % 10 == 0:
                progress(0.5 + 0.5 * i / total, "ならした動画を書いています…")
        if len(before) < 2 * total:
            raise RuntimeError("動画を最後まで読めませんでした")
        enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace").strip()
        if enc.wait() != 0:
            raise RuntimeError("ならした動画を書けませんでした：" + (err.splitlines()[-1] if err else "ffmpeg が失敗しました"))
    except BaseException:
        try:
            enc.kill()
        except OSError:
            pass
        enc.wait()
        try:
            os.remove(out)
        except OSError:
            pass
        raise
    # つなぎ目：範囲の頭は、場面の切りかわりより前から続いているときだけ数える（切りかわりから直すのは、つなぎ目ではない）
    ends = [abs(after[j] - before[j]) / max(before[j] - 16.0, 8.0)
            for j in ((0, 1) if cut < plan["first"] else ()) + (len(before) - 2, len(before) - 1)]
    cf = plan["r0"] + cut // 2
    return {"mode": "lift", "before": before, "after": after, "gain_min": 1.0, "gain_max": 1.0, "edge": float(max(ends)),
            "calm": plan["calm"], "touched": touched, "shots": shots, "frames": total, "lift_min": dmin, "lift_max": dmax,
            "kind": plan["kind"], "slope": plan["slope"], "want": plan["want"], "blocks": plan["blocks"], "of": plan["of"], "base": base,
            "cut": (cf, cut % 2) if cut > 0 and cf >= s - 1 else None, "rect": rect, "fade": fade}


def flick_make(ffmpeg, path, s, e, nframes, w, h, fps, out, progress=None, stop=None, mode="flat", want_shots=True, rect=None, fade=0):
    """区間 s〜e の明るさの揺れをならした動画を out に書く（Ut Video・音声なし。元の動画は変えない）。
    mode ＝ "flat"（地が 1色の場面。今までの直し方）か "picture"（絵のある場面。v1.55.0）か "lift"（動く場面の頭の浮き。v1.69.0）。
    戻り値：dict（前と後のフィールドごとの明るさ・倍率の幅・確かめる用の絵[JPEG。左が前・右が後]）"""
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)       # 「明るさ直し」フォルダ（無ければ作る。v1.72.0）
    if mode == "lift":
        return flick_make_lift(ffmpeg, path, s, e, nframes, w, h, fps, out, progress=progress, stop=stop, want_shots=want_shots, rect=rect, fade=fade)
    a0, a1 = max(0, s - FLICK_MARGIN), min(nframes - 1, e + FLICK_MARGIN)
    total = a1 - a0 + 1
    size_y = w * h
    x0, x1 = int(w * 0.08), int(w * 0.92)
    picture = mode == "picture"
    fh = h // 2
    if picture:
        nr, nc = (fh - 16) // 4, (w - 80) // 8                 # 明るさの区画（縦 4 行 × 横 8 画素）
        by0, bx0 = (fh - nr * 4) // 2, (w - nc * 8) // 2
        nrc, ncc = (fh - 16) // 7, (w // 2 - 40) // 8          # 色の区画（縦 7 行 × 横 8 画素[色の面で]）
        cy0, cx0 = (fh - nrc * 7) // 2, (w // 2 - ncc * 8) // 2
        if min(nr, nc, nrc, ncc) < 8:
            raise RuntimeError("この大きさの動画には使えません")
        yg, ug, vg, pw, yr = [], [], [], [], []
        blank = np.ones((2, fh), bool)                         # 絵の無い行（上下の黒い縁）。どのフィールドでも真っ黒な行は、変えない（v1.63.4）
        blankc = np.ones((2, w), bool)                         # 絵の無い列（左右の黒い縁）も、同じに変えない（v1.65.0）
        for i, buf in enumerate(_flick_frames(ffmpeg, path, a0, total, w, h, fps)):
            if stop and stop():
                raise InterruptedError
            arr = np.frombuffer(buf, np.uint8)
            y = arr[:size_y].reshape(h, w)
            u = arr[size_y:size_y + size_y // 2].reshape(h, w // 2)
            v = arr[size_y + size_y // 2:].reshape(h, w // 2)
            for k in (0, 1):
                yc = y[k::2][by0:by0 + nr * 4, bx0:bx0 + nc * 8]
                yg.append(yc.reshape(nr, 4, nc, 8).mean((1, 3), dtype=np.float32))
                yr.append((y[k::2, bx0:bx0 + nc * 8].reshape(fh, nc, 8).mean(2, dtype=np.float32) + 0.5).astype(np.uint8))
                blank[k] &= yr[-1].max(1) <= FLICK_P_BLACK
                blankc[k] &= y[k::2].max(0) <= FLICK_P_BLACK
                ug.append(u[k::2][cy0:cy0 + nrc * 7, cx0:cx0 + ncc * 8].reshape(nrc, 7, ncc, 8).mean((1, 3), dtype=np.float32))
                vg.append(v[k::2][cy0:cy0 + nrc * 7, cx0:cx0 + ncc * 8].reshape(nrc, 7, ncc, 8).mean((1, 3), dtype=np.float32))
                flat = yc.ravel()
                kth = int(flat.size * 0.998)
                pw.append(float(np.partition(flat, kth)[kth]))
            if progress and i % 10 == 0:
                progress(0.25 * i / total, "明るさを測っています…")
        if len(yg) < 2 * total:
            raise RuntimeError("動画を最後まで読めませんでした")
        pw = np.array(pw, np.float32)
        A, B, refw, Q, edges, G, Wt, lift, one = flick_curves(
            np.array(yg), np.array(ug), np.array(vg), pw,
            progress=(lambda f: progress(0.25 + 0.3 * f, "揺れを調べています…")) if progress else None, stop=stop)
        flick_doubt(A, B, Q, edges, lift)
        for j in np.nonzero(one)[0].tolist():
            # ほとんど 1色の絵：主な明るさが、明るい所の別あつかい（FLICK_P_KNEE より上は、白い所の明るさで戻す）に入ってしまうので、
            # 別あつかいが合わせた式と同じ直線になるようにする（白い所の明るさは 1 きざみで、となりのフィールドと 1〜3 ずれることがあった）
            pw[j], Wt[j] = float(np.mean(A[j])) * refw[j] + float(np.mean(B[j])), None
        near, hit = flick_near(A, B, Q, edges)
        flick_soften(A, B, refw, pw, Wt, near, hit, flick_trust(Q, edges))
        mov, use = flick_motion(np.array(yg), Q, edges, stop=stop,
                                progress=(lambda f: progress(0.55 + 0.1 * f, "動いている所を調べています…")) if progress else None)
        nb = A.shape[1]
        rr = (np.arange(fh) - by0 + 0.5) / (4.0 * FLICK_P_BANDS) - 0.5       # フィールドの行 → 帯の位置
        rg = (np.arange(fh) - by0 + 0.5) / 4.0 - 0.5                           # フィールドの行 → 区画の行
        ri = np.arange(fh)[:, None]
        settle = flick_settle(np.array(yg), Q, edges, stop)
        sharp = flick_edges(np.array(yr), mov, use, edges, rg, stop) if (use > 0.01).any() else {}
        # ほとんど 1色の絵は、合い方がよくても「同じ色の面を物差しにする直し」の相手にする（面の明るさを行ごとに測るほうが確か。v1.63.4）
        plain = flick_plain(np.array(yg), np.array(ug), np.array(vg), np.where(one, 0.0, np.maximum(Q, use * 1.0)), edges)
        for j, v in plain.items():
            mov[j], use[j] = v, 1.0
            sharp.pop(j, None)
        del yg, ug, vg, yr
        base = 0.65
    else:
        base = 0.4
    rm, cells, cutoff = [], [], None
    for i, buf in enumerate(_flick_frames(ffmpeg, path, a0, total, w, h, fps) if not picture else ()):
        if stop and stop():
            raise InterruptedError
        y = np.frombuffer(buf, np.uint8, size_y).reshape(h, w)
        rm.append(np.median(y[0::2, x0:x1], axis=1))
        rm.append(np.median(y[1::2, x0:x1], axis=1))
        cells += _flat_cells(buf, w, h)
        if progress and i % 10 == 0:
            progress(0.4 * i / total, "明るさを測っています…")
    if not picture:
        if len(rm) < 2 * total:
            raise RuntimeError("動画を最後まで読めませんでした")
        rm = np.array(rm, np.float32)
        # 範囲の前後（手がかりに読む所）に場面の切りかわりがあれば、その先は計算に入れない（v1.72.0。次の場面の明るさへ、引きずられていた）
        f0, f1 = 2 * (s - a0), 2 * (e - a0) + 1
        cuts = flat_cuts(cells)
        lo = max([c for c in cuts if c <= f0], default=0)
        hi = min([c for c in cuts if c > f1], default=len(rm))
        del cells
        g = np.ones_like(rm)
        g[lo:hi], calm = flick_gains(rm[lo:hi])
        if lo > 0 or hi < len(rm):
            cutoff = (a0 + lo // 2 if lo > 0 else None, a0 + hi // 2 if hi < len(rm) else None)
    touched, gmin, gmax = 0, 1.0, 1.0
    enc = subprocess.Popen([ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "yuv422p",
                            "-video_size", f"{w}x{h}", "-framerate", fps, "-i", "pipe:0",
                            "-c:v", "utvideo", "-pix_fmt", "yuv422p", "-an", "-metadata", "comment=" + flick_tag(mode), "-f", "avi", out],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOCONSOLE)
    before, after, shots = [], [], []
    lines = FlickLines(w, h) if picture else None

    def put(arr, buf):
        y = arr[:size_y].reshape(h, w)
        after.extend(float(y[k::2, x0:x1].mean()) for k in (0, 1))
        new = arr.tobytes()
        enc.stdin.write(new)
        if HAS_PREVIEW and want_shots:
            both = np.concatenate([_flick_small(buf, w, h), _flick_small(new, w, h)], axis=1)
            bio = io.BytesIO()
            Image.fromarray(both).save(bio, "JPEG", quality=88)
            shots.append(bio.getvalue())

    try:
        for i, buf in enumerate(_flick_frames(ffmpeg, path, a0, total, w, h, fps)):
            if stop and stop():
                raise InterruptedError
            n = a0 + i
            if n < s or n > e:
                continue
            arr = np.frombuffer(buf, np.uint8).copy()
            y = arr[:size_y].reshape(h, w)
            if picture:
                for k in (0, 1):
                    j = 2 * i + k
                    before.append(float(y[k::2, x0:x1].mean()))
                    aa, bb = np.interp(rr, np.arange(nb), A[j]), np.interp(rr, np.arange(nb), B[j])
                    ww = None
                    if hit[j]:           # (Y − 16) が g 倍になっている行：その分も一緒に戻す
                        gg = np.interp(rg, np.arange(nr), G[j])
                        aa, bb = aa * gg, 16.0 + (bb - 16.0) * gg
                        ww = None if Wt[j] is None else np.interp(rg, np.arange(nr), Wt[j])
                    lut = _flick_lut(aa, bb, float(pw[j]), float(refw[j]), float(near[j]), ww)
                    if use[j] > 0.01:    # 絵が動いている所：隣とつないで出した比で戻す（つなぎ目では、今までの直し方と混ぜる）
                        v, t = sharp[j] if j in sharp else np.interp(rg, np.arange(nr), mov[j]), float(use[j])
                        old = np.arange(256, dtype=np.float32)[None, :] if lut is None else lut.astype(np.float32)
                        lut = (_flick_mlut(v) * t + old * (1.0 - t) + 0.5).astype(np.uint8)
                        aa = np.exp(v) * t + aa * (1.0 - t)
                    if j in settle:      # 場面の頭で沈んで、落ちつくまで：明るさの段ごとに戻す
                        ped, tone, t = settle[j]
                        lv = np.arange(256, dtype=np.float32)[None, :]
                        new = np.interp(lv - np.interp(rg, np.arange(nr), ped)[:, None], np.arange(-40.0, 300.0), tone)
                        lut = (new * t + (lv if lut is None else lut) * (1.0 - t) + 0.5).clip(0, 255).astype(np.uint8)
                        aa = (100.0 - 16.0) / np.maximum(lut[:, 100].astype(np.float32) - 16.0, 1.0)
                    if lut is not None:
                        if blank[k].any():
                            lut = lut.copy()
                            lut[blank[k]] = np.arange(256, dtype=np.uint8)
                        keep = y[k::2][:, blankc[k]] if blankc[k].any() else None      # 左右の黒い縁は、元のまま残す
                        y[k::2] = lut[ri, y[k::2]]
                        if keep is not None:
                            y[k::2][:, blankc[k]] = keep
                        touched += 1
                        gmin, gmax = min(gmin, float((1.0 / aa).min())), max(gmax, float((1.0 / aa).max()))
            else:
                f = y.astype(np.float32)
                for k in (0, 1):
                    gg = g[2 * i + k]
                    before.append(float(y[k::2, x0:x1].mean()))
                    f[k::2] = 16.0 + (f[k::2] - 16.0) * gg[:, None]
                y[:] = np.clip(f + 0.5, 0, 255).astype(np.uint8)
            for a, b in (lines.push(buf, arr, buf) if picture else [(arr, buf)]):      # 横の線は、少し先のコマまで見てから消す
                put(a, b)
            if progress and i % 10 == 0:
                progress(base + (1.0 - base) * i / total, "ならした動画を書いています…")
        for a, b in lines.flush() if picture else ():
            if stop and stop():
                raise InterruptedError
            put(a, b)
        enc.stdin.close()
        err = enc.stderr.read().decode(errors="replace").strip()
        if enc.wait() != 0:
            raise RuntimeError("ならした動画を書けませんでした：" + (err.splitlines()[-1] if err else "ffmpeg が失敗しました"))
    except BaseException:
        try:
            enc.kill()
        except OSError:
            pass
        enc.wait()
        try:
            os.remove(out)
        except OSError:
            pass
        raise
    if picture:
        f0, f1 = 2 * (s - a0), 2 * (e - a0) + 2
        ends = [abs(after[j] - before[j]) / max(before[j] - 16.0, 8.0) for j in (0, 1, len(before) - 2, len(before) - 1)]
        return {"mode": "picture", "before": before, "after": after, "gain_min": gmin, "gain_max": gmax,
                "edge": float(max(ends)), "calm": int(f1 - f0 - touched), "touched": touched, "lines": lines.lines, "settled": sum(1 for j in settle if f0 <= j < f1),
                "unfit": sum(1 for j in range(f0, f1) if Q[j] < 0.6 and use[j] < 0.5 and j not in settle), "scenes": int(sum(1 for x in edges[1:-1] if f0 < x < f1)) + 1,
                "shots": shots, "frames": e - s + 1}
    gi = g[2 * (s - a0):2 * (e - a0) + 2]
    return {"mode": "flat", "before": before, "after": after, "gain_min": float(gi.min()), "gain_max": float(gi.max()),
            "edge": float(max(np.abs(gi[:2] - 1.0).max(), np.abs(gi[-2:] - 1.0).max())), "calm": calm, "shots": shots, "frames": e - s + 1, "cutoff": cutoff}


def flick_which(ffmpeg, path, s, e, nframes, w, h, fps, made, stop=None):
    """直し方が書いていない ならした動画 made が、どちらの直し方で作ったものかを調べる（v1.62.0）。
    「地が 1色」の計算は、はじめ（v1.52.0）から変わっていないので、いくつかのコマを計算し直して、中身が同じなら "flat"。違えば "picture" """
    a0, a1 = max(0, s - FLICK_MARGIN), min(nframes - 1, e + FLICK_MARGIN)
    x0, x1 = int(w * 0.08), int(w * 0.92)
    rm = []
    for buf in _flick_frames(ffmpeg, path, a0, a1 - a0 + 1, w, h, fps):
        if stop and stop():
            raise InterruptedError
        y = np.frombuffer(buf, np.uint8, w * h).reshape(h, w)
        rm += [np.median(y[0::2, x0:x1], axis=1), np.median(y[1::2, x0:x1], axis=1)]
    if len(rm) < 2 * (a1 - a0 + 1):
        raise RuntimeError("動画を最後まで読めませんでした")
    try:
        g, _calm = flick_gains(np.array(rm, np.float32))
    except ValueError:                       # 手がかりが足りない ＝ 「地が 1色」では作れない
        return "picture"
    n = e - s + 1
    how = np.abs(g[2 * (s - a0):2 * (s - a0) + 2 * n] - 1.0).mean(1).reshape(n, 2).max(1)
    for i in sorted({0, n // 2, n - 1, *(int(k) for k in np.argsort(how)[-3:])}):         # よく変えたコマほど、見分けやすい
        a = b = None
        for a in _flick_frames(ffmpeg, path, s + i, 1, w, h, fps):
            pass
        for b in _flick_frames(ffmpeg, made, i, 1, w, h, fps):
            pass
        if a is None or b is None:
            raise RuntimeError("コマを取り出せませんでした")
        f = np.frombuffer(a, np.uint8, w * h).reshape(h, w).astype(np.float32)
        for k in (0, 1):
            f[k::2] = 16.0 + (f[k::2] - 16.0) * g[2 * (s - a0 + i) + k][:, None]
        d = np.abs(np.clip(f + 0.5, 0, 255).astype(np.uint8).astype(np.int16) - np.frombuffer(b, np.uint8, w * h).reshape(h, w))
        if float((d > 1).mean()) > 0.001:
            return "picture"
    return "flat"


def flick_lines(fixes):
    """avs に入れる、差しかえの関数（明るさの揺れをならした範囲があるときだけ使う）"""
    return ["# 明るさの揺れをならした範囲を、直した動画に差しかえる（コマ数は同じ・音声は元のまま）",
            "function FlickFix(clip c, string f, int s, int e) {",
            "    v = AviSource(f, audio=false)",
            "    a = (s > 0) ? c.KillAudio().Trim(0, -s) + v : v",
            "    b = (e < c.FrameCount() - 1) ? a + c.KillAudio().Trim(e + 1, 0) : a",
            "    return c.HasAudio() ? AudioDub(b, c) : b",
            "}", ""]


# ---------- 場面の頭の明るさを直す（v1.58.0）
# 場面が切りかわった直後の数フィールドだけ、画面全体の明るさが行きすぎる（明るい場面へは明るすぎ・暗い場面へは暗すぎ）ことがある。
# 行きすぎは「行ごとにほぼ同じ量の足し引き」で、縁の黒は動かない（実物で確かめた）。切りかわった直後は絵がほぼ同じなので、
# 落ちついたフィールドと比べて量を測り、引く。元の動画は変えず、直したコマだけを別の動画に入れて、avs で差しかえる
HEAD_CUT, HEAD_CUT_BIG = 0.4, 0.8    # となりの同じ側のフィールドから、絵が変わった区画の割合（これを超えたら切りかわり・はっきりした切りかわり）
HEAD_FIT, HEAD_FIT_BIG = 0.75, 0.5   # 足し引きだけで説明できる区画の割合（はっきりした切りかわりでは、絵が少し動いていてもよい）
HEAD_MIN = 4.0                       # 行きすぎがこれより小さい所は、直さない
HEAD_BLOCK = 600                     # 1回に見るフィールド数


def head_paths(path):
    """直したコマを入れておく動画と、その一覧の名前（元の動画の横）"""
    base = os.path.splitext(path)[0] + ".場面の頭"
    return base + ".avi", base + ".json"


def head_layout(w, h):
    """明るさの区画の数と位置（縦 4 行 × 横 8 画素）"""
    fh = h // 2
    nr, nc = (fh - 16) // 4, (w - 80) // 8
    return nr, nc, (fh - nr * 4) // 2, (w - nc * 8) // 2


def head_change(yg, ug, vg):
    """フィールドごとに、同じ側の前のフィールドから絵が変わった区画の割合（画面全体の明るさの上げ下げは数えない）"""
    n = len(yg)
    fr = np.zeros(n)
    if n > 2:
        d = (yg[2:] - yg[:-2]).reshape(n - 2, -1)
        s = (np.abs(d - np.median(d, axis=1, keepdims=True)) > 6).mean(1)
        c = ((np.abs(ug[2:] - ug[:-2]) + np.abs(vg[2:] - vg[:-2])).reshape(n - 2, -1) > 4).mean(1)
        fr[2:] = np.maximum(s, c)
    return fr


def head_rows(d):
    """行ごとの足し引きの量。行の向きになめらか（ゆるい曲がりまで）にして、横の線を作らない"""
    r = np.median(d, axis=1).astype(np.float64)
    x = np.linspace(-1.0, 1.0, len(r))
    wt = np.ones(len(r))
    p = np.zeros(3)
    for _ in range(6):
        p = np.polyfit(x, r, 2, w=wt)
        wt = 1.0 / (1.0 + ((r - np.polyval(p, x)) / 2.0) ** 2)
    return np.polyval(p, x)


def head_find(yg, fr, lo=2, hi=None):
    """場面の頭の、明るさの行きすぎを探す。戻り値：[(始まりのフィールド, [行ごとの量, …])]（重ならない）"""
    n = len(yg)
    out, used = [], -1
    for c in range(max(2, lo), min(n - 6, n if hi is None else hi)):
        if not (fr[c] > HEAD_CUT and fr[c - 1] <= HEAD_CUT):
            continue
        need = HEAD_FIT_BIG if fr[c] > HEAD_CUT_BIG else HEAD_FIT
        best = None
        for s in (c - 1, c):                    # 行きすぎが、見つけた所の 1つ手前から始まっていることがある
            if s < 1 or s <= used:
                continue
            for j in range(s + 5, s + 2, -1):   # j ＝ 落ちついたフィールド（同じ絵で、もう明るさが動いていない）
                if j >= n or abs(float(np.median(yg[j] - yg[j - 1]))) >= 2.5:
                    continue
                d = yg[s] - yg[j]
                q = float((np.abs(d - head_rows(d)[:, None]) < 5).mean())
                if q >= need:
                    best = (s, j, q)
                    break
            if best:
                break
        if not best:
            continue
        s, j, q = best
        offs = []
        for i in range(s, j):
            d = yg[i] - yg[j]
            o = head_rows(d)
            offs.append(o if float((np.abs(d - o[:, None]) < 5).mean()) >= min(0.7, q - 0.1) else None)
        ms = [0.0 if o is None else abs(float(o.mean())) for o in offs]
        # 行きすぎは、1フィールドごとに小さくなって消える。同じ量が続いて急に消えるもの（稲光などの演出）は直さない
        if ms[0] < HEAD_MIN or ms[1] > 0.8 * ms[0] or ms[2] > 0.6 * ms[0] or ms[-1] > 0.3 * ms[0]:
            continue
        keep = []
        for o in offs:
            if o is None:
                break
            keep.append(o)
        out.append((s, keep))
        used = j
    return out


def head_scan(ffmpeg, path, nframes, w, h, progress=None, stop=None):
    """動画全体を縮めて読み、直せそうな場面の頭（始まりのフィールド番号）を並べる"""
    nr, nc, y0, x0 = head_layout(w, h)
    cw, ch = nc // 2, nr // 2
    nc2, nr2 = cw * 2, ch * 2
    size = nr2 * nc2 + 2 * cw * ch
    p = subprocess.Popen([ffmpeg, "-v", "error", "-i", path, "-an",
                          "-vf", f"setfield=tff,separatefields,crop={nc2 * 8}:{nr2 * 4}:{x0 // 2 * 2}:{y0},"
                                 f"scale={nc2}:{nr2}:flags=area,format=yuv420p",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOCONSOLE)
    found, base, buf, end = [], 0, None, False
    total = max(1, nframes * 2)
    keep = 12
    try:
        while not end:
            if stop and stop():
                raise InterruptedError
            raw = p.stdout.read(size * HEAD_BLOCK)
            end = len(raw) < size * HEAD_BLOCK
            new = np.frombuffer(raw[:len(raw) // size * size], np.uint8).reshape(-1, size)
            buf = new if buf is None else np.concatenate([buf, new])
            n = len(buf)
            if n < 10:
                break
            yg = buf[:, :nr2 * nc2].reshape(n, nr2, nc2).astype(np.float32)
            odd = (np.arange(n) + base) % 2 == 1
            up = np.concatenate([yg[:, :1], yg[:, :-1]], axis=1)
            yg[odd] = yg[odd] * 0.875 + up[odd] * 0.125           # 下の側のフィールドは半行（区画の 1/8）下にある
            c = buf[:, nr2 * nc2:].reshape(n, 2, ch, cw).astype(np.float32)
            last = n if end else n - keep // 2
            for s, offs in head_find(yg, head_change(yg, c[:, 0], c[:, 1]), 2 if base == 0 else keep // 2, last):
                if not found or base + s > found[-1] + 2:
                    found.append(base + s)
            if progress:
                progress(min(1.0, (base + n) / total))
            if not end:
                base += n - keep
                buf = buf[n - keep:].copy()
    finally:
        try:
            p.stdout.close()
            p.kill()
        except OSError:
            pass
        p.wait()
    if base + (0 if buf is None else len(buf)) < 2 * (nframes - 2):
        raise RuntimeError("動画を最後まで読めませんでした")
    return found


def head_cells(buf, w, h):
    """1コマ（yuv422p）→ 上・下のフィールドの、明るさの区画と色の区画"""
    nr, nc, y0, x0 = head_layout(w, h)
    a = np.frombuffer(buf, np.uint8)
    y = a[:w * h].reshape(h, w)
    uv = a[w * h:].reshape(2, h, w // 2)
    out = []
    cw, ch = nc // 2, nr // 2
    for k in (0, 1):
        f = y[k::2].astype(np.float32)
        if k:                                    # 下の側のフィールドを、上の側の行の位置にそろえる
            f = np.concatenate([f[:1], (f[1:] + f[:-1]) / 2])
        c = uv[:, k::2][:, y0:y0 + ch * 8, x0 // 2:x0 // 2 + cw * 8].reshape(2, ch, 8, cw, 8).mean((2, 4), dtype=np.float32)
        out.append((f[y0:y0 + nr * 4, x0:x0 + nc * 8].reshape(nr, 4, nc, 8).mean((1, 3)), c))
    return out


def head_apply(y, k, off, w, h):
    """コマの明るさ y（書きかえる）の、k 側のフィールドから、行ごとの量 off を引く。縁の黒（17 前後）は動かさない"""
    _nr, _nc, y0, _x0 = head_layout(w, h)
    r = np.interp((np.arange(h // 2) - y0 + 0.5) / 4.0 - 0.5, np.arange(len(off)), off)[:, None].astype(np.float32)
    f = y[k::2].astype(np.float32)
    ramp = np.clip((f - 17.0) / np.maximum(20.0, 1.5 * np.abs(r)), 0.0, 1.0)
    y[k::2] = np.clip(f - r * ramp + 0.5, 0, 255).astype(np.uint8)


def head_make(ffmpeg, path, nframes, w, h, fps, progress=None, stop=None):
    """動画全体の場面の頭を直して、直したコマだけの動画と一覧を書く（元の動画は変えない。使うかどうかは一覧の use）。戻り値：一覧"""
    out, js = head_paths(path)
    tmp = f"{out}.{os.getpid()}.part"
    found = head_scan(ffmpeg, path, nframes, w, h, (lambda f: progress(0.75 * f, "動画全体を読んでいます…")) if progress else None, stop)
    runs, total, enc = [], 0, None
    size_y = w * h
    try:
        for k, s in enumerate(found):
            if stop and stop():
                raise InterruptedError
            if progress and k % 5 == 0:
                progress(0.75 + 0.25 * k / len(found), f"直したコマを書いています…（{k}／{len(found)} か所）")
            a = max(0, s // 2 - 3)
            frames = list(_flick_frames(ffmpeg, path, a, min(nframes - a, 9), w, h, fps))
            cells = [c for b in frames for c in head_cells(b, w, h)]
            if len(cells) < 14:
                continue
            yg = np.array([c[0] for c in cells])
            col = np.array([c[1] for c in cells])
            # 元の大きさのコマで、もう一度確かめて量を測る（場所がずれていれば、ここで外れる）
            hits = [x for x in head_find(yg, head_change(yg, col[:, 0], col[:, 1])) if abs(2 * a + x[0] - s) <= 2]
            if not hits:
                continue
            s1, offs = hits[0]
            f0, f1 = (2 * a + s1) // 2, (2 * a + s1 + len(offs) - 1) // 2
            if runs and f0 < runs[-1]["frame"] + runs[-1]["count"]:
                continue
            if enc is None:
                enc = subprocess.Popen([ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "yuv422p",
                                        "-video_size", f"{w}x{h}", "-framerate", fps, "-i", "pipe:0",
                                        "-c:v", "utvideo", "-pix_fmt", "yuv422p", "-an", "-f", "avi", tmp],
                                       stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOCONSOLE)
            for fr in range(f0, f1 + 1):
                arr = np.frombuffer(frames[fr - a], np.uint8).copy()
                y = arr[:size_y].reshape(h, w)
                for side in (0, 1):
                    i = 2 * fr + side - (2 * a + s1)
                    if 0 <= i < len(offs):
                        head_apply(y, side, offs[i], w, h)
                enc.stdin.write(arr.tobytes())
            runs.append({"frame": f0, "count": f1 - f0 + 1, "at": total, "field": 2 * a + s1,
                         "amount": round(float(offs[0].mean()), 1), "on": True})
            total += f1 - f0 + 1
        if enc is not None:
            enc.stdin.close()
            err = enc.stderr.read().decode(errors="replace").strip()
            if enc.wait() != 0:
                raise RuntimeError("直したコマの動画を書けませんでした：" + (err.splitlines()[-1] if err else "ffmpeg が失敗しました"))
            if avi_total_frames(tmp) != total:
                raise RuntimeError("直したコマの動画の、コマ数が合いませんでした")
            os.replace(tmp, out)
        data = {"format": 1, "source_size": os.path.getsize(path), "frames": int(nframes), "total": total, "use": False, "runs": runs}
        head_save(path, data)
        return data
    except BaseException:
        if enc is not None:
            try:
                enc.kill()
            except OSError:
                pass
            enc.wait()
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def head_save(path, data):
    js = head_paths(path)[1]
    with open(js + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(js + ".tmp", js)


def head_load(path):
    """出来ている一覧（無い・動画が別の中身・直したコマの動画が合わないときは None）"""
    out, js = head_paths(path)
    try:
        with open(js, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format") != 1 or d["source_size"] != os.path.getsize(path):
            return None
        if d["runs"] and avi_total_frames(out) != d["total"]:
            return None
        for r in d["runs"]:
            r["frame"], r["count"], r["at"] = int(r["frame"]), int(r["count"]), int(r["at"])
        return d
    except (OSError, ValueError, KeyError, TypeError):
        return None


def head_fix(path):
    """avs で差しかえるコマ：(直したコマの動画, [(開始コマ, コマ数, その動画の中の開始)], 全体のコマ数)。使わないときは None"""
    if not path or not os.path.exists(head_paths(path)[1]):
        return None
    d = head_load(path)
    if not d or not d.get("use"):
        return None
    runs = [(r["frame"], r["count"], r["at"]) for r in d["runs"] if r.get("on", True)]
    return (head_paths(path)[0], runs, int(d["frames"])) if runs else None


def head_lines(fix):
    """avs に入れる、差しかえの関数。1つずつ順につなぐと深くなるので、16 個ずつまとめる"""
    f, runs, nframes = fix
    parts, pos = [], 0
    for s, n, at in runs:
        if s > pos:
            parts.append(f"k.Trim({pos}, -{s - pos})")
        parts.append(f"v.Trim({at}, -{n})")
        pos = s + n
    if pos < nframes:
        parts.append(f"k.Trim({pos}, 0)")
    L = [f"# 場面の頭の明るさを直したコマに差しかえる（{len(runs)} か所。コマ数は同じ・音声は元のまま）",
         "function HeadFix(clip c) {", f'    v = AviSource("{f}", audio=false)', "    k = c.KillAudio()"]
    lv = 0
    while len(parts) > 1:
        names = []
        for i in range(0, len(parts), 16):
            names.append(f"p{lv}_{i // 16}")
            L.append(f"    {names[-1]} = " + " + ".join(parts[i:i + 16]))
        parts, lv = names, lv + 1
    return L + [f"    return c.HasAudio() ? AudioDub({parts[0]}, c) : {parts[0]}", "}", ""]


# ---------- 動画全体から、明るさの揺れを探す（v1.53.0。見るだけ・目安。設定・avs・動画には触らない）
FSCAN_W, FSCAN_H = 32, 24        # 1フィールドを、この大きさに縮めて見る（面で平均する）
FSCAN_JUMP = 0.02                # となりのフィールドとの明るさの比が、これ以上変わったら「飛び」
FSCAN_JOIN = 120                 # これ以内（フィールド数。約 2 秒）の飛びは、ひとまとめにする
FSCAN_MIN_JUMPS = 4              # ひとまとめの中の飛びが、これ以上
FSCAN_MIN_SIZE = 0.04            # いちばん大きい飛びが、これ以上（4%）
FSCAN_FLAT = 0.8                 # 画面のこの割合以上が、地の明るさの近くなら「地が 1色の場面」（ならせる見込み）
FSCAN_KW = 15                    # 見立て：前後このフィールド数の、まん中の絵と比べる（v1.60.0）
FSCAN_KHEAD = 8                  # 見立て：場面が変わってからこのフィールド数までは「場面の頭」
FSCAN_PAD = 45                   # 候補を「開始点〜終了点」に入れるとき、前後に足すコマ数（約 1.5 秒）


def flick_scan(ffmpeg, path, nframes, progress=None, stop=None):
    """動画を最初から最後まで読み、フィールドごとの明るさと、画面全体の明るさが一様に飛んだ所を調べる。
    戻り値：dict（mean = フィールドごとの明るさ・g = となりのフィールドとの明るさの比の対数・jump = 一様な飛びか・flat = 地が 1色の割合・
    cells = フィールドごとの粗い絵[12 × 16 区画]。見立て（flick_kinds）に使う）
    フィールドは「下・上」の順で読んでいる（録画の AVI には順の印が無く、ffmpeg は前からこの順で出していた。飛びの見つけ方は
    この順で実物に合っているので変えない。正しい順にすると、本物の揺れを見つけられなくなる）。cells だけは「上・下」の順に直してある"""
    n = FSCAN_W * FSCAN_H
    p = subprocess.Popen([ffmpeg, "-v", "error", "-i", path, "-an",
                          "-vf", f"setfield=bff,extractplanes=y,separatefields,scale={FSCAN_W}:{FSCAN_H}:flags=area",
                          "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOCONSOLE)
    means, gs, jumps, flats, cells = [], [], [], [], []
    prev, done, total = None, 0, max(1, nframes * 2)
    try:
        while True:
            if stop and stop():
                raise InterruptedError
            buf = p.stdout.read(n * 512)
            if not buf:
                break
            a = np.frombuffer(buf[:len(buf) // n * n], np.uint8).reshape(-1, n).astype(np.float32)
            if not len(a):
                break
            b = a if prev is None else np.concatenate([prev[None], a])
            med = np.median(a, axis=1, keepdims=True)
            flats.extend(((np.abs(a - med) < 0.12 * np.maximum(med - 16.0, 0.0) + 3.0).mean(1)).tolist())
            means.extend(a.mean(1).tolist())
            cells.append((a.reshape(-1, FSCAN_H // 2, 2, FSCAN_W // 2, 2).mean((2, 4)) + 0.5).astype(np.uint8))
            x, y = b[:-1], b[1:]
            ok = (x > 40) & (y > 28)
            lr = np.where(ok, np.log(np.maximum(y - 16.0, 1.0) / np.maximum(x - 16.0, 1.0)), np.nan)
            enough = ok.sum(1) >= n * 0.25
            g = np.zeros(len(lr), np.float32)
            sp = np.full(len(lr), 9.0, np.float32)
            if enough.any():
                q = np.nanpercentile(lr[enough], [25, 50, 75], axis=1)
                g[enough], sp[enough] = q[1], q[2] - q[0]
            j = (np.abs(g) > FSCAN_JUMP) & (sp < 0.4 * np.abs(g) + 0.006)
            if prev is None:                 # 最初のフィールドには、比べる相手が無い
                gs.append(0.0); jumps.append(False)
            gs.extend(g.tolist()); jumps.extend(j.tolist())
            prev = a[-1]
            done += len(a)
            if progress:
                progress(min(1.0, done / total))
    finally:
        try:
            p.stdout.close()
            p.kill()
        except OSError:
            pass
        p.wait()
    if not means:
        raise RuntimeError("動画を読めませんでした")
    cells = np.concatenate(cells)
    m = len(cells) // 2 * 2
    cells[:m] = cells[:m].reshape(-1, 2, *cells.shape[1:])[:, ::-1].reshape(cells[:m].shape)
    return {"cells": cells, "mean": np.array(means, np.float32), "g": np.array(gs, np.float32),
            "jump": np.array(jumps, bool), "flat": np.array(flats, np.float32),
            "read": len(means) // 2, "expect": int(nframes)}


def scan_short_text(scan, fps=30000 / 1001):
    """動画全体を読んだとき、途中から読めなかったら、その知らせの文（読めていれば ""）。v1.70.0"""
    got, want = scan.get("read"), scan.get("expect")
    if got is None or not want or got >= want - 5:
        return ""
    return (f"【注意】この動画は、{got:,} コマ目（{fmt_clock(got / fps)}）から先が読めませんでした（全部で {want:,} コマ・{fmt_clock(want / fps)} のはず）。"
            "ファイルがこわれているか、途中までしか書かれていないようです。候補は、読めた所までのものです。")


def flick_candidates(scan):
    """調べた結果から、明るさの揺れの候補を出す：[(開始のコマ, 終了のコマ, 飛びの数, いちばん大きい飛び, 地が 1色の場面か)]。
    「揺れ」＝ 画面全体の明るさが、絵はそのままで、短い間に何度も上がったり下がったりする所（上がるだけ・下がるだけのフェードは入れない）"""
    g, flat = scan["g"], scan["flat"]
    idx = np.nonzero(scan["jump"])[0]
    groups = []
    for i in idx.tolist():
        if groups and i - groups[-1][-1] <= FSCAN_JOIN:
            groups[-1].append(i)
        else:
            groups.append([i])
    out = []
    for grp in groups:
        v = g[grp]
        if len(grp) < FSCAN_MIN_JUMPS or not ((v < 0).any() and (v > 0).any()):
            continue
        size = float(np.exp(np.abs(v).max()) - 1.0)
        if size < FSCAN_MIN_SIZE:
            continue
        f = float(flat[grp[0]:grp[-1] + 1].mean())
        out.append((grp[0] // 2, grp[-1] // 2, len(grp), size, f >= FSCAN_FLAT))
    return out


def _fscan_fit(x, y):
    """フィールドごとに y ≒ a·x + b（動いた区画に引っぱられない合わせ方）。戻り値：(a, b, 合った割合)"""
    w = np.ones_like(x)
    for _ in range(4):
        t = w.sum(1, keepdims=True) + 1e-6
        mx, my = (w * x).sum(1, keepdims=True) / t, (w * y).sum(1, keepdims=True) / t
        vx, cv = (w * (x - mx) ** 2).sum(1, keepdims=True) / t, (w * (x - mx) * (y - my)).sum(1, keepdims=True) / t
        a = np.where(vx > 25.0, cv / np.maximum(vx, 1e-6), 1.0)
        b = my - a * mx
        d = np.abs(y - a * x - b)
        sc = np.minimum(1.4826 * np.median(d, axis=1, keepdims=True) + 0.5, 2.0)
        w = 1.0 / (1.0 + (d / (2.5 * sc)) ** 2) ** 2
    return a[:, 0], b[:, 0], (d < 4.0).mean(1)


def _fscan_drift(y):
    """粗い絵[フィールド × 区画] → (同じ場面の前後の絵より、全体が何 % 明るいか, 合った割合, 場面が変わってからのフィールド数)"""
    n = len(y)
    cut = np.zeros(n, bool)
    if n > 2:                            # 同じ側のフィールドどうしで、全体の足し算でも掛け算でも説明できない変わり方 ＝ 絵が変わった
        p, q = y[:-2], y[2:]
        d = q - p
        r1 = (np.abs(d - np.median(d, axis=1, keepdims=True)) > 6.0).mean(1)
        k = np.median((q - 16.0) / np.maximum(p - 16.0, 4.0), axis=1, keepdims=True)
        r2 = (np.abs(q - 16.0 - k * (p - 16.0)) > 6.0).mean(1)
        cut[2:] = np.minimum(r1, r2) > 0.4
    edges = [0] + [i for i in range(2, n) if cut[i] and not cut[i - 1]] + [n]
    dv, fit, age = np.zeros(n), np.zeros(n), np.full(n, 9999)
    for j, (s0, s1) in enumerate(zip(edges[:-1], edges[1:])):
        if j:
            age[s0:s1] = np.arange(s1 - s0)
        if s1 - s0 < 8:
            continue
        ref = np.stack([np.median(y[max(s0, i - FSCAN_KW):min(s1, i + FSCAN_KW + 1)], axis=0) for i in range(s0, s1)])
        a, b, fit[s0:s1] = _fscan_fit(ref, y[s0:s1])
        mu = np.median(ref, axis=1)
        dv[s0:s1] = (a * mu + b - mu) / np.maximum(mu - 16.0, 20.0) * 100.0
    return dv, fit, age


def flick_kinds(scan, cands):
    """候補ごとの見立て（v1.60.0。目安）：[(種類, いちばん大きいずれ %, ずれたフィールドの数)]。
    flick ＝ 同じ場面の中で、絵はそのまま明るさだけがずれた・head ＝ 場面が変わった直後だけ・
    other ＝ どちらでもない（場面の切りかわり・動き・光の演出らしい）"""
    cells, out = scan["cells"], []
    y = cells.reshape(len(cells), -1)
    for c in cands:
        lo, hi = max(0, 2 * c[0] - 60), min(len(y), 2 * c[1] + 62)
        dv, fit, age = _fscan_drift(y[lo:hi].astype(np.float32))
        k = np.zeros(hi - lo, bool)
        k[max(0, 2 * c[0] - 4 - lo):2 * c[1] + 8 - lo] = True
        k &= (np.abs(dv) >= 3.0) & (fit >= 0.8)
        kind, size, cnt = "other", 0.0, 0
        for name, sel in (("flick", k & (age > FSCAN_KHEAD)), ("head", k)):
            if sel.sum() >= 2 and np.abs(dv[sel]).max() >= 4.0:
                kind, size, cnt = name, float(np.abs(dv[sel]).max()), int(sel.sum())
                break
        out.append((kind, size, cnt))
    return out


# ---------- ならした所の見本を書き出す（v1.59.0。見つけ方・直し方を良くするための材料。動画・設定・avs は変えない）
SAMPLE_BH, SAMPLE_BW = 8, 16     # 1区画の大きさ（フィールドの行 × 横の画素）。絵は粗い区画の明るさと色だけを入れる


def sample_path(path):
    return os.path.splitext(path)[0] + ".揺れの見本.zip"


def sample_found(ranges, cands):
    """ならした範囲ごとに、「動画全体から探す」の候補に入っていたか"""
    return [any(c[0] <= e and s <= c[1] for c in cands) for s, e in ranges]


def _sample_cells(buf, w, h, color=True):
    """1コマ（yuv422p）→ 上・下のフィールドの、区画ごとの明るさ（と色）。値は 0〜255 のまま"""
    a = np.frombuffer(buf, np.uint8)
    y, uv = a[:w * h].reshape(h, w), a[w * h:].reshape(2, h, w // 2)
    nr, nc = h // 2 // SAMPLE_BH, w // SAMPLE_BW
    ys, cs = [], []
    for k in (0, 1):
        f = y[k::2][:nr * SAMPLE_BH, :nc * SAMPLE_BW].reshape(nr, SAMPLE_BH, nc, SAMPLE_BW).mean((1, 3), dtype=np.float32)
        ys.append((f + 0.5).astype(np.uint8))
        if color:
            c = uv[:, k::2][:, :nr * SAMPLE_BH, :nc * SAMPLE_BW // 2]
            c = c.reshape(2, nr, SAMPLE_BH, nc, SAMPLE_BW // 2).mean((2, 4), dtype=np.float32)
            cs.append((c + 0.5).astype(np.uint8))
    return ys, cs


def flick_sample(ffmpeg, path, ranges, nframes, w, h, fps, scan, cands, progress=None, stop=None):
    """ならした範囲（前後 FLICK_MARGIN コマも）の区画ごとの明るさ・色と、直したあとの明るさ、動画全体の調べた結果を
    1つのファイル（numpy の .npz と同じ形の zip）に書く。動画の名前と、細かい絵は入れない。戻り値：(ファイル, 大きさ)"""
    out = sample_path(path)
    tmp = f"{out}.{os.getpid()}.part"
    found = sample_found(ranges, cands)
    head = head_load(path)
    meta = {"format": 1, "app": APP_VERSION, "frames": int(nframes), "size": [w, h], "fps": fps,
            "block": [SAMPLE_BH, SAMPLE_BW], "ranges": [],
            "candidates": [[int(a), int(b), int(n), round(float(z), 4), bool(f)] for a, b, n, z, f in cands],
            "kinds": [[k, round(z, 1), n] for k, z, n in flick_kinds(scan, cands)],
            "heads": [[r["frame"], r["count"], r["amount"], bool(r.get("on", True))] for r in head["runs"]] if head else None,
            "heads_used": bool(head and head.get("use"))}
    data = {"mean": np.round(scan["mean"] * 16).astype(np.uint16), "g": scan["g"].astype(np.float16),
            "jump": scan["jump"], "flat": np.round(scan["flat"] * 255).astype(np.uint8)}
    for i, c in enumerate(cands):        # 候補すべての、粗い絵（12 × 16 区画。前後 1 秒も）：ならさなかった候補も調べられるように（v1.60.0）
        data[f"k{i}"] = scan["cells"][max(0, 2 * c[0] - 60):2 * c[1] + 62]
    try:
        for i, (s, e) in enumerate(ranges):
            if progress:
                progress(i / len(ranges))
            a0, a1 = max(0, s - FLICK_MARGIN), min(nframes - 1, e + FLICK_MARGIN)
            Y, C, Z = [], [], []
            for lst, col, f, first, count in ((Y, C, path, a0, a1 - a0 + 1), (Z, None, flick_path(path, s, e), 0, e - s + 1)):
                n = 0
                for buf in _flick_frames(ffmpeg, f, first, count, w, h, fps):
                    if stop and stop():
                        raise InterruptedError
                    ys, cs = _sample_cells(buf, w, h, col is not None)
                    lst.extend(ys)
                    if col is not None:
                        col.extend(cs)
                    n += 1
                if n != count:
                    raise RuntimeError(f"{fmt_tc(s, nframes_fps(fps))} の範囲を、最後まで読めませんでした")
            data[f"y{i}"], data[f"c{i}"], data[f"z{i}"] = np.array(Y), np.array(C), np.array(Z)
            meta["ranges"].append({"start": int(s), "end": int(e), "first": int(a0), "found": bool(found[i])})
        data["meta"] = np.frombuffer(json.dumps(meta).encode("utf-8"), np.uint8)
        with open(tmp, "wb") as f:
            np.savez_compressed(f, **data)
        os.replace(tmp, out)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return out, os.path.getsize(out)


def nframes_fps(fps):
    """"30000/1001" → 29.97…"""
    a, b = (str(fps).split("/") + ["1"])[:2]
    return float(a) / float(b)


def load_sync_curve(path, nframes=0):
    """動画の横の録画の記録から、ずれの変わり方を読む。戻り値：(ずれの変わり方, fps, 使えない理由)。使えるときの理由は空文字"""
    fps = 30000 / 1001
    try:
        with open(os.path.splitext(path)[0] + SYNC_SUFFIX, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return [], fps, "この動画の横に、録画の記録（.録画の記録.json）がありません"
    curve = data.get("audio_sync_curve") if isinstance(data, dict) else None
    if not isinstance(curve, list) or not data.get("audio_untouched"):
        return [], fps, "この録画の記録には、ずれの変わり方が入っていません（v1.15.2 より前の録画）"
    frames = data.get("file_frames")
    if nframes and isinstance(frames, int) and frames != nframes:
        return [], fps, f"録画の記録と、動画のコマ数が合いません（記録 {frames:,}・動画 {nframes:,}）。別の動画の記録かもしれません"
    try:
        fps = float(Fraction(str(data.get("fps") or "30000/1001")))
    except (ValueError, ZeroDivisionError):
        pass
    return curve, fps, ""


def load_full_rows(path):
    """フルで録った動画（録画の記録の size が 720x484 など、720x480 より行が多い）なら、その行の数を返す。ほかは 0。
    たつさんの決定（2026-12-20）：フルで録ったときだけ、切り出さずに全部の行を出す（1440x1056 → 1440x1064）。
    今までどおり・1行下・記録の無い動画は、今までと同じ（avs もコマンドも 1文字も変えない）"""
    try:
        with open(os.path.splitext(path)[0] + SYNC_SUFFIX, encoding="utf-8") as f:
            m = re.match(r"720x(\d+)$", str(json.load(f).get("size", "")))
        h = int(m.group(1)) if m else 0
        if 480 < h <= 600 and h % 4 == 0:
            return h
    except (OSError, ValueError, AttributeError):
        pass
    return 0


def full_height(h, rows):
    """フルで録った動画の、出力の縦幅。画素の形は同じなので、行が増えた分だけ縦に長くする（1056 → 1064。偶数に切り捨て）"""
    return int(h) * rows // 480 // 2 * 2 if rows else int(h)


def load_sync_plan(path, nframes=0):
    """動画の横の録画の記録から、調整の一覧を作る。戻り値：(一覧, fps, 使えない理由)。使えるときの理由は空文字"""
    curve, fps, why = load_sync_curve(path, nframes)
    if why:
        return [], fps, why
    return sync_plan_from_curve(curve, fps, nframes), fps, ""


# ---- 速さを合わせる（v1.31.0 から）：コマを抜かず・足さず、映像の「速さの表示」だけを、実際に測った値にする
# 機器の中で、映像と音声は別々の時計で進む。1コマあたりの音声は、きっちり 1601.6 個ではない（実機で 1601.592 個）。
# 映像を「毎秒 29.97003 コマ」ではなく、測った速さ（たとえば 29.97015）として扱えば、コマも音声も変えずに合う。
SYNC_MODE_RATE = "速さを合わせる（コマはそのまま）"
SYNC_MODES = ["コマを抜く・足す", SYNC_MODE_RATE]
SYNC_RATE_MIN_SEC = 60.0      # これより短い録画では、速さを決めない（測った値が当てにならない）
SYNC_RATE_RESID = 0.5         # 速さを合わせたあとに残るずれが、このコマ数を超える録画には使わない（ずれが一定の速さで増えていない）


def sync_rate_from_curve(curve):
    """ずれの変わり方 [(時刻, ずれの秒数)…] から、ずれが増える速さ（1 秒あたりの秒数）と、合わせたあとに残るずれの最大（秒）を出す。
    戻り値：(速さ, 残るずれ, 録画の長さ)。点が足りなければ (0, 0, 0)"""
    pts = []
    for item in curve or []:
        try:
            pts.append((float(item[0]), float(item[1])))
        except (TypeError, ValueError, IndexError):
            continue
    if len(pts) < 2:
        return 0.0, 0.0, 0.0
    n = len(pts)
    mt, my = sum(t for t, _ in pts) / n, sum(y for _, y in pts) / n
    var = sum((t - mt) ** 2 for t, _ in pts)
    span = max(t for t, _ in pts) - min(t for t, _ in pts)
    if var <= 0 or span <= 0:
        return 0.0, 0.0, 0.0
    rate = sum((t - mt) * (y - my) for t, y in pts) / var
    return rate, max(abs(y - rate * t) for t, y in pts), span


def load_sync_rate(path, nframes=0):
    """動画の横の録画の記録から、映像の速さの直し方を決める。戻り値：(速さ, 残るずれの秒数, fps, 使えない理由)"""
    curve, fps, why = load_sync_curve(path, nframes)
    if why:
        return 0.0, 0.0, fps, why
    rate, resid, span = sync_rate_from_curve(curve)
    if span < SYNC_RATE_MIN_SEC:
        return 0.0, 0.0, fps, "録画が短いので、速さを決められません（1 分より長い録画で使えます）"
    if resid * fps > SYNC_RATE_RESID:
        return 0.0, resid, fps, (f"この録画は、ずれが一定の速さで増えていません（速さを合わせても、最大 {resid * 1000:.0f} ミリ秒 残ります）。"
                                 "純正ドライバの録画に多い形です。「コマを抜く・足す」のほうを使ってください")
    return rate, resid, fps, ""


def sync_rate_num(rate, num=30000):
    """速さの表示の分子（分母は 1001000）。AviSynth の中の式と同じ計算"""
    return num * 1000 + int(math.floor(num * (rate * 1000) + 0.5))


def sync_rate_expr(rate, clip=""):
    """avs に入れる式：今の速さの表示を、(1 + rate) 倍にする。コマも音声も変えない"""
    p = clip + "." if clip else ""
    return (f"AssumeFPS({p}FrameRateNumerator() * 1000 + Round({p}FrameRateNumerator() * {rate * 1000:.6f}), "
            f"{p}FrameRateDenominator() * 1000)")


def sync_rate_summary(rate, resid, fps):
    """速さの直し方を、人が読める1行にする"""
    if not sync_rate_num(rate) - 30000000:
        return "調整なし（ずれは、ほとんど増えていません）"
    return (f"映像の速さの表示を 毎秒 {fps:.5f} → {fps * (1 + rate):.5f} コマにします"
            f"（1 時間で {rate * 3600 * 1000:+.1f} ミリ秒ぶん）。コマも音声も変えません。合わせたあとに残るずれ：最大 {resid * 1000:.1f} ミリ秒")


def sync_map(frame, plan):
    """取り込んだままのコマ番号 → 調整したあとのコマ番号"""
    return frame + sum(d for f, d in plan if f < frame)


def sync_summary(plan, fps):
    """調整の内容を、人が読める1行にする"""
    if not plan:
        return "調整なし（ずれは 1 コマ未満）"
    cut, add = sum(1 for _, d in plan if d < 0), sum(1 for _, d in plan if d > 0)
    head = "・".join(x for x in (f"{cut} コマ抜く" if cut else "", f"{add} コマ足す" if add else "") if x)
    pos = "、".join(f"{fmt_clock(f / fps)}（{'抜く' if d < 0 else '足す'}）" for f, d in plan[:12])
    return f"{head}：{pos}" + (f" ほか {len(plan) - 12} か所" if len(plan) > 12 else "")


def sync_lines(plan, fps, prefix=""):
    """avs に入れる行。コマ番号が変わらないように、後ろのコマから順に行う。prefix は「src = src.」のような前置き"""
    cut, add = sum(1 for _, d in plan if d < 0), sum(1 for _, d in plan if d > 0)
    L = ["", f"# 映像を音声に合わせる（録画の記録から。音声は変えない）：{cut} コマ抜く・{add} コマ足す",
         "# コマ番号は、取り込んだままの番号（後ろのコマから順に行う）"]
    for f, d in sorted(plan, reverse=True):
        L.append(f"{prefix}{'DeleteFrame' if d < 0 else 'DuplicateFrame'}({f})".ljust(len(prefix) + 24)
                 + f"# {fmt_clock(f / fps)}")
    return L + [""]


def kept_frames(cuts, nframes):
    cuts = normalize_cuts(cuts or [])
    if not cuts:
        return nframes
    return sum(e - s + 1 for s, e, _ in cuts)


# ---------------------------------------------------------------- avs生成
def parse_color(o):
    """明るさ補正・色相彩度の設定を数値にして返す（プレビューとavs生成で共通）"""
    c = {}
    if o["levels"]:
        il = float(_num(o["in_low"], "入力 黒"))
        g = float(_num(o["gamma"], "ガンマ"))
        ih = float(_num(o["in_high"], "入力 白"))
        ol = float(_num(o["out_low"], "出力 黒"))
        oh = float(_num(o["out_high"], "出力 白"))
        if ih <= il:
            raise ValueError("「入力 白」は「入力 黒」より大きくしてください")
        if g <= 0:
            raise ValueError("「ガンマ」は0より大きくしてください")
        c["levels"] = (il, g, ih, ol, oh)
    if o["tweak"]:
        hue = float(_num(o["hue"], "色相"))
        sat = float(_num(o["sat"], "彩度"))
        if not -180 <= hue <= 180:
            raise ValueError("「色相」は -180 〜 180 の間で入れてください")
        if sat < 0:
            raise ValueError("「彩度」は0以上にしてください")
        c["tweak"] = (hue, sat)
    if o.get("cast"):
        by = float(_num(o.get("cast_by", "0"), "色かぶり（青↔黄）"))
        gm = float(_num(o.get("cast_gm", "0"), "色かぶり（緑↔マゼンタ）"))
        if not (-100 <= by <= 100 and -100 <= gm <= 100):
            raise ValueError("「色かぶり補正」は -100 〜 100 の間で入れてください")
        if by != 0 or gm != 0:
            c["cast"] = cast_gains(by, gm)
    return c


def cast_gains(by, gm):
    """色かぶり補正の2つの値を、赤・緑・青それぞれの倍率にする（プレビューとavsで同じ値を使う）。
    by：＋で黄色寄り（赤と緑を上げて青を下げる）／－で青寄り。 gm：＋でマゼンタ寄り（緑を下げる）／－で緑寄り。
    灰色の明るさ（BT.601 の輝度）が変わらないように、3つの倍率をそろえて割る"""
    t = by / 100.0 * CAST_STRENGTH
    m = gm / 100.0 * CAST_STRENGTH
    r = math.exp(t / 3 + m / 3)
    g = math.exp(t / 3 - 2 * m / 3)
    b = math.exp(-2 * t / 3 + m / 3)
    k = 1.0 / (0.299 * r + 0.587 * g + 0.114 * b)
    return tuple(round(x * k, 4) for x in (r, g, b))     # avs に書く桁数（小数4桁）にそろえる


WHITE_DARK = 40.0          # 白・グレーの見本：これより暗い所は、ノイズで色が安定しないので使わない（表示の明るさ 0〜255）
WHITE_CLIPPED = 254.0      # 元の絵でこれ以上の色がある所は、白飛びで色かぶりが隠れているので使わない
WHITE_TINT = 0.30          # 色の差がこれより大きい所は、白やグレーではなさそうなので使わない
WHITE_UNEVEN = 14.0        # 明るさのばらつきがこれより大きい所は、模様や輪郭にかかっているので使わない
WHITE_SPREAD = 15          # 見本（場面）どうしで、提案の値がこれより離れていたら「そろっていない」とする
CAST_BIG = 25              # 色かぶり補正の提案がこれ以上なら、使う前に確かめてもらう
CAST_SMALL = 4             # 自動の判定：これ以下なら「色かぶりは見当たらない」
HUE_BIG = 15               # 色相の提案がこれ以上なら、使う前に確かめてもらう
WHITE_AUTO_TINT = 0.15     # 自動で探すとき：色の差がこれ以下の所だけを「白っぽい所」とする（手で選ぶときより厳しい）
WHITE_AUTO_LUMA = 150.0    # 自動で探すとき：これより明るい所だけ
WHITE_AUTO_FLAT = 6.0      # 自動で探すとき：明るさのばらつきがこれ以下の、平らな所だけ
WHITE_AUTO_BAND = 25.0     # 自動で探すとき：その場面でいちばん明るい白っぽい所から、この幅までを使う
WHITE_AUTO_MIN = 6         # 自動で探すとき：これより少ないマス数しかなければ、その場面は使わない


def patch_block(raw, xr, yr):
    """画像の (xr, yr)（0〜1の位置）のまわりの小さな範囲の画素（patch_mean と同じ範囲）"""
    a = np.asarray(raw)
    h, w = a.shape[:2]
    r = max(3, w // 120)
    cx, cy = int(xr * w), int(yr * h)
    return a[max(0, cy - r):cy + r + 1, max(0, cx - r):cx + r + 1]


def white_sample(raw, xr, yr, o):
    """白・グレーの見本1点を調べる。(色かぶり補正を掛ける直前の色 RGB, 使えない理由 or None)
    色は、今の明るさ補正・色相彩度を掛けたあと（色かぶり補正の前）の値。色かぶり補正はここに掛かるので、
    今入っている色かぶり補正の値には左右されない"""
    block = patch_block(raw, xr, yr)
    pre, _, _ = simulate_stages(block, dict(o, cast=False))
    # 上は切り捨てない：明るさ補正で上限に届くだけの白は、色の比がそのまま残っているので使える
    pre = np.maximum(pre, 0).reshape(-1, 3)
    mean = pre.mean(axis=0)
    luma = 0.299 * mean[0] + 0.587 * mean[1] + 0.114 * mean[2]
    lumas = pre @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    reason = None
    if (block.reshape(-1, 3).max(axis=1) >= WHITE_CLIPPED).mean() > 0.1:     # 元の絵で、本当に上限に張り付いている所だけ
        reason = "明るすぎ（白飛び）"
    elif luma < WHITE_DARK:
        reason = "暗すぎ"
    elif float(lumas.std()) > WHITE_UNEVEN:
        reason = "模様や輪郭にかかっている"
    elif (mean.max() - mean.min()) / max(mean.max(), 1.0) > WHITE_TINT:
        reason = "色が濃い（白やグレーではなさそう）"
    return mean, reason


def cast_value(color):
    """白・グレーの見本1点の色から、それが無彩色になる色かぶり補正の値 (青↔黄, 緑↔マゼンタ)。丸める前の小数"""
    r, g, b = (max(float(x), 1.0) for x in color)
    return math.log(b / r) / CAST_STRENGTH * 100, math.log(g / r) / CAST_STRENGTH * 100


def cast_spread(values):
    """提案の値 [(青↔黄, 緑↔マゼンタ), …] のばらつき（いちばん離れた2つの差。2軸の大きいほう）"""
    if len(values) < 2:
        return 0.0
    return max(max(v[i] for v in values) - min(v[i] for v in values) for i in (0, 1))


def auto_white(raw, o):
    """1場面から、白っぽい所（明るくて、平らで、色の薄い所）を自動で探す。
    (色かぶり補正を掛ける直前の代表の色 RGB, [画面に印を付ける位置 (xr, yr), …])。見つからなければ None
    その場面でいちばん明るい白っぽい所の近くだけを使う（暗い灰色より、明るい白のほうが当てになるため）"""
    a = np.asarray(raw)
    h, w = a.shape[:2]
    y0, y1, x0, x1 = judge_area(h, w)
    bs = 2 * max(3, w // 120) + 1
    hb, wb = (y1 - y0) // bs, (x1 - x0) // bs
    if hb < 1 or wb < 1:
        return None
    src = a[y0:y0 + hb * bs, x0:x0 + wb * bs]
    pre = np.maximum(simulate_stages(src, dict(o, cast=False))[0], 0)
    cells = lambda v: v.reshape(hb, bs, wb, bs, 3).transpose(0, 2, 1, 3, 4).reshape(hb, wb, bs * bs, 3)
    S, P = cells(src.astype(np.float32)), cells(pre)
    clipped = (S.max(axis=-1) >= WHITE_CLIPPED).mean(axis=-1)
    mean = P.mean(axis=2)
    lum = P @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    l_mean, l_std = lum.mean(axis=-1), lum.std(axis=-1)
    tint = (mean.max(axis=-1) - mean.min(axis=-1)) / np.maximum(mean.max(axis=-1), 1.0)
    ok = (clipped <= 0.1) & (l_mean >= WHITE_AUTO_LUMA) & (l_std <= WHITE_AUTO_FLAT) & (tint <= WHITE_AUTO_TINT)
    if int(ok.sum()) < WHITE_AUTO_MIN:
        return None
    use = ok & (l_mean >= float(l_mean[ok].max()) - WHITE_AUTO_BAND)
    if int(use.sum()) < WHITE_AUTO_MIN:
        return None
    m = np.maximum(mean[use], 1.0)
    t = float(np.median(np.log(m[:, 2] / m[:, 0])))
    g = float(np.median(np.log(m[:, 1] / m[:, 0])))
    level = float(np.median(m[:, 0]))
    color = np.array([level, level * math.exp(g), level * math.exp(t)], dtype=np.float32)
    marks = []
    ys, xs = np.nonzero(use)
    for i in np.argsort(-l_mean[use]):                       # 明るい順に、離れた所を3つまで
        by_, bx_ = int(ys[i]), int(xs[i])
        if all(abs(by_ - py) + abs(bx_ - px) >= 6 for py, px in marks):
            marks.append((by_, bx_))
            if len(marks) >= 3:
                break
    points = [((x0 + (bx_ + 0.5) * bs) / w, (y0 + (by_ + 0.5) * bs) / h) for by_, bx_ in marks]
    return color, points


def suggest_cast(colors):
    """白・グレーの見本の色（色かぶり補正を掛ける直前の RGB のリスト）から、
    それが無彩色になる色かぶり補正の値 (青↔黄, 緑↔マゼンタ) を出す。複数の点は、点ごとに出した値の平均"""
    ts, ms = [], []
    for r, g, b in colors:
        r, g, b = max(r, 1.0), max(g, 1.0), max(b, 1.0)
        ts.append(math.log(b / r))        # 青が赤より強いほど ＋（黄のほうへ）
        ms.append(math.log(g / r))        # 緑が赤より強いほど ＋（マゼンタのほうへ）
    to_val = lambda x: int(round(max(-100.0, min(100.0, x / CAST_STRENGTH * 100))))
    return to_val(sum(ts) / len(ts)), to_val(sum(ms) / len(ms))


def fmt_signed(v):
    """色かぶり補正の値の表示（+20 / -10 / 0）"""
    return f"{v:+d}" if v else "0"


def cast_tint(colors, gains):
    """見本に倍率を掛けたあとの、色のかたより（%）。0 なら完全な無彩色。見本の平均"""
    out = []
    for c in colors:
        v = np.maximum(np.asarray(c, dtype=float) * np.asarray(gains, dtype=float), 0)
        out.append((v.max() - v.min()) / max(v.mean(), 1.0) * 100)
    return float(np.mean(out))


def cast_active(s):
    """色かぶり補正が、実際に何かを変える設定になっているか"""
    try:
        return bool(s.get("cast")) and (float(s.get("cast_by", 0)) != 0 or float(s.get("cast_gm", 0)) != 0)
    except (TypeError, ValueError):
        return bool(s.get("cast"))


def build_script(path, o, cuts=None, nframes=0):
    """動画パスと設定dictから avs の文字列を作る"""
    L = []
    segs = normalize_cuts(cuts or [])
    if segs:
        flags = {f for _, _, f in segs}
    else:
        flags = {bool(o.get("anime24"))}
    mixed = len(flags) == 2            # 24pにする区間としない区間が混ざっている
    all24 = flags == {True}
    # NVIDIA を使わないインターレース解除（QTGMC。v1.41.0 から）も、AviSynth+ 3.7.5 の側で動かす。
    # 選んでいないとき（初期値の KFMDeint）は cpu が False で、avs は今までと 1文字も変わらない
    cpu = cpu_deint(o) and not (all24 or mixed)
    any24 = all24 or mixed or cpu      # AviSynth+ 3.7.5 で処理する

    plug = (o.get("plug24") or "").strip()
    if any24:
        # 24p化（と、QTGMC でのインターレース解除）は AviSynth+ 3.7.5 側で動かす。元のavsと同じく、標準のプラグインは読み込まない
        L.append("ClearAutoloadDirs()")
        if plug:
            L.append(f'AddAutoloadDir("{plug}")')
        L.append("")
    elif o["deint"]:
        L.append("SetMemoryMax(2048, type=DEV_TYPE_CUDA)")
    L.append(f'srcfile="{path}"')

    src = o["source"]
    if src.startswith("自動"):
        src = "AviSource" if os.path.splitext(path)[1].lower() == ".avi" else "LWLibavVideoSource"

    # 明るさの揺れをならした範囲（v1.52.0。直した動画が出来ている範囲だけ。無ければ fixes は空で、avs は今までと 1文字も変わらない）
    fixes = [(int(a_), int(b_), str(f_)) for a_, b_, f_ in (o.get("_flick") or [])] if src == "AviSource" else []
    if fixes:
        L += [""] + flick_lines(fixes)
    # 場面の頭の明るさを直したコマ（v1.58.0。使うと決めた動画だけ。無ければ avs は今までと 1文字も変わらない）。
    # ならした範囲と重なる所は、あとに書く FlickFix（ならした動画）が勝つ
    head = o.get("_head") if src == "AviSource" else None
    if head:
        L += [""] + head_lines(head)
    fix_chain = (".HeadFix()" if head else "") + "".join(f'.FlickFix("{f_}", {a_}, {b_})' for a_, b_, f_ in fixes)

    # フルで録った動画（720x484）だけ、リサイズの縦幅を、行が増えた分だけ大きくする。ほかの動画では rows は 0 で、avs は変わらない
    rows = load_full_rows(path)

    # 映像を音声に合わせる（オンで、録画の記録があるときだけ。無ければ sync は空で、avs は今までと1文字も変わらない）
    sync, sync_fps, rate = [], 30000 / 1001, 0.0
    if o.get("av_sync"):
        if str(o.get("av_sync_mode", "")).startswith("速さ"):
            # 速さを合わせる：コマを抜かず・足さず、速さの表示だけを直す（使えない録画では rate は 0 で、avs は今までと変わらない）
            rate, _, _, why_rate = load_sync_rate(path, nframes)
            if why_rate or sync_rate_num(rate) == 30000000:
                rate = 0.0
        else:
            sync, sync_fps, _ = load_sync_plan(path, nframes)
    rate_note = "# 映像を音声に合わせる（速さの表示だけを、録画の記録で測った値にする。コマも音声も変えない）"

    # SRestoreのあとに AssumeFPS で正確に 24000/1001 にそろえる（長い動画での音ズレ防止）
    qtgmc = ["QTGMC(Preset=\"Slower\", TR2=3)", "SRestore(frate=24000.0/1001)",
             "AssumeFPS(24000, 1001)"]
    kfm = ['KFMDeint(mode=1, preset="Slower", nr=true, cuda=true)']

    if mixed:
        # 24p化する区間としない区間を、1本のavsの中でつなぐ（QTGMCで59.94pにしてから区間ごとに切り出す）。
        # 24p化する区間は、SRestoreで24pにしたあと、59.94pに戻して（コマの複製）つなぐ。
        L += ["", "# アニメ部分：24pに間引いてから59.94に戻す",
              "function Anime24(clip c) {",
              ("    v = c.AssumeFPS(60000, 1001)." if rate else "    v = c.")
              + "SRestore(frate=24000.0/1001).AssumeFPS(24000, 1001)"
              ".RequestLinear(rlim=100, clim=100).ChangeFPS(60000, 1001)" + (".AssumeFPS(c)" if rate else ""),
              # 24p にして戻すと、コマ数が元の区間と 1コマ違うことがある。そのままつなぐと、AviSynth が音声の終わりに
              # 無音を足したり、音声を切ったりする（v1.31.0 まで）。コマ数を元の区間にそろえ、音声は切り出したままを使う
              "    # コマ数を、切り出した区間と同じにそろえる（違うままつなぐと、音声に無音が足されたり、音声が切られたりする）",
              "    n = c.FrameCount()",
              "    m = v.FrameCount()",
              "    v = (m > n) ? v.Trim(0, -n) : (m < n) ? v.Loop(n - m + 1, m - 1, m - 1) : v",
              "    return AudioDub(v, c)      # 音声は、切り出したままのものを使う（変えない）",
              "}", "",
              f"src = {src}(srcfile){fix_chain}.ConvertToYV12(interlaced=true).Assume{o['field']}()"]
        if sync:
            L += sync_lines(sync, sync_fps, "src = src.")[:-1]
        L += ['bob = src.QTGMC(Preset="Slower", TR2=3)       # 2倍のコマ数（59.94p）になる']
        if rate:
            L += ["", rate_note, "# 区間を切る前に直す（音声を、正しい位置で切るため）", "bob = bob." + sync_rate_expr(rate, "bob")]
        L += [
              "", "# 残す区間（カット編集）。コマ番号は、取り込んだままのコマ数の2倍で切る"
              + ("（音声に合わせて抜いた・足した分は、読みかえてある）" if sync else ""),
              ]
        names = []
        for i, (s_, e_, f) in enumerate(segs, 1):
            if nframes and e_ >= nframes - 1:
                t = f"bob.Trim({2 * sync_map(s_, sync)}, 0)"
            else:
                t = f"bob.Trim({2 * sync_map(s_, sync)}, {2 * sync_map(e_, sync) + 1})"
            L.append(f"seg{i} = {t}" + (".Anime24()" if f else "") + ("      # 24p化" if f else ""))
            names.append(f"seg{i}")
        L += ["", " ++ ".join(names), ""]
    else:
        L.append(f"{src}(srcfile)")
        if head:
            L.append("HeadFix()")
        L += [f'FlickFix("{f_}", {a_}, {b_})' for a_, b_, f_ in fixes]
        if sync:
            L += sync_lines(sync, sync_fps)[:-1]
            # カットのコマ番号を、抜いた・足したあとの番号に読みかえる（指定した絵のままになるように）
            expr = " ++ ".join(
                f"Trim({sync_map(s_, sync)}, 0)" if (nframes and e_ >= nframes - 1)
                else trim_expr(sync_map(s_, sync), sync_map(e_, sync))
                for s_, e_, _ in normalize_cuts(cuts or []))
            if expr:
                L += ["", "# 残す区間（カット編集。コマ番号は、音声に合わせて抜いた・足した分を読みかえてある）", expr, ""]
            else:
                L.append("")
        else:
            expr = cut_expression(cuts, nframes)
            if expr and rate:
                # 区間を切るときだけ、先に速さを直す（音声を、正しい位置で切るため）。切ったあとは元の表示に戻して、
                # フィルターには今までと同じ速さで渡す。最後にもう一度、測った速さにする
                L += ["", rate_note, "sync_n = FrameRateNumerator()", "sync_d = FrameRateDenominator()", sync_rate_expr(rate),
                      "", "# 残す区間（カット編集）", expr, "",
                      "AssumeFPS(sync_n, sync_d)      # フィルターには、いつもの速さで渡す（最後に、測った速さに直す）", ""]
            elif expr:   # 取り込んだままのフレーム番号で切る（インターレース解除の前）
                L += ["", "# 残す区間（カット編集）", expr, ""]
        if all24:
            L += ["# アニメを24pにする（QTGMC + SRestore）", "ConvertToYV12(interlaced=true)",
                  f"Assume{o['field']}()"] + qtgmc
        elif cpu:
            L += ["# インターレース解除（QTGMC。NVIDIA を使わない。2倍のコマ数 = 59.94p になる）",
                  "ConvertToYV12(interlaced=true)", f"Assume{o['field']}()", 'QTGMC(Preset="Slower", TR2=3)']
        elif o["deint"]:
            L.append("ConvertToYV12(interlaced=true)")
            L.append(f"Assume{o['field']}()")
            L.append("OnCPU(2)")
            L += kfm
            L.append("OnCUDA(2)")
        else:
            L.append("ConvertToYV12()")

    color = parse_color(o)   # 数字のまちがいはここでエラーにする

    if "levels" in color:
        il = _num(o["in_low"], "入力 黒", True)
        g = _num(o["gamma"], "ガンマ")
        ih = _num(o["in_high"], "入力 白", True)
        ol = _num(o["out_low"], "出力 黒", True)
        oh = _num(o["out_high"], "出力 白", True)
        L += ["", "# 明るさ補正", f"Levels({il}, {g}, {ih}, {ol}, {oh}, coring=false)"]

    if "tweak" in color:
        hue, sat = color["tweak"]
        parts = []
        if hue != 0:
            parts.append(f"hue={_num(o['hue'], '色相')}")
        if sat != 1:
            parts.append(f"sat={_num(o['sat'], '彩度')}")
        if parts:
            L += ["", "# 色相・彩度の補正（hue: ＋で赤寄り／－で緑寄り）",
                  f"Tweak({', '.join(parts)}, coring=false)"]

    if o["resize"]:
        w = _num(o["width"], "横幅", True)
        h = _num(o["height"], "縦幅", True)
        if rows:
            L += ["", f"Spline36Resize({w}, {full_height(float(h), rows)})      # フルで録った動画（720x{rows}）：全部の行を出す。画素の形は同じなので、縦幅を {h} から行の分だけ大きくする"]
        else:
            L += ["", f"Spline36Resize({w}, {h})"]

    # 色かぶり補正：16bit の RGB にした所で、赤・緑・青に倍率を掛ける（Levels・Tweak・リサイズのあと）
    cast = color.get("cast")
    adj = ["RGBAdjust(r=%.4f, g=%.4f, b=%.4f)      # 色かぶり補正" % cast] if cast else []

    if o["color"]:
        if any24:
            # AviSynth+ 3.7.5 では ConvertToYV12 は8bit専用なので、16bitのまま使える関数で変換する
            L += ["", "# 色空間変換（BT.601 → BT.709）RGB経由版",
                  "ConvertBits(16)",
                  'ConvertToPlanarRGB(matrix="Rec601")'] + adj + [
                  'ConvertToYUV420(matrix="Rec709")',
                  "ConvertBits(8, dither=0)"]
        else:
            L += ["", "# 色空間変換（BT.601 → BT.709）RGB経由版",
                  "ConvertBits(16)",
                  'ConvertToRGB48(matrix="Rec601")'] + adj + [
                  'ConvertToYV12(matrix="Rec709")',
                  "ConvertBits(8)"]
    elif cast:
        # 色空間変換をしないとき：色かぶり補正のためだけに RGB を往復する（BT.601 のまま戻す）
        il_c = "" if (o["deint"] or any24) else ", interlaced=true"
        if any24:
            L += ["", "# 色かぶり補正（16bit の RGB で掛けて、BT.601 のまま戻す）",
                  "ConvertBits(16)",
                  'ConvertToPlanarRGB(matrix="Rec601")'] + adj + [
                  'ConvertToYUV420(matrix="Rec601")',
                  "ConvertBits(8, dither=0)"]
        else:
            L += ["", "# 色かぶり補正（16bit の RGB で掛けて、BT.601 のまま戻す）",
                  "ConvertBits(16)",
                  f'ConvertToRGB48(matrix="Rec601"{il_c})'] + adj + [
                  f'ConvertToYV12(matrix="Rec601"{il_c})',
                  "ConvertBits(8)"]

    # 24p化（SRestore）は Prefetch を付けない。SRestoreは前のコマの判定を引き継ぎながら
    # 順番に処理するので、マルチスレッドにすると間引きが狂うことがある
    if not any24 and o["deint"]:
        L += ["", "OnCPU(2)"]

    if o["ccd"]:   # CCDはCPUで動く8bit RGB32専用のフィルタなので、最後（CPUに戻した後）に掛ける
        th = int(_num(o["ccd_th"], "CCDの閾値", True))
        if not 0 <= th <= 100:
            raise ValueError("「CCDの閾値」は 0 〜 100 の間で入れてください")
        matrix = "Rec709" if o["color"] else "Rec601"
        il = "" if (o["deint"] or any24) else ", interlaced=true"
        L += ["", "# 色ノイズ除去（VirtualDubのCCD。RGB32に変換して掛け、YV12に戻す）",
              f'ConvertToRGB32(matrix="{matrix}"{il})',
              f'LoadVirtualDubPlugin("{ccd_vdf_path()}", "CCD", 1)',
              f"CCD({th}, 1)",
              f'ConvertToYV12(matrix="{matrix}"{il})']

    if rate and not mixed:      # 区間ごとに 24p化を切り替えるとき（mixed）は、区間を切る前に直してある
        L += ["", rate_note, sync_rate_expr(rate)]

    return "\n".join(L) + "\n"


def split_parts(cuts, anime24, cpu=False):
    """動画1本ぶんの処理のまとまりを返す：[(AviSynth+ 3.7.5 で処理するか, 区間のリスト)]。
    24p化する区間が1つでもあれば、動画全体を1本のavsにして 3.7.5 側で処理する
    （通常の区間も、KFMDeintではなく QTGMC で処理して、24p区間と同じavsの中でつなぐ）"""
    segs = normalize_cuts(cuts or [])
    if not segs:
        return [(bool(anime24) or bool(cpu), [])]
    return [(any(f for _, _, f in segs) or bool(cpu), segs)]


def build_part_scripts(path, o, cuts=None, nframes=0):
    """動画1本ぶんのavsを、パートごとに作る。戻り値：[(24p化するか, 区間, avsの文字列)]
    （AviSynth Neo と AviSynth+ 3.7.5 は同じavsに混ぜられないため、別々のavsにする）"""
    return [(f, c, build_script(path, o, c if c else None, nframes))
            for f, c in split_parts(cuts, o.get("anime24"), cpu_deint(o))]


def bad_chars(text):
    """avs（cp932）で扱えない文字を、出てきた順に重ならないように返す（無ければ空）"""
    out = []
    for ch in text:
        try:
            ch.encode("cp932")
        except UnicodeEncodeError:
            if ch not in out:
                out.append(ch)
    return "".join(out)


def write_avs(out_path, text):
    """avs を cp932（日本語環境の ANSI）で保存する。扱えない文字があるときは、何も書かずに ValueError を出す。
    UTF-8 では保存しない：BOM 付きは AviSynth（Neo・3.7.5）が受け付けず、BOM なしでは動画のパスを読めない"""
    bad = bad_chars(text)
    if bad:
        raise ValueError(f"ファイルやフォルダの名前に、AviSynth で扱えない文字（{' '.join(bad)}）があります。名前を変えてください。")
    with open(out_path, "w", encoding="cp932", newline="\r\n") as f:
        f.write(text)


# ---------- 録画・エンコードの間、PC が自動でスリープしないようにする（v1.46.1 から）
def keep_awake(on):
    """自動のスリープを止める（on=False で元に戻す）。画面が消えるのは止めない。
    Windows では、頼んだスレッドが終わると自動で元に戻る。いつも同じスレッド（画面のスレッド）から呼ぶこと"""
    if os.name != "nt":
        return
    try:
        import ctypes
        # ES_CONTINUOUS = 0x80000000 ／ ES_SYSTEM_REQUIRED = 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000001 if on else 0x80000000))
    except (AttributeError, OSError):
        pass


# ---------------------------------------------------------------- プレビュー用の計算
def levels_chroma_scale(c):
    """明るさ補正（Levels）が、色の濃さを何倍にするか。
    AviSynth の Levels は、明るさを引き伸ばした分だけ色（U・V）も同じ倍率で引き伸ばす"""
    if "levels" not in c:
        return 1.0
    il, g, ih, ol, oh = c["levels"]
    return (oh - ol) / (ih - il)


def apply_yuv(Y, U, V, c):
    """映像の値（Y は 0〜255、U・V は中心 0）に、avs の Levels → Tweak と同じ計算をする。
    AviSynth と同じ所で値を切り捨てる（coring=false なので 0〜255 の範囲）"""
    if "levels" in c:
        il, g, ih, ol, oh = c["levels"]
        t = np.clip((Y - il) / (ih - il), 0, 1) ** (1.0 / g)
        Y = np.clip(t * (oh - ol) + ol, 0, 255)
        k = levels_chroma_scale(c)
        U = np.clip(U * k, -128, 127)
        V = np.clip(V * k, -128, 127)
    if "tweak" in c:
        hue, sat = c["tweak"]
        th = math.radians(hue)
        cs, sn = math.cos(th), math.sin(th)
        # AviSynthのTweakと同じ回転（hue>0で赤寄り）
        U, V = (U * cs + V * sn) * sat, (V * cs - U * sn) * sat
        U = np.clip(U, -128, 127)
        V = np.clip(V, -128, 127)
    return Y, U, V


def simulate_stages(rgb, o):
    """simulate の中身。(色かぶり補正の前の RGB, あとの RGB, 補正後の映像の明るさ Y)
    RGB は小数で、0〜255 をはみ出すことがある（はみ出した所は、実際には切り捨てられる）"""
    c = parse_color(o)
    a = rgb.astype(np.float32)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    Yf = 0.299 * R + 0.587 * G + 0.114 * B
    Y = 16 + Yf * (219 / 255)                      # 放送レンジ(16-235)の輝度
    U = (B - Yf) / 1.772 * (224 / 255)             # 中心0の色差
    V = (R - Yf) / 1.402 * (224 / 255)
    Y, U, V = apply_yuv(Y, U, V, c)
    Yf = (Y - 16) * (255 / 219)
    Cb = U * (255 / 224)
    Cr = V * (255 / 224)
    R = Yf + 1.402 * Cr
    B = Yf + 1.772 * Cb
    G = (Yf - 0.299 * R - 0.114 * B) / 0.587
    pre = np.stack([R, G, B], axis=-1)
    if "cast" in c:
        # avs と同じ順番：RGB にした所で範囲の外が切り捨てられ、そのあとで倍率が掛かる
        post = np.clip(pre, 0, 255) * np.array(c["cast"], dtype=np.float32)
    else:
        post = pre
    return pre, post, Y


def simulate(rgb, o):
    """RGB画像(uint8)に、avsのLevels / Tweak / 色かぶり補正と同じ補正をかけた見本を返す。
    （インターレース解除・リサイズ・色空間変換・CCDは再現しません）"""
    if not parse_color(o):
        return rgb
    _, out, _ = simulate_stages(rgb, o)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


COLOR_CLIP_TOL = 4.0       # 赤・緑・青がこれだけ範囲（0〜255）をはみ出したら「張り付き」と数える（わずかなはみ出しは見えない）
COLOR_CLIP_DARK = 32.0     # これより暗い所（映像の明るさ Y）の下限はみ出しは数えない（黒に近い所の色ノイズなので）
COLOR_CLIP_WARN = 1.0      # 色の張り付きがこの割合（%）以上の場面は、多めとして知らせる


def color_clip_mask(rgb, o):
    """色の張り付き：補正のあと、明るさは範囲内なのに、色が濃すぎて赤・緑・青のどれかが
    範囲をはみ出す画素（そこは切り捨てられて、濃淡が平らになる）。白飛び・黒潰れの所は数えない。
    補正で新しくはみ出した所だけを数える：元の絵でその色がすでに上限・下限いっぱいの所は、
    もう濃淡が残っていない（補正のせいではない）ので数えない"""
    pre, post, Y = simulate_stages(rgb, o)       # 色かぶり補正の前でも、あとでも、はみ出したら数える
    src = np.asarray(rgb)
    over = (pre > 255 + COLOR_CLIP_TOL) | (post > 255 + COLOR_CLIP_TOL)
    upper = (over & (src < 254)).any(axis=-1) & (Y < 234)
    lower = ((pre < -COLOR_CLIP_TOL) & (src > 1)).any(axis=-1) & (Y > COLOR_CLIP_DARK)
    return upper | lower


def color_clip_pct(raw, o, step=2):
    """1場面の色の張り付きの割合（%）。判定する範囲の中で数える（速くするため step おきの画素で）"""
    a = np.asarray(raw)
    y0, y1, x0, x1 = judge_area(*a.shape[:2])
    return float(color_clip_mask(a[y0:y1:step, x0:x1:step], o).mean() * 100)


def tweak_active(s):
    """色相・彩度の補正が、実際に何かを変える設定になっているか"""
    try:
        return bool(s.get("tweak")) and (float(s.get("hue", 0)) != 0 or float(s.get("sat", 1)) != 1)
    except (TypeError, ValueError):
        return bool(s.get("tweak"))


def nb(text):
    """ラベル用：空白の所で早めに改行されて読みにくくなるのを防ぐ（改行されない空白に置きかえる）"""
    return text.replace(" ", "\u00a0")


def fmt_sat(v):
    """彩度の表示（1.0 / 1.05 / 1.1 のように）"""
    t = f"{v:.2f}".rstrip("0")
    return t + "0" if t.endswith(".") else t


def suggest_sat(raws, o, margin=0.3):
    """彩度を上げたせいで色の張り付きが増えない、いちばん大きい彩度（今の値より上げない。1.0 が下限）。
    彩度 1.0 のとき（色相は今のまま）の各場面の張り付きを基準にして、そこから margin（%）以内に収まる値を探す"""
    try:
        cur = float(o.get("sat", 1))
    except (TypeError, ValueError):
        return None
    if not raws or cur <= 1.0:
        return None
    clip = lambda r, sat: color_clip_pct(r, dict(o, tweak=True, sat=f"{sat:.3f}"), step=3)
    limits = [max(clip(r, 1.0) + margin, COLOR_CLIP_WARN * 0.5) for r in raws]
    ok = lambda sat: all(clip(r, sat) <= lim for r, lim in zip(raws, limits))
    lo, hi = 1.0, cur
    for _ in range(7):                    # 彩度を上げるほど張り付きは増えるので、半分ずつ探す
        mid = (lo + hi) / 2
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return math.floor(lo * 20 + 1e-6) / 20     # 0.05 きざみに切り下げ


# ---------------------------------------------------------------- 比較画像（補正前｜補正後）
def _load_font(size):
    """日本語が出せるフォントを探す（なければPillowの標準フォント）"""
    from PIL import ImageFont
    fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in ("meiryo.ttc", "YuGothM.ttc", "msgothic.ttc", "BIZ-UDGothicR.ttc"):
        p = os.path.join(fdir, name)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size), True
            except OSError:
                pass
    try:
        return ImageFont.load_default(size=size), False
    except TypeError:            # 古いPillow
        return ImageFont.load_default(), False


def cut_kind(cuts, n=None):
    """残す区間の 24p化の印から、インターレース解除の種類を返す（v1.55.3。比較画像の表示用。avs の作り方と同じ見方）。
    "" = 24p化の区間なし（設定のとおり）／"24" = 24p化／"mixed" = 24p化とふつうの区間が混ざる（n が無いとき）／
    "plain" = 混ざった動画の、ふつうの区間（エンコードでは QTGMC で処理される）"""
    segs = normalize_cuts(cuts or [])
    flags = {bool(f) for _, _, f in segs}
    if True not in flags:
        return ""
    if flags == {True}:
        return "24"
    if n is None:
        return "mixed"
    return "24" if real_cut_flag(segs, n, False) else "plain"


def settings_summary(o, cuts=None, n=None):
    """比較画像の下に書く、今の設定の要約（Claudeなどに見せるとき用）。
    cuts（残す区間）に 24p化の区間があるときは、その分を書く（v1.55.2 までは、設定の欄のまま「KFMDeint」と出ていた）。
    n はその場面のコマ（1場面の画像のとき）。24p化の区間が無いときの文は、今までと同じ"""
    items = []
    kind = cut_kind(cuts, n)
    if kind == "24":
        items.append("24p化(QTGMC+SRestore)")
    elif kind == "mixed":
        items.append(f"24p化の区間: QTGMC+SRestore ／ ほかの区間: QTGMC({o['field']})")
    elif kind == "plain":
        items.append(f"QTGMC({o['field']}) ※24p化の区間が混ざる動画の、ふつうの区間")
    elif o.get("anime24"):
        items.append("24p化(QTGMC+SRestore)")
    elif o.get("deint"):
        items.append(f"QTGMC({o['field']})" if cpu_deint(o) else f"KFMDeint({o['field']})")
    if o.get("levels"):
        items.append(f"Levels({o['in_low']}, {o['gamma']}, {o['in_high']}, {o['out_low']}, {o['out_high']})")
    if o.get("tweak"):
        items.append(f"Tweak(hue={o['hue']}, sat={o['sat']})")
    if cast_active(o):
        items.append(f"色かぶり(青黄 {o['cast_by']}, 緑マゼンタ {o['cast_gm']})")
    if o.get("ccd"):
        items.append(f"CCD({o['ccd_th']}) ※画像には未反映")
    if o.get("resize"):
        items.append(f"Resize {o['width']}x{o['height']}")
    if o.get("color"):
        items.append("BT.601→709")
    return " / ".join(items) if items else "補正なし"


def make_compare_image(raw, o, title="", show_settings=True, real=None, cuts=None, n=None):
    """補正前を左、補正後を右に並べ、見出しと設定の要約を付けた画像を作る。
    real を渡すと、3列目に「実際の AviSynth の結果」を並べる（画像。取れなかったときは、理由の文字列）"""
    from PIL import ImageDraw
    aspect = display_aspect(raw.width, raw.height, o)
    h = raw.height
    w = max(1, int(round(h * aspect)))
    before = raw.resize((w, h), Image.LANCZOS) if (w, h) != raw.size else raw.copy()
    after = Image.fromarray(simulate(np.asarray(before), o))

    gap, head = 8, 34
    font, jp = _load_font(18)
    small, _ = _load_font(15)
    lines = [l for l in (title, settings_summary(o, cuts, n) if (jp and show_settings) else "") if l]
    foot = 10 + 22 * len(lines)
    W, H = w * (3 if real is not None else 2) + gap * (2 if real is not None else 1), head + h + foot
    img = Image.new("RGB", (W, H), (32, 32, 32))
    img.paste(before, (0, head))
    img.paste(after, (w + gap, head))
    d = ImageDraw.Draw(img)
    if real is not None:
        x3 = (w + gap) * 2
        d.text((x3 + 8, 7), "実際（AviSynth の出力）" if jp else "REAL (AviSynth)", fill=(235, 235, 235), font=font)
        if isinstance(real, str):
            d.rectangle([x3, head, x3 + w - 1, head + h - 1], fill=(20, 20, 20))
            msg = ("取り出せませんでした\n" + real) if jp else "failed"
            d.multiline_text((x3 + 16, head + 16), "\n".join(l[:60] for l in msg.splitlines()[:8]),
                             fill=(255, 150, 150), font=small, spacing=6)
        else:
            img.paste(real.resize((w, h), Image.LANCZOS), (x3, head))
    d.text((8, 7), "補正前" if jp else "BEFORE", fill=(235, 235, 235), font=font)
    after_label = "補正後（Levels/Tweak/色かぶりの見本）" if cast_active(o) else "補正後（Levels/Tweakの見本）"
    d.text((w + gap + 8, 7), after_label if jp else "AFTER", fill=(235, 235, 235), font=font)
    y = head + h + 6
    for line in lines:
        d.text((8, y), line, fill=(200, 200, 200), font=small)
        y += 22
    return img


COMPARE_MAX_SIDE = 7000    # まとめた比較画像の、縦・横の上限の目安。これより長い画像は、チャットに貼ると縮められて文字がつぶれる
                           # （8000 画素を超えた画像が、8000 に縮められて JPEG になったのを確認）


def stack_compare_images(imgs, o, cuts=None):
    """複数の比較画像を縦に並べ、いちばん下に設定の要約を1回だけ書く。
    場面が多くて縦に長くなりすぎるときは、何列かに折り返す（上から下、左の列から右の列の順）"""
    from PIL import ImageDraw
    gap, colgap = 6, 24
    font, jp = _load_font(15)
    foot = 34 if jp else 0
    W = max(i.width for i in imgs)
    tall = sum(i.height for i in imgs) + gap * (len(imgs) - 1)
    cols = 1
    if tall + foot > COMPARE_MAX_SIDE:
        cols = min(len(imgs), -(-(tall + foot) // COMPARE_MAX_SIDE))
        cols = max(1, min(cols, (COMPARE_MAX_SIDE + colgap) // (W + colgap)))      # 横も長くなりすぎないように
    per = -(-len(imgs) // cols)
    groups = [imgs[k:k + per] for k in range(0, len(imgs), per)]
    body = max(sum(i.height for i in g) + gap * (len(g) - 1) for g in groups)
    H = body + foot
    out = Image.new("RGB", (W * len(groups) + colgap * (len(groups) - 1), H), (32, 32, 32))
    for c, g in enumerate(groups):
        y = 0
        for i in g:
            out.paste(i, (c * (W + colgap), y))
            y += i.height + gap
    if jp:
        ImageDraw.Draw(out).text((8, H - foot + 6), settings_summary(o, cuts), fill=(200, 200, 200), font=font)
    return out


COVER_MAX = 1280           # mp4 に付けるサムネの、長いほうの辺（これより大きい画像は縮める）
COVER_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".gif")


def mp4_streams(ffprobe, path, count=False):
    """mp4 の中身の一覧を調べる。[(種類, 形式, コマ数か None, 画像か)]。読めなければ None。
    コマ数は、ふだんは mp4 に書いてある数（すぐ終わる）。count=True なら、最後まで読んで数える（大きいと時間がかかる）"""
    key = "nb_read_packets" if count else "nb_frames"
    try:
        r = subprocess.run([ffprobe, "-v", "error"] + (["-count_packets"] if count else []) + ["-show_entries",
                            f"stream=codec_type,codec_name,codec_tag_string,{key}:stream_disposition=attached_pic", "-of", "json", path],
                           capture_output=True, timeout=3600 if count else 120, stdin=subprocess.DEVNULL, creationflags=NOCONSOLE)
        out = []
        for st in json.loads(r.stdout.decode("utf-8", "replace")).get("streams", []):
            kind, nb = st.get("codec_type", "?"), str(st.get(key, ""))
            out.append((kind, st.get("codec_name" if kind in ("video", "audio", "subtitle") else "codec_tag_string", "?"),
                        int(nb) if nb.isdigit() and int(nb) > 0 else None,
                        bool((st.get("disposition") or {}).get("attached_pic"))))
        return out or None
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def cover_lost(before, after):
    """サムネを付ける前と後の中身（mp4_streams）を比べて、無くなったもの・変わったものを文で返す（問題なければ空）"""
    names = {"video": "映像", "audio": "音声", "subtitle": "字幕"}
    for kind, name in names.items():
        a = [x for x in before if x[0] == kind and not x[3]]
        b = [x for x in after if x[0] == kind and not x[3]]
        if [x[1] for x in a] != [x[1] for x in b]:
            return f"{name}の数か形式が、元と合いませんでした（元 {len(a)} 本・写したもの {len(b)} 本）"
        # 字幕は、入れ物の都合で「何も出ない所」の数え方が変わることがあるので、コマ数は比べない
        if kind != "subtitle" and any(x[2] and y[2] and x[2] != y[2] for x, y in zip(a, b)):
            return f"{name}のコマ数が、元と合いませんでした"
    # チャプターやタイムコードは、ffmpeg が作り直す（数は変わることがある）。種類ごと無くなっていないかだけを見る
    lost = {x[1] for x in before if x[0] not in names} - {x[1] for x in after if x[0] not in names}
    if lost:
        return f"この mp4 には、写せないデータ（{'・'.join(sorted(lost))}）が入っています"
    if not any(x[3] for x in after):
        return "画像が入りませんでした"
    return ""


def build_cover_cmds(ffmpeg, mp4, image, jpg, out, videos=1):
    """mp4 にサムネ（ジャケットなどの画像）を付けるコマンド 2本。
    1本目：画像を JPEG にする（大きければ縮める）。2本目：mp4 の映像・音声・字幕は 1バイトも変えずに写し（-c copy）、画像を足す。
    videos は、mp4 に入っている映像の数（前に付けた画像は数えない）。0:V は「付いている画像のほかの映像」。
    -map 0（全部）にしないのは、タイムコードなどが入った mp4 で、ffmpeg がエラーで止まるため
    エンコードのコマンド（build_ffmpeg_cmd）には手を加えない"""
    a = [ffmpeg, "-hide_banner", "-y", "-nostdin", "-loglevel", "error", "-i", image,
         "-vf", f"scale='min({COVER_MAX},iw)':'min({COVER_MAX},ih)':force_original_aspect_ratio=decrease:flags=lanczos",
         "-frames:v", "1", "-q:v", "2", "-pix_fmt", "yuvj420p", jpg]
    b = [ffmpeg, "-hide_banner", "-y", "-nostdin", "-loglevel", "error", "-i", mp4, "-i", jpg,
         "-map", "0:V", "-map", "0:a?", "-map", "0:s?", "-map", "1:v:0", "-c", "copy", "-map_metadata", "0",
         f"-disposition:v:{videos}", "attached_pic", "-f", "mp4", out]
    return a, b


def attach_cover(ffmpeg, mp4, image):
    """mp4 にサムネを付ける。(できたか, 知らせ)。うまくいかなかったら、mp4 はそのまま残す。
    もう画像が付いている mp4 では、付いていた画像を新しい画像に入れかえる（前の画像は写さないので）"""
    if not (ffmpeg and os.path.isfile(mp4) and os.path.isfile(image)):
        return False, "ffmpeg・mp4・画像のどれかが見つかりません"
    ffprobe = find_tool("ffprobe", ffmpeg)
    before = mp4_streams(ffprobe, mp4) if ffprobe else None
    if ffprobe and not before:
        return False, "mp4 の中身を読めませんでした"
    videos = sum(1 for x in before if x[0] == "video" and not x[3]) if before else 1
    base = os.path.splitext(mp4)[0]
    jpg, out = base + ".cover.tmp.jpg", base + ".cover.tmp.mp4"
    try:
        for cmd in build_cover_cmds(ffmpeg, mp4, image, jpg, out, videos):
            r = subprocess.run(cmd, capture_output=True, timeout=3600, stdin=subprocess.DEVNULL, creationflags=NOCONSOLE)
            if r.returncode != 0:
                return False, (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["ffmpeg がエラーで終わりました"])[-1]
        if before:      # 写したものの中身が、元とそろっているときだけ使う（大きさでは、字幕が消えても気づけない）
            why = cover_lost(before, mp4_streams(ffprobe, out) or [])
            if "コマ数" in why:      # 切り出した mp4 では、再生されない分まで書いてあることがあるので、読んで数え直す
                why = cover_lost(mp4_streams(ffprobe, mp4, True) or before, mp4_streams(ffprobe, out, True) or [])
            if why:
                return False, why
        elif os.path.getsize(out) < os.path.getsize(mp4) * 0.98:      # ffprobe が無いときだけ、大きさで見る
            return False, "写したファイルの大きさが合いませんでした"
        os.replace(out, mp4)
        return True, ""
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    finally:
        for f in (jpg, out):
            try:
                if os.path.exists(f):
                    os.remove(f)
            except OSError:
                pass


def parse_position(text, fps, nframes):
    """「18743」→ フレーム番号、「10:25.4」「1:02:03」→ 時間 として、フレーム番号を返す"""
    t = str(text).strip().replace("：", ":").replace("　", "").replace(" ", "")
    t = t.translate(str.maketrans("０１２３４５６７８９．", "0123456789."))
    if not t:
        raise ValueError("フレーム番号か時間を入れてください")
    if re.fullmatch(r"\d+", t):
        n = int(t)
    elif re.fullmatch(r"\d+(:\d+(\.\d+)?){1,2}", t) or re.fullmatch(r"\d+:\d+:\d+(\.\d+)?", t):
        sec = 0.0
        for part in t.split(":"):
            sec = sec * 60 + float(part)
        if not fps:
            raise ValueError("動画の長さを調べられていないため、時間では移動できません")
        n = int(round(sec * fps))
    else:
        raise ValueError(f"「{text}」は読み取れませんでした。\n"
                         "フレーム番号（例：18743）か、時間（例：10:25.4 や 1:02:03）で入れてください")
    if nframes:
        n = min(max(n, 0), nframes - 1)
    return max(n, 0)


def copy_image_to_clipboard(img):
    """Windowsのクリップボードに画像を入れる（チャットに貼り付け用）。できなければ False"""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    data = buf.getvalue()[14:]               # BMPのファイルヘッダーを除いた部分がDIB
    CF_DIB, GMEM_MOVEABLE = 8, 0x0002
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.SetClipboardData.restype = wintypes.HANDLE
    h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        return False
    p = k32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    k32.GlobalUnlock(h)
    if not u32.OpenClipboard(None):
        return False
    try:
        u32.EmptyClipboard()
        return bool(u32.SetClipboardData(CF_DIB, h))
    finally:
        u32.CloseClipboard()


# ---------------------------------------------------------------- ffmpeg まわり
def find_tool(name, custom=""):
    """ffmpeg / ffprobe を探す。指定された場所 → 同じフォルダ → PATH の順。
    ffmpeg は、選ばれたファイルを名前にかかわらずそのまま使う（ffmpeg_neo.exe のように名前を変えていても可）"""
    if custom and os.path.isfile(custom):
        stem, ext = os.path.splitext(os.path.basename(custom))
        if name == "ffmpeg" or stem.lower() == name:
            return custom
        d = os.path.dirname(custom)
        cands = []
        if stem.lower().startswith("ffmpeg"):          # ffmpeg_neo.exe → ffprobe_neo.exe も探す
            cands.append(name + stem[len("ffmpeg"):] + ext)
        cands += [name + ".exe", name]
        for cand in cands:
            p = os.path.join(d, cand)
            if os.path.isfile(p):
                return p
    return shutil.which(name)


def _parse_fraction(text):
    try:
        f = Fraction(str(text))
        return f if f > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def probe_video(ffprobe, path):
    """動画のフレームレートとフレーム数を調べる。失敗したら None"""
    if not ffprobe:
        return None
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=r_frame_rate,avg_frame_rate,nb_frames,duration:format=duration",
                            "-of", "json", path],
                           capture_output=True, timeout=30, creationflags=NOCONSOLE)
        j = json.loads(r.stdout.decode("utf-8", "replace"))
        st = j["streams"][0]
        fps = _parse_fraction(st.get("avg_frame_rate")) or _parse_fraction(st.get("r_frame_rate"))
        if not fps:
            return None
        nb = st.get("nb_frames")
        if nb and str(nb).isdigit() and int(nb) > 0:
            n = int(nb)
        else:
            dur = st.get("duration") or j.get("format", {}).get("duration")
            n = int(float(dur) * float(fps))
        return {"fps": float(fps), "nframes": max(n, 1)}
    except Exception:
        return None


SCOPE_W, SCOPE_H = 360, 240       # スコープ用に取り出す絵の大きさ（間の画素を選ぶだけ。値はならさない）


def grab_yuv(ffmpeg, path, t):
    """動画の t 秒付近の 1コマを、ファイルに入っている値のまま（Y・U・V）取り出す。スコープ用。
    RGB に直すと 16 未満・235 超えが切り捨てられるので、直さない。戻り値は (Y, U, V)。U・V は中心 0"""
    cmd = [ffmpeg, "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
           "-vf", f"scale={SCOPE_W}:{SCOPE_H}:flags=neighbor:in_range=tv:out_range=tv,format=yuv444p",
           "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=40, creationflags=NOCONSOLE)
    n = SCOPE_W * SCOPE_H
    if r.returncode != 0 or len(r.stdout) < n * 3:
        msg = r.stderr.decode(errors="replace").strip().splitlines()
        raise RuntimeError(msg[-1] if msg else "ffmpegが画像を返しませんでした")
    a = np.frombuffer(r.stdout[:n * 3], dtype=np.uint8).reshape(3, SCOPE_H, SCOPE_W).astype(np.float32)
    return a[0], a[1] - 128.0, a[2] - 128.0


def scope_after(Y, U, V, c):
    """スコープ用：avs と同じ順番（Levels → Tweak → 色かぶり補正）を、映像の値のままで計算する"""
    Y, U, V = apply_yuv(Y, U, V, c)
    if "cast" in c:
        Yf = (Y - 16) * (255 / 219)
        Cb, Cr = U * (255 / 224), V * (255 / 224)
        R = Yf + 1.402 * Cr
        B = Yf + 1.772 * Cb
        G = (Yf - 0.299 * R - 0.114 * B) / 0.587
        g = c["cast"]
        R, G, B = np.clip(R, 0, 255) * g[0], np.clip(G, 0, 255) * g[1], np.clip(B, 0, 255) * g[2]
        R, G, B = np.clip(R, 0, 255), np.clip(G, 0, 255), np.clip(B, 0, 255)
        Yf = 0.299 * R + 0.587 * G + 0.114 * B
        Y = 16 + Yf * (219 / 255)
        U = (B - Yf) / 1.772 * (224 / 255)
        V = (R - Yf) / 1.402 * (224 / 255)
    return Y, U, V


def scope_stats(Y, U, V):
    """スコープの下に出す数字。黒・白は、ごく少ない点（ノイズ）を除いた 0.5%・99.5% の所の明るさ"""
    lo, hi = np.percentile(Y, [0.5, 99.5])
    return {"lo": float(lo), "hi": float(hi), "under": float((Y < 15.5).mean() * 100), "over": float((Y > 235.5).mean() * 100),
            "sat": float(np.sqrt(U * U + V * V).mean())}


SCOPE_PW, SCOPE_WH, SCOPE_VS = 200, 128, 160      # 1枚の幅・波形の高さ・ベクトルスコープの大きさ


def scope_image(before, after):
    """波形（上）とベクトルスコープ（下）を、補正前（左）・補正後（右）で並べた画像を作る"""
    from PIL import ImageDraw
    img = Image.new("RGB", (SCOPE_PW * 2 + 10, SCOPE_WH + 8 + SCOPE_VS), "#181818")
    d = ImageDraw.Draw(img)
    cols = (np.arange(SCOPE_W) * SCOPE_PW // SCOPE_W)[None, :].repeat(SCOPE_H, 0)
    for k, (Y, U, V) in enumerate((before, after)):
        x0 = k * (SCOPE_PW + 10)
        # 波形：横は画面の横の位置、縦は明るさ（下が 0、上が 255）
        rows = (SCOPE_WH - 1 - np.clip(Y, 0, 255) * (SCOPE_WH - 1) / 255).astype(np.intp)
        h = np.zeros((SCOPE_WH, SCOPE_PW), dtype=np.float32)
        np.add.at(h, (rows, cols), 1.0)
        v = 1.0 - np.exp(-h / 2.5)
        wf = np.stack([v * 110 + 16, v * 235 + 16, v * 130 + 16], axis=-1).astype(np.uint8)
        img.paste(Image.fromarray(wf), (x0, 0))
        for val in (16, 235):                      # 基準の線（黒 16・白 235）
            y = int(SCOPE_WH - 1 - val * (SCOPE_WH - 1) / 255)
            for x in range(x0, x0 + SCOPE_PW, 6):
                d.line([(x, y), (x + 2, y)], fill="#d9a441")
            d.text((x0 + 2, y - 11 if val == 16 else y + 1), str(val), fill="#d9a441")
        # ベクトルスコープ：横が U（青↔黄）、縦が V（赤↔緑）。まん中が無彩色、外へ行くほど色が濃い
        half = SCOPE_VS // 2
        sc = (half - 2) / 128.0
        xs = np.clip(half + U * sc, 0, SCOPE_VS - 1).astype(np.intp)
        ys = np.clip(half - V * sc, 0, SCOPE_VS - 1).astype(np.intp)
        h = np.zeros((SCOPE_VS, SCOPE_VS), dtype=np.float32)
        np.add.at(h, (ys, xs), 1.0)
        v = 1.0 - np.exp(-h / 4.0)
        vs = np.stack([v * 235 + 16, v * 235 + 16, v * 235 + 16], axis=-1).astype(np.uint8)
        vx, vy = x0 + (SCOPE_PW - SCOPE_VS) // 2, SCOPE_WH + 8
        im = Image.fromarray(vs)
        dd = ImageDraw.Draw(im)
        dd.line([(half, 0), (half, SCOPE_VS)], fill="#444444")
        dd.line([(0, half), (SCOPE_VS, half)], fill="#444444")
        dd.ellipse([2, 2, SCOPE_VS - 3, SCOPE_VS - 3], outline="#444444")
        th = math.radians(123)                     # 肌色のおおよその向き（目安の線）
        dd.line([(half, half), (half + math.cos(th) * (half - 2), half - math.sin(th) * (half - 2))], fill="#b0703a")
        im2 = Image.fromarray(np.maximum(np.asarray(im), vs))      # 線の上にも、点が見えるように
        img.paste(im2, (vx, vy))
    return img


def grab_frame(ffmpeg, path, t, deint, field):
    """動画のt秒付近の1コマをPIL画像(RGB)で返す"""
    vf = []
    if deint:   # 見た目確認用の簡易インターレース解除
        vf.append(f"yadif=mode=0:parity={0 if field == 'TFF' else 1}")
    vf.append("scale='min(960,iw)':-2")
    cmd = [ffmpeg, "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
           "-vf", ",".join(vf), "-f", "image2pipe", "-vcodec", "png", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=40, creationflags=NOCONSOLE)
    if r.returncode != 0 or not r.stdout:
        msg = r.stderr.decode(errors="replace").strip().splitlines()
        raise RuntimeError(msg[-1] if msg else "ffmpegが画像を返しませんでした")
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def display_aspect(sw, sh, o):
    """プレビューの縦横比。リサイズがオンなら出力サイズの比率に合わせる"""
    if o["resize"]:
        try:
            w, h = int(o["width"]), int(o["height"])
            if w > 0 and h > 0:
                return w / h
        except ValueError:
            pass
    if sw == 720 and sh in (480, 486, 576):
        return 4 / 3
    return sw / sh


def aspect_arg(o):
    """-aspect に渡す値（1440x1056 → 15:11）。リサイズしないときは指定しない"""
    if o["resize"]:
        try:
            w, h = int(o["width"]), full_height(o["height"], o.get("_full_rows", 0))
            g = math.gcd(w, h)
            if g > 0 and w > 0 and h > 0:
                return f"{w // g}:{h // g}"
        except ValueError:
            pass
    return None


def encoder_supports(ffmpeg, encoder, word):
    """そのffmpegのエンコーダーが、指定の語（例: tuneのuhq）に対応しているか。調べられなければ None"""
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-h", f"encoder={encoder}"],
                           capture_output=True, timeout=20, creationflags=NOCONSOLE)
        text = (r.stdout + r.stderr).decode("utf-8", "replace")
        if encoder not in text or "Unknown encoder" in text or "is not recognized" in text:
            return None
        return word in text
    except Exception:
        return None


# ---------- 映像の圧縮に使うもの（エンコーダー）。v1.40.0 から。m2ts エンコーダーと同じ考え方
# NVIDIA（hevc_nvenc）のときのコマンドは、v1.39.0 までと 1文字も変えない。
# ほかの 3つは、こちらでは実機で確かめられていない（CPU だけ、Linux の ffmpeg で動かして確かめた）。
ENCODERS = [("auto", "自動（使えるものを選ぶ）"), ("nvenc", "NVIDIA（hevc_nvenc）"), ("qsv", "Intel（hevc_qsv）"),
            ("amf", "AMD（hevc_amf）"), ("x265", "CPU（libx265・遅い）")]
ENCODER_ORDER = ("nvenc", "qsv", "amf", "x265")
ENCODER_LABEL = dict(ENCODERS)
_enc_cache = {}       # (ffmpeg の場所, 名前) → 使えるか


def encoder_key(label):
    """設定欄の文字 → 名前（分からなければ 自動）"""
    for k, lab in ENCODERS:
        if label == lab or label == k:
            return k
    return "auto"


def encoder_video_args(enc, cq):
    """NVIDIA 以外で使う、映像の指定（10bit の HEVC）。画質の数字（CQ）は、そのまま目安として渡す"""
    tail = ["-profile:v", "main10", "-tag:v", "hvc1"]
    if enc == "qsv":
        return ["-c:v", "hevc_qsv", "-preset", "veryslow", "-global_quality", str(max(1, cq)), "-pix_fmt", "p010le"] + tail
    if enc == "amf":
        return ["-c:v", "hevc_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", str(cq), "-qp_p", str(cq),
                "-pix_fmt", "p010le"] + tail
    return ["-c:v", "libx265", "-preset", "medium", "-crf", str(cq), "-x265-params", "log-level=error",
            "-pix_fmt", "yuv420p10le"] + tail


def encoder_works(ffmpeg, enc, timeout=30.0):
    """そのエンコーダーで、ごく短い映像を実際にエンコードしてみて、使えるかを調べる（結果は覚えておく）"""
    key = (ffmpeg, enc)
    if key not in _enc_cache:
        o = dict(DEFAULTS, color=False, _encoder=enc)
        cmd = build_ffmpeg_cmd(ffmpeg, "x.avs", "-", o)
        i = cmd.index("x.avs")
        cmd = cmd[:i - 1] + ["-f", "lavfi", "-i", "color=c=black:s=720x480:r=30000/1001:d=0.5"] + cmd[i + 1:]
        a = cmd.index("-c:a")
        cmd = [c for c in cmd[:a] if c not in ("-progress", "pipe:1")] + ["-frames:v", "5", "-an", "-f", "null", "-"]
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=timeout, creationflags=NOCONSOLE)
            _enc_cache[key] = r.returncode == 0
        except Exception:
            _enc_cache[key] = False
    return _enc_cache[key]


def pick_encoder(ffmpeg, choice):
    """設定（自動か、名前）から、実際に使うものを決める。戻り値は (名前, 使えると確かめられたか)"""
    if choice in ENCODER_ORDER:
        return choice, encoder_works(ffmpeg, choice)
    for enc in ENCODER_ORDER:          # 自動：上から順に、使えるものを探す（NVIDIA が使えれば、今までと同じ）
        if encoder_works(ffmpeg, enc):
            return enc, True
    return "nvenc", False


# ---------------------------------------------------------------- デッキの名前を、動画のファイルの中に書く（v1.49.0 から）
# 録画の AVI と、エンコードした mp4 の「コメント」に「デッキ: （名前）」と入れる。映像・音声の中身は変えない（付け足すのは文字だけ）。
# デッキの名前が空のときは、何も足さない（コマンドは今までと同じ）。
DECK_TAG = "デッキ: "


def deck_meta(deck):
    """ffmpeg に渡す、デッキの名前の指定（名前が空なら、何も足さない）"""
    d = " ".join(str(deck or "").split())[:120]
    return ["-metadata", f"comment={DECK_TAG}{d}"] if d else []


def avi_comment(path):
    """AVI の中の「コメント」（RIFF の INFO の ICMT）を読む。無ければ空"""
    try:
        with open(path, "rb") as f:
            head = f.read(1 << 20)
    except OSError:
        return ""
    if head[:4] != b"RIFF" or head[8:12] != b"AVI ":
        return ""
    i = head.find(b"INFO")
    while i >= 0:
        if i >= 8 and head[i - 8:i - 4] == b"LIST":
            end = min(len(head), i - 4 + int.from_bytes(head[i - 4:i], "little"))
            p = i + 4
            while p + 8 <= end:
                size = int.from_bytes(head[p + 4:p + 8], "little")
                if head[p:p + 4] == b"ICMT":
                    raw = head[p + 8:p + 8 + size].split(b"\x00")[0]
                    for enc in ("utf-8", "cp932"):
                        try:
                            return raw.decode(enc).strip()
                        except UnicodeDecodeError:
                            pass
                    return ""
                p += 8 + size + (size & 1)
            return ""
        i = head.find(b"INFO", i + 4)
    return ""


def read_deck(path):
    """その動画を録ったデッキの名前。動画の中の「コメント」→ 横の「.録画の記録.json」の順に探す。無ければ空"""
    c = avi_comment(path)
    if c.startswith(DECK_TAG.strip()):
        return c[len(DECK_TAG.strip()):].strip()
    try:
        with open(os.path.splitext(path)[0] + ".録画の記録.json", encoding="utf-8") as f:
            d = json.load(f).get("deck", "")
        return " ".join(str(d or "").split())
    except (OSError, ValueError, AttributeError):
        return ""


# ffmpeg に「入力はすでに BT.709（放送レンジ）」と伝える指定（映像の中身は変えず、印だけを付けるフィルタ）
FFMPEG_ALREADY_BT709 = "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"


def build_ffmpeg_cmd(ffmpeg, avs, out_mp4, o, video_args=None):
    """VirtualDubで使っていた設定と同じ内容のffmpegコマンドを作る"""
    cq = int(_num(o["cq"], "画質(CQ)", True))
    if not 0 <= cq <= 51:
        raise ValueError("「画質(CQ)」は 0 〜 51 の間で入れてください")
    if video_args is None and o.get("_encoder", "nvenc") != "nvenc":
        video_args = encoder_video_args(o["_encoder"], cq)       # NVIDIA 以外（v1.40.0 から）
    if video_args is None:
        # 古いffmpegは uhq 非対応なので、そのときは一段下の hq で代わりにする
        tune = ["-tune", "uhq" if o.get("uhq", True) else "hq"]
        video_args = ["-c:v", "hevc_nvenc", "-preset", "p7"] + tune + [
                      "-rc", "vbr",
                      "-cq", str(cq), "-b:v", "0", "-spatial-aq", "1", "-temporal-aq", "1",
                      "-pix_fmt", "p010le", "-profile:v", "main10", "-tag:v", "hvc1"]
    cmd = [ffmpeg, "-hide_banner", "-y", "-nostdin", "-loglevel", "error",
           "-progress", "pipe:1", "-nostats", "-i", avs]
    if o.get("color"):
        # 色の処理の順番： avs の中で BT.601 → BT.709 に変換（16bit の RGB 経由）→ ffmpeg は印（タグ）を付けるだけ。
        # avs から来る映像には色空間の印がないので、新しい ffmpeg は「BT.601 だろう」とみなし、下の
        # -colorspace bt709 に合わせて自分でもう一度変換してしまう（色が2回変換される）。
        # それを防ぐために、「入力はすでに BT.709」と先に伝える。古い ffmpeg では、付けても結果は変わらない。
        # 「色空間変換」がオフのときは、今までの動きを変えないために付けない。
        cmd += ["-vf", FFMPEG_ALREADY_BT709]
    cmd += video_args
    asp = aspect_arg(o)
    if asp:
        cmd += ["-aspect", asp]
    cmd += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-color_range", "tv",
            "-c:a", "flac", "-compression_level", "8"]
    cmd += deck_meta(o.get("_deck"))         # 録ったデッキの名前（分かるときだけ。映像・音声には関係しない）
    return cmd + [out_mp4]


_PROGRESS_LINE = re.compile(r"^[A-Za-z0-9_]+=\S*$")   # frame=… / stream_0_0_q=… / speed=… などの進捗情報


def run_ffmpeg(cmd, total_sec, on_progress, on_start):
    """ffmpegを実行して (終了コード, エラーメッセージの行たち) を返す。
    on_progress(割合 or None, 経過秒) が進捗のたびに呼ばれる"""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, creationflags=NOCONSOLE,
                         text=True, encoding="utf-8", errors="replace")
    on_start(p)
    lines = []
    for line in p.stdout:
        line = line.strip()
        if line.startswith("out_time_us="):
            try:
                sec = int(line.split("=", 1)[1]) / 1e6
            except ValueError:      # 開始直後は N/A
                continue
            if sec >= 0:
                on_progress(min(sec / total_sec, 1.0) if total_sec else None, sec)
        elif _PROGRESS_LINE.match(line):
            continue
        elif line:
            lines.append(line)
            del lines[:-200]
    p.wait()
    return p.returncode, lines


def exit_code_text(code):
    """Windowsのクラッシュ(0xC0000005など)も分かる形にする"""
    return f"終了コード {code}" + (f"（0x{code & 0xFFFFFFFF:08X}）" if code is not None and code < 0 or (code or 0) > 255 else "")


# ---------------------------------------------------------------- 更新（GitHub から最新版を取ってくる）
def _version_tuple(v):
    """'1.2.10' → (1, 2, 10)。数字でない部分は 0 とみなす"""
    out = []
    for part in str(v).strip().split("."):
        m = re.match(r"\d+", part)
        out.append(int(m.group()) if m else 0)
    return tuple(out)


def _http_get(url, timeout=20):
    import urllib.request
    req = urllib.request.Request(
        f"{url}?t={int(time.time())}",          # 古い版がキャッシュから返らないように
        headers={"User-Agent": f"avs_maker/{APP_VERSION}", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


class UpdateMismatch(Exception):
    """version.json と本体の版番号が食い違う（公開した直後で、配信が追いついていないとき）"""


class UpdateBroken(Exception):
    """ダウンロードした本体が、配布元の記録（SHA-256）と合わない・小さすぎる（壊れている可能性があるとき）"""


UPDATE_MIN_SIZE = 100_000     # これより小さい本体は、壊れているとみなして受け付けない（tools/release.py と同じ下限）


def fetch_latest_commit():
    """main の最新コミットの番号（sha）を返す。調べられなければ None"""
    try:
        import urllib.request
        req = urllib.request.Request(
            f"https://api.github.com/repos/{UPDATE_REPO}/commits/{UPDATE_BRANCH}",
            headers={"User-Agent": f"avs_maker/{APP_VERSION}", "Accept": "application/vnd.github.sha"})
        with urllib.request.urlopen(req, timeout=15) as r:
            sha = r.read().decode("ascii", "replace").strip()
        return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None
    except Exception:
        return None


def fetch_latest_info():
    """GitHub の version.json を読む → {"version": "1.2.0", "notes": [...], "_base": 取ってきた場所}
    同じコミットから version.json と本体を取るので、公開した直後でも2つの版が食い違わない"""
    sha = fetch_latest_commit()
    base = f"https://raw.githubusercontent.com/{UPDATE_REPO}/{sha}/" if sha else UPDATE_RAW
    data = json.loads(_http_get(base + "version.json").decode("utf-8"))
    if not isinstance(data, dict) or "version" not in data:
        raise ValueError("version.json の中身が正しくありません")
    data["_base"] = base
    return data


def fetch_notes_since(current, base=None):
    """changelog.json から、今の版より新しい版の変更内容を集める → [(版, [内容…]), …]（新しい順）"""
    data = json.loads(_http_get((base or UPDATE_RAW) + "changelog.json").decode("utf-8"))
    out = []
    for r in data.get("releases", []):
        v = str(r.get("version", ""))
        if re.match(r"\d", v) and _version_tuple(v) > _version_tuple(current):
            notes = r.get("notes") or []
            out.append((v, [notes] if isinstance(notes, str) else list(notes)))
    return out


def download_new_version(expected_version, base=UPDATE_RAW, sha256=""):
    """新しい avs_maker.pyw を取ってきて、壊れていないか確かめてから返す（bytes。改行を LF にそろえた中身）
    sha256 は version.json に書いてある値。無い・空のとき（sha256 を付ける前の公開のしかた）は、照合せずに通す"""
    data = _http_get(base + "avs_maker.pyw", timeout=60)
    # 改行を LF にそろえる。SHA-256 はこの形で計算し（tools/release.py と同じ計算。改行コードの違いだけで
    # 更新が止まらないように）、保存もこの形でする（改行が二重にならないように）
    data = data.replace(b"\r\n", b"\n")
    # 先に版番号を見る：別の版が返ってきたのなら「配信が追いついていない」で、壊れているわけではない
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', data.decode("utf-8", "replace"), re.M)
    if m and _version_tuple(m.group(1)) != _version_tuple(expected_version):
        raise UpdateMismatch("ダウンロードしたファイルの版番号が、案内された版と一致しません。"
                             "少し時間をおいてから、もう一度お試しください。")
    expected = str(sha256 or "").strip().lower()
    if expected:
        # 配布ファイルが途中で壊れたり、書き換わったりしていないかを確かめる
        if hashlib.sha256(data).hexdigest() != expected:
            raise UpdateBroken("ダウンロードしたファイルが、配布元の記録（SHA-256）と一致しません。\n"
                               "ファイルが途中で壊れた可能性があります。\n\n"
                               "少し時間をおいてから、もう一度「更新を確認」を押してください。\n"
                               "何度やっても同じときは、「使い方」のページから新しいファイルを入れ直してください。")
    if len(data) < UPDATE_MIN_SIZE:
        raise UpdateBroken("ダウンロードしたファイルが小さすぎます（壊れている可能性があります）。\n"
                           "少し時間をおいてから、もう一度「更新を確認」を押してください。")
    try:
        compile(data.decode("utf-8"), "avs_maker.pyw", "exec")     # 壊れたファイルなら、ここでエラーになる
    except (UnicodeDecodeError, SyntaxError, ValueError) as e:
        raise UpdateBroken("ダウンロードしたファイルを、プログラムとして読めませんでした（壊れている可能性があります）。\n"
                           f"少し時間をおいてから、もう一度「更新を確認」を押してください。\n\n{e}")
    if not m:
        raise UpdateMismatch("ダウンロードしたファイルの版番号が、案内された版と一致しません。"
                             "少し時間をおいてから、もう一度お試しください。")
    return data


def install_new_version(data):
    """今の版を avs_maker_old.pyw として残し、新しい版に入れ替える"""
    me = os.path.abspath(__file__)
    folder = os.path.dirname(me)
    backup = os.path.join(folder, os.path.splitext(os.path.basename(me))[0] + "_old.pyw")
    tmp = me + ".new"
    with open(tmp, "wb") as f:
        f.write(data)
    shutil.copy2(me, backup)
    os.replace(tmp, me)
    return backup


# ---------------------------------------------------------------- ツールチップ（マウスを置くと説明が出る）
def add_tips(widget, table, owner=None, named=None):
    """窓の中の部品に、まとめて説明（ツールチップ）を付ける（v1.64.0）。table は {部品に書いてある文字: 説明}。
    文字の無い部品（一覧・グラフなど）は、named ＝ {owner の持ち物の名前: 説明} で付ける"""
    try:
        text = str(widget.cget("text"))
    except tk.TclError:
        text = ""
    if text in table:
        ToolTip(widget, table[text])
    for c in widget.winfo_children():
        add_tips(c, table)
    for name, tip in (named or {}).items():
        w = getattr(owner, name, None)
        if w is not None:
            ToolTip(w, tip)


class ToolTip:
    """ウィジェットにマウスを置いて少し待つと、説明の小窓を出す"""
    DELAY_MS = 600

    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.job = None
        self.win = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress>", self._leave, add="+")
        widget.bind("<MouseWheel>", self._leave, add="+")

    def _enter(self, _=None):
        self._cancel()
        self.job = self.widget.after(self.DELAY_MS, self._show)

    def _leave(self, _=None):
        self._cancel()
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None

    def _cancel(self):
        if self.job:
            try:
                self.widget.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None

    def _show(self):
        self.job = None
        if self.win is not None or not self.widget.winfo_exists():
            return
        self.win = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        try:
            tw.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        lbl = tk.Label(tw, text=self.text, justify="left", wraplength=420,
                       background="#ffffe8", foreground="#222", relief="solid", borderwidth=1,
                       padx=8, pady=5)
        lbl.pack()
        tw.update_idletasks()
        # マウスの右下に出す。画面からはみ出すときは内側に寄せる
        x = self.widget.winfo_pointerx() + 14
        y = self.widget.winfo_pointery() + 18
        w, h = tw.winfo_reqwidth(), tw.winfo_reqheight()
        sw, sh = self.widget.winfo_screenwidth(), self.widget.winfo_screenheight()
        if x + w > sw - 4:
            x = max(4, sw - w - 4)
        if y + h > sh - 40:
            y = max(4, self.widget.winfo_pointery() - h - 10)
        tw.wm_geometry(f"+{x}+{y}")


# ボタン・チェックボックスの説明（表示されている文字で対応づけ）
TIPS_BY_TEXT = {
    # ① 動画ファイル
    "ファイルを追加…": "動画ファイルを選んで一覧に追加します。ドラッグ＆ドロップでも追加できます（フォルダごとでもOK）。",
    "選んだものを削除": "一覧で選んだ動画を外します（ファイル自体は消えません）。Deleteキーでも外せます。",
    "全部クリア": "一覧を空にします（ファイル自体は消えません）。",
    # ② 設定
    "インターレース解除":
        "インターレースを解除します。やり方は、右の欄で選びます（はじめは KFMDeint）。\n"
        "KFMDeint：Neo（CUDA）で動かします。NVIDIA のグラフィックボードが要ります。\n"
        "24コマのアニメ部分は元のコマを組み直し、60iの部分（スクロールする文字など）は"
        "なめらかなまま 59.94p で出力します。普通のアニメや実写はこれでOK。\n"
        "QTGMC：NVIDIA が無くても動きます。全部のフィールドを 1コマずつにして 59.94p で出力します"
        "（24コマのアニメのコマの組み直しは、しません）。\n"
        "※24p化する区間があるときは、この設定は使われず QTGMC で処理されます。",
    "アニメを24pにする（QTGMC＋SRestore）":
        "動画全体を QTGMC で 59.94p にしてから、SRestore で混ざっていないコマを選んで 24p にします。\n"
        "口や手が二重に見える（フィールドがブレンドされた）アニメ向け。AviSynth+ 3.7.5 で処理します。\n"
        "※区間を登録しているときは、右の区間リストの ☑／□ が優先されます。ここは新しく登録する区間の初期値です。",
    "明るさ補正（Levels）":
        "Levels で明るさの範囲を広げます。\n"
        "入力 黒：この明るさ以下を黒にする（上げると黒が締まる。上げすぎると暗部がつぶれる）\n"
        "入力 白：この明るさ以上を白にする（下げると明るくなる。下げすぎると白飛びする）\n"
        "比較画像で、一番明るい場面と暗い場面の両方を確認して決めてください。",
    "色相・彩度の補正（Tweak）":
        "Tweak で色の向きと濃さを変えます。\n"
        "色相：－で緑寄り／＋で赤寄りに全体の色を回します（肌がピンクっぽいテープは －10 くらい）。\n"
        "彩度：1.0 がそのまま。上げると色が濃くなります（1.1〜1.15 くらいまでが目安）。\n"
        "　　　明るさ補正で「入力 白」を下げていると、それだけで色も濃くなります。上げすぎは補正アシスタントが知らせます。\n"
        "動画を追加すると、前の動画の値を引き継ぎます。引き継いだままのときは、右にオレンジの字で出ます。\n"
        "※白やグレーの色かぶりは、色相では直りません（下の「色かぶり補正」を使います）。",
    "色かぶり補正":
        "画面全体にうっすら乗った色（色かぶり）を取ります。白い物や灰色の物に色が付いて見えるときに使います。\n"
        "青 ↔ 黄：全体が青っぽいときは＋（黄のほう）へ、黄色っぽいときは－（青のほう）へ。\n"
        "緑 ↔ マゼンタ：全体が緑っぽいときは＋（マゼンタのほう）へ、赤紫っぽいときは－（緑のほう）へ。\n"
        "色相（色の輪を回す）とは別の補正です。色相では、白やグレーの色かぶりは直りません。\n"
        "全体の明るさは変わらないようにしてあります。効果は右の比較画像に出ます。\n"
        "値を大きくすると、明るい所の色が上限に張り付きやすくなります（補正アシスタントが知らせます）。",
    "色ノイズ除去（CCD）":
        "VirtualDub の Color Camcorder Denoise（CCD）で、色のザラつき・色ノイズを取ります。\n"
        "閾値を大きくするほど強く効きます（30 が目安）。強すぎると細かい色が薄くなります。\n"
        "※24p化するときは、プラグインのフォルダに VDubFilter.dll が必要です。\n"
        "※効果は右の比較画像には出ません。",
    "リサイズ（Spline36Resize）":
        "出力の大きさを変えます。1440×1056 は、4:3 の映像を正方形ピクセルにした大きさ（15:11）です。",
    "色空間変換（BT.601 → BT.709）":
        "SD（BT.601）の色を、HD 用（BT.709）の色に変換します。\n"
        "1440×1056 などHDの大きさで出力するときは、オンにしておくと色が正しく再生されます。",
    # ③ 保存先
    "動画と同じフォルダに保存": "avs と mp4 を、元の動画と同じフォルダに作ります。",
    "このフォルダに保存：": "avs と mp4 を、右で指定したフォルダにまとめて作ります。",
    # 動画ごとの設定・プリセット
    "設定をコピー": "今表示している動画の設定（② の内容）を覚えます。\nほかの動画を選んで「選んだ動画に貼り付け」で、同じ設定にできます。",
    "選んだ動画に貼り付け": "「設定をコピー」で覚えた設定を、一覧で選んでいる動画（複数可）に貼り付けます。\nカット区間はそのままです。",
    "全部の動画に適用": "今の設定を、一覧にある全部の動画に適用します（確認が出ます）。カット区間はそのままです。",
    "選んだ動画に適用": "左で選んだプリセットの設定を、一覧で選んでいる動画（複数可）に適用します。",
    "今の設定を保存…": "今の設定に名前を付けて、プリセットとして保存します（例：アニメA 2巻）。\n同じ名前なら上書きします。",
    "プリセットを削除": "左で選んでいるプリセットを削除します。",
    # 実行
    "avsだけ作成": "avs ファイルだけを作ります（エンコードはしません）。VirtualDub などで開いて確認したいとき用。",
    "avsを作成してエンコード":
        "avs を作り、そのまま ffmpeg（HEVC / NVENC）で mp4 にエンコードします。\n"
        "24p化する区間がある動画は「24p用ffmpeg」、それ以外は「通常用ffmpeg」を使います。",
    "エンコードを中止": "今のエンコードを止めます。途中までのファイルは削除されます。",
    "使い方": "使い方のページ（説明書）をブラウザで開きます。",
    "更新を確認": "インターネット（GitHub）に新しい版があるか確認します。\n"
                  "あれば変更内容を表示し、「はい」で自動で入れ替えます。設定とプリセットはそのまま残ります。\n"
                  "前の版は avs_maker_old.pyw として残るので、不具合があればそれを起動すれば戻せます。",
    # プレビュー
    "◀◀ 1秒": "1秒前に戻ります（画像を押したあと Shift+← でも同じ）。",
    "◀ 1コマ": "1コマ前に戻ります（画像を押したあと ← でも同じ）。",
    "1コマ ▶": "1コマ先に進みます（画像を押したあと → でも同じ）。",
    "1秒 ▶▶": "1秒先に進みます（画像を押したあと Shift+→ でも同じ）。",
    "この場面を取り直す":
        "今の位置の1コマを、動画から読み直します。表示がおかしい・真っ黒なときに押してください\n"
        "（動画の長さを調べられていなければ、調べ直します）。",
    "補正アシスタント…": "別ウインドウで、覚えた場面を大きく表示して補正を詰めます（上級者向け）。\n"
                          "・白飛び・黒潰れを場面ごとに判定し、潰れている所を色で表示\n"
                          "・全部の場面で潰れにくい「入力 黒」「入力 白」のおすすめ値\n"
                          "・肌をクリックして、自然な肌色になる色相のおすすめ値\n"
                          "先にメイン画面で、明るい場面・暗い場面・顔のアップを「この場面を覚える」で登録しておくと便利です。",
    "この場面を覚える": "今表示している場面を「チェックする場面」に登録します（1本の動画に16まで）。\n"
                        "明るい場面・暗い場面・顔のアップなどを覚えておくと、設定を変えたあとすぐ見直せます。\n"
                        "覚えた場面は動画ごとに記録され、次に同じ動画を追加したときも残っています。",
    "選んだ場面を忘れる": "リストで選んだ場面を消します（Delete キーでも可）。",
    "まとめてコピー": "覚えた場面すべての比較画像（左＝補正前／右＝補正後）を縦に並べた1枚を、クリップボードにコピーします。\n"
                      "設定を変えるたびに押せば、全場面の見え方を一度に確認・相談できます。",
    "まとめて保存…": "覚えた場面すべての比較画像を縦に並べた1枚を、PNG / JPEG で保存します。",
    "移動": "左の欄に入れたフレーム番号か時間の場面へ移動します（Enter キーでも可）。",
    "コピー":
        "左に補正前、右に補正後を並べた比較画像を、クリップボードにコピーします。\n"
        "チャットに Ctrl+V で貼り付けられます。下にファイル名・フレーム番号・設定も入ります。",
    "保存…": "比較画像（左＝補正前／右＝補正後）を PNG / JPEG で保存します。",
    # カット編集
    "ここを開始点に": "今表示しているコマを、残す区間の開始点にします。",
    "ここを終了点に": "今表示しているコマを、残す区間の終了点にします。",
    "この区間を残す ＋":
        "開始点〜終了点を「残す区間」として登録します。\n"
        "開始点だけなら最後まで、終了点だけなら先頭からそこまでになります。",
    "選んだ区間を削除": "リストで選んだ区間を消します（Delete / BackSpace キーでも可）。",
    "全部削除（カットなし）": "登録した区間を全部消して、動画全体を使う状態に戻します。",
}

# 入力欄の説明（設定の名前で対応づけ）
TIPS_BY_VAR = {
    "cut_disp": "「残す区間」のリストの表示を切り替えます。\n時間 … 0:01:02.3 のような時間\nフレーム番号 … #1863 のような、取り込んだままのコマ番号\n両方 … 時間とフレーム番号を並べて表示",
    "source": "動画の読み込み方法です。自動なら、avi は AviSource、mp4 / mkv などは LWLibavVideoSource を使います。",
    "field": "インターレースのフィールドの順番です。VHSの取り込みは、ほぼ TFF（トップファースト）です。",
    "plug24": "24p化（AviSynth+ 3.7.5）で読み込むプラグインのフォルダです。\n"
              "SRestore.avsi・QTGMC.avsi・Zs_RF_Shared.avsi と、masktools2 / RgTools / mvtools2 / nnedi3 /\n"
              "TIVTC / Average / grunt の dll、CCDを使うなら VDubFilter.dll を入れておきます。",
    "in_low": "入力 黒：この明るさ以下を黒にします（標準は16）。上げると黒が締まります。",
    "in_high": "入力 白：この明るさ以上を白にします（標準は235）。下げると明るくなりますが、下げすぎると白飛びします。",
    "gamma": "ガンマ：中間の明るさを調整します。1.0 がそのまま、大きくすると中間が明るくなります。",
    "out_low": "出力 黒：黒をどの明るさにするか（ふつうは16のまま）。",
    "out_high": "出力 白：白をどの明るさにするか（ふつうは235のまま）。",
    "hue": "色相：－で緑寄り／＋で赤寄り。肌がピンクっぽいときは －10 くらい。",
    "sat": "彩度：1.0 がそのまま。上げると色が濃くなります。",
    "ccd_th": "CCDの閾値：大きいほど強く効きます（VirtualDubのCCDと同じ値。30 が目安）。",
    "width": "出力の横幅です。",
    "height": "出力の縦幅です。",
    "out_dir": "avs と mp4 をまとめて保存するフォルダです。",
    "cq": "画質（CQ）：小さいほど高画質でファイルが大きくなります。VHSの保存用なら 18〜20 が目安。",
    "ffmpeg": "通常用（KFMDeint / Neo）の ffmpeg.exe です。\n"
              "同じフォルダに avisynth.dll を置かないこと（置くとNeoではなくそのdllが使われ、CUDAのエラーになります）。",
    "ffmpeg24": "24p化用の ffmpeg.exe です。\n"
                "AviSynth+ 3.7.5 の avisynth.dll と同じフォルダに置いたものを選んでください。",
}

TIP_CHOOSE = {
    "out_dir": "avs と mp4 を保存するフォルダを選びます。",
    "ffmpeg": "通常用（Neo）の ffmpeg.exe を選びます。",
    "ffmpeg24": "24p用（AviSynth+ 3.7.5 の avisynth.dll と同じフォルダ）の ffmpeg.exe を選びます。",
}


# ---------------------------------------------------------------- 補正アシスタント（判定・おすすめ値・肌の色）
# 自然な肌色の色相の目安（度）。アニメは作品ごとに塗りが違うので広めにとり、
# 外れているときだけ、範囲の少し内側まで動かす（直しすぎない）
SKIN_RANGE = (24.0, 42.0)
SKIN_PULL = (27.0, 39.0)


def video_luma(rgb):
    """表示用RGB(0-255) → 映像の明るさ(16-235の範囲)"""
    a = rgb.astype(np.float32)
    return 16.0 + (0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]) * (219.0 / 255.0)


def judge_area(h, w):
    """判定に使う範囲（VHSの端の黒い縁や、下のノイズの線を除く）"""
    return (int(h * 0.02), int(h * 0.95), int(w * 0.03), int(w * 0.97))


def levels_params(o):
    """(入力黒, ガンマ, 入力白, 出力黒, 出力白)。明るさ補正がオフなら変換なしの値"""
    c = parse_color(o)
    return c.get("levels", (16.0, 1.0, 235.0, 16.0, 235.0))


def yuv_area(yuv):
    """スコープと同じ取り出し方の 1コマ (Y, U, V) から、判定する範囲だけを切り出す"""
    Y, U, V = yuv
    y0, y1, x0, x1 = judge_area(*Y.shape)
    return Y[y0:y1, x0:x1], U[y0:y1, x0:x1], V[y0:y1, x0:x1]


def yuv_to_rgb(Y, U, V):
    """映像の値（Y は 16〜235 が基準、U・V は中心 0）を、切り捨てずに RGB（0〜255 が基準）に直す（BT.601）"""
    Yf = (Y - 16) * (255 / 219)
    R = Yf + 1.402 * (255 / 224) * V
    B = Yf + 1.772 * (255 / 224) * U
    G = (Yf - 0.299 * R - 0.114 * B) / 0.587
    return np.stack([R, G, B], axis=-1)


def gamut_out_pct(yuv, c, new_only=True):
    """色の範囲を出る所の割合（%）。動画に入っている値のまま、avs と同じ順番（Levels → Tweak → 色かぶり補正）で計算して、
    RGB に直したときに赤・緑・青のどれかが 0〜255 をはみ出す画素を数える。決まりは color_clip_mask と同じ：
    白飛び・黒潰れの所と、暗い所の下限は数えない。new_only なら、元の絵でその色がもう上限・下限いっぱいの所も数えない"""
    src = yuv_to_rgb(*yuv)
    Y, U, V = apply_yuv(*yuv, c)
    pre = yuv_to_rgb(Y, U, V)
    over = pre > 255 + COLOR_CLIP_TOL
    if "cast" in c:
        over = over | (np.clip(pre, 0, 255) * np.array(c["cast"], dtype=np.float32) > 255 + COLOR_CLIP_TOL)
    under = pre < -COLOR_CLIP_TOL
    if new_only:
        over, under = over & (src < 254), under & (src > 1)
    bad = (over.any(axis=-1) & (Y < 234)) | (under.any(axis=-1) & (Y > COLOR_CLIP_DARK))
    return float(bad.mean() * 100)


def color_only(o, sat=None):
    """parse_color の結果。sat を渡すと、その彩度（色相は今のまま）にしたときのもの"""
    return parse_color(o if sat is None else dict(o, tweak=True, sat=f"{sat:.3f}"))


def suggest_sat_yuv(yuvs, o, margin=0.3):
    """suggest_sat と同じ考え方を、動画に入っている値のまま（スコープと同じ測り方）で行う。
    彩度 1.0 のときの「色の範囲を出る所」から margin（%）以内に収まる、いちばん大きい彩度（今の値より上げない。1.0 が下限）"""
    try:
        cur = float(o.get("sat", 1))
    except (TypeError, ValueError):
        return None
    if not yuvs or cur <= 1.0:
        return None
    out = lambda y, sat: gamut_out_pct(y, color_only(o, sat))
    limits = [max(out(y, 1.0) + margin, COLOR_CLIP_WARN * 0.5) for y in yuvs]
    ok = lambda sat: all(out(y, sat) <= lim for y, lim in zip(yuvs, limits))
    lo, hi = 1.0, cur
    for _ in range(7):
        mid = (lo + hi) / 2
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return math.floor(lo * 20 + 1e-6) / 20


def analyze_scene(raw, o, yuv=None):
    """1場面の判定。白飛び・黒潰れの割合（%）、補正後の一番暗い所、元の暗い所・明るい所。
    yuv（スコープと同じ取り出し方の 1コマ）があれば、明るさは動画に入っている値のままで測る（16 未満・235 超えも見える）。
    無ければ、今までどおり画面用の絵（RGB）から測る"""
    a = np.asarray(raw)
    y0, y1, x0, x1 = judge_area(*a.shape[:2])
    extra = {}
    if yuv is not None:
        area = yuv_area(yuv)
        yv = area[0]
        c = parse_color(o)
        mag0 = np.hypot(area[1], area[2])
        _, U1, V1 = scope_after(*area, c) if c else area
        mag1 = np.hypot(U1, V1)
        extra = {"raw": True, "over": float((yv > 235.5).mean() * 100), "under": float((yv < 15.5).mean() * 100),
                 "sat0": float(mag0.mean()), "sat1": float(mag1.mean()), "satmax": float(np.percentile(mag1, 99.5)),
                 "gout": gamut_out_pct(area, c), "gout_src": gamut_out_pct(area, {}, new_only=False),
                 "gout_base": gamut_out_pct(area, parse_color(dict(o, tweak=False, cast=False)))}
    else:
        yv = video_luma(a[y0:y1, x0:x1])
    il, g, ih, ol, oh = levels_params(o)
    t = np.clip((yv - il) / max(ih - il, 1e-6), 0, 1) ** (1.0 / g)
    out_disp = (ol + t * (oh - ol) - 16.0) * (255.0 / 219.0)
    return {
        **extra,
        "white": float((yv >= ih - 0.5).mean() * 100),
        "black": float((yv <= il + 0.5).mean() * 100),
        "darkest": float(np.percentile(out_disp, 0.5)),
        "src_lo": float(np.percentile(yv, 0.5)),
        "src_hi": float(np.percentile(yv, 99.9)),
        "cclip": color_clip_pct(raw, o),                                  # 色の張り付き（今の設定）
        "cclip_base": color_clip_pct(raw, dict(o, tweak=False, cast=False)),   # 色の補正（色相・彩度・色かぶり）なしのとき
    }


def recommend_levels(stats, flags):
    """覚えた場面すべてで白飛び・黒潰れしにくい「入力 黒」「入力 白」を出す。
    stats: {フレーム: analyze_scene の結果} / flags: {フレーム: {"b": 黒は演出, "w": 白は演出}}"""
    lows = {n: s["src_lo"] for n, s in stats.items() if not flags.get(n, {}).get("b")}
    highs = {n: s["src_hi"] for n, s in stats.items() if not flags.get(n, {}).get("w")}
    # 動画の値のままで測った場面だけなら、235 を超える白も見えているので、「入力 白」は 235 より上も出す
    top = 255 if stats and all(s.get("raw") for s in stats.values()) else 235
    lo = int(min(max(math.floor(min(lows.values())) - 1, 16), 80)) if lows else 16
    hi = int(max(min(math.ceil(max(highs.values())) + 1, top), lo + 40)) if highs else 235
    lo_by = min(lows, key=lows.get) if lows else None     # 黒の値を決めた場面
    hi_by = max(highs, key=highs.get) if highs else None  # 白の値を決めた場面
    return lo, hi, len(lows), len(highs), lo_by, hi_by


def patch_mean(raw, xr, yr):
    """画像の (xr, yr)（0〜1の位置）のまわりの小さな範囲の平均色"""
    a = np.asarray(raw)
    h, w = a.shape[:2]
    r = max(3, w // 120)
    cx, cy = int(xr * w), int(yr * h)
    p = a[max(0, cy - r):cy + r + 1, max(0, cx - r):cx + r + 1].reshape(-1, 3).astype(np.float32)
    return p.mean(axis=0)


def hue_of(rgb):
    import colorsys
    hdeg = colorsys.rgb_to_hsv(*(np.clip(np.asarray(rgb, dtype=float), 0, 255) / 255.0))[0] * 360
    return hdeg - 360 if hdeg > 180 else hdeg            # 赤のあたりを 0° 前後の数字にそろえる


def skin_hue(means, o):
    """肌の見本（平均色のリスト）に設定を当てたときの、色相の平均"""
    arr = np.clip(np.round(np.array(means, dtype=np.float32)), 0, 255).astype(np.uint8).reshape(-1, 1, 3)
    out = simulate(arr, o).reshape(-1, 3)
    return float(np.mean([hue_of(c) for c in out]))


def suggest_hue(means, o):
    """肌の見本が自然な範囲に入る、いちばん小さな色相（Tweak の hue）を探す。(おすすめの値, そのときの色相)"""
    sat = o.get("sat", "1.0") if o.get("tweak") else "1.0"
    now = skin_hue(means, o)
    target = min(max(now, SKIN_PULL[0]), SKIN_PULL[1])
    best = None
    for h in range(-30, 31):
        o2 = dict(o, tweak=True, hue=str(h), sat=sat)
        v = skin_hue(means, o2)
        d = abs(v - target)
        if best is None or d < best[2] - 1e-6 or (abs(d - best[2]) < 1e-6 and abs(h) < abs(best[0])):
            best = (h, v, d)
    return best[0], best[1]


# ---------------------------------------------------------------- キャプチャー機器を調べる（録画機能の下調べ）
# ffmpeg が、パソコンにつないだキャプチャー機器（DirectShow）を読めるかどうかと、対応している形式を調べて文字にする。
# 調べるだけで、録画はしない。設定・avs・エンコードには触らない。
def _run_dshow(ffmpeg, args, timeout=25):
    """ffmpeg を動かして、出てきた文字を返す（機器の一覧や形式は、エラー出力のほうに出る）"""
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin"] + args, capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, creationflags=NOCONSOLE)
    except subprocess.TimeoutExpired:
        return f"（{timeout} 秒たっても返事がなかったので、止めました）"
    except OSError as e:
        return f"（ffmpeg を動かせませんでした：{e}）"
    return (r.stderr or b"").decode("utf-8", errors="replace").replace("\r\n", "\n")


def parse_dshow_devices(text):
    """ffmpeg -list_devices の出力から、[(機器の名前, "video" か "audio"), …] を取り出す。
    ffmpeg の版によって書き方が2通りある（名前の後ろに (video) と付く／見出しの下に名前が並ぶ）"""
    out, section = [], None
    for line in text.splitlines():
        body = re.sub(r"^\[[^\]]*\]\s*", "", line).strip()
        if "DirectShow video devices" in body:
            section = "video"
            continue
        if "DirectShow audio devices" in body:
            section = "audio"
            continue
        if body.startswith("Alternative name"):
            continue
        m = re.match(r'^"(.+)"(?:\s*\(([a-z, ]+)\))?\s*$', body)
        if not m:
            continue
        # (audio, video) のように両方が付く機器がある（GV-USB2 など）。映像が含まれていれば、映像の機器として扱う
        kinds = [k.strip() for k in m.group(2).split(",")] if m.group(2) else [section]
        kind = "video" if "video" in kinds else ("audio" if "audio" in kinds else None)
        if kind and (m.group(1), kind) not in out:
            out.append((m.group(1), kind))
    return out


def dshow_pair(name, devices):
    """映像の機器と同じ製品の、音声の機器の名前（名前の「, 」より前が同じもの）。無ければ None"""
    head = name.split(",")[0].strip()
    for other, kind in devices:
        if kind == "audio" and head and other.split(",")[0].strip().endswith(head) or (
                kind == "audio" and head and head in other):
            return other
    return None


def _trial_summary(text):
    """試しに読んだときの出力から、要る行だけを残す（入力の形式・最後の進み具合・エラー）"""
    lines = [l for l in text.replace("\r", "\n").splitlines() if l.strip()]
    keep = [l for l in lines if re.search(r"Input #|Stream #|Duration:|real-time buffer|rror|arning|crossbar|Crossbar", l)]
    last = [l for l in lines if l.lstrip().startswith(("frame=", "size="))][-1:]
    return "\n".join((keep + last)[-30:]) or "（何も出ませんでした）"


def driver_report(devices):
    """キャプチャー機器のドライバの情報（版・日付・作った会社・ハードウェアID）を、Windows に問い合わせて文字にする。
    調べるだけで、何も変えない。Windows 以外や、問い合わせに失敗したときは、その旨の1行を返す"""
    if os.name != "nt":
        return "（Windows でだけ調べられます）"
    keys = sorted({re.split(r"[,（(]", name)[0].strip() for name, _ in devices if name.strip()})
    keys = [k.replace("'", "''") for k in keys if len(k) >= 3][:6]
    if not keys:
        return "（機器の名前が分からないので、調べませんでした）"
    # 名前が合う機器だけを見る（v1.17.7 までは、スキャナーやカメラも一緒に出ていた。関係がないうえ、
    # プリンターの場所（家の中のアドレス）まで出てしまうので、やめた）
    cond = " -or ".join(f"$_.DeviceName -like '*{k}*'" for k in keys)
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              "Get-CimInstance Win32_PnPSignedDriver | Where-Object { " + cond + " } | "
              "Select-Object DeviceName,DeviceClass,Manufacturer,DriverProviderName,DriverVersion,"
              "@{n='DriverDate';e={if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')}}},InfName,HardwareID | "
              "Format-List | Out-String -Width 300")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                           capture_output=True, timeout=40, stdin=subprocess.DEVNULL, creationflags=NOCONSOLE)
        text = (r.stdout or b"").decode("utf-8", errors="replace").strip()
        err = (r.stderr or b"").decode("utf-8", errors="replace").strip()
        return text or ("（見つかりませんでした）" + (f" {err[:300]}" if err else ""))
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"（調べられませんでした：{e}）"


def parse_driver_report(text):
    """driver_report の文字から、機器ごとの {名前, 版, 日付, 提供元, ハードウェアID} の一覧を作る（録画の記録に残すため）"""
    out, cur = [], {}
    for line in (text or "").splitlines() + [""]:
        m = re.match(r"\s*(\w+)\s*:\s*(.*)$", line)
        if m:
            cur[m.group(1)] = m.group(2).strip()
        elif not line.strip() and cur:
            if cur.get("DeviceName"):
                out.append({"name": cur.get("DeviceName", ""), "version": cur.get("DriverVersion", ""),
                            "date": cur.get("DriverDate", ""), "provider": cur.get("DriverProviderName", ""),
                            "hardware_id": cur.get("HardwareID", ""), "inf": cur.get("InfName", "")})
            cur = {}
    return out


def minute_counts(times):
    """時刻（秒）の一覧を、「何分台に何個」の文字にする"""
    per = {}
    for t in times:
        per[int(t // 60)] = per.get(int(t // 60), 0) + 1
    return "、".join(f"{k}分台 {v}" for k, v in sorted(per.items())[:60]) + (" …" if len(per) > 60 else "")


def dshow_report(ffmpeg, trial=False):
    """キャプチャー機器の一覧と、機器ごとの対応形式をまとめた文字（そのままチャットに貼れる形）。
    trial が True なら、映像の機器を5秒ずつ実際に開いて、読めるかどうかも試す（ファイルには何も書かない）"""
    lines = [f"avs-maker v{APP_VERSION} ／ キャプチャー機器の調査", f"ffmpeg: {ffmpeg}", ""]
    ver = _run_dshow(ffmpeg, ["-version"])
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-version"], capture_output=True, timeout=15,
                           stdin=subprocess.DEVNULL, creationflags=NOCONSOLE)
        ver = (r.stdout or b"").decode("utf-8", errors="replace").splitlines()[0]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        ver = ver.strip().splitlines()[0] if ver.strip() else "（版が分かりません）"
    lines += [ver, "", "===== 機器の一覧 ====="]
    listing = _run_dshow(ffmpeg, ["-list_devices", "true", "-f", "dshow", "-i", "dummy"])
    lines.append(listing.strip() or "（何も出ませんでした）")
    devices = parse_dshow_devices(listing)
    if not devices:
        lines += ["", "機器が1つも見つかりませんでした。キャプチャー機器をつないでから、もう一度調べてください。",
                  "（この ffmpeg が DirectShow に対応していない場合も、ここに何も出ません）"]
    for name, kind in devices:
        lines += ["", f"===== {'映像' if kind == 'video' else '音声'}：{name} ====="]
        lines.append(_run_dshow(ffmpeg, ["-list_options", "true", "-f", "dshow", "-i", f"{kind}={name}"]).strip()
                     or "（何も出ませんでした）")
    if devices:
        lines += ["", "===== ドライバの情報（Windows に問い合わせた結果。調べるだけで、何も変えません） =====",
                  driver_report(devices)]
    if trial:
        for name, kind in devices:
            if kind != "video":
                continue
            lines += ["", f"===== 5秒の読み取り試験（映像だけ）：{name} ====="]
            lines.append(_trial_summary(_run_dshow(
                ffmpeg, ["-loglevel", "info", "-stats", "-f", "dshow", "-rtbufsize", "256M", "-i", f"video={name}",
                         "-t", "5", "-f", "null", "-"], timeout=40)))
            audio = dshow_pair(name, devices)
            if audio:
                lines += ["", f"===== 5秒の読み取り試験（映像＋音声）：{name} ＋ {audio} ====="]
                lines.append(_trial_summary(_run_dshow(
                    ffmpeg, ["-loglevel", "info", "-stats", "-f", "dshow", "-rtbufsize", "256M",
                             "-i", f"video={name}:audio={audio}", "-t", "5", "-f", "null", "-"], timeout=40)))
    return "\n".join(lines) + "\n", devices


# ---------------------------------------------------------------- 動画全体を調べる（判定に向いた場面を自動で選ぶ）
# 動画を小さく縮めながら最後まで読み、コマごとの特徴（暗い所・明るい所・色の濃さ・白っぽい所など）を記録して、
# 判定に効く場面を選ぶ。選んだ場面は「覚えた場面」に足すだけで、設定・avs には触らない。
# 記録は avs_maker_scan フォルダに残し、場面を選び直すときに、動画を読み直さなくて済むようにする。
SCAN_W, SCAN_H = 160, 120        # 調べるときの大きさ（画素を間引くだけ。ならさないので、暗い点・明るい点が残る）
SCAN_PICKS = 8                   # 自動で選ぶ場面の数
MARK_MAX = 16                    # 1本の動画で覚えておける場面の数（手で覚えた分と、自動で選んだ分の合計）
SCAN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avs_maker_scan")
SCAN_KEEP = 40                   # 残しておく記録の数（古いものから消す）
SCAN_FORMAT = 1
(F_LO, F_HI, F_MEAN, F_STD, F_U, F_V, F_SAT, F_SATM, F_WFRAC, F_WT, F_WM, F_ROUGH) = range(12)
# v1.54.0 から足した 4つ（動画に入っている値のままの明るさ。前に調べた記録には無い）：暗い所・明るい所・235 超えの割合・16 未満の割合
(F_RLO, F_RHI, F_ROVER, F_RUNDER) = range(12, 16)
SCAN_COLS = 16
SCAN_SPAN_MIN = 40.0             # 暗い所と明るい所の差がこれより小さいコマは使わない（真っ黒・単色・ブルーバックなど）
SCAN_FADE = 4.0                  # 前後 0.5 秒で、全体の明るさがこれより変わるコマは使わない（フェード・場面の変わり目・点滅）
SCAN_ROUGH = 0.7                 # 隣どうしの画素の差が大きすぎるコマは使わない（砂嵐など。ふつうの絵は 0.1〜0.4）
SCAN_DIFF = 0.35                 # 選んだ場面どうしは、画面の特徴がこれ以上ちがうこと（似た場面ばかり選ばないため）


class ScanCancelled(Exception):
    pass


def scan_features(buf):
    """小さくしたコマ（n, 高さ, 幅, 3 の uint8）から、コマごとの特徴（n, 12）を出す"""
    y0, y1, x0, x1 = judge_area(SCAN_H, SCAN_W)
    a = buf[:, y0:y1, x0:x1].astype(np.float32)
    n = a.shape[0]
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    Yf = 0.299 * R + 0.587 * G + 0.114 * B
    flat = Yf.reshape(n, -1)
    Yv = 16.0 + flat * (219.0 / 255.0)
    out = np.zeros((n, 12), dtype=np.float32)
    out[:, F_LO] = np.percentile(Yv, 0.5, axis=1)
    out[:, F_HI] = np.percentile(Yv, 99.9, axis=1)
    out[:, F_MEAN] = Yv.mean(axis=1)
    out[:, F_STD] = Yv.std(axis=1)
    U = ((B - Yf) / 1.772 * (224.0 / 255.0)).reshape(n, -1)
    V = ((R - Yf) / 1.402 * (224.0 / 255.0)).reshape(n, -1)
    out[:, F_U] = U.mean(axis=1)
    out[:, F_V] = V.mean(axis=1)
    mag = np.hypot(U, V)
    out[:, F_SAT] = np.percentile(mag, 95, axis=1)
    out[:, F_SATM] = mag.mean(axis=1)
    mx, mn = a.max(axis=-1), a.min(axis=-1)
    white = ((Yf >= WHITE_AUTO_LUMA) & ((mx - mn) <= WHITE_AUTO_TINT * np.maximum(mx, 1.0)) & (mx < WHITE_CLIPPED)).reshape(n, -1)
    cnt = white.sum(axis=1)
    out[:, F_WFRAC] = cnt / white.shape[1]
    sums = (a.reshape(n, -1, 3) * white[..., None]).sum(axis=1)
    col = np.maximum(sums / np.maximum(cnt, 1)[:, None], 1.0)
    has = cnt > 0
    out[:, F_WT] = np.where(has, np.log(col[:, 2] / col[:, 0]) / CAST_STRENGTH * 100, 0.0)
    out[:, F_WM] = np.where(has, np.log(col[:, 1] / col[:, 0]) / CAST_STRENGTH * 100, 0.0)
    out[:, F_ROUGH] = np.abs(np.diff(Yf, axis=2)).mean(axis=(1, 2)) / (flat.std(axis=1) + 1.0)
    return out


def scan_features_yuv(buf):
    """小さくしたコマ（n, 3, 高さ, 幅 の uint8。Y・U・V は動画に入っている値のまま）から、コマごとの特徴（n, 16）を出す。
    前からの 12 個は、今までと同じ計算（画面用の RGB に直してから）。あとの 4 個は、Y をそのまま測ったもの"""
    a = buf.astype(np.float32)
    Y, U, V = a[:, 0], a[:, 1] - 128.0, a[:, 2] - 128.0
    Yf = (Y - 16.0) * (255.0 / 219.0)
    R = Yf + 1.402 * (255.0 / 224.0) * V
    B = Yf + 1.772 * (255.0 / 224.0) * U
    G = (Yf - 0.299 * R - 0.114 * B) / 0.587
    rgb = np.clip(np.rint(np.stack([R, G, B], axis=-1)), 0, 255).astype(np.uint8)
    out = np.zeros((len(buf), SCAN_COLS), dtype=np.float32)
    out[:, :12] = scan_features(rgb)
    y0, y1, x0, x1 = judge_area(SCAN_H, SCAN_W)
    flat = Y[:, y0:y1, x0:x1].reshape(len(buf), -1)
    out[:, F_RLO] = np.percentile(flat, 0.5, axis=1)
    out[:, F_RHI] = np.percentile(flat, 99.9, axis=1)
    out[:, F_ROVER] = (flat > 235.5).mean(axis=1)
    out[:, F_RUNDER] = (flat < 15.5).mean(axis=1)
    return out


SCAN_LV_LO, SCAN_LV_HI = 1.0, 99.5     # 動画全体からの「入力 黒」「入力 白」：暗いほうから 1%・明るいほうから 0.5% のコマで決める


def scan_levels(scan):
    """動画全体を調べた記録から、「入力 黒」「入力 白」の目安を出す。記録が古くて、動画の値のままの明るさが入っていなければ None。
    場面の候補と同じコマだけを使う（真っ黒・単色、砂嵐、前後 0.5 秒で明るさが変わるコマ ＝ フェード・点滅・テープの乱れ、は外す）。
    1コマだけの傷で決まらないように、前後 1コマとの中央値を使い、端のごく少ないコマは見ない"""
    feats = scan.get("feats")
    if feats is None or feats.ndim != 2 or feats.shape[1] < SCAN_COLS:
        return None
    keep, _ = scan_valid(scan["frames"], feats, float(scan.get("fps") or 29.97))
    if int(keep.sum()) < 30:
        return None
    rlo, rhi = _median3(feats[:, F_RLO])[keep], _median3(feats[:, F_RHI])[keep]
    dark, bright = float(np.percentile(rlo, SCAN_LV_LO)), float(np.percentile(rhi, SCAN_LV_HI))
    lo = int(min(max(math.floor(dark) - 1, 16), 80))
    hi = int(max(min(math.ceil(bright) + 1, 255), lo + 40))
    return {"lo": lo, "hi": hi, "dark": dark, "bright": bright, "n": int(keep.sum()),
            "all": int(len(feats)), "min": float(rlo.min()), "max": float(rhi.max()),
            "above": int((rhi > hi).sum()), "below": int((rlo < lo).sum()),
            "over": float((feats[keep, F_ROVER] > 0.001).mean() * 100), "under": float((feats[keep, F_RUNDER] > 0.001).mean() * 100)}


def scan_ranges(cuts, nframes):
    """調べる範囲 [(開始, 終了), …]（両端を含む）。「残す区間」があればその中だけ、なければ動画全体"""
    last = max(int(nframes) - 1, 0)
    cuts = normalize_cuts(cuts or [])
    if not cuts:
        return [(0, last)]
    return [(max(0, s), min(e, last)) for s, e, _ in cuts if s <= last]


def ranges_frames(ranges):
    return sum(e - s + 1 for s, e in ranges)


def scan_video(ffmpeg, path, fps, ranges, on_progress, stop, holder):
    """動画（の ranges の中）を全コマ読んで、(フレーム番号の配列, 特徴の配列) を返す。
    stop（threading.Event）が立ったら ffmpeg を止めて ScanCancelled。holder["proc"] に、動いている ffmpeg を入れる"""
    total = ranges_frames(ranges)
    size = SCAN_W * SCAN_H * 3              # yuv444p：Y・U・V の 3面
    batch = 48
    frames, feats, done = [], [], 0
    for s, e in ranges:
        want = e - s + 1
        cmd = [ffmpeg, "-v", "error", "-nostdin"]
        if s > 0:
            cmd += ["-ss", f"{max(0.0, (s - 0.3) / fps):.4f}"]
        cmd += ["-i", path, "-frames:v", str(want), "-an", "-sn",
                "-vf", f"scale={SCAN_W}:{SCAN_H}:flags=neighbor:in_range=tv:out_range=tv,format=yuv444p",
                "-f", "rawvideo", "-"]              # 動画に入っている値のまま（スコープと同じ。RGB には、こちらで直す）
        with tempfile.TemporaryFile() as errf:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, stdin=subprocess.DEVNULL,
                                    creationflags=NOCONSOLE)
            holder["proc"] = proc
            got, rest = 0, b""
            try:
                while True:
                    if stop.is_set():
                        raise ScanCancelled()
                    chunk = proc.stdout.read(size * batch)
                    if not chunk:
                        break
                    data = rest + chunk
                    k = len(data) // size
                    rest = data[k * size:]
                    if k:
                        buf = np.frombuffer(data, dtype=np.uint8, count=k * size).reshape(k, 3, SCAN_H, SCAN_W)
                        feats.append(scan_features_yuv(buf))
                        frames.append(np.arange(s + got, s + got + k, dtype=np.int32))
                        got += k
                        done += k
                        on_progress(min(done, total), total)
                proc.wait()
                if stop.is_set():
                    raise ScanCancelled()
                if got == 0:
                    errf.seek(0)
                    msg = errf.read().decode(errors="replace").strip().splitlines()
                    raise RuntimeError(msg[-1] if msg else "ffmpeg が映像を返しませんでした")
            finally:
                if proc.poll() is None:
                    try:
                        proc.kill()
                        proc.wait(timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                try:
                    proc.stdout.close()
                except OSError:
                    pass
                holder["proc"] = None
    if not frames:
        raise RuntimeError("調べるコマがありませんでした")
    return np.concatenate(frames), np.concatenate(feats)


def scan_valid(frames, feats, fps):
    """場面の候補にできるコマ（True）と、外した理由ごとの数。
    外すもの：真っ黒・単色、フェードや場面の変わり目（前後 0.5 秒で明るさが変わる）、砂嵐のようなノイズ"""
    n = len(frames)
    idx = np.arange(n)
    k = max(1, int(round(fps * 0.5)))
    mean = feats[:, F_MEAN]
    prev, nxt = np.maximum(idx - k, 0), np.minimum(idx + k, n - 1)
    # 続いていない所（残す区間の境目・動画の端）をまたいでは比べない
    dp = np.where(frames - frames[prev] == idx - prev, np.abs(mean - mean[prev]), 0.0)
    dn = np.where(frames[nxt] - frames == nxt - idx, np.abs(mean[nxt] - mean), 0.0)
    flat = (feats[:, F_HI] - feats[:, F_LO]) < SCAN_SPAN_MIN
    noise = feats[:, F_ROUGH] > SCAN_ROUGH
    moving = (dp > SCAN_FADE) | (dn > SCAN_FADE)
    valid = ~(flat | noise | moving)
    why = {"flat": int(flat.sum()), "noise": int((noise & ~flat).sum()), "moving": int((moving & ~flat & ~noise).sum())}
    return valid, why


def _median3(v):
    """前後1コマとの中央値（1コマだけの傷やノイズで、暗い所・明るい所が決まらないように）"""
    p = np.concatenate([v[:1], v[:-1]])
    q = np.concatenate([v[1:], v[-1:]])
    return np.median(np.stack([p, v, q]), axis=0)


def pick_scenes(frames, feats, fps, ranges, existing, skip, count):
    """判定に向いた場面を count 個まで選ぶ。[(フレーム番号, 選んだ理由), …] と、候補から外したコマの数。
    existing（もう覚えている場面）と似た場面・近い場面は選ばない。skip（利用者が外した場面）の近くも選ばない。
    時間が離れているだけでなく、画面の特徴（明るさ・コントラスト・色の向き・色の濃さ）もちがう場面を選ぶ"""
    valid, why = scan_valid(frames, feats, fps)
    inr = np.zeros(len(frames), dtype=bool)
    for s, e in ranges:
        inr |= (frames >= s) & (frames <= e)
    cand = valid & inr
    for f in skip:
        cand &= np.abs(frames - int(f)) > int(fps * 2)
    why = dict(why, total=int(inr.sum()), cand=int(cand.sum()))
    if count <= 0 or not cand.any():
        return [], why
    min_gap = int(max(10 * fps, inr.sum() / 60))
    z = np.stack([feats[:, F_MEAN] / 30, feats[:, F_STD] / 20, feats[:, F_U] / 12,
                  feats[:, F_V] / 12, feats[:, F_SATM] / 12], axis=1)
    lo, hi = _median3(feats[:, F_LO]), _median3(feats[:, F_HI])
    picked, result = [], []
    for f in existing:
        i = int(np.argmin(np.abs(frames - int(f))))
        if abs(int(frames[i]) - int(f)) <= fps:
            picked.append(i)

    def choose(pool, label, score, force=False):
        if len(result) >= count:
            return
        m = cand & pool
        if force and any(m[i] for i in picked):
            return                              # いちばん暗い・明るい場面は、もう一覧にある
        for i in picked:
            m &= np.abs(frames - frames[i]) >= min_gap
        ids = np.nonzero(m)[0]
        if not len(ids):
            return
        if picked:
            d = np.min(np.stack([np.linalg.norm(z[ids] - z[i], axis=1) for i in picked]), axis=0)
            if d.max() < SCAN_DIFF and not force:
                return                          # 似た場面しか残っていない
            best = int(ids[int(np.argmax(d))])
        else:
            best = int(ids[int(np.argmax(score[ids]))])
        picked.append(best)
        result.append((int(frames[best]), label))

    c = cand
    mean, sat, wf = feats[:, F_MEAN], feats[:, F_SAT], feats[:, F_WFRAC]
    choose(lo <= lo[c].min() + 1.5, "いちばん暗い所がある", -lo, force=True)
    choose(hi >= hi[c].max() - 1.5, "いちばん明るい所がある", hi, force=True)
    choose(sat >= sat[c].max() * 0.92, "色がいちばん濃い", sat)
    wmax = float(wf[c].max())
    if wmax >= 0.03:
        choose(wf >= max(0.03, wmax * 0.6), "白っぽい所が多い", wf)
    choose(mean <= np.percentile(mean[c], 5), "全体が暗い", -mean)
    choose(mean >= np.percentile(mean[c], 95), "全体が明るい", mean)
    if wmax >= 0.03:
        choose(wf >= 0.03, "白っぽい所がある", wf)
    while len(result) < count:
        before = len(result)
        choose(np.ones(len(frames), dtype=bool), "ほかと傾向がちがう", mean)
        if len(result) == before:
            break
    return sorted(result), why


def scan_cache_base(path, sig):
    """記録のファイル名（拡張子なし）。同じ名前でも、大きさ・更新日時が違えば別の記録になる"""
    name = os.path.basename(path)
    h = hashlib.sha1(f"{name.lower()}|{sig[0]}|{sig[1]}".encode("utf-8")).hexdigest()[:16]
    return os.path.join(SCAN_DIR, h)


def save_scan_meta(scan):
    """記録のうち、小さい部分（調べた範囲・外した場面・選んだ場面）だけを書く"""
    meta = {k: scan[k] for k in ("format", "name", "size", "mtime", "fps", "nframes", "ranges",
                                 "elapsed", "when", "skip", "picked")}
    tmp = scan["base"] + ".json.tmp"
    try:
        os.makedirs(SCAN_DIR, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp, scan["base"] + ".json")
        return True
    except OSError:
        return False


def save_scan(scan):
    """調べた結果を avs_maker_scan フォルダに残す（次に開いたときも、動画を読み直さなくて済むように）"""
    tmp = scan["base"] + ".tmp.npz"
    try:
        os.makedirs(SCAN_DIR, exist_ok=True)
        np.savez_compressed(tmp, frames=scan["frames"], feats=scan["feats"])
        os.replace(tmp, scan["base"] + ".npz")
    except OSError:
        return False
    ok = save_scan_meta(scan)
    try:                                 # 古い記録を消す
        metas = sorted((os.path.join(SCAN_DIR, n) for n in os.listdir(SCAN_DIR) if n.endswith(".json")),
                       key=os.path.getmtime, reverse=True)
        for old in metas[SCAN_KEEP:]:
            for p in (old, old[:-5] + ".npz"):
                try:
                    os.remove(p)
                except OSError:
                    pass
    except OSError:
        pass
    return ok


def load_scan(path, sig):
    """残してある記録を読む。無い・壊れている・動画が変わっている（大きさ・更新日時が違う）ときは None"""
    base = scan_cache_base(path, sig)
    try:
        with open(base + ".json", encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("format") != SCAN_FORMAT or meta.get("size") != sig[0] or meta.get("mtime") != sig[1]:
            return None
        with np.load(base + ".npz") as d:
            frames, feats = d["frames"].astype(np.int32), d["feats"].astype(np.float32)
        if frames.ndim != 1 or feats.ndim != 2 or feats.shape[0] != len(frames) or feats.shape[1] not in (12, SCAN_COLS) or not len(frames):
            return None
        return {
            "format": SCAN_FORMAT, "base": base, "name": str(meta.get("name", "")),
            "size": sig[0], "mtime": sig[1], "fps": float(meta["fps"]), "nframes": int(meta["nframes"]),
            "ranges": [(int(s), int(e)) for s, e in meta["ranges"]],
            "elapsed": float(meta.get("elapsed", 0)), "when": float(meta.get("when", 0)),
            "skip": [int(x) for x in meta.get("skip", [])],
            "picked": {str(int(k)): str(v) for k, v in (meta.get("picked") or {}).items()},
            "frames": frames, "feats": feats,
        }
    except (OSError, ValueError, KeyError, TypeError):
        return None


def plan_real(path, o, cuts, nframes, n):
    """場面 n を実際の AviSynth で確かめるための (ffmpeg, avs の文字列, 開始, 終了, 24p側か)。作れないときは理由の文字列"""
    flag = real_cut_flag(cuts, n, o.get("anime24"))
    side = flag or cpu_deint(o)       # AviSynth+ 3.7.5 の側で動かすか（24p化か、QTGMC でのインターレース解除）
    ff = find_tool("ffmpeg", o.get("ffmpeg24" if side else "ffmpeg") or "")
    if not ff:
        return ("「24p用ffmpeg」が見つかりません。" if side else "「通常用ffmpeg」が見つかりません。") + "メイン画面の「④ エンコード」で選んでください。"
    try:
        text, s, e = real_script(path, o, n, nframes, flag)
    except ValueError as ex:
        return f"設定にまちがいがあります：{ex}"
    return ff, text, s, e, flag


# ---------------------------------------------------------------- 通常用の ffmpeg が、AviSynth Neo を読めているか
# KFMDeint（CUDA）は AviSynth Neo でしか動かない。ふつうの AviSynth+ が読まれていると、avs の 1行目で
# 「This Avisynth does not support memory type 2 (CUDA)」と出て止まる（2026-12-24 に実機で出た）。調べるだけで、何も変えない。
AVS_NOT_NEO = ("does not support memory type", "DEV_TYPE_CUDA")
_neo_cache = {}


def avs_error_hint(text):
    """AviSynth のエラーの文に、原因が分かるものがあれば、説明を返す（無ければ空）"""
    if any(k in (text or "") for k in AVS_NOT_NEO):
        return ("「通常用ffmpeg（Neo）」が、AviSynth Neo ではない AviSynth を読んでいます（KFMDeint は Neo でしか動きません）。\n"
                "・「④ エンコード」の「通常用ffmpeg（Neo）」が、24p用と同じ ffmpeg になっていないか\n"
                "・最近 AviSynth+ を入れて、Neo の avisynth.dll が入れかわっていないか\n"
                "を確かめてください。")
    return ""


def neo_check(ffmpeg, timeout=30.0):
    """通常用の ffmpeg で、avs の 1行目と同じ指定を試しに動かす。Neo でないと分かったときだけ、その文を返す
    （ほかの理由で動かなかったときは、ここでは何も言わない。問題が無かった結果だけ、ffmpeg ごとに覚える）"""
    if ffmpeg not in _neo_cache:
        why = ""
        tmp = tempfile.mkdtemp(prefix="avs_maker_neo_")
        try:
            avs = os.path.join(tmp, "neo.avs")
            write_avs(avs, 'SetMemoryMax(2048, type=DEV_TYPE_CUDA)\nBlankClip(length=1, width=64, height=64, pixel_type="YV12")\n')
            r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", avs, "-frames:v", "1", "-f", "null", "-"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               timeout=timeout, creationflags=NOCONSOLE)
            err = r.stderr.decode(errors="replace")
            if r.returncode != 0 and avs_error_hint(err):
                why = next((x.strip() for x in err.splitlines() if any(k in x for k in AVS_NOT_NEO)), "")
                why = re.sub(r"^\[[^\]]*\]\s*", "", why).replace(tmp + os.sep, "")
        except Exception:
            why = ""
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if why:                 # Neo でないと分かった結果は、覚えない：avisynth.dll を直したあと、次のエンコードで調べ直して、知らせが消えるように
            return why
        _neo_cache[ffmpeg] = why
    return _neo_cache[ffmpeg]


def real_summary(st):
    """比較画像に書く、実際の結果とプレビューの差のひとこと"""
    text = f"実際−見本：明るさ {st['dy']:+.1f}"
    if st["chroma"] >= REAL_CHROMA_MIN:
        text += f"・色の濃さ {st['sat']:.2f}倍・色相 {st['hue']:+.1f}°"
    else:
        text += f"・色のずれ {st.get('cdiff', 0.0):.1f}（色が薄い場面）"
    return text + ("（ほぼ同じ）" if real_verdict(st) else "（差が大きめ）")


# ---------------------------------------------------------------- 実際の AviSynth で1コマ確かめる
# 今の設定どおりの avs を、場面のまわりの数十コマだけに切って実際に動かし、まん中の1コマを取り出す。
# 確かめるためだけの機能：avs の作り方（build_script）・プレビューの計算・エンコードには手を加えない。
REAL_HALF = 10                   # 場面の前後に、このコマ数ずつ付けて動かす（インターレース解除が前後のコマを使うため）
REAL_W, REAL_H = 960, 720        # 取り出すときの大きさ（表示と比較に使うだけ）
REAL_TIMEOUT = 300
REAL_CHROMA_MIN = 15.0           # 色の濃さの比・色相のずれを出すのは、色の平均がこれ以上の場面だけ


def real_cut_flag(cuts, n, anime24):
    """フレーム n が、24p化する区間に入っているか（区間がなければ、動画全体の設定）"""
    segs = normalize_cuts(cuts or [])
    if not segs:
        return bool(anime24)
    for s, e, f in segs:
        if s <= n <= e:
            return bool(f)
    return any(f for _, _, f in segs)


def real_script(path, o, n, nframes, flag):
    """場面 n のまわりだけを処理する avs（今の設定のまま。残す区間だけを、場面の前後に置きかえる）と、その範囲"""
    s, e = max(0, n - REAL_HALF), min(max(nframes - 1, 0), n + REAL_HALF)
    return build_script(path, o, [(s, e, bool(flag))], nframes), s, e


def real_frame(ffmpeg, text, o, n, s, e, holder):
    """avs を実際に動かして、場面 n にあたる1コマを RGB 画像で返す。
    色は、avs の出力（「色空間変換」がオンなら BT.709、オフなら BT.601）を、そのとおりに RGB に直す
    （v1.50.1 から accurate_rnd と full_chroma_int を付ける：付けないと、ffmpeg の速い計算のせいで、絵が 2 ほど暗く出る。
    　見るための絵だけの話で、avs・エンコードには関係しない）"""
    tmp = tempfile.mkdtemp(prefix="avs_maker_check_")
    avs = os.path.join(tmp, "check.avs")
    try:
        write_avs(avs, text)
        matrix = "bt709" if o.get("color") else "bt601"
        cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", avs, "-an", "-sn",
               "-vf", f"scale={REAL_W}:{REAL_H}:in_color_matrix={matrix}:in_range=tv:out_range=pc:flags=bilinear+accurate_rnd+full_chroma_int,format=rgb24",
               "-f", "rawvideo", "-"]
        with tempfile.TemporaryFile() as errf:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, stdin=subprocess.DEVNULL,
                                    creationflags=NOCONSOLE)
            holder["proc"] = proc
            try:
                data, _ = proc.communicate(timeout=REAL_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise RuntimeError(f"{REAL_TIMEOUT} 秒たっても終わらなかったので、止めました")
            finally:
                holder["proc"] = None
            size = REAL_W * REAL_H * 3
            count = len(data) // size
            if count < 1:
                errf.seek(0)
                msg = [x for x in errf.read().decode(errors="replace").strip().splitlines() if x.strip()]
                # 理由は最初のほうの行に出る（例：プラグインが無い、avs の何行目か）。一時フォルダの名前は消す
                msg = [re.sub(r"^\[[^\]]*\]\s*", "", x).replace(tmp + os.sep, "") for x in msg
                       if not x.lstrip().startswith(("Error opening input", "[in#")) or "Error opening" not in x]
                text = "\n".join(msg[:5]) if msg else "AviSynth が映像を返しませんでした"
                hint = avs_error_hint(text)
                raise RuntimeError(text + ("\n→ " + hint if hint else ""))
        # 出てきたコマ数は、インターレース解除（2倍）や24p化で変わるので、場面の位置を割合で合わせる
        # v1.55.4：コマ数が 2倍（59.94p）のときは、そのコマの「先のフィールド」（TFF なら上の行）の絵を選ぶ。見本と同じ側。
        # v1.55.3 までは +0.5 で「後のフィールド」を選んでいた。上と下の行で色が少し違うテープ（実物で約 3°）では、
        # その差が「色相のずれ」として出ていた。コマ数が同じとき（解除なし）に選ぶコマは、前と同じ
        k = int((n - s + 0.25) / (e - s + 1) * count)
        k = max(0, min(count - 1, k))
        arr = np.frombuffer(data, dtype=np.uint8, count=size, offset=k * size).reshape(REAL_H, REAL_W, 3)
        return Image.fromarray(arr.copy()), count
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def compare_real(raw, real, o):
    """プレビューの計算（補正後の見本）と、実際の AviSynth の結果を比べる。
    細かい所（インターレース解除・リサイズ・CCD の違い）に引っぱられないように、小さくならしてから比べる。
    戻り値：明るさの差（実際 − プレビュー）、明るさの傾き、色の濃さの比、色相のずれ（度）、赤緑青それぞれの差"""
    # 先に元の大きさで補正を計算してから、大きくならす（細かい網目や輪郭の差が、傾きや色の比に出ないように）
    size = (48, 36)
    a = np.asarray(Image.fromarray(simulate(np.asarray(raw), o)).resize(size, Image.BOX)).astype(np.float32)
    b = np.asarray(real.resize(size, Image.BOX)).astype(np.float32)
    y0, y1, x0, x1 = judge_area(size[1], size[0])
    a, b = a[y0:y1, x0:x1].reshape(-1, 3), b[y0:y1, x0:x1].reshape(-1, 3)
    w = np.array([0.299, 0.587, 0.114], dtype=np.float32)
    ya, yb = a @ w, b @ w
    ca = (a[:, 2] - ya) / 1.772 + 1j * (a[:, 0] - ya) / 1.402
    cb = (b[:, 2] - yb) / 1.772 + 1j * (b[:, 0] - yb) / 1.402
    den = float((np.abs(ca) ** 2).sum())
    r = complex((cb * np.conj(ca)).sum() / den) if den > 1e-6 else 1 + 0j
    va = float(((ya - ya.mean()) ** 2).sum())
    slope = float(((ya - ya.mean()) * (yb - yb.mean())).sum() / va) if va > 1e-6 else 1.0
    return {
        "dy": float((yb - ya).mean()), "slope": slope,
        "sat": abs(r), "hue": math.degrees(math.atan2(r.imag, r.real)),
        "chroma": float(np.abs(ca).mean()),
        "cdiff": float(np.abs(cb - ca).mean()),      # 色のずれの大きさ（色が薄い場面の判定に使う）
        "coff": float(abs((cb - ca).mean())),        # 画面全体が同じ向きにずれている分（色かぶりのようなずれ）
        "rgb": [float(x) for x in (b - a).mean(axis=0)],
    }


REAL_CLIP_MANY = 5.0     # 色の張りつきが、画面のこの割合（%）以上なら「多め」と書く（目安）
REAL_WHITE_MANY = 0.5    # 白飛び（明るさ 250 以上）が、この割合（%）以上なら「白飛び」と書く（目安）


def real_clip(real):
    """実際の AviSynth の結果（RGB の絵）で、色が上限・下限に張りついている所と、白飛びを数える（見るだけ・目安）。
    hi = 赤緑青のどれかが上限（253 以上）の画素の割合。白い所（明るさ 225 以上）は白飛びとして別に数えるので、入れない
    lo = 赤緑青のどれかが下限（2 以下）の画素の割合。もともと暗い所（明るさ 40 以下）は入れない
    white = 明るさが 250 以上の画素の割合、top = いちばん明るい所（上から 0.5% の所の明るさ）"""
    a = np.asarray(real.convert("RGB")).astype(np.int16)
    y0, y1, x0, x1 = judge_area(a.shape[0], a.shape[1])
    a = a[y0:y1, x0:x1].reshape(-1, 3)
    if not len(a):
        return {"hi": 0.0, "lo": 0.0, "white": 0.0, "top": 0.0}
    y = a.astype(np.float32) @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    return {"hi": float(((a >= 253).any(axis=1) & (y < 225)).mean() * 100),
            "lo": float(((a <= 2).any(axis=1) & (y > 40)).mean() * 100),
            "white": float((y >= 250).mean() * 100), "top": float(np.percentile(y, 99.5))}


def real_clip_many(c):
    """色の張りつきか白飛びが「多め」か（目安）"""
    return c["hi"] >= REAL_CLIP_MANY or c["lo"] >= REAL_CLIP_MANY or c["white"] >= REAL_WHITE_MANY


def real_clip_summary(c):
    """比較画像に書く、色の張りつきと白のひとこと"""
    return (f"色の張りつき：上限 {c['hi']:.1f}%・下限 {c['lo']:.1f}%／いちばん明るい所 {c['top']:.0f}"
            + (f"（白飛び {c['white']:.1f}%）" if c["white"] >= REAL_WHITE_MANY else "")
            + ("（多め）" if real_clip_many(c) else ""))


def real_verdict(st):
    """比べた結果が「ほぼ同じ」と言えるか（目安）。
    色が薄い場面（白っぽい・暗い・文字だけ）では、色の濃さの比や色相の角度は、わずかなずれで大きく動いて
    当てにならないので、色のずれの大きさそのもので見る"""
    ok = abs(st["dy"]) <= 4.0 and 0.93 <= st["slope"] <= 1.07 and st.get("coff", 0.0) <= 3.0
    if st["chroma"] >= REAL_CHROMA_MIN:
        ok = ok and 0.92 <= st["sat"] <= 1.08 and abs(st["hue"]) <= 4.0
    else:
        ok = ok and st.get("cdiff", 0.0) <= 3.0
    return ok


# ---------------------------------------------------------------- 録画
# キャプチャー機器（DirectShow）から、ffmpeg で可逆圧縮の AVI に録る。
# 設定・avs・エンコードには触らない。
REC_CODECS = [      # (表示名, ffmpeg の引数, 説明)
    ("Ut Video（可逆・おすすめ）", ["-c:v", "utvideo", "-pix_fmt", "yuv422p"],
     "可逆圧縮。AviSynth で読むには、Ut Video Codec Suite が入っている必要があります。"),
    ("HuffYUV（可逆）", ["-c:v", "huffyuv", "-pix_fmt", "yuv422p"],
     "可逆圧縮。AviSynth で読むには、Huffyuv のコーデックが入っている必要があります。"),
    ("無圧縮 YUY2（とても大きい）", ["-c:v", "rawvideo", "-pix_fmt", "yuyv422", "-vtag", "YUY2"],
     "圧縮しません。どの環境でも読めますが、1時間で約 75GB になります。"),
]
REC_RATE_MB = {     # 形式ごとの、1秒あたりの大きさの目安（MB）。空き容量から「あと何時間録れるか」を出すのに使う
    "Ut Video（可逆・おすすめ）": 7.3,          # 実機（GV-USB2・VHS）で、毎秒 7.0〜7.5MB
    "HuffYUV（可逆）": 9.5,                    # 実機では未計測（Ut Video より大きめ、という見込みの値）
    "無圧縮 YUY2（とても大きい）": 20.9,        # 720×480×2 バイト×29.97 コマ ＋ 音声。計算どおりになる
}
REC_MIN_FREE_GB = 2.0      # 録画中に、保存先の空きがこれより少なくなったら、ファイルを閉じて止める
REC_SIZE = "720x480"
REC_FPS = "30000/1001"
REC_RTBUF = "1024M"          # ffmpeg が機器から受け取ったコマをためておく量（アマレコの「書込みバッファ」にあたる）
REC_PV_W, REC_PV_H = 480, 360    # プレビューの大きさ（4:3）。純正ドライバのとき、ffmpeg から受け取る絵の大きさ
REC_SHOW_W, REC_SHOW_H = 640, 480  # 画面に出す絵の、もとの大きさ（窓の大きさに合わせて、伸び縮みさせて出す）
REC_SHOW_MAX_W = 960               # プレビューを広げる上限（幅）。これより大きい窓でも、絵はここまで
# テープの終わりを見つける（目安）：録画を始めて END_AFTER 秒より後で、「黒い画面か単色の画面」と「小さい音」が END_HOLD 秒続いたら
END_AFTER, END_HOLD = 300, 180
END_STOP_WAIT = 30         # 自動で止めるとき：終わりと見てから、この秒数だけ録り続けてから止める（その間に絵や音が戻ったら、止めない）
END_BLACK = 19            # プレビューの絵（0〜255 に広げたあと）での明るさ。元の値（16〜235）で 約 32 にあたる
END_FRAC = 0.90           # 画面のこの割合より多くが、黒い（か、同じ色）
END_FLAT = 16             # 単色の画面：画面のまん中の色から、この幅の中
END_QUIET = 10 ** (-40 / 20)   # これより大きい音がしたら、終わりとは見ない（−40 dB）
# v1.36.0 で足した、ほかの終わり方（実機の録画 1本で決めた値。目安）：
#   砂嵐 ＝ となりの画素との差も、1 秒前の絵との差も大きい。音は、小さいか、大きさが一定（サーという音）
#   おしらせの画面 ＝ ほとんどが暗くて止まった絵（黒い地に文字）と、大きさが一定の音（ピーという音）。
#     この組み合わせは本編ではまず起きないので、END_NOTICE 秒続いたら、END_HOLD を待たずに終わりと見る
END_SNOW_ROUGH, END_SNOW_MOVE = 12.0, 18.0
END_NOTICE_DARK, END_STILL = 0.70, 3.0
END_NOTICE_BLACK = 48     # おしらせの画面の「暗い」：END_BLACK より広く取る。黒が少し浮いたテープ（実機の 2本目：地の明るさが 19 前後）では、
                          # END_BLACK（19）だと半分しか暗いと数えられず、見つけられなかった。止まった絵と一定の音が要るので、広げても本編では起きにくい
END_TONE_SECS, END_TONE_SPREAD = 8, 3.0     # 音の大きさが一定：この秒数のあいだ、1 秒ごとのピークの幅がこの dB の中
END_PURE_SPREAD, END_PURE_CREST = 1.5, 10.5    # おしらせの画面の音（ピー）：1 秒ごとの音の強さ（RMS）の幅がこの dB の中で、ピーク ÷ 強さ がこの dB 以下。
                          # 実物 2本のピー音は 幅 0.3 dB・8.2〜9.3 dB。黒い地に字が出る終わりの歌（実機で誤って止まった録画）は 幅 5 dB 以上・11〜20 dB
END_NOTICE, END_NOTICE_SPAN = 20, 30       # 直近 END_NOTICE_SPAN 秒のうち、END_NOTICE 秒がおしらせの画面なら


def blank_kind(rgb, dim):
    """プレビューの 1コマが、黒い画面か単色の画面（デッキや安定装置が出す青い画面など）なら、その名前を返す。違えば None"""
    a = np.frombuffer(rgb, dtype=np.uint8).reshape(dim[1], dim[0], 3)[4:-4:4, 4:-4:4].astype(np.int16)
    luma = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    if float((luma < END_BLACK).mean()) >= END_FRAC:
        return "黒い画面"
    med = np.median(a.reshape(-1, 3), axis=0)
    if float((np.abs(a - med).max(axis=2) <= END_FLAT).mean()) >= END_FRAC:
        return "単色の画面"
    return None


END_PLAIN = 0.995          # 「何も写っていない」と見る割合。本編のあとのロゴ（黒い地に絵や文字）は、実物で 0.98〜0.99 だった


def end_plain(rgb, dim):
    """プレビューの 1コマに、何も写っていないか（ほぼ全部が黒いか、同じ色）。黒い地にロゴや文字がある絵は False。
    下の 8% は見ない（テープの下の端に出るノイズの帯があっても、黒と見るため）"""
    a = np.frombuffer(rgb, dtype=np.uint8).reshape(dim[1], dim[0], 3)[4:-4:4, 4:-4:4].astype(np.int16)
    a = a[:max(1, int(a.shape[0] * 0.92))]
    luma = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    if float((luma < END_BLACK).mean()) >= END_PLAIN:
        return True
    med = np.median(a.reshape(-1, 3), axis=0)
    return float((np.abs(a - med).max(axis=2) <= END_FLAT).mean()) >= END_PLAIN


def end_candidate(ew, t0):
    """終わりの候補（録画の始まりからの秒）。本編のあとのロゴなど、絵がある所は残す（v1.42.0 から）。
    何も写っていない画面・砂嵐が始まった所。それが無く、おしらせの画面で決まったときは、おしらせが始まる少し手前。
    どちらも無ければ（黒い地に絵がある画面が 3 分続いた）、今までどおり、その画面が始まった所"""
    if ew.get("plain_from") is not None:
        return max(0.0, ew["plain_from"] - t0)
    if ew.get("notice_from") is not None:
        return max(0.0, ew["notice_from"] - t0 - END_CUT_KEEP - 1.0)
    return max(0.0, ew["since"] - t0)


def end_scene(rgb, dim, prev=None):
    """プレビューの 1コマが、テープの終わりに出る絵かどうか。(名前か None, 次に比べるための小さな絵) を返す。
    名前：「黒い画面」「単色の画面」「砂嵐」「おしらせの画面」（暗くて止まった絵。音が一定かどうかは、呼ぶ側が見る）"""
    a = np.frombuffer(rgb, dtype=np.uint8).reshape(dim[1], dim[0], 3)[4:-4:4, 4:-4:4].astype(np.int16)
    luma = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
    kind = blank_kind(rgb, dim)
    move = float(np.abs(luma - prev).mean()) if prev is not None and prev.shape == luma.shape else None
    if kind is None and move is not None:
        if move >= END_SNOW_MOVE and float(np.abs(np.diff(luma, axis=1)).mean()) >= END_SNOW_ROUGH:
            kind = "砂嵐"
        elif move <= END_STILL and float((luma < END_NOTICE_BLACK).mean()) >= END_NOTICE_DARK:
            kind = "おしらせの画面"
    return kind, luma


def end_judge(kind, quiet, tone, pure=True):
    """絵（end_scene の名前）と音（小さいか・大きさが一定か）から、(終わりらしい 1 秒ならその名前, おしらせの画面か, まだ決められないか)。
    黒・単色 ＋ 小さい音 ／ 砂嵐 ＋ 小さい音か一定の音 ／ 暗くて止まった絵（黒・単色も）＋ 一定の音（＝おしらせの画面）"""
    dark = kind in ("おしらせの画面", "黒い画面", "単色の画面")
    notice = dark and tone and pure and not quiet       # pure：ピーという音か（音楽ではないか）。砂嵐の「一定の音」には使わない
    if notice:
        return "おしらせの画面", True, False
    if kind == "砂嵐":
        return (kind if (quiet or tone) else None), False, False
    if dark and quiet and kind != "おしらせの画面":
        return kind, False, False
    return None, False, dark and not quiet


def end_phrase(kind):
    """結果に書く言い方"""
    return {"おしらせの画面": "おしらせの画面（止まった暗い絵と、大きさが一定の音）", "砂嵐": "砂嵐"}.get(kind, f"{kind}と小さい音")


def pure_tone(rms, peaks):
    """1 秒ごとの音の強さ（RMS）とピークの並びが、ピーという音（強さがほとんど変わらず、とがった所の無い音）か。
    音楽は、ピークがそろっていても、強さが秒ごとに変わり、ピークが強さよりずっと大きい"""
    n = END_TONE_SECS
    if len(rms) < n or len(peaks) < n:
        return False
    r, p = list(rms)[-n:], list(peaks)[-n:]
    mid = sorted(r)[n // 2]
    if mid <= 0:
        return False
    half = 10 ** (END_PURE_SPREAD / 2 / 20)
    if sum(1 for v in r if mid / half <= v <= mid * half) < n - 2:
        return False
    crest = sorted(pk / max(v, 1e-9) for pk, v in zip(p, r))[n // 2]
    return crest <= 10 ** (END_PURE_CREST / 20)


def steady_tone(peaks):
    """1 秒ごとの音のピーク（0〜1）の並びが、「大きさが一定の音」（ピー・サー）か。小さい音は含めない"""
    if len(peaks) < END_TONE_SECS:
        return False
    last = sorted(list(peaks)[-END_TONE_SECS:])
    mid = last[len(last) // 2]
    if mid < END_QUIET:
        return False
    half = 10 ** (END_TONE_SPREAD / 2 / 20)                 # まん中の値から ± 半分の幅。1〜2 秒の外れ（プツッという音）は許す
    return sum(1 for v in last if mid / half <= v <= mid * half) >= len(last) - 2


SAVER_COLORS = ("#ff5a4d", "#ffb02e", "#f7e04a", "#5fd35f", "#4dc3ff", "#b08cff", "#ff7ad1")   # 跳ね返る文字の色
REC_SIDE_W = 480                   # 録画タブの右の列（録り方・設定）の幅
REC_METER_RATE = 48000           # 音量メーターと、音を出すために送ってもらう音声の周波数（2ch・16bit）
REC_SOUND_LEAD = 0.25            # 音を出し始める前に、これだけ（秒）ためてから ffplay に渡す。
                                 # ためずに渡すと、届くのが少し遅れただけで音が途切れて、ブツブツ聞こえる
# プレビューと音量メーターは、fifo という仕組みを通して出す：受け取る側（このソフト）が遅れたり止まったりしても、
# あふれた分を捨てるだけで、録画そのものは止まらない
REC_FIFO = ["-drop_pkts_on_overflow", "1", "-attempt_recovery", "1", "-recover_any_error", "1"]
REC_NO_FILL = 86400              # 途中で無音を足して合わせ直すのは、ずれがこの秒数を超えたときだけ（＝実際には、しない）
REC_DELAY_MAX = 500              # 音声をずらせる幅（±ミリ秒）
# 音声の受け取りの大きさ（調べる用。ffmpeg の dshow の -audio_buffer_size。ミリ秒）。0 は指定なし（＝今までどおり）。
# 音声の値は変えない。機器から1回に受け取るかたまりの大きさが変わるだけ。設定ファイルには残さない（窓を開くたびに「指定なし」に戻る）
REC_ABUF_CHOICES = [0, 10, 20, 50, 100, 200]
REC_ABUF_NONE = "（指定なし）"
# 録画の窓の設定（音声の遅れ・保存先など）は、本体の設定ファイルとは別のファイルに残す
REC_SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avs_maker_録画の設定.json")


def record_audio_filter(delay_ms=0):
    """録画するファイルに入れる音声のフィルタ。
    音声は、機器から届いたサンプルを1つも変えずに並べる（伸び縮みさせない。途中に無音を足したり、削ったりもしない）。
    やるのは頭をそろえることだけ：映像の始まりを 0 秒として、音声が遅れて始まった分だけ、頭に無音を入れる（first_pts=0）。
    ・delay_ms：音声を全体にずらす（プラスで遅らせる = 頭の無音が増える。マイナスで進める = 頭の無音が減り、足りなければ頭を切る）
    ・min_hard_comp を大きくしてあるのは、途中で合わせ直させないため。v1.15.0 までの「aresample=async=1」は、
      時刻とのずれが 0.1 秒たまると、そこに無音を足していた（実機の 24 分録画の動きをまねたテストで確認）
    ・伸び縮みさせて時刻に合わせ続ける方法（async を 1 より大きくする）は、音声の値が変わるので使わない（v1.15.0 だけにあった）"""
    delay_ms = int(delay_ms or 0)
    parts = [f"asetpts=PTS{delay_ms / 1000:+.3f}/TB"] if delay_ms else []
    parts.append(f"aresample=async=1:min_hard_comp={REC_NO_FILL}:first_pts=0")
    return ",".join(parts)


def record_input_args(video, audio, video_pin=None, audio_pin=None, limit_sec=0, audio_buf=0):
    """機器から読むところの引数（録画でも、映像の確認だけでも同じ）。
    audio_buf が 0 でなければ、音声の受け取りの大きさ（ミリ秒）を指定する（調べる用。0 のときは、今までと同じ引数）"""
    args = ["-f", "dshow", "-rtbufsize", REC_RTBUF,
            "-video_size", REC_SIZE, "-framerate", REC_FPS, "-pixel_format", "yuyv422"]
    if audio and audio_buf:
        args += ["-audio_buffer_size", str(int(audio_buf))]
    if video_pin is not None:
        args += ["-crossbar_video_input_pin_number", str(video_pin)]
    if audio and audio_pin is not None:
        args += ["-crossbar_audio_input_pin_number", str(audio_pin)]
    if limit_sec and limit_sec > 0:
        args += ["-t", str(int(limit_sec))]
    return args + ["-i", f"video={video}" + (f":audio={audio}" if audio else "")]


def preview_output_args(audio, meter_port=None):
    """プレビュー（小さくした映像を標準出力へ）と、音量メーター（小さくした音声をこのソフトへ）の出力"""
    # コマ数は機器のまま（29.97fps）。v1.12.0 は毎秒10コマに間引いていたので、動きがガクガクして見えた
    args = ["-map", "0:v", "-vf", f"scale={REC_PV_W}:{REC_PV_H}:flags=fast_bilinear", "-pix_fmt", "rgb24",
            "-c:v", "rawvideo", "-f", "fifo", "-fifo_format", "rawvideo"] + REC_FIFO + ["-queue_size", "30", "pipe:1"]
    if audio and meter_port:
        args += ["-map", "0:a", "-ar", str(REC_METER_RATE), "-ac", "2", "-c:a", "pcm_s16le",
                 "-f", "fifo", "-fifo_format", "s16le"] + REC_FIFO + ["-queue_size", "100",
                 f"tcp://127.0.0.1:{meter_port}"]
    return args


def build_ffplay_cmd(ffplay):
    """受け取った音声を、そのままスピーカーから出すための ffplay コマンド（標準入力から読む。窓は出さない。遅れを小さくする指定つき）"""
    return [ffplay, "-hide_banner", "-loglevel", "error", "-nodisp", "-autoexit",
            "-probesize", "32", "-analyzeduration", "0",
            "-f", "s16le", "-ar", str(REC_METER_RATE), "-ch_layout", "stereo", "-i", "pipe:0"]


def build_preview_cmd(ffmpeg, video, audio, video_pin=None, audio_pin=None, meter_port=None, audio_buf=0):
    """録画せずに、映像と音量だけを見るための ffmpeg コマンド"""
    return ([ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostats"]
            + record_input_args(video, audio, video_pin, audio_pin, audio_buf=audio_buf)
            + preview_output_args(audio, meter_port))


def parse_crossbar(text):
    """ffmpeg -list_options の出力から、入力端子の一覧 {"video": [(番号, 名前)…], "audio": [(番号, 名前)…]} を取り出す"""
    pins = {"video": [], "audio": []}
    for num, name in re.findall(r'Crossbar Input pin (\d+) - "([^"]+)"', text):
        pins["audio" if "audio" in name.lower() else "video"].append((int(num), name))
    return pins


def crossbar_label(name):
    low = name.lower()
    if "composite" in low:
        return "コンポジット（黄色の端子）"
    if "s-video" in low or "svideo" in low:
        return "S端子"
    return name


def build_record_cmd(ffmpeg, video, audio, out_path, codec_args, video_pin=None, audio_pin=None, limit_sec=0,
                     progress="pipe:1", preview=False, meter_port=None, measure=False, delay_ms=0, audio_buf=0, meta=()):
    """録画の ffmpeg コマンド。
    ・機器からは 720x480・29.97fps・YUY2 で受け取る（指定しないと、GV-USB2 は 59.94fps で出してくる）
    ・-fps_mode cfr：機器の時刻どおりにコマを並べ、足りない所は同じコマを足し（dup）、多い所は捨てる（drop）。
      アマレコTV の Drop(+) / Drop(-) にあたる
    ・音声：出だしだけを映像の時刻に合わせ（機器は音声を少し遅れて出し始める）、あとは届いたまま並べる（record_audio_filter）
    ・preview が True なら、録画のファイルとは別に、プレビューと音量メーター用の出力を足す（録画のファイルの中身は同じ）
    ・measure が True なら、機器から来た音声の「時刻」と「サンプルの数」を1かたまりごとに知らせてもらう（ashowinfo）。
      どこにも書き出さない出力（null）を1つ足すだけで、録画のファイルの中身は同じ。
      これで、音声の出だしの遅れ・音声の時計のずれ・時刻の飛び（途切れ）を、録画しながら測れる
    ・delay_ms：音声を全体にずらす（record_audio_filter）"""
    cmd = [ffmpeg, "-hide_banner", "-y", "-loglevel", "info" if (measure and audio) else "warning",
           "-progress", progress, "-nostats"]
    cmd += record_input_args(video, audio, video_pin, audio_pin, limit_sec, audio_buf)
    cmd += ["-map", "0:v"] + (["-map", "0:a"] if audio else [])
    cmd += list(codec_args) + ["-fps_mode", "cfr", "-r", REC_FPS]
    if audio:
        cmd += ["-af", record_audio_filter(delay_ms), "-c:a", "pcm_s16le"]
    cmd += list(meta) + [out_path]          # meta：ファイルの中に書く文字（デッキの名前。空なら何も足さない）
    if preview:
        cmd += preview_output_args(audio, meter_port)
    if measure and audio:
        cmd += ["-map", "0:a", "-af", "ashowinfo", "-c:a", "pcm_s16le", "-f", "null", "-"]
    return cmd


# ----- つなぎっぱなしで録る（v1.17.0 から）
# 今までは「映像だけ出す ffmpeg」と「録画する ffmpeg」が別で、切り替えのたびに機器を開き直していた（1〜2 秒の間があく）。
# つなぎっぱなしでは、機器につなぐ ffmpeg を1本だけ動かし続け、録画中だけ、そこから受け取った映像と音声を、
# ファイルに書く2本目の ffmpeg に渡す。録画ボタンを押したコマから録れて、プレビューも途切れない。
class LiveFeed:
    """機器につなぎっぱなしの ffmpeg から、無圧縮の映像と音声を受け取り続け、録画中だけ、ファイルに書く ffmpeg へ渡す。
    ・映像：1コマ FRAME バイト。届いた順に 0, 1, 2… と番号を付ける（コマの足し引きは、つないでいる ffmpeg が済ませている）
    ・音声：48000Hz・2ch・16bit。届いた順にサンプルの番号を付ける。頭の無音は、つないでいる ffmpeg が入れてあるので、
      「サンプルの番号 ÷ 48000」が、映像の「コマ番号 ÷ コマ数」と同じ時刻になる
    ・録画の開始と終了は、番号で切り出すだけ。音声の値は1つも変えない"""
    FRAME = 720 * 480 * 2
    RATE = 48000
    FPS = 30000 / 1001
    RING_SEC = 4                     # 音声は、少し前の分までとっておく（録画の始まりを、音声を遅らせる分だけ前から取るため）
    VQ_MAX = 1800                    # ファイルに書く側が遅れたとき、ためておけるコマ数（約 60 秒・約 1.25GB。v1.45.0 までは 900、v1.24.1 までは 300）。
                                     # 実機で、書く側が 21 秒止まって 900 ちょうどまでたまった（2026-12-20）。メモリを使うのは、たまっている間だけ
                                     # これを超えたら、機器側やプレビューを止めずに、録画のほうをそこで終える（はっきり知らせる）

    def __init__(self):
        self.vlock = threading.Lock()
        self.alock = threading.Lock()
        self.vframes = 0             # これまでに届いた映像のコマ数
        self.asamples = 0            # これまでに届いた音声のサンプル数
        self.ring = []               # [(始まりのサンプル番号, bytes)…]
        self.rec = None              # 録画中の受け渡し先
        self.alive = True
        self.error = ""              # 受け取りが止まった理由（調べるため）
        self.vsrv = self._server()
        self.asrv = self._server()

    @staticmethod
    def _server():
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.settimeout(30)
        return srv

    @property
    def vport(self):
        return self.vsrv.getsockname()[1]

    @property
    def aport(self):
        return self.asrv.getsockname()[1]

    def start(self, audio=True):
        threading.Thread(target=self._read_video, daemon=True).start()
        if audio:
            threading.Thread(target=self._read_audio, daemon=True).start()
        else:
            self.asrv.close()

    def close(self):
        self.alive = False
        for srv in (self.vsrv, self.asrv):
            try:
                srv.close()
            except OSError:
                pass

    # ----- 受け取り
    def _read_video(self):
        conn = None
        try:
            conn, _ = self.vsrv.accept()
            self.vsrv.close()
            conn.settimeout(None)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * self.FRAME)
            while True:
                buf = bytearray(self.FRAME)
                view, got = memoryview(buf), 0
                while got < self.FRAME:
                    n = conn.recv_into(view[got:], self.FRAME - got)
                    if not n:
                        raise EOFError
                    got += n
                with self.vlock:
                    idx = self.vframes
                    self.vframes += 1
                    r = self.rec
                    if r is not None and r["M"] is None and idx >= r["N"]:
                        if r["vq"].qsize() >= self.VQ_MAX:
                            # 書く側が追いつかない：ここで待つと、機器側とプレビューまで止まる。待たずに、録画をこのコマの手前で終える
                            r["M"] = idx
                            r["overflow"] = True
                            r["vq"].put(None)
                            continue
                        r["vq"].put(buf)
                        r["vsent"] += 1
                        r["vmax"] = max(r["vmax"], r["vq"].qsize())
                        if r["limit"] and r["vsent"] >= r["limit"]:      # 指定した長さになった：ちょうどそのコマで終える
                            r["M"] = idx + 1
                            r["auto"] = True
                            r["vq"].put(None)
        except (OSError, EOFError) as e:
            self.error = self.error or f"映像の受け取り: {e!r}"
        except Exception as e:                       # 思わぬ失敗も、理由を残して止める
            self.error = self.error or f"映像の受け取り（想定外）: {e!r}"
        finally:
            self.alive = False
            with self.vlock:                         # 機器との接続が切れた：録画中なら、そこまでのファイルを閉じさせる
                r = self.rec
                if r is not None and r["M"] is None:
                    r["M"] = self.vframes
                    r["lost"] = True
                    r["vq"].put(None)
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass

    def _pump_audio(self, r):
        """とってある音声のうち、録画に入れる分を渡す。alock を持った状態で呼ぶ。
        映像が届いた所までしか渡さない（音声だけ先に進めない）ので、終わりは映像とぴったりそろう"""
        if r["adone"]:
            return
        got = r["M"] if r["M"] is not None else self.vframes         # 録画に入った（入る）映像は、ここまで
        limit = r["E"] if r["E"] is not None else r["S"] + int((got - r["N"]) / self.FPS * self.RATE)
        if limit > r["apos"]:
            for a0, data in self.ring:
                a1 = a0 + len(data) // 4
                if a1 <= r["apos"]:
                    continue
                if a0 >= limit:
                    break
                lo, hi = max(a0, r["apos"]), min(a1, limit)
                r["aq"].put(bytes(data[(lo - a0) * 4:(hi - a0) * 4]))
                r["asent"] += hi - lo
                r["apos"] = hi
        if r["E"] is not None and r["apos"] >= r["E"]:
            r["adone"] = True
            r["aq"].put(None)

    def _read_audio(self):
        conn = None
        try:
            conn, _ = self.asrv.accept()
            self.asrv.close()
            conn.settimeout(None)
            rest = b""
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                data = rest + data
                n = len(data) // 4 * 4
                rest, data = data[n:], data[:n]
                if not n:
                    continue
                with self.alock:
                    a0 = self.asamples
                    self.asamples += n // 4
                    self.ring.append((a0, data))
                    r = self.rec
                    if r is not None and r["audio"] and not r["adone"]:
                        self._pump_audio(r)
                        keep = min(r["apos"], self.asamples - self.RING_SEC * self.RATE)   # まだ渡していない分は捨てない
                    else:
                        keep = self.asamples - self.RING_SEC * self.RATE
                    while self.ring and self.ring[0][0] + len(self.ring[0][1]) // 4 < keep:
                        self.ring.pop(0)
        except Exception as e:
            self.error = self.error or f"音声の受け取り: {e!r}"
        finally:
            with self.alock:
                r = self.rec
                if r is not None and r["audio"] and not r["adone"]:
                    r["adone"] = True
                    r["aq"].put(None)
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass

    # ----- 録画の開始と終了（番号で切り出すだけ）
    def begin(self, audio=True, delay_ms=0, drift=0.0, limit_frames=0):
        """今からのコマを、録画に入れ始める。戻り値は、受け渡しの情報。
        delay_ms：音声を遅らせる量（プラスなら、その分だけ前の音声から入れる＝音声が遅れる）
        drift：今の時点の、機器の時刻と音声の量のずれ（秒）。つないでからたまった分を、切り出す位置で合わせる"""
        r = {"N": None, "M": None, "S": None, "E": None, "audio": bool(audio), "vq": queue.Queue(), "overflow": False,
             "aq": queue.Queue(), "apos": 0, "vsent": 0, "asent": 0, "vmax": 0, "adone": not audio, "lost": False,
             "delay": delay_ms, "drift": drift, "pad": 0, "limit": int(limit_frames or 0), "auto": False}
        with self.vlock:
            r["N"] = self.vframes
            if audio:
                with self.alock:
                    s = int(round((r["N"] / self.FPS - delay_ms / 1000 - drift) * self.RATE))
                    r["S"] = s
                    first = self.ring[0][0] if self.ring else self.asamples
                    start = max(s, first)                       # とってある分より前は、無音で埋める（つないだ直後だけ起きる）
                    if start > s:
                        r["pad"] = start - s
                        r["aq"].put(bytes(4 * (start - s)))
                        r["asent"] += start - s
                    r["apos"] = start
                    self.rec = r
                    self._pump_audio(r)
            else:
                self.rec = r
        return r

    def end(self, r):
        """ここまでのコマで、録画を終える。音声は、同じ時刻まで入れてから閉じる"""
        with self.vlock:
            if r["M"] is None:
                r["M"] = self.vframes
                r["vq"].put(None)
        if r["audio"]:
            with self.alock:
                if r["E"] is None:
                    e = r["S"] + int(round((r["M"] - r["N"]) / self.FPS * self.RATE))
                    r["E"] = max(e, r["apos"])
                    self._pump_audio(r)

    def detach(self, r):
        with self.vlock:
            with self.alock:
                if self.rec is r:
                    self.rec = None


# ---- ドライバを通さない取り込み（v1.20.0 から。別のプログラムが USB から直接読み、このパソコン内の通信で渡してくれる） ----
DIRECT_NAME = "GV-USB2（ドライバを通さない取り込み）"
# 取得プログラムの入力端子の値（Muse から。2026-12-18）。コンポジットは、実機では未確認
DIRECT_INPUTS = [("S端子", "0x14"), ("コンポジット（未確認）", "0x00")]
DIRECT_INPUT = "0x14"                 # 取得プログラムに渡す入力の指定（録画の設定ファイルの direct_input で変えられる）
DIRECT_VHEAD = "<4sIdIIII"            # 映像の頭 32 バイト：印 GVF1・通し番号・届き終わった時刻・受け取ったバイト数・USB のエラー数・USB のフレーム番号・予備
DIRECT_AHEAD = "<4sdQII"              # 音声の頭 28 バイト：印 GVA1・届いた時刻・このかたまりより前のサンプル数・中身のバイト数・USB のフレーム番号
# 予備には、取得プログラムに --status-log を付けたときだけ、映像の信号の状態が入る（v1.32.0 から。0.2 秒おきに読んだ、いちばん新しい値）
#   0 ＝ 状態なし（古い取得プログラム・まだ読めていない） ／ 0x100 | 値 ＝ 読めた（値は TW9910 の 0x01 番） ／ 0x200 ＝ 読めなかった
# 値の見方（実機で確かめた分だけ使う）：0x80 が立つ ＝ 信号なし ／ 0x08 が落ちる ＝ 垂直の同期が外れている。
# 0x20（色の同期）は白黒の映像でも落ちるので、乱れとは数えない。0x10 は毎回変わる。0x40 は信号が切れても立ったまま
DIRECT_STATUS = True                  # 信号の状態を見るか（録画の設定ファイルの direct_status を false にすると、見ない）
# 取り込みの位置（取得プログラムの --vstart。gvusb2_capture.py v24 から）。機器が出している 244 行のうち、どの 240 行を取るか。
#   2 ＝ 今までどおり（各フィールドのいちばん上が、絵のない黒い行） ／ 3 ＝ 1 行下（黒い行のかわりに、下の絵を 1 行多く取る）
# 1 行下で取り込んでいる間は、取得プログラムが映像の頭の「予備」に 0x1000 を足す。絵の大きさ・画素の形・音声は変わらない
# 1 ＝ フル（v1.44.0 から。取得プログラムの --full。gvusb2_capture.py v25 から）：機器が出している行を全部取る（720x484）。
#   今までの 720x480 より、上に 4 行（絵のない黒い行）多い。絵のある 480 行は「1行下」と同じ（フルの 4〜483 行目）。
#   大きさは、取得プログラムが READY の行で知らせてくる（READY 720x484）。大きさの無い READY は 720x480
DIRECT_VSTARTS = [("今までどおり", 2), ("1行下（上の黒い行をなくす）", 3), ("フル（試験。720x484。機器が出す行を全部）", 1)]
DIRECT_FULL_SIZE = (720, 484)
DIRECT_FULL_CROP = (0, 2, 720, 480)   # フルの絵の中で、今までの 720x480 に当たる所（記録に残すだけ。横は、本当は 1 画素 右から。Muse の訂正と実測）
DIRECT_VSTART = 2
SIG_NAMES = {1: "同期の外れ", 2: "信号なし"}


def signal_kind(r):
    """映像の頭の「予備」から、信号の様子を出す。None ＝ 分からない ／ 0 ＝ ふつう ／ 1 ＝ 同期の外れ ／ 2 ＝ 信号なし"""
    if not r & 0x100:
        return None
    return 2 if r & 0x80 else (0 if r & 0x08 else 1)


def direct_python():
    """取得プログラムを動かす Python。このソフトが pythonw で動いていれば、同じ場所の python を使う"""
    exe = sys.executable or "python"
    d, name = os.path.split(exe)
    if name.lower().startswith("pythonw"):
        cand = os.path.join(d, "python" + name[7:])
        if os.path.isfile(cand):
            return cand
    return exe


# ---- 取得プログラムの置きかえ（v1.33.0 から）
# 取得プログラム（リポジトリの gvusb2 フォルダ）の、この版の本体と組になる版。 名前: (版の番号, 改行を LF にそろえた中身の SHA-256)
# 取得プログラムを選んであるフォルダのファイルが、これより古い版なら、置きかえるかを聞く（勝手には置きかえない）。
# gvusb2 フォルダのファイルを入れ替えたら、ここも直す（tools/release.py が、食い違っていたら止める）
CAPTURE_FILES = {
    "gvusb2_capture.py": (25, "5a926800f18fbd11a89bb6ed8b45ceedd4f9154b53e90b54f46184bc24220877"),
    "gvusb2_serve.py": (4, "3f5934ea5ca658db207da78d2b11cefef57e344a7024371e7fc1c6b2a726372b"),
    "gvusb2_gui.pyw": (8, "3308d8cdf69058dbfa900686bcdc41342a3b8251cf761a902866ba7fe50f9815"),
}
# 取得プログラムの中身（v1.34.0 から、本体に入れてある）。 名前: 中身を zlib で縮めて base64 にした文字。
# 中身は gvusb2 フォルダのファイルそのまま（改行を LF にそろえただけ）。tools/embed_capture.py が書く（手で書かない）
CAPTURE_BLOB = {
    "gvusb2_capture.py": (
        "eNrNPP1zG0Wyv+uvmFPqqF0iK9JKdhJXTFU+bHAREr/ESYpnXFuytLL3LO8K7cof+PwqsvnIZyUPCIELvAQIEA4IHBx3IQnhf3mK"
        "7OQn/oXX3TO7O/slG969qucCRTvT3dPT093T09OrXX/Y03Zae2ZMa49hLbLmijtnW6VMNpt9/vTAqZOHNLb5/q3expXdT2/+0Pv0"
        "O9a7emnzg/Xelfd6j67/+vBcw5xpOzMvss0Pv9786LODE+O/Pjy/qA1mMr3zlzevXB1m/16pmbOs2/mCeaDdzle9f97tdq5v3vil"
        "2zm3ee9ct/NL9+x65vHP8Pz65ns/DQs22OwiYGh6tdJ02y0j31xhU1tfvL157btpNtV7637vwo1u5+7TW9/A4/ixseMnXuqdva0U"
        "C0/Pfq9C08DAouNWWi7T/lyazjDmP5fYf5/9nMEcuusXnjx6iMN37j7++fLWz3e762+zInvy8aXH9y52O/dgho/vXcBBHrwNvEE7"
        "fO92LnbXrwAuzKR7tkOQd7d+/NHH7d3+S7dzhehfBHng3Fj47/GD97ud/+x2/oqf60D0O6bhWA+A5iMQVrfzZbdzAYbg6BoI7Q6w"
        "TYM/wPE735K0zhGJ1wG1zIit8703oO1b5KZzqff3L5G4zwQX2TA7ACJ7Ll9ZNAFvr1ZYLu8rsJdPvXya4QxOuey0WTNsXLPNG/eA"
        "erdzk+sADf8LEBPT4XSWKos4/r75F15jxaEZE+RdnQO5bL3+ce/Crd4/P4si/MmxLcDoblzrbnzd3XjY3bi1h2sXDIDKde7Bkzvv"
        "P730fRSxXl9oGrP5hj0L6PwBRbJ18zOYeLdzI4CXlQMEwax2o8Gld6fbuQwCEhNaf5umCPKEFftq897XIKxu5xauCsjryYNPnp7t"
        "IPSVq0Dx6a03ccWpu/fW51tX4fEDku456Nq6Bitxt/fGZ7SeQkOevv/95jefCPGDTWXMhaYNGlh1V5qGE37KL5kWfWEVhy25XidK"
        "y/tu+yivto224T047Zlmy64ajt/trPhf3bmWATZozfoN5oKPCWtnZDJgmWzE4+KMaR05elTJCnPN5ljbMfRGxXF1o9WyWyOTrbah"
        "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"
    ),
    "gvusb2_serve.py": (
        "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"
        "hkwS/gNT+iop"
    ),
    "gvusb2_gui.pyw": (
        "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"
    ),
}
CAPTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avs_maker_gvusb2")   # 本体の中の取得プログラムを書き出す場所


def capture_install(folder=None):
    """本体に入っている取得プログラムを、フォルダに書き出す（無いもの・中身が違うものだけ）。gvusb2_capture.py の場所を返す。
    本体のフォルダに書けないときは、一時フォルダに書き出す"""
    import base64
    import zlib
    last = None
    for target in ([folder] if folder else [CAPTURE_DIR, os.path.join(tempfile.gettempdir(), "avs_maker_gvusb2")]):
        try:
            os.makedirs(target, exist_ok=True)
            for name, (_ver, digest) in CAPTURE_FILES.items():
                path = os.path.join(target, name)
                try:
                    with open(path, "rb") as f:
                        if hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest() == digest:
                            continue
                except OSError:
                    pass
                data = zlib.decompress(base64.b64decode("".join(CAPTURE_BLOB[name])))
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"本体に入っている {name} が壊れています。「更新を確認」か、使い方ページから、本体を入れ直してください")
                with open(path, "wb") as f:
                    f.write(data)
            return os.path.join(target, "gvusb2_capture.py")
        except OSError as e:
            last = e
    raise OSError(f"取得プログラムを書き出せませんでした：{last}")


def capture_versions():
    """本体に入っている取得プログラムの版を、ひとことで"""
    return "・".join(f"{name} v{ver}" for name, (ver, _d) in CAPTURE_FILES.items() if name in CAPTURE_NEED)


CAPTURE_NEED = ("gvusb2_capture.py", "gvusb2_serve.py")     # 無いと動かないもの（gvusb2_gui.pyw は、あれば置きかえる）


def capture_file_version(data):
    """取得プログラムの頭の説明から、版の番号を読む（「v23」の 23）。読めなければ None"""
    m = re.search(rb"\bv(\d+)\b", data[:400])
    return int(m.group(1)) if m else None


def capture_updates(folder):
    """取得プログラムのフォルダを見て、置きかえる候補を返す [(名前, 今の版か None, 新しい版)]。
    古い版と分かるものと、無いと動かないのに無いものだけ。同じ版・新しい版・版が読めないものには触らない"""
    out = []
    for name, (ver, digest) in CAPTURE_FILES.items():
        path = os.path.join(folder, name)
        try:
            with open(path, "rb") as f:
                data = f.read().replace(b"\r\n", b"\n")
        except OSError:
            if name in CAPTURE_NEED:
                out.append((name, None, ver))
            continue
        if hashlib.sha256(data).hexdigest() == digest:
            continue
        have = capture_file_version(data)
        if have is not None and have < ver:
            out.append((name, have, ver))
    return out


def capture_fetch(name):
    """取得プログラムを 1つ取ってくる。中身が、この本体に書いてある SHA-256 と同じときだけ返す（改行を LF にそろえた bytes）"""
    data = _http_get(UPDATE_RAW + "gvusb2/" + name, timeout=30).replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != CAPTURE_FILES[name][1]:
        raise UpdateMismatch("取ってきたファイルが、この版のテープ工房と組になる版ではありません"
                             "（配る側が先に進んでいるか、途中で壊れています）。先に「更新を確認」で本体を新しくしてください")
    return data


def capture_replace(folder, todo, fetch=None):
    """候補を全部取ってきてから、置きかえる（1つでも取れなければ、何も変えない）。今のファイルは「(名前).old-v(版)」で残す。
    戻り値：置きかえた名前の一覧"""
    fetch = fetch or capture_fetch
    got = [(name, have, fetch(name)) for name, have, _ in todo]
    done = []
    for name, have, data in got:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            keep = f"{path}.old-v{have}" if have is not None else path + ".old"
            if os.path.exists(keep):
                keep += time.strftime("-%Y%m%d-%H%M%S")
            os.replace(path, keep)
        with open(path, "wb") as f:
            f.write(data)
        done.append(name)
    return done


def signal_summary(sig):
    """信号の乱れを、ひとことで（回数と、合わせた長さ）"""
    sec = sum(b - a for a, b, _ in sig) / LiveFeed.FPS
    return f"映像の信号の乱れ {len(sig)} 回（合わせて {sec:.1f} 秒）"


def build_direct_cmd(python, script, vport, aport, inp=DIRECT_INPUT, status=DIRECT_STATUS, vstart=DIRECT_VSTART):
    # --status-log は、古い取得プログラムでは読み飛ばされる（そのときは、信号の状態は「見ていない」になるだけ）
    # --vstart も同じ（古い取得プログラムでは、今までどおりの位置で録れる。結果に、そう書く）
    return [python, "-X", "utf8", "-u", script, "--serve", "--video-port", str(vport), "--audio-port", str(aport),
            "--input", str(inp)] + (["--status-log"] if status else []) + (["--vstart", "3"] if vstart == 3 else []) \
        + (["--full"] if vstart == 1 else [])


def yuyv_preview(buf, size=None, yvyu=False):
    """720 画素幅の YUYV（1コマ。ふつうは 720x480）から、プレビュー用の RGB を作る。上のフィールドだけ使う（くし状のぎざぎざを出さない）"""
    a = np.frombuffer(buf, dtype=np.uint8).reshape(-1, 1440)[0::2]
    y = a[:, 0::4]
    lut_y = np.clip((np.arange(256) - 16) * (255 / 219), 0, 255).astype(np.uint8)
    lut_c = np.clip((np.arange(256) - 128) * (255 / 224) + 128, 0, 255).astype(np.uint8)
    cb, cr = (a[:, 3::4], a[:, 1::4]) if yvyu else (a[:, 1::4], a[:, 3::4])     # フル（v25）は、色の 2つの並びが逆（Y V Y U）
    ycc = np.dstack((lut_y[y], lut_c[cb], lut_c[cr]))
    img = Image.fromarray(ycc, "YCbCr").convert("RGB").resize(size or (REC_SHOW_W, REC_SHOW_H), Image.BILINEAR)
    return img.tobytes()


class DirectFeed(LiveFeed):
    """ドライバを通さない取り込みのプログラムから、映像と音声を受け取る。録画の開始と終了は LiveFeed と同じ（番号で切り出すだけ）。
    ・映像：頭 32 バイト ＋ 1コマ。通し番号が飛んでいたら（取得側が落とした）、前のコマをもう1回入れて長さを保ち、位置を覚える
    ・音声：頭 28 バイト ＋ PCM。値はそのまま。取得側の数え方と、こちらが受け取った数が合うかを見る
    ・映像と音声の位置合わせ：届いた時刻から出す。時刻は遅れる向きにしか揺れないので、区切り（BLOCK サンプル）ごとに、
      いちばん早い受け取りを基準にする。off ＝「コマ番号 ÷ コマ数」と「サンプル番号 ÷ 48000」の時刻の差（秒）"""
    BLOCK = 96000                    # 位置合わせを出す区切り（2 秒ぶんの音声）
    FILL_MAX = 300

    def set_size(self, w=720, h=480, order=""):
        """取得側が知らせてきた 1コマの大きさ（READY 幅x高さ [並び]）。おかしな値なら 720x480 のまま。
        並び（yuyv か yvyu）が書いてなければ：720x480 は YUYV、フル（720x484）は YVYU。
        gvusb2_capture.py v25 のフルは、横の始まりを 1 画素ずらしているので、色の 2つ（U と V）が逆の順で届く
        （実機の試し録りと、同じコマの前の録画を比べて確かめた：そのまま読むと、赤と青が入れかわる）。値は変えず、読み方だけを合わせる"""
        if w == 720 and h % 2 == 0 and 400 <= h <= 600 and not self.size_evt.is_set():
            self.size = (w, h)
            self.FRAME = w * h * 2
            self.pixfmt = {"yuyv": "yuyv422", "yvyu": "yvyu422"}.get(order, "yvyu422" if (w, h) == DIRECT_FULL_SIZE else "yuyv422")
        self.size_evt.set()

    def __init__(self):
        super().__init__()
        self.t_open = time.time()
        self.filled = 0              # 取得側が落としたので、前のコマで埋めたコマ数
        self.fill_log = []           # その位置（こちらのコマ番号）
        self.bad_log = []            # 乱れた可能性のあるコマ（大きさが違う・USB のエラー）
        self.bad = 0
        self.vshift = False          # 取得側が、1 行下で取り込んでいると知らせてきたか
        self.pixfmt = "yuyv422"      # 1コマの中の並び（フルは yvyu422。set_size を参照）
        self.size = (720, 480)       # 1コマの大きさ（取得側が READY の行で知らせてくる。知らせが無ければ 720x480）
        self.FRAME = LiveFeed.FRAME
        self.size_evt = threading.Event()   # READY の行を読んだ（か、取得側が終わった）
        self.sig_known = False       # 取得側から、映像の信号の状態が届いているか
        self.sig_fail = False        # 取得側が、状態を読もうとして読めなかったことがあるか
        self.sig_now = None          # 今の信号の様子（signal_kind の値）
        self.sig_open = None         # 続いている乱れ（sig_log の中の1つ）
        self.sig_log = []            # 信号の乱れ [始まりのコマ, 終わりのコマ（続いていれば None）, 種類]。コマはこちらの番号
        self.agaps = []              # 取得側の数え方と合わなかった所 (こちらのサンプル番号, 差)
        self.sent_samples = None     # 取得側が数えた、ここまでのサンプル数
        self.mlock = threading.Lock()
        self.vmin = self.amin = float("inf")
        self.next_block = self.BLOCK
        self.blocks = []             # まだ画面側が読んでいない off の一覧
        self.offs = []               # 最近の off（録画を始めるときに使う）
        self.latest = None           # いちばん新しいコマ（プレビュー用）
        self.pv_event = threading.Event()
        self.on_preview = None       # プレビューの絵（RGB のバイト列）を受け取る関数
        self.mq = queue.Queue(maxsize=60)   # 音量メーター・音出し用。受け取る側が遅れたら捨てる（録画には関係しない）

    def start(self, audio=True):
        super().start(audio)
        threading.Thread(target=self._preview_loop, daemon=True).start()

    def close(self):
        super().close()
        self.pv_event.set()

    def offset(self):
        """今の off（秒）。まだ出せないときは None"""
        with self.mlock:
            if self.offs:
                recent = sorted(self.offs[-5:])
                return recent[len(recent) // 2]
            if self.vmin < float("inf") and self.amin < float("inf"):
                return self.amin - self.vmin + 1 / self.FPS
        return None

    def take_blocks(self):
        with self.mlock:
            out, self.blocks = self.blocks, []
        return out

    def _signal(self, n, r):
        """コマ n に付いてきた信号の状態を覚える。乱れが続いている間は、1つの区間にまとめる"""
        kind = signal_kind(r)
        if kind is None:                 # 状態なし・読めなかった：前の様子のまま（区間は切らない）
            if r & 0x200:
                self.sig_fail = True
            return
        self.sig_known = True
        self.sig_now = kind
        ev = self.sig_open
        if kind:
            if ev is None:
                ev = self.sig_open = [n, None, kind]
                if len(self.sig_log) < 5000:
                    self.sig_log.append(ev)
            elif kind > ev[2]:
                ev[2] = kind
        elif ev is not None:
            ev[1] = n
            self.sig_open = None

    def signal_events(self, N, M):
        """コマ N から M の手前までにかかる信号の乱れを、N からの番号で返す [(始まり, 終わりの次, 種類)]"""
        out = []
        for a, b, kind in list(self.sig_log):
            b = M if b is None else min(b, M)
            a = max(a, N)
            if a < b:
                out.append((a - N, b - N, kind))
        return out

    def _preview_loop(self):
        while self.alive:
            self.pv_event.wait(1.0)
            self.pv_event.clear()
            buf, cb = self.latest, self.on_preview
            if buf is None or cb is None:
                continue
            try:
                cb(yuyv_preview(buf, yvyu=getattr(self, "pixfmt", "yuyv422") == "yvyu422"))
            except Exception:
                pass

    def _deliver(self, buf):
        """1コマを数えて、録画中なら書く側へ渡す（LiveFeed の受け取りと同じ決まり）"""
        with self.vlock:
            idx = self.vframes
            self.vframes += 1
            r = self.rec
            if r is not None and r["M"] is None and idx >= r["N"]:
                if r["vq"].qsize() >= self.VQ_MAX:
                    r["M"] = idx
                    r["overflow"] = True
                    r["vq"].put(None)
                    return
                r["vq"].put(buf)
                r["vsent"] += 1
                r["vmax"] = max(r["vmax"], r["vq"].qsize())
                if r["limit"] and r["vsent"] >= r["limit"]:
                    r["M"] = idx + 1
                    r["auto"] = True
                    r["vq"].put(None)

    @staticmethod
    def _recv(conn, n):
        buf = bytearray(n)
        view, got = memoryview(buf), 0
        while got < n:
            k = conn.recv_into(view[got:], n - got)
            if not k:
                raise EOFError
            got += k
        return buf

    def _read_video(self):
        import struct
        conn, T = None, 1 / self.FPS
        hsize = struct.calcsize(DIRECT_VHEAD)
        expect, prev = None, None
        try:
            conn, _ = self.vsrv.accept()
            self.vsrv.close()
            conn.settimeout(None)
            self.size_evt.wait(15)       # 1コマの大きさが分かってから読み始める（取得側は、READY を出してからコマを送る）
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * self.FRAME)
            while True:
                mark, idx, t, nbytes, errs, _usb, sig = struct.unpack(DIRECT_VHEAD, self._recv(conn, hsize))
                if mark != b"GVF1":
                    raise ValueError(f"映像の頭の印が違います（{bytes(mark)!r}）")
                buf = self._recv(conn, self.FRAME)
                if expect is not None and idx > expect and prev is not None:
                    for _ in range(min(idx - expect, self.FILL_MAX)):       # 取得側が落としたコマ：前のコマで埋める
                        if len(self.fill_log) < 5000:
                            self.fill_log.append(self.vframes)
                        self.filled += 1
                        self._deliver(prev)
                expect = idx + 1
                n = self.vframes
                if nbytes != self.FRAME or errs:
                    self.bad += 1
                    if len(self.bad_log) < 5000:
                        self.bad_log.append(n)
                if sig:
                    self.vshift = bool(sig & 0x1000)
                    self._signal(n, sig)
                with self.mlock:
                    self.vmin = min(self.vmin, t - n * T)
                self._deliver(buf)
                prev = buf
                self.latest = buf
                self.pv_event.set()
        except (OSError, EOFError) as e:
            self.error = self.error or f"映像の受け取り: {e!r}"
        except Exception as e:
            self.error = self.error or f"映像の受け取り（想定外）: {e!r}"
        finally:
            self.alive = False
            with self.vlock:
                r = self.rec
                if r is not None and r["M"] is None:
                    r["M"] = self.vframes
                    r["lost"] = True
                    r["vq"].put(None)
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass

    def _read_audio(self):
        import struct
        conn = None
        hsize = struct.calcsize(DIRECT_AHEAD)
        base = None
        try:
            conn, _ = self.asrv.accept()
            self.asrv.close()
            conn.settimeout(None)
            while True:
                mark, t, before, nbytes, _usb = struct.unpack(DIRECT_AHEAD, self._recv(conn, hsize))
                if mark != b"GVA1":
                    raise ValueError(f"音声の頭の印が違います（{bytes(mark)!r}）")
                if nbytes % 4 or nbytes > 1 << 24:
                    raise ValueError(f"音声のかたまりの大きさが変です（{nbytes}）")
                if not nbytes:
                    continue
                data = bytes(self._recv(conn, nbytes))
                with self.alock:
                    a0 = self.asamples
                    if base is None:
                        base = before - a0
                    elif before - base != a0 and len(self.agaps) < 500:
                        self.agaps.append((a0, before - base - a0))
                        base = before - a0
                    self.asamples += nbytes // 4
                    self.sent_samples = before + nbytes // 4
                    self.ring.append((a0, data))
                    r = self.rec
                    if r is not None and r["audio"] and not r["adone"]:
                        self._pump_audio(r)
                        keep = min(r["apos"], self.asamples - self.RING_SEC * self.RATE)
                    else:
                        keep = self.asamples - self.RING_SEC * self.RATE
                    while self.ring and self.ring[0][0] + len(self.ring[0][1]) // 4 < keep:
                        self.ring.pop(0)
                    end = self.asamples
                with self.mlock:
                    self.amin = min(self.amin, t - end / self.RATE)
                    if end >= self.next_block:
                        self.next_block = end + self.BLOCK
                        if self.vmin < float("inf"):
                            off = self.amin - self.vmin + 1 / self.FPS
                            self.blocks.append(off)
                            self.offs.append(off)
                            del self.offs[:-5]
                        self.vmin = self.amin = float("inf")
                try:
                    self.mq.put_nowait(data)
                except queue.Full:
                    pass
        except Exception as e:
            self.error = self.error or f"音声の受け取り: {e!r}"
        finally:
            with self.alock:
                r = self.rec
                if r is not None and r["audio"] and not r["adone"]:
                    r["adone"] = True
                    r["aq"].put(None)
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass


def write_log_lines(r):
    """結果に出す、書く側の様子（1コマ渡すのにかかった最長の時間と、待ちが増えた所）"""
    out = [f"書く側に 1コマ渡すのにかかった最長の時間: {r.get('wslow', 0.0):.2f} 秒 ／ 音声は {r.get('aslow', 0.0):.2f} 秒"
           f"（音声の待ちの最大 {r.get('amax', 0)} 個）"]
    log = [e for e in r.get("wlog", []) if e[2] > 1 and (e[3] >= 30 or e[4] >= 0.25)]
    if log:
        out.append("書く側が遅れた所（録画の時間／渡したコマ／待ち／かかった秒）: " + "、".join(
            f"{fmt_clock(e[0])} {e[1]} {e[2]:,}コマ目 待ち{e[3]} {e[4]:.2f}秒" for e in log[:16])
            + (f" ほか {len(log) - 16} 件（記録の .json に全部あります）" if len(log) > 16 else ""))
    ws = [e for e in r.get("wsum", []) if e[1] >= 30 or e[2] >= 0.25]
    if ws:
        # v1.55.2：遅れが続いた時間帯（10 秒ごとのまとめを、間が 30 秒以内ならひとつづきに）
        spans = []
        for k, q, s in ws:
            if spans and k - spans[-1][1] <= 30:
                spans[-1][1] = k + 10
                spans[-1][2] = max(spans[-1][2], q)
                spans[-1][3] = max(spans[-1][3], s)
            else:
                spans.append([k, k + 10, q, s])
        out.append("書く側が遅れていた時間帯（10 秒きざみ）: " + "、".join(
            f"{fmt_clock(a)}〜{fmt_clock(b)}（待ちの最大 {q}・最長 {s:.2f}秒）" for a, b, q, s in spans[:12])
            + (f" ほか {len(spans) - 12} か所" if len(spans) > 12 else ""))
    return out


def live_writers(r, proc, asrv):
    """受け渡しの列から、ファイルに書く ffmpeg へ流す2本のスレッドを動かす（映像は標準入力、音声はこのパソコン内の通信）。
    書く側が先に終わってしまったときも、列は空にし続ける（つないでいる ffmpeg を詰まらせないため）"""
    # 書く側の様子の記録（詰まったとき、いつから・どちら側で・どのくらい、を後から読めるように。録画の中身には関係しない）
    r.update({"wlog": [], "wsum": [], "wframes": 0, "wslow": 0.0, "aslow": 0.0, "amax": 0, "wt0": time.time()})
    lock = threading.Lock()

    def note(kind, took, q):
        # v1.55.2：くわしい行は 6000 行まで（前は 240 行で、長い詰まりの終わりが残らなかった）。
        # それとは別に、10 秒ごとのまとめ（その 10 秒の、映像の待ちの最大と、いちばん長くかかった秒）を残す。
        # まとめは、遅れがあった 10 秒だけ。詰まりがいつ解けたかは、まとめの最後の行で分かる
        t = time.time() - r["wt0"]
        with lock:
            if len(r["wlog"]) < 6000:
                r["wlog"].append([round(t, 2), kind, r["wframes"], q, round(took, 3)])
            k = int(t // 10) * 10
            vq = q if kind == "映像" else 0
            ws = r["wsum"]
            if ws and ws[-1][0] == k:
                ws[-1][1] = max(ws[-1][1], vq)
                ws[-1][2] = max(ws[-1][2], round(took, 3))
            elif len(ws) < 3000:
                ws.append([k, vq, round(took, 3)])

    def video():
        ok = True
        level = 0
        while True:
            buf = r["vq"].get()
            if buf is None:
                break
            if ok:
                try:
                    t = time.time()
                    proc.stdin.write(buf)
                    took = time.time() - t
                    r["wframes"] += 1
                    if r["wframes"] > 1:                      # 最初の 1コマは、書く側の ffmpeg が立ち上がるのを待つ分なので、数えない
                        r["wslow"] = max(r["wslow"], took)
                    q = r["vq"].qsize()
                    if took >= 0.25 or q // 30 != level:      # 1コマ渡すのに 0.25 秒以上かかった／待ちが 30 コマきざみで変わった
                        level = q // 30
                        note("映像", took, q)
                except (OSError, ValueError):
                    ok = False
                    r["failed"] = True
        r["vstate"] = "映像を渡し終えて、閉じるところ"
        try:
            proc.stdin.close()
            r["vstate"] = "映像を渡し終えて、閉じた"
        except (OSError, ValueError) as e:
            r["vstate"] = f"映像を閉じるときに失敗: {e!r}"

    def audio():
        conn = None
        r["astate"] = "書く側の ffmpeg がつなぎに来るのを待っている"
        try:
            conn, _ = asrv.accept()
            conn.settimeout(None)
            r["astate"] = "音声を渡している"
        except OSError as e:
            r["failed"] = True
            r["astate"] = f"書く側の ffmpeg がつなぎに来なかった: {e!r}"
        finally:
            try:
                asrv.close()
            except OSError:
                pass
        while True:
            data = r["aq"].get()
            if data is None:
                break
            if conn is not None:
                try:
                    t = time.time()
                    conn.sendall(data)
                    took = time.time() - t
                    r["aslow"] = max(r["aslow"], took)
                    q = r["aq"].qsize()
                    r["amax"] = max(r["amax"], q)
                    if took >= 0.25:
                        note("音声", took, q)
                except OSError:
                    conn = None
                    r["failed"] = True
        if conn is not None:
            r["astate"] = "音声を渡し終えて、閉じるところ"
            try:
                conn.shutdown(socket.SHUT_WR)
                conn.close()
                r["astate"] = "音声を渡し終えて、閉じた"
            except OSError as e:
                r["astate"] = f"音声を閉じるときに失敗: {e!r}"
    r["vstate"] = "映像を渡している"
    r["astate"] = "音声なし"
    threading.Thread(target=video, daemon=True).start()
    if r["audio"]:
        threading.Thread(target=audio, daemon=True).start()


def build_live_capture_cmd(ffmpeg, video, audio, video_pin=None, audio_pin=None, vport=0, aport=0,
                           meter_port=None, progress="pipe:2", preview=True, audio_buf=0):
    """機器につなぎっぱなしにする ffmpeg のコマンド。
    出力は順に：①無圧縮の映像（コマの足し引き済み）②音声（頭の無音だけ入れたもの。値は機器のまま）
    ③プレビュー用の小さい映像 ④音量メーター・音出し用 ⑤音声の時刻を測るための、どこにも書かない出力"""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "info" if audio else "warning", "-progress", progress, "-nostats"]
    cmd += record_input_args(video, audio, video_pin, audio_pin, audio_buf=audio_buf)
    cmd += ["-map", "0:v", "-c:v", "rawvideo", "-pix_fmt", "yuyv422", "-fps_mode", "cfr", "-r", REC_FPS,
            "-flush_packets", "1", "-f", "rawvideo", f"tcp://127.0.0.1:{vport}"]
    if audio:
        cmd += ["-map", "0:a", "-af", record_audio_filter(0), "-c:a", "pcm_s16le",
                "-flush_packets", "1", "-f", "s16le", f"tcp://127.0.0.1:{aport}"]
    if preview:
        cmd += preview_output_args(audio, meter_port)
    if audio:
        cmd += ["-map", "0:a", "-af", "ashowinfo", "-c:a", "pcm_s16le", "-f", "null", "-"]
    return cmd


def build_live_writer_cmd(ffmpeg, out_path, codec_args, audio_port=None, progress="pipe:2", size=None, pixfmt=None, meta=()):
    """つなぎっぱなしの ffmpeg から受け取った映像と音声を、圧縮して AVI に書く ffmpeg のコマンド。
    映像は標準入力から、音声はこのパソコン内の通信から読む。コマは来たまま（足し引きしない）、音声は値をそのまま書く"""
    cmd = [ffmpeg, "-hide_banner", "-y", "-loglevel", "warning", "-progress", progress, "-nostats",
           "-thread_queue_size", "1024", "-f", "rawvideo", "-pixel_format", pixfmt or "yuyv422", "-video_size", size or REC_SIZE,
           "-framerate", REC_FPS, "-i", "pipe:0"]
    if audio_port:
        cmd += ["-thread_queue_size", "1024", "-f", "s16le", "-ar", "48000", "-ac", "2",
                "-i", f"tcp://127.0.0.1:{audio_port}"]
    cmd += ["-map", "0:v"] + (["-map", "1:a"] if audio_port else [])
    cmd += list(codec_args) + ["-fps_mode", "passthrough"]
    if audio_port:
        cmd += ["-c:a", "pcm_s16le"]
    return cmd + list(meta) + [out_path]


class AudioClock:
    """ashowinfo の知らせ（音声のかたまりごとの「時刻」と「サンプルの数」）から、音声の様子を測る。
    ・start：最初のかたまりの時刻（映像の始まりを 0 として、音声が何秒遅れて始まったか）
    ・drift：時刻の進み −（受け取ったサンプルの数 ÷ 周波数）。プラスなら、時刻のわりに音が足りない
            （機器の音声の時計が遅い、または途中で抜けた）。マイナスなら、音が多い
    ・gaps：前のかたまりの終わりと、次のかたまりの時刻が 5 ミリ秒以上ずれた回数（途切れ・重なり）。
            GV-USB2 は、時刻が 0.010 秒きざみで行き来することがある（実機で確認）
    ・short：サンプルの数が、いつもの数（最初のかたまりの数）より少ないかたまりの数。short_total はその合計（秒）"""
    LINE = re.compile(r"pts_time:\s*(-?[0-9.]+).*?rate:\s*(\d+).*?nb_samples:\s*(\d+)")

    def __init__(self):
        self.start = None
        self.end = None          # 最後のかたまりの終わりの時刻
        self.samples = 0
        self.rate = 48000
        self.gaps = 0
        self.gap_total = 0.0
        self.gap_list = []       # (時刻, 飛んだ秒数)。多すぎるときは、最初の 500 回まで
        self.nominal = None      # いつものサンプルの数（最初のかたまりの数）
        self.short = 0
        self.short_samples = 0
        self.short_list = []     # サンプルの少ないかたまりが来た時刻（音がプツッとなりうる位置）。多すぎるときは最初の 20000 個まで
        self.curve = []          # (時刻, そのときのずれ)。ずれが 0.002 秒変わるごとに1点。あとで映像を音声に合わせるときの元になる
        self.count = 0
        self.sizes = {}          # かたまりの大きさ（サンプルの数）ごとの個数。受け取りの大きさを変えて調べるときに見る
        # 傾き（1秒あたり、どれだけずれていくか）を、全部のかたまりから最小二乗で出すための合計
        self.sx = self.sy = self.sxx = self.sxy = self.syy = 0.0
        self.rows = []           # (時刻, サンプルの数) の一覧。「くわしい記録」を残すときに書き出す（1時間で約7万行）
        self.keep_rows = True
        self.tail = []           # いちばん新しいほうのかたまりの、サンプルの数（確かめ算で、届く途中の分を見分けるのに使う）
        self.last = None         # いちばん新しいかたまり (時刻, 周波数, サンプルの数)

    def feed(self, line):
        """ffmpeg の1行を見る。ashowinfo の行なら True（測るのに使ったので、ほかの知らせには混ぜない）"""
        if "ashowinfo" not in line:
            return False
        m = self.LINE.search(line)
        if not m:
            return True
        t, rate, n = float(m.group(1)), int(m.group(2)), int(m.group(3))
        if rate <= 0 or n <= 0:
            return True
        self.last = (t, rate, n)
        self.feed_values(t, rate, n)
        return True

    def feed_values(self, t, rate, n):
        """音声のかたまり1つ（時刻・周波数・サンプルの数）を数える"""
        self.rate = rate
        if self.start is None:
            self.start = t
        elif self.end is not None and abs(t - self.end) >= 0.005:
            self.gaps += 1
            self.gap_total += t - self.end
            if len(self.gap_list) < 500:
                self.gap_list.append((round(t, 3), round(t - self.end, 4)))
        if self.nominal is None:
            self.nominal = n
        elif n < self.nominal:
            self.short += 1
            self.short_samples += self.nominal - n
            if len(self.short_list) < 20000:
                self.short_list.append(round(t, 2))
        if self.keep_rows:
            self.rows.append((t, n))
        x = self.samples / rate                  # サンプルの数から数えた時間
        y = (t - self.start) - x                 # 機器の時刻との差
        if (not self.curve or abs(y - self.curve[-1][1]) >= 0.002) and len(self.curve) < 20000:
            self.curve.append((round(t, 3), round(y, 4)))
        self.sx += x
        self.sy += y
        self.sxx += x * x
        self.sxy += x * y
        self.syy += y * y
        self.end = t + n / rate
        self.samples += n
        self.count += 1
        if n in self.sizes or len(self.sizes) < 200:
            self.sizes[n] = self.sizes.get(n, 0) + 1
        self.tail.append(n)
        del self.tail[:-24]

    def size_text(self, top=4):
        """かたまりの大きさの内訳（多い順に top 種類まで）。例：「2400 サンプル × 5,812 個、2396 × 187 個」"""
        items = sorted(self.sizes.items(), key=lambda kv: -kv[1])
        text = "、".join((f"{n:,} サンプル × {c:,} 個" if i == 0 else f"{n:,} × {c:,} 個") for i, (n, c) in enumerate(items[:top]))
        return text + (f" ほか {len(items) - top} 種類" if len(items) > top else "")

    @property
    def slope(self):
        """1秒あたりのずれ（全体の傾き）。かたまりが少ないうちは None"""
        n = self.count
        den = n * self.sxx - self.sx * self.sx
        if n < 200 or den <= 0:
            return None
        return (n * self.sxy - self.sx * self.sy) / den

    @property
    def jitter(self):
        """傾きを引いたあとに残る、時刻のばらつき（標準偏差・秒）。機器が付ける時刻そのものの粗さ"""
        n, b = self.count, self.slope
        if b is None:
            return None
        a = (self.sy - b * self.sx) / n
        var = (self.syy - a * self.sy - b * self.sxy) / n
        return math.sqrt(max(var, 0.0))

    @property
    def drift(self):
        if self.start is None or self.end is None:
            return None
        return (self.end - self.start) - self.samples / self.rate

    @property
    def short_total(self):
        return self.short_samples / self.rate


def audio_untouched_check(ck, delay_ms, file_audio_sec):
    """録れたファイルの音声の長さが、「頭の無音 ＋ 機器から届いた音声」と合っているか。
    (頭の無音の秒数, 届いた音声の秒数, ファイルの音声 − その合計)。測れないときは None。
    差が 0 なら、途中には何も足されていない・削られていない（頭がマイナスのときは、その分だけ頭を切ってある）"""
    if file_audio_sec is None or ck.start is None or not ck.samples:
        return None
    head = ck.start + (delay_ms or 0) / 1000
    got = ck.samples / ck.rate
    return head, got, file_audio_sec - (head + got)


def live_untouched_check(received, ck):
    """つなぎっぱなしのときの、無加工の確かめ算。
    受け取った音声のサンプル数（received）が、「頭の無音 ＋ 機器から届いた分」と合っているか。
    知らせ（ashowinfo）のほうが少し先に進んでいることがあるので、いちばん新しい何個かのかたまりは、届く途中として認める。
    戻り値：(頭の無音のサンプル数, 機器から届いたサンプル数, 届く途中のかたまりの数, 合わない分のサンプル数)。合えば最後が 0"""
    head = max(0, int(round((ck.start or 0.0) * ck.rate)))
    diff = received - head - ck.samples
    acc, best = 0, (0, diff)
    for k in range(len(ck.tail) + 1):
        if abs(diff + acc) <= 2:
            return head, ck.samples, k, 0
        if abs(diff + acc) < abs(best[1]):
            best = (k, diff + acc)
        if k < len(ck.tail):
            acc += ck.tail[-1 - k]
    return head, ck.samples, best[0], best[1]


def fmt_clock(sec):
    """秒 → 「時:分:秒」（録画の中の位置を示すため）"""
    sec = int(max(0, sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def load_rec_settings():
    try:
        with open(REC_SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def settle_file(path, timeout=60.0):
    """録れたファイルを、ディスクへ書き切らせる（Windows がメモリにためている分を書かせる。中身は変えない）。v1.70.0
    戻り値：True = 書き切った ／ False = できなかった ／ None = 時間内に終わらなかった"""
    box = {}

    def work():
        try:
            fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            box["ok"] = True
        except OSError as ex:
            box["ok"], box["why"] = False, str(ex)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    return box.get("ok")


READ_CHECK_AT = (0.25, 0.5, 0.75)     # 録画のあとに読んでみる位置（長さに対する割合）。ほかに、終わりの 2 秒手前


def read_check(ffmpeg, path, seconds, timeout=40.0):
    """録れたファイルの途中と終わり近くのコマを、実際に 1コマずつ読んでみる。v1.70.0
    戻り値：[(位置の秒, 読めたか)]。調べられなければ []"""
    if not ffmpeg or not seconds or seconds < 20:
        return []
    out = []
    for t in [seconds * f for f in READ_CHECK_AT] + [seconds - 2.0]:
        try:
            r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", path, "-map", "0:v:0", "-frames:v", "1",
                                "-vf", "scale=64:48", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                               capture_output=True, timeout=timeout, creationflags=NOCONSOLE)
            out.append((t, len(r.stdout) == 64 * 48))
        except subprocess.TimeoutExpired:
            out.append((t, False))
        except OSError:
            return []
    return out


def probe_recording(ffprobe, path):
    """録れたファイルの、映像のコマ数・長さと、音声の長さ（ずれを見るため）。分からない所は None"""
    out = {"frames": None, "vdur": None, "adur": None, "codec": None}
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-count_packets", "-show_entries",
                            "stream=codec_type,codec_name,nb_read_packets,nb_frames,sample_rate,duration",
                            "-of", "json", path],
                           capture_output=True, timeout=600, creationflags=NOCONSOLE)
        for st in json.loads(r.stdout.decode("utf-8", errors="replace") or "{}").get("streams", []):
            dur = float(st["duration"]) if st.get("duration") not in (None, "N/A") else None
            if st.get("codec_type") == "video" and out["frames"] is None:
                out["codec"] = st.get("codec_name")
                out["vdur"] = dur
                if str(st.get("nb_read_packets", "")).isdigit():
                    out["frames"] = int(st["nb_read_packets"])
            elif st.get("codec_type") == "audio" and out["adur"] is None:
                # AVI の無圧縮音声は、長さが出ないことがある。そのときは、サンプルの数 ÷ 周波数で出す
                if dur is None and str(st.get("nb_frames", "")).isdigit() and str(st.get("sample_rate", "")).isdigit():
                    dur = int(st["nb_frames"]) / int(st["sample_rate"])
                out["adur"] = dur
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        pass
    return out


# ---- 録れた映像の乱れを探す（v1.30.0 から。見るだけ。目安） ----
# 1本の横の筋：その行だけが、同じフィールドの上下の行・となりの行（もう片方のフィールド）・前後のコマのどれとも違う所が、横に続く
STREAK_TH = 28           # 明るさの差（元の値で）
STREAK_RUN = 14          # 横に続く画素の数
STREAK_TOP, STREAK_BOT = 6, 14   # 上と下の端は見ない（下はヘッドの切り替えのノイズが入る）
STREAK_FPS = 30000 / 1001
STREAK_BIG = 50          # 1コマに筋のある行がこれ以上なら「大きな乱れの候補」（v1.43.0 までは 10。実機の 30 分のアニメで、ふつうの絵が 41 行まで出た）


def streak_rows(P, F, N):
    """前・今・次の 3コマ（720x480 の明るさ）から、今のコマで筋になっている行の番号を返す"""
    H = F.shape[0]
    G = F.astype(np.int16)
    rows = []

    def both(a, b):                # 両方に対して同じ向きにずれている分だけ
        return np.where((a > 0) == (b > 0), np.minimum(np.abs(a), np.abs(b)), 0)
    for par in (0, 1):
        f, pp, nn = G[par::2], P[par::2].astype(np.int16), N[par::2].astype(np.int16)
        c = f[1:-1]
        y = np.arange(1, f.shape[0] - 1) * 2 + par
        yc = np.clip(y, 1, H - 2)
        hit = ((both(c - f[:-2], c - f[2:]) > STREAK_TH) & (both(c - pp[1:-1], c - nn[1:-1]) > STREAK_TH)
               & (both(G[yc] - G[yc - 1], G[yc] - G[yc + 1]) > STREAK_TH)).astype(np.int16)
        cs = np.cumsum(hit, axis=1)
        run = ((cs[:, STREAK_RUN:] - cs[:, :-STREAK_RUN]) >= STREAK_RUN).any(axis=1)
        rows += [int(v) for v in y[run] if STREAK_TOP <= v < H - STREAK_BOT]
    return sorted(rows)


def scan_streaks(ffmpeg, path, prog=None):
    """動画を頭から終わりまで読んで、筋のあるコマを集める。動画は変えない。
    戻り値: {"frames", "big": [[始めのコマ, 終わりのコマ, 行のいちばん多い数], …], "small": [[コマ, [行…]], …]}"""
    W, H = 720, 480
    proc = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", path, "-an",
                             "-vf", f"extractplanes=y,crop={W}:{H}:0:0", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOCONSOLE)
    buf, i, big, small = [], 0, [], []
    try:
        while True:
            b = proc.stdout.read(W * H)
            if len(b) < W * H:
                break
            buf.append(np.frombuffer(b, dtype=np.uint8).reshape(H, W))
            if len(buf) == 3:
                rows, n = streak_rows(*buf), i - 1               # 見ているのは、まん中のコマ
                if len(rows) >= STREAK_BIG:
                    if big and n - big[-1][1] <= 30:            # 1 秒以内に続くものは、ひとまとめ
                        big[-1][1], big[-1][2] = n, max(big[-1][2], len(rows))
                    else:
                        big.append([n, n, len(rows)])
                elif rows:
                    small.append([n, rows])
                buf.pop(0)
            i += 1
            if prog is not None:
                prog["done"] = i
                if prog.get("stop"):
                    break
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        err = proc.stderr.read().decode("utf-8", errors="replace")
        proc.wait()
    if i < 3:
        raise RuntimeError(err.strip()[-300:] or "映像を読めませんでした（720x480 の録画だけ調べられます）")
    return {"frames": i, "big": big, "small": small}


def streak_report(path, res, fps=STREAK_FPS):
    """調べた結果を、文にする"""
    def at(n):
        return f"{fmt_clock(n / fps)}（コマ {n:,}）"
    lines = [f"avs-maker v{APP_VERSION} ／ 映像の乱れを調べた結果（目安）", f"ファイル: {path}",
             f"調べたコマ: {res['frames']:,}（{fmt_clock(res['frames'] / fps)}）", ""]
    big, small = res["big"], res["small"]
    lines.append(f"■ 大きな乱れの候補（1コマに、横の筋が {STREAK_BIG} 行以上）: {len(big)} か所")
    lines.append("  ※ テープの頭や終わりのノイズの帯は、ここに出ます。絵の側のもの（字・光・細かい模様）でも出ることがあります。")
    for a, b, k in big[:200]:
        lines.append(f"  {at(a)}" + (f" 〜 {at(b)}" if b > a else "") + f"　筋 最大 {k} 行")
    if len(big) > 200:
        lines.append(f"  …ほか {len(big) - 200} か所（記録の .json に全部あります）")
    lines += ["", f"■ 細い筋の候補（1コマに 1〜{STREAK_BIG - 1} 行）: {len(small)} コマ",
              "  ※ アニメの光・キラキラ・字・細い横線・速い動きでも出ます（実機の録画で確かめたら、ほとんどが絵の側のものでした）。",
              "     ドロップアウトかどうかは、その場面を目で見て確かめてください。"]
    for n, rows in small[:40]:
        lines.append(f"  {at(n)}　行 {', '.join(str(r) for r in rows[:6])}" + (" …" if len(rows) > 6 else ""))
    if len(small) > 40:
        lines.append(f"  …ほか {len(small) - 40} コマ（記録の .json に全部あります）")
    lines += ["", "見ているのは明るさだけです。色だけの乱れ・画面全体のゆがみ・音の乱れは見つけられません。動画は変えていません。"]
    return "\n".join(lines) + "\n"


# ---- 外で取り込んだファイルをまとめる（v1.19.0 から。ドライバを通さない取り込みの .avi・.wav・.json を、1つの AVI にする） ----
IMPORT_RATE = 48000
IMPORT_SPF = IMPORT_RATE * 1001 / 30000      # 1コマあたりのサンプル数（1601.6）
IMPORT_FRAME_BYTES = 720 * 480 * 2
IMPORT_HEAD_SEC = 30.0                       # 頭の位置は、最初の 30 秒の時刻から見積もる


def import_paths(path):
    """.json・.avi・.wav のどれを選んでも、同じ名前の3つのファイルの場所を返す"""
    base = os.path.splitext(path)[0]
    return {k: f"{base}.{k}" for k in ("avi", "wav", "json")}


def import_analyze(meta):
    """取り込みの記録（.json）から、頭の位置・落としたコマ・乱れたコマ・コマの間の空き・映像と音声の速さの比を出す。
    head = 「映像のコマ 0 の始まり」に当たる、音声のサンプルの番号（+ なら音声のほうが先に始まっている）。分からなければ None。
    時刻は「パソコンが受け取った時刻」で、遅れる向きにしか揺れないので、いちばん早い受け取りを基準にする"""
    T = 1001 / 30000
    ft = [float(t) for t in (meta.get("frame_times") or [])]
    am = [(float(a[0]), int(a[1])) for a in (meta.get("audio_marks") or []) if len(a) >= 2]
    out = {"frames": len(ft), "dropped": sorted({int(n) for n in (meta.get("dropped_frames") or [])}),
           "bad": [], "gaps": [], "head": None, "spf": None, "audio_samples": am[-1][1] if am else None}
    for n, st in enumerate(meta.get("frame_stats") or []):
        try:
            if int(st[0]) != IMPORT_FRAME_BYTES or int(st[1]) > 0:
                out["bad"].append(n)
        except (TypeError, ValueError, IndexError):
            pass
    for n in range(1, len(ft)):
        if ft[n] - ft[n - 1] > 1.5 * T:
            out["gaps"].append((n, round(ft[n] - ft[n - 1], 4)))
    if len(ft) >= 10 and len(am) >= 10:
        b0 = min(t - n * T for n, t in enumerate(ft) if t <= ft[0] + IMPORT_HEAD_SEC)
        a0 = min(t - k / IMPORT_RATE for t, k in am if t <= am[0][0] + IMPORT_HEAD_SEC)
        out["head"] = int(round((b0 - T - a0) * IMPORT_RATE))
    if len(ft) >= 600 and len(am) >= 600 and ft[-1] - ft[0] >= 20 and am[-1][0] - am[0][0] >= 20:
        try:
            if HAS_IMG:
                va = np.polyfit(np.array([t for t, _ in am]), np.array([k for _, k in am], dtype=float), 1)[0]
                vv = np.polyfit(np.array(ft), np.arange(len(ft), dtype=float), 1)[0]
            else:
                va = (am[-1][1] - am[0][1]) / (am[-1][0] - am[0][0])
                vv = (len(ft) - 1) / (ft[-1] - ft[0])
            if va > 0 and vv > 0:
                out["spf"] = float(va / vv)
        except (ValueError, ZeroDivisionError):
            pass
    return out


def import_cut(head, delay_ms, total, frames):
    """音声の切り出し方を決める。値は変えず、頭を切る（skip）か、頭に無音を足す（pad）だけ。
    終わりは、映像の長さ（コマ数 × 1601.6）を超えた分だけ切る。足りないときは、そのまま"""
    shift = int(head or 0) - int(round(delay_ms * IMPORT_RATE / 1000))
    skip, pad = (shift, 0) if shift >= 0 else (0, -shift)
    skip = min(skip, total)
    want = int(round(frames * IMPORT_SPF)) if frames else None
    if want is not None:
        pad = min(pad, want)
    copy = total - skip
    if want is not None:
        copy = max(0, min(copy, want - pad))
    return {"skip": skip, "pad": pad, "copy": copy, "tail": total - skip - copy, "want": want}


def build_import_cmd(ffmpeg, avi, out):
    """映像はそのまま写し（-c:v copy）、音声は標準入力から受け取った PCM をそのまま入れる。フィルターは1つも通さない"""
    return [ffmpeg, "-hide_banner", "-y", "-loglevel", "error", "-i", avi,
            "-f", "s16le", "-ar", str(IMPORT_RATE), "-ac", "2", "-i", "pipe:0",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "pcm_s16le", out]


def merge_capture(ffmpeg, avi, wav, out, head, delay_ms, frames, prog=None):
    """取り込んだ .avi（映像だけ）と .wav を、1つの AVI にまとめる。元の2つのファイルは変えない。
    渡した音声の SHA-256 と、できたファイルから読み直した音声の SHA-256 を返す（同じなら、1サンプルも変わっていない）"""
    import wave
    prog = prog if prog is not None else {}
    try:
        w = wave.open(wav, "rb")
    except (wave.Error, EOFError) as e:
        raise RuntimeError(f"音声のファイル（.wav）を開けません：{e}")
    with w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (IMPORT_RATE, 2, 2):
            raise RuntimeError("音声のファイルが 48000Hz・2ch・16bit ではありません。")
        total = w.getnframes()
        if total <= 0:
            raise RuntimeError("音声のファイルの長さが 0 です（取り込みが途中で強制終了されて、閉じられていない可能性があります）。")
        cut = import_cut(head, delay_ms, total, frames)
        cmd = build_import_cmd(ffmpeg, avi, out)
        sha = hashlib.sha256()
        prog.update(stage="まとめています", done=0, total=cut["pad"] + cut["copy"])
        with tempfile.TemporaryFile() as errf:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errf, creationflags=NOCONSOLE)
            broken = False
            try:
                left = cut["pad"]
                while left > 0:
                    n = min(left, IMPORT_RATE)
                    b = bytes(n * 4)
                    sha.update(b)
                    proc.stdin.write(b)
                    left -= n
                    prog["done"] += n
                w.setpos(cut["skip"])
                left = cut["copy"]
                while left > 0:
                    b = w.readframes(min(left, IMPORT_RATE))
                    if not b:
                        break
                    sha.update(b)
                    proc.stdin.write(b)
                    left -= len(b) // 4
                    prog["done"] += len(b) // 4
                cut["copy"] -= left          # .wav が見出しより短かったとき
            except (BrokenPipeError, OSError):
                broken = True
            try:
                proc.stdin.close()
            except OSError:
                pass
            code = proc.wait()
            errf.seek(0)
            err = errf.read().decode("utf-8", errors="replace").strip()
        if broken or code != 0 or not os.path.isfile(out):
            raise RuntimeError(err[-400:] or "ffmpeg が途中で終わりました")
    # できたファイルの音声を読み直して、渡したものと同じかを確かめる
    prog.update(stage="できたファイルを確かめています", done=0, total=cut["pad"] + cut["copy"])
    back, got = hashlib.sha256(), 0
    proc = subprocess.Popen([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", out, "-vn", "-map", "0:a:0",
                             "-c:a", "copy", "-f", "s16le", "pipe:1"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOCONSOLE)
    while True:
        b = proc.stdout.read(1 << 20)
        if not b:
            break
        back.update(b)
        got += len(b)
        prog["done"] = got // 4
    proc.wait()
    cut.update(total=total, sent=cut["pad"] + cut["copy"], sha_sent=sha.hexdigest(), sha_file=back.hexdigest(),
               file_samples=got // 4, cmd=cmd, warn=err)
    return cut


def import_report(paths, out, meta, an, cut, delay_ms, info, avi_frames):
    """まとめた結果の文（コピー用）と、気をつける点があるか"""
    def at(n):
        sec = n / (30000 / 1001)
        return f"{int(sec // 3600)}:{int(sec // 60) % 60:02d}:{sec % 60:04.1f}"
    same = cut["sha_sent"] == cut["sha_file"] and cut["file_samples"] == cut["sent"]
    warn = []
    L = [f"avs-maker v{APP_VERSION} ／ 外で取り込んだファイルをまとめた結果", "",
         f"できたファイル: {out}",
         f"もとのファイル: {paths['avi']} ／ {os.path.basename(paths['wav'])} ／ {os.path.basename(paths['json'])}（3つとも変えていません）", "",
         f"映像: {avi_frames:,} コマ（{avi_frames / (30000 / 1001):.3f} 秒）。そのまま写しました（圧縮し直していません）",
         f"音声: {cut['sent']:,} サンプル（{cut['sent'] / IMPORT_RATE:.3f} 秒）"]
    if an["head"] is None:
        L.append("頭の位置: 記録から見積もれなかったので、音声の頭はそのままにしました")
        warn.append("頭の位置を見積もれませんでした")
    else:
        L.append(f"頭の位置（記録からの見積もり。数ミリ秒の誤差あり）: 音声は、映像の最初のコマより "
                 f"{abs(an['head']) / IMPORT_RATE * 1000:.1f} ミリ秒 {'早く' if an['head'] >= 0 else '遅く'}始まっていました（{an['head']:+,} サンプル）")
    L.append(f"音声を遅らせる量: {delay_ms:+d} ミリ秒")
    if cut["skip"]:
        L.append(f"  → 音声の頭を {cut['skip']:,} サンプル（{cut['skip'] / IMPORT_RATE * 1000:.1f} ミリ秒）切りました")
    if cut["pad"]:
        L.append(f"  → 音声の頭に {cut['pad']:,} サンプル（{cut['pad'] / IMPORT_RATE * 1000:.1f} ミリ秒）の無音を足しました")
    if cut["tail"]:
        L.append(f"  → 映像より後ろに出る音声 {cut['tail']:,} サンプル（{cut['tail'] / IMPORT_RATE:.3f} 秒）は入れていません")
    if cut["want"] is not None and cut["sent"] < cut["want"]:
        L.append(f"  → 音声は、映像より {(cut['want'] - cut['sent']) / IMPORT_RATE:.3f} 秒 短いです（足していません）")
    L += ["", "無加工の確かめ算: 入れた音声 ＝ 頭の無音 ＋ .wav の "
          f"{cut['skip']:,} 番目から {cut['copy']:,} サンプル → "
          + ("できたファイルから読み直した音声と、1サンプルも違いません（SHA-256 が同じ）" if same else
             "【合いません】できたファイルの音声が、渡したものと違います")]
    if not same:
        warn.append("できたファイルの音声が、渡したものと合いません。このファイルは使わないでください")
    L.append("")
    expect = an["frames"] - len(an["dropped"])
    if an["frames"] and avi_frames != expect:
        L.append(f"【注意】コマ数が記録と合いません（.avi は {avi_frames:,} コマ、記録では {expect:,} コマ）。頭の位置や音ずれの見積もりは当てになりません")
        warn.append("コマ数が記録と合いません")
    if an["dropped"]:
        L.append(f"【注意】取り込みのときに書けなかったコマ: {len(an['dropped'])} コマ（" + "、".join(at(n) for n in an["dropped"][:20])
                 + ("…" if len(an["dropped"]) > 20 else "") + "）。その分、そこから後ろの映像が音声より早くなります")
        warn.append(f"書けなかったコマが {len(an['dropped'])} コマあります")
    else:
        L.append("取り込みのときに書けなかったコマ: 0")
    if an["bad"]:
        L.append(f"【注意】乱れた可能性のあるコマ（大きさが違う・USB のエラー）: {len(an['bad'])} コマ（" + "、".join(at(n) for n in an["bad"][:20])
                 + ("…" if len(an["bad"]) > 20 else "") + "）")
        warn.append(f"乱れた可能性のあるコマが {len(an['bad'])} コマあります")
    else:
        L.append("乱れたコマ（大きさが違う・USB のエラー）: 0")
    if an["gaps"]:
        L.append(f"【注意】コマの間が空いた所（機器からコマが来なかった可能性。目安）: {len(an['gaps'])} か所（"
                 + "、".join(f"{at(n)} に {d * 1000:.0f} ミリ秒" for n, d in an["gaps"][:20]) + ("…" if len(an["gaps"]) > 20 else "") + "）")
        warn.append(f"コマの間が空いた所が {len(an['gaps'])} か所あります")
    else:
        L.append("コマの間が空いた所: 0")
    if an["spf"]:
        ppm = (an["spf"] / IMPORT_SPF - 1) * 1e6
        L.append(f"映像と音声の速さの比（記録から）: 1コマあたり {an['spf']:.3f} サンプル（決まりの 1601.6 との差 {ppm:+.1f}ppm ＝ "
                 f"1時間で約 {abs(ppm) * 3.6:.0f} ミリ秒、音声が{'後ろへ' if ppm > 0 else '前へ'}ずれる見込み）")
    for k, label in (("write_queue_max", "映像の書き込み待ちの最大"), ("audio_queue_max", "音声の書き込み待ちの最大")):
        if meta.get(k) is not None:
            L.append(f"{label}: {meta[k]}")
    if meta.get("write_error"):
        L.append(f"【注意】取り込みのときの書き込みの失敗: {meta['write_error']}")
        warn.append("取り込みのときに書き込みの失敗がありました")
    if info.get("frames") is not None:
        L += ["", f"できたファイルを読み直した結果: 映像 {info['frames']:,} コマ"
              + (f"・音声 {info['adur']:.3f} 秒" if info.get("adur") else "")]
    if cut.get("warn"):
        L += ["", "ffmpeg からの知らせ:", cut["warn"][-600:]]
    L += ["", "ffmpeg のコマンド: " + " ".join(f'"{c}"' if " " in c else c for c in cut["cmd"])]
    return "\n".join(L) + "\n", warn


class RecordWindow:
    """録画の画面（メインの窓の「録画」タブの中身。v1.24.2 までは別の窓だった）"""

    def __init__(self, app, parent):
        self.app = app
        self.win = parent            # タブの枠（名前は、別の窓だったころのまま）
        self.show_w, self.show_h, self.show_x, self.show_y = REC_SHOW_W, REC_SHOW_H, 0, 0
        self.show_geom = None
        self.devices = []            # [(名前, "video" か "audio")]
        self.pins = {}               # 映像の機器の名前 → 入力端子の一覧
        self.job = None              # 録画中の情報
        self.idle = None             # 録画せずに映像を確認している最中の情報
        self.q = queue.Queue()
        self.last_file = None
        self.report = ""
        self.pv_frame = None         # いちばん新しいプレビューのコマ（bytes）。別スレッドが入れ、画面側が取り出す
        self.pv_shown = None
        self.pv_time = 0.0
        self.level = [0.0, 0.0]      # 音量（左・右。0〜1）
        self.hold = [[0.0, 0.0], [0.0, 0.0]]   # ピークの印（値, 時刻）
        self.phase, self.phase_time, self.full_time = None, 0.0, 0.0
        self.mstat = {"job": object()}   # 録画中にメーターで見た音声のまとめ（記録に残す。目安）
        self.saver, self.saver_imgs = None, {}
        self.loud_time, self.endw_time = 0.0, 0.0
        self.sec_peak = 0.0
        self.sec_sq, self.sec_n = 0.0, 0                    # 同じく：この 1 秒の音の強さ（2乗の合計と数）
        self.level_time = 0.0
        self.tkimg = None
        self.v_sound_on = True
        self.v_verbose_on = False
        self.sound_note = ""
        self.rate_seen = {}          # 形式 → この PC で実際に録ったときの、1秒あたりの大きさ（MB）
        self.drivers = []            # キャプチャー機器のドライバの版（裏で1回だけ調べて、録画の記録に残す。調べるだけ）
        self.live_err = []           # つなぎっぱなしで映像が出なかったときの、ffmpeg からの知らせ
        self.live_broken = False     # つなぎっぱなしでは始まらなかった（この窓を開いている間は、今までの方式を使う）
        self.want_idle = True        # 録画していない間も、機器の映像を出しておくか（窓を開いたら自動で出す。ボタンで止めたら False）
        self.build()
        self.apply_mode()
        self.win.after(200, self.poll)
        self.win.after(100, self.load_devices)

    def build(self):
        w = self.win
        # 左：プレビューと録画（主役）。右：録り方と設定（ふだんは触らない）
        # 窓の大きさを変えたとき：プレビューだけが伸び縮みする。録画のボタンの枠は高さを変えない（切れない）。
        # 右の列は幅を変えず、収まらないときは縦にスクロールする
        body = ttk.Frame(w)
        body.pack(fill="both", expand=True, pady=(8, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        main = ttk.Frame(body)
        main.grid(row=0, column=0, sticky="nsew", padx=(10, 6))
        main.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)
        right = ttk.Frame(main)          # プレビュー（伸び縮みする）
        right.grid(row=0, column=0, sticky="nsew")
        left2 = ttk.Frame(main)          # 録画のボタンと様子（高さは中身のまま）
        left2.grid(row=1, column=0, sticky="ew")
        try:
            bg = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        except Exception:
            bg = "#f0f0f0"
        self.scol = ScrollColumn(body, bg, fill_width=False)
        self.scol.outer.grid(row=0, column=1, sticky="ns", padx=(0, 10))
        left = self.scol.inner           # 録り方と設定
        ttk.Frame(left, width=REC_SIDE_W, height=1).pack()      # 列の幅を決めるだけの、見えない枠

        fm = ttk.LabelFrame(left, text="録り方")
        fm.pack(fill="x", pady=4)
        srow = ttk.Frame(left)
        srow.pack(fill="x", pady=(4, 0))
        self.b_set = ttk.Button(srow, text="▶ 設定", command=self.toggle_settings)
        self.b_set.pack(side="left")
        self.l_set = ttk.Label(srow, text="", foreground="#444444", wraplength=380, justify="left")
        self.l_set.pack(side="left", padx=8)
        ToolTip(self.b_set, "録画の形式・保存するフォルダ・音声を遅らせる量などを、出す／しまうボタンです。\n"
                            "一度決めたら、ふだんはしまっておけます。")
        f = ttk.LabelFrame(left, text="設定")
        self.f_set = f
        f.columnconfigure(1, weight=1)
        self.v_video, self.v_audio, self.v_pin = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.v_codec = tk.StringVar(value=REC_CODECS[0][0])
        self.v_dir = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Videos"))
        self.v_limit = tk.StringVar(value="0")      # 0 = 止めるまで録る（保存しない。窓を開くたびに 0）
        self.v_preview = tk.BooleanVar(value=HAS_PREVIEW)
        self.v_sound = tk.BooleanVar(value=True)
        self.v_detail = tk.BooleanVar(value=False)
        self.v_delay = tk.StringVar(value="0")
        self.v_live = tk.BooleanVar(value=True)
        self.v_abuf = tk.StringVar(value=REC_ABUF_NONE)   # 調べる用。保存しない（開くたびに「指定なし」）
        saved = load_rec_settings()
        try:
            self.v_delay.set(str(max(-REC_DELAY_MAX, min(REC_DELAY_MAX, int(saved.get("audio_delay_ms", 0))))))
        except (TypeError, ValueError):
            pass
        self.v_live.set(bool(saved.get("live", True)))
        self.v_direct = tk.BooleanVar(value=bool(saved.get("direct", False)))
        self.direct_script = saved.get("direct_script") if isinstance(saved.get("direct_script"), str) else ""
        # 取得プログラムは、本体に入っているものを使う（v1.34.0 から）。direct_own が true のときだけ、direct_script の場所のものを使う
        self.v_down = tk.BooleanVar(value=saved.get("direct_own") is True and os.path.isfile(self.direct_script))
        self.direct_input = saved.get("direct_input") if isinstance(saved.get("direct_input"), str) else DIRECT_INPUT
        self.direct_status = DIRECT_STATUS and saved.get("direct_status") is not False
        self.direct_vstart = saved.get("direct_vstart") if saved.get("direct_vstart") in (1, 3) else DIRECT_VSTART
        if isinstance(saved.get("folder"), str) and os.path.isdir(saved["folder"]):
            self.v_dir.set(saved["folder"])
        if saved.get("codec") in [c[0] for c in REC_CODECS]:
            self.v_codec.set(saved["codec"])
        self.player = None           # 音を出している ffplay
        self.tick = 0
        # 録り方によって、出す欄が変わる（使わない欄は出さない）
        #   g_vendor = 純正ドライバのときだけ（機器・入力端子）  g_direct = ドライバを通さないときだけ（取得プログラムの場所）
        self.g_vendor = ttk.LabelFrame(f, text="純正ドライバの機器")
        self.g_vendor.columnconfigure(1, weight=1)
        self.g_direct = ttk.Frame(f)
        self.g_direct.columnconfigure(1, weight=1)
        self.combos = {}
        for i, (label, key) in enumerate([("映像の機器", "video"), ("音声の機器", "audio"), ("入力端子", "pin")]):
            ttk.Label(self.g_vendor, text=label).grid(row=i, column=0, sticky="w", padx=8, pady=3)
            var = {"video": self.v_video, "audio": self.v_audio, "pin": self.v_pin}[key]
            cb = ttk.Combobox(self.g_vendor, textvariable=var, state="readonly")
            cb.grid(row=i, column=1, sticky="ew", padx=(0, 8), pady=3)
            self.combos[key] = cb
        self.b_load = ttk.Button(self.g_vendor, text="機器を読み込み直す", command=self.load_devices)
        self.b_load.grid(row=3, column=1, sticky="w", pady=(2, 6))
        ttk.Label(self.g_direct, text="取得プログラム").grid(row=0, column=0, sticky="nw", padx=8, pady=3)
        drow = ttk.Frame(self.g_direct)
        drow.grid(row=0, column=1, sticky="w", pady=3)
        self.c_down = ttk.Checkbutton(drow, text="別の場所のものを使う（開発用）", variable=self.v_down, command=self.on_direct_own)
        self.c_down.pack(side="left")
        self.b_direct = ttk.Button(drow, text="選ぶ…", command=self.choose_direct)
        self.b_direct.pack(side="left", padx=6)
        self.l_direct = ttk.Label(self.g_direct, text="", foreground=ui_color("muted"), wraplength=330, justify="left")
        self.l_direct.grid(row=1, column=1, sticky="w", padx=(0, 8), pady=(0, 4))
        ToolTip(self.c_down, "ふだんは、チェックなしで使います：取得プログラムは、テープ工房の本体に入っているものを使います\n"
                             "（本体を更新すると、取得プログラムも一緒に新しくなります。場所を選ぶ必要はありません）。\n"
                             "チェックを入れると、「選ぶ…」で選んだ場所の gvusb2_capture.py を使います\n"
                             "（取得プログラムを作り直して試すとき用。gvusb2_serve.py も同じフォルダに要ります）。")
        ttk.Label(self.g_direct, text="入力端子").grid(row=2, column=0, sticky="w", padx=8, pady=3)
        names = [n for n, v in DIRECT_INPUTS]
        known = {v.lower(): n for n, v in DIRECT_INPUTS}
        cur = known.get(self.direct_input.lower())
        if cur is None:                  # 設定ファイルに、一覧に無い値が入っている：そのまま使えるように、選択肢に足す
            cur = f"その他（{self.direct_input}）"
            names.append(cur)
        self.v_dinput = tk.StringVar(value=cur)
        self.c_dinput = ttk.Combobox(self.g_direct, textvariable=self.v_dinput, state="readonly", values=names, width=22)
        self.c_dinput.grid(row=2, column=1, sticky="w", pady=3)
        self.c_dinput.bind("<<ComboboxSelected>>", lambda e: self.on_dinput())
        ToolTip(self.c_dinput, "デッキをつないでいる端子を選びます。変えると、取得プログラムを動かし直します。\n"
                               "コンポジットは、まだ実機で確かめていません。映像が出ない・色がおかしいときは、S端子に戻してください。")
        ttk.Label(self.g_direct, text="取り込みの位置").grid(row=3, column=0, sticky="w", padx=8, pady=3)
        self.v_dvstart = tk.StringVar(value=next(n for n, v in DIRECT_VSTARTS if v == self.direct_vstart))
        self.c_dvstart = ttk.Combobox(self.g_direct, textvariable=self.v_dvstart, state="readonly",
                                      values=[n for n, v in DIRECT_VSTARTS], width=38)
        self.c_dvstart.grid(row=3, column=1, sticky="w", pady=3)
        self.c_dvstart.bind("<<ComboboxSelected>>", lambda e: self.on_dvstart())
        ToolTip(self.c_dvstart, "「今までどおり」だと、絵のいちばん上の 2 行が黒い行になります。\n"
                                "「1行下」にすると、黒い行のかわりに、下で切れていた絵を 2 行多く録ります（絵の大きさ・縦横比は変わりません）。\n"
                                "絵の位置が、今までの録画より 2 行上にずれます。\n"
                                "「フル」は、機器が出す行を全部録ります（720x484。「1行下」の絵の上に、絵のない黒い行が 4 行付きます）。\n"
                                "エンコードのときは、絵のある 480 行を切り出して使います。変えると、取得プログラムを動かし直します。")
        ttk.Label(f, text="録画の形式").grid(row=3, column=0, sticky="w", padx=8, pady=3)
        cb = ttk.Combobox(f, textvariable=self.v_codec, state="readonly")
        cb.grid(row=3, column=1, sticky="ew", padx=(0, 8), pady=3)
        self.combos["codec"] = cb
        self.combos["codec"]["values"] = [c[0] for c in REC_CODECS]
        self.combos["video"].bind("<<ComboboxSelected>>", lambda e: (self.on_video(), self.restart_idle()))
        self.combos["audio"].bind("<<ComboboxSelected>>", lambda e: self.restart_idle())
        self.combos["pin"].bind("<<ComboboxSelected>>", lambda e: self.restart_idle())
        self.combos["codec"].bind("<<ComboboxSelected>>", lambda e: self.on_codec())
        self.codec_note = ttk.Label(f, text=REC_CODECS[0][2], foreground=ui_color("muted"), wraplength=330, justify="left")
        self.codec_note.grid(row=4, column=1, sticky="w", padx=(0, 8))
        ttk.Label(f, text="保存するフォルダ").grid(row=5, column=0, sticky="w", padx=8, pady=3)
        drow = ttk.Frame(f)
        drow.grid(row=5, column=1, sticky="ew", padx=(0, 8), pady=3)
        ttk.Entry(drow, textvariable=self.v_dir).pack(side="left", fill="x", expand=True)
        ttk.Button(drow, text="選ぶ…", command=self.choose_dir).pack(side="left", padx=(4, 0))
        self.space_note = ttk.Label(f, text="", foreground=ui_color("muted"), wraplength=330, justify="left")
        self.space_note.grid(row=6, column=1, sticky="w", padx=(0, 8), pady=(0, 4))
        ttk.Label(f, text="音声").grid(row=7, column=0, sticky="w", padx=8, pady=3)
        arow = ttk.Frame(f)
        arow.grid(row=7, column=1, sticky="w", pady=3)
        self.s_delay = ttk.Spinbox(arow, from_=-REC_DELAY_MAX, to=REC_DELAY_MAX, increment=1, textvariable=self.v_delay, width=6)
        self.s_delay.pack(side="left")
        ttk.Label(arow, text="ミリ秒 遅らせる（音声は加工しません）", foreground=ui_color("muted")).pack(side="left", padx=(6, 0))
        ToolTip(self.s_delay, "録画するファイルの音声を、映像に対してずらします（アマレコTV の「音声遅延」と同じ向き）。\n"
                              "プラスにすると音声が遅れ、マイナスにすると音声が進みます。0 なら、ずらしません。\n"
                              "音声は、機器から届いたまま保存します。伸び縮みや、途中の無音の追加はしません。\n"
                              "機器との間に画像安定装置などを挟んでいて、映像のほうが遅れて届くときに使います"
                              "（1コマ遅れるなら 33）。\n"
                              "やるのは、頭の無音の長さを変えることだけです（音声そのものは変えません）。\n"
                              f"−{REC_DELAY_MAX}〜{REC_DELAY_MAX} の範囲で指定できます。プレビューの音には関係しません。")
        self.v_auto_add = tk.BooleanVar(value=bool(saved.get("auto_add", False)))
        self.v_auto_end = tk.BooleanVar(value=bool(saved.get("auto_end", False)))
        self.c_auto_add = ttk.Checkbutton(f, text="録り終わったら、メインの一覧に追加する", variable=self.v_auto_add)
        self.c_auto_add.grid(row=8, column=1, sticky="w", pady=3)
        ttk.Label(f, text="デッキ").grid(row=9, column=0, sticky="w", padx=8, pady=3)
        self.v_deck = tk.StringVar(value=saved.get("deck") if isinstance(saved.get("deck"), str) else "")
        self.e_deck = ttk.Entry(f, textvariable=self.v_deck)
        self.e_deck.grid(row=9, column=1, sticky="ew", padx=(0, 8), pady=3)
        ToolTip(self.e_deck, "再生に使っているビデオデッキの名前（型番など）を入れておくと、録画ごとの記録に残ります。\n"
                             "空のままでも録画できます。")
        ToolTip(self.c_auto_add, "録画がきちんと終わったら、メインの画面の一覧に、録れた動画を自動で追加します。")

        brow = ttk.Frame(f)
        brow.grid(row=11, column=0, columnspan=2, sticky="w", padx=8, pady=(2, 8))
        self.v_more = tk.BooleanVar(value=False)
        self.b_more = ttk.Button(brow, text="▶ くわしい設定・調べる道具", command=self.toggle_more)
        self.b_more.pack(side="left")
        ToolTip(self.b_more, "ふだんは使わない設定と、録画を調べるための道具を出します。")
        # ----- くわしい設定・調べる道具（ふだんは閉じておく）
        self.more = ttk.Frame(f)
        self.more_vendor = ttk.Frame(self.more)      # 純正ドライバのときだけ出す
        m1 = ttk.Frame(self.more_vendor)
        m1.pack(fill="x", pady=(0, 4))
        ttk.Button(m1, text="機器をくわしく調べる…", command=self.check_devices).pack(side="left")
        self.c_detail = ttk.Checkbutton(m1, text="くわしい記録も残す", variable=self.v_detail)
        self.c_detail.pack(side="left", padx=(8, 0))
        m1b = ttk.Frame(self.more_vendor)
        m1b.pack(fill="x", pady=(0, 4))
        self.c_live = ttk.Checkbutton(m1b, text="つなぎっぱなしで録る", variable=self.v_live, command=self.on_live)
        self.c_live.pack(side="left")
        self.v_verbose = tk.BooleanVar(value=False)
        self.more_common = ttk.Frame(self.more)      # 録り方によらず出す
        self.more_common.pack(fill="x", side="top")
        m1c = ttk.Frame(self.more_common)
        m1c.pack(fill="x", pady=(0, 4))
        self.c_verbose = ttk.Checkbutton(m1c, text="録画中に、くわしい数字を出す", variable=self.v_verbose)
        self.c_verbose.pack(side="left")
        self.v_saver = tk.BooleanVar(value=bool(saved.get("saver", True)))
        m1d = ttk.Frame(self.more_common)
        m1d.pack(fill="x", pady=(0, 4))
        self.c_saver = ttk.Checkbutton(m1d, text="映像が出ていない間、「VHS」の文字を動かす", variable=self.v_saver)
        self.c_saver.pack(side="left")
        ToolTip(self.c_saver, "機器がつながっていない・映像を止めている間、プレビューの枠の中で「VHS」の文字が跳ね返ります（お遊びです）。\n"
                              "録画中や、映像が出ている間は出ません。")
        ToolTip(self.c_verbose, "録画中の表示を、コマ数・足したコマ・捨てたコマ・書き込み待ちなどの、くわしい数字にします。\n"
                                "ふだんは外したままで構いません（同じ数字は「結果をコピー」に入ります）。")
        ToolTip(self.c_live, "純正ドライバで録るときの設定です。ふだんは入れたままにしてください。\n"
                             "機器につないだまま、録画を始めたり止めたりします（機器を開き直しません）。\n"
                             "録画ボタンを押したコマから録れて、録画の前後でプレビューが途切れません。\n"
                             "音声は、機器から届いたものを切り出すだけで、値は変えません。\n"
                             "外すと、録画のたびに機器を開き直す方式（1〜2 秒の間があく）で録ります。\n"
                             "コマ落ち（足したコマ・バッファ警告）が増えるようなら、外してください。\n"
                             "「ドライバを通さずに録る」のときは、いつもつなぎっぱなしです（この欄は関係しません）。")
        m2 = ttk.Frame(self.more_vendor)
        m2.pack(fill="x", pady=(0, 4))
        ttk.Label(m2, text="音声の受け取り（調べる用）").pack(side="left", padx=(0, 4))
        self.c_abuf = ttk.Combobox(m2, textvariable=self.v_abuf, state="readonly", width=11,
                                   values=[REC_ABUF_NONE if v == 0 else f"{v} ミリ秒" for v in REC_ABUF_CHOICES])
        self.c_abuf.pack(side="left")
        self.c_abuf.bind("<<ComboboxSelected>>", lambda e: self.restart_idle())
        ToolTip(self.c_abuf, "調べるための欄です。ふだんは「（指定なし）」のままにしてください。\n"
                             "機器から音声を1回に受け取る大きさ（ffmpeg の -audio_buffer_size）を変えます。\n"
                             "音声の値は変えません。「音声の少ないかたまり」の出方が、この大きさで変わるかを見るためのものです。\n"
                             "変えると、機器につなぎ直します（つないでからの時間と数は 0 に戻ります）。\n"
                             "この欄は保存しません。アプリを起動するたびに「（指定なし）」に戻ります。\n"
                             "指定した値は、録画の結果と記録（.json）に残ります。")
        ToolTip(self.c_detail, "録画ファイルの横に、機器から届いた音声の「時刻」と「サンプルの数」の一覧（.音声の時刻.csv）も残します。\n"
                               "機器の時刻の付け方や、音声のずれ方を、あとでくわしく調べるためのものです（純正ドライバのとき）。\n"
                               "1時間で 1〜2MB ほどです。録画するファイルの中身は変わりません。")
        m3 = ttk.Frame(self.more_common)
        m3.pack(fill="x")
        self.b_wav = ttk.Button(m3, text="音声だけ取り出す…", command=self.extract_wav)
        self.b_wav.pack(side="left")
        ToolTip(self.b_wav, "録画した動画から、音声だけを .wav に取り出します（値はそのまま。動画は変えません）。\n"
                            "音のプツッという雑音が、録れたファイルに入っているのか、聞くときだけのものかを調べるのに使います。\n"
                            "動画と同じフォルダに「(名前).音声.wav」ができます。")
        m4 = ttk.Frame(self.more_common)
        m4.pack(fill="x", pady=(4, 0))
        self.b_streak = ttk.Button(m4, text="映像の乱れを調べる…", command=self.find_streaks)
        self.b_streak.pack(side="left")
        ToolTip(self.b_streak, "録画した動画を頭から終わりまで読んで、横に走る筋（ドロップアウト・ノイズの帯）のある所を探します（目安）。\n"
                               "・大きな乱れ（テープの頭・トラッキングのずれ・ノイズの帯）は、わりあい当てになります\n"
                               "・細い筋は、アニメの光や細い線でも出るので、候補として並べるだけです\n"
                               "動画は変えません。結果は「結果をコピー」と、動画の横の「(名前).乱れの記録.json」に残します。\n"
                               "1時間の録画で 10 分ほどかかります（もう一度押すと、途中でやめます）。")
        self.b_import = ttk.Button(m3, text="外で取り込んだファイルをまとめる…", command=self.import_capture)
        self.b_import.pack(side="left", padx=6)
        ToolTip(self.b_import, "取得プログラムを単体で動かして作った .avi（映像）・.wav（音声）・.json（記録）を、\n"
                               "1つの AVI にまとめます。映像はそのまま写し、音声は値を変えません。\n"
                               "頭の位置を記録から合わせ、上の「○ ミリ秒 遅らせる」の分だけ音声を後ろへずらします。\n"
                               "もとの3つのファイルは変えません。\n"
                               "「ドライバを通さずに録る」で録るときは、使いません。")
        mrow = ttk.Frame(fm)
        mrow.pack(fill="x", padx=8, pady=(6, 2))
        self.c_direct = ttk.Radiobutton(mrow, text="ドライバを通さずに録る", variable=self.v_direct, value=True,
                                        command=self.on_direct)
        self.c_direct.pack(side="left")
        mrow2 = ttk.Frame(fm)
        mrow2.pack(fill="x", padx=8, pady=(0, 6))
        self.c_vendor = ttk.Radiobutton(mrow2, text="純正ドライバで録る", variable=self.v_direct,
                                        value=False, command=self.on_direct)
        self.c_vendor.pack(side="left")
        self.b_switch = ttk.Button(mrow2, text="ドライバを切り替える…", command=self.open_switcher)
        self.b_switch.pack(side="left", padx=6)
        self.switcher = None             # 動かしている切り替えの画面
        ToolTip(self.b_switch, "GV-USB2 のドライバを、libusbK（ドライバを通さずに録る用）と純正の間で切り替える画面を開きます。\n"
                               "取得プログラムと同じフォルダにある gvusb2_gui.pyw を動かします（切り替えは、その画面で行います）。\n"
                               "切り替えの間は機器を使えないので、ここで出している映像は止めます。画面を閉じると、また映像を出します。\n"
                               "はじめて libusbK にするときは、先に Zadig で 1回切り替えておく必要があります（使い方ページの 8-2）。")
        ToolTip(self.c_direct, "純正のドライバを通さず、別の取得プログラム（gvusb2_capture.py）が USB から直接読んだ映像と音声を録ります。\n"
                               "機器のドライバを libusbK に切り替えてあるときだけ使えます（切り替えは、取得プログラムの側の画面で行います）。\n"
                               "音声は、届いたものを切り出すだけで、値は変えません。取得側が落としたコマは、前のコマで埋めて、位置を記録します。\n"
                               "取得プログラムは、このソフトには入っていません。場所は、「設定」の「取得プログラム」で 1回選ぶと、覚えます。")
        ToolTip(self.c_vendor, "キャプチャー機器のふつうのドライバ（DirectShow）で録ります。\n"
                               "「設定」の「純正ドライバの機器」で選んだ機器から録ります。")
        self.show_direct_path()
        f2 = ttk.LabelFrame(left2, text="録画")
        f2.pack(fill="x", pady=4)
        r2 = ttk.Frame(f2)
        r2.pack(fill="x", padx=8, pady=8)
        self.b_start = ttk.Button(r2, text="● 録画を始める", command=self.start)
        self.b_start.pack(side="left", ipadx=8, ipady=3)
        self.b_stop = ttk.Button(r2, text="■ 止める", command=self.stop, state="disabled")
        self.b_stop.pack(side="left", padx=6, ipadx=8, ipady=3)
        self.b_add = ttk.Button(r2, text="録れた動画を一覧に追加", command=self.add_to_list, state="disabled")
        self.b_add.pack(side="left", padx=(12, 0))
        self.b_copy = ttk.Button(r2, text="結果をコピー", command=self.copy_report, state="disabled")
        self.b_copy.pack(side="left", padx=6)
        nrow = ttk.Frame(f2)
        nrow.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Label(nrow, text="テープの名前").pack(side="left")
        self.v_name = tk.StringVar()
        self.e_name = ttk.Entry(nrow, textvariable=self.v_name, width=30)
        self.e_name.pack(side="left", padx=(6, 12))
        ToolTip(self.e_name, "入れておくと、録画するファイルの名前になります（例：運動会 1本目）。\n"
                             "空のままなら、今までどおり「録画_日付_時刻」になります。\n"
                             "同じ名前のファイルがあるときは、後ろに番号を付けます（上書きしません）。")
        ttk.Label(nrow, text="メモ").pack(side="left")
        self.v_memo = tk.StringVar()
        self.e_memo = ttk.Entry(nrow, textvariable=self.v_memo, width=20)
        self.e_memo.pack(side="left", padx=(6, 0), fill="x", expand=True)
        ToolTip(self.e_memo, "このテープについてのメモ（ラベルの文字、テープの状態、気づいたことなど）。録画ごとの記録に残ります。\n"
                             "録画中にも書き足せます（録画が終わった時の文字が残ります）。")
        lrow = ttk.Frame(f2)
        lrow.pack(fill="x", padx=8, pady=(0, 6))
        ttk.Label(lrow, text="録画する長さ").pack(side="left")
        self.s_limit = ttk.Spinbox(lrow, from_=0, to=600, textvariable=self.v_limit, width=6)
        self.s_limit.pack(side="left", padx=(6, 0))
        ttk.Label(lrow, text="分（0 なら、止めるまで録り続けます）").pack(side="left", padx=6)
        ToolTip(self.s_limit, "分数を入れておくと、その長さで自動で止まります（テープの長さが分かっているときに）。\n"
                              "0 なら、「■ 止める」を押すまで録り続けます。アプリを起動するたびに 0 に戻ります。")
        erow = ttk.Frame(f2)
        erow.pack(fill="x", padx=8, pady=(0, 6))
        self.c_auto_end = ttk.Checkbutton(erow, text="テープが終わったら、自動で止める（黒い画面・砂嵐が 3 分など）", variable=self.v_auto_end)
        self.c_auto_end.pack(side="left")
        ToolTip(self.c_auto_end, "録画を始めて 5 分より後で、次のどれかになったら、テープの終わりと見ます（目安です）。\n"
                                 "・「画面の 9 割以上が黒い（か、青などの単色）」と「音が小さい（−40 dB 未満）」が 3 分続く\n"
                                 "・砂嵐（ザーッという画面）が 3 分続く（黒い画面と入れかわっても、続きとして数えます）\n"
                                 "・テープの最後の「おしらせ」の画面（止まった暗い絵と、ピーという一定の音）が 20 秒続く\n"
                                 "・チェックなし：知らせるだけで、録画は続けます\n"
                                 "・チェックあり：そのあと 30 秒録ってから、ファイルをきちんと閉じて止めます\n"
                                 "　（その間に、絵や音が 5 秒続けて戻ったら、止めるのをやめます。5 秒より短い戻りでは、そのまま止めます。\n"
                                 "　　待っている間にチェックを外すと、止めません。終わりの候補の位置は変わりません）\n"
                                 "どちらでも、ファイルは切りません。終わりの候補の位置（黒い画面が始まった所）を、録画の記録に残します。\n"
                                 "プレビューと音量メーターが出ているときだけ働きます。")
        self.stat = ttk.Label(f2, text="", justify="left", font=("Consolas", 11) if os.name == "nt" else None)
        self.stat.pack(anchor="w", padx=10)
        self.health = ttk.Label(f2, text="", wraplength=620, justify="left")
        self.health.pack(anchor="w", padx=10)
        self.msg = ttk.Label(f2, text="", wraplength=620, justify="left")
        self.msg.pack(anchor="w", padx=10, pady=(6, 8))
        f2.bind("<Configure>", lambda e: self.fit_wrap(e.width), add="+")

        f3 = ttk.LabelFrame(right, text="プレビュー（映像と音量）")
        f3.pack(fill="both", expand=True, pady=4)
        # 下の行（チェックとボタン）と音量を先に置く：窓が低いときに縮むのは、映像だけ
        prow = ttk.Frame(f3)
        prow.pack(side="bottom", fill="x", padx=8, pady=(0, 8))
        self.meter = tk.Canvas(f3, width=320, height=52, bg="#202020", highlightthickness=0)
        self.meter.pack(side="bottom", padx=8, pady=(0, 4))
        # 映像の枠は、いつも 4:3。空いた所は窓の地の色のまま（v1.26.0 までは、横長の黒い枠の中に絵を置いていた）
        self.pv_box = ttk.Frame(f3, width=320, height=240)
        self.pv_box.pack(side="top", fill="both", expand=True, padx=8, pady=(8, 4))
        self.canvas = tk.Canvas(self.pv_box, bg="#101010", highlightthickness=0)
        self.canvas.place(relx=0.5, rely=0.5, anchor="center", width=320, height=240)
        self.pv_box.bind("<Configure>", lambda e: self.fit_canvas(), add="+")
        self.meter.bind("<Configure>", lambda e: self.draw_meter(), add="+")
        self.c_preview = ttk.Checkbutton(prow, text="録画中もプレビューを出す", variable=self.v_preview)
        self.c_preview.pack(side="left")
        self.c_sound = ttk.Checkbutton(prow, text="音を出す", variable=self.v_sound)
        self.c_sound.pack(side="left", padx=(10, 0))
        self.b_idle = ttk.Button(prow, text="映像を出す（録画しない）", command=self.toggle_idle)
        self.b_idle.pack(side="right")
        self.live_note = ttk.Label(left, text="", foreground=ui_color("muted"), wraplength=460, justify="left")
        self.live_note.pack(side="bottom", anchor="w", pady=(0, 8))
        self.pv_note = ttk.Label(left, text="", foreground=ui_color("muted"), wraplength=460, justify="left")
        self.pv_note.pack(side="bottom", anchor="w", pady=(0, 2))
        ToolTip(self.meter, "左・右：音量です。白い線は、直前のいちばん大きかった所（ピーク）。数字が赤いときは、ほぼ最大（0 dB）に届いています。\n"
                            "位相：左右の音の似かたです。右いっぱい（+1）＝ 左右が同じ音（モノラルのテープ）、まん中（0）＝ ばらばら、\n"
                            "左（マイナス）＝ 左右が逆さま。ずっとマイナスなら、配線やテープの録音に問題があるかもしれません（目安）。\n"
                            "見るためだけのもので、録画する音声は変えません。")
        ToolTip(self.live_note, "「つなぎっぱなしで録る」のとき、機器につないでからの時間と、\n"
                                "機器から届いた音声が少し足りなかった回数（音がプツッとなりうる所）を出します。\n"
                                "録画していなくても数えています。つないでから 3 分ごろに出始めて、数分で収まることが多いので、\n"
                                "「この 1 分」が 0 になるのを待ってから録り始める、という使い方ができます。")
        if not HAS_PREVIEW:
            self.c_preview.config(state="disabled")
            self.b_idle.config(state="disabled")
            self.pv_note.config(text="プレビューには Pillow が必要です（使い方の「必要なもの」を見てください）。")
        ToolTip(self.b_start, "選んだ機器から録画を始めます。録画中は、設定を変えられません。")
        ToolTip(self.b_stop, "録画を止めて、ファイルを閉じます（数秒かかることがあります）。")
        ToolTip(self.b_copy, "録画の結果（コマ数・足したコマ・捨てたコマ・映像と音声の長さなど）を、貼り付けられる文字にしてコピーします。")
        ToolTip(self.b_idle, "録画していない間の映像と音量の表示を、止める／出し直すボタンです。\n"
                             "このタブを開くと、何もしなくても機器の映像が出ます（テープの頭出しや、入力端子の確認に使えます）。\n"
                             "録画を始めると録画中のプレビューに切り替わり、録画が終わると、また自動で映像が出ます。\n"
                             "ここで止めたときは、もう一度押すまで出しません。")
        ToolTip(self.c_sound, "機器から来ている音を、パソコンのスピーカーから出します（プレビューを出しているときだけ）。\n"
                              "ffmpeg と同じフォルダにある ffplay.exe を使います。無いときは、音量メーターだけになります。\n"
                              "映像より少し遅れて聞こえることがあります（録画するファイルの音は、ずれません）。\n"
                              "途中でチェックを外すと、すぐに音が止まります。")
        ToolTip(self.c_preview, "録画しながら、小さくした映像と音量メーターを表示します。\n"
                                "録画するファイルの中身は、プレビューを出しても出さなくても同じです。\n"
                                "プレビューが遅れても、録画は止まらないようにしてあります。\n"
                                "コマ落ちが気になるときは、外して試してください。")
        self.pv_dim = (REC_PV_W, REC_PV_H)
        for var in (self.v_codec, self.v_dir, self.v_delay):
            var.trace_add("write", lambda *a: self.update_summary())
        self.v_set = tk.BooleanVar(value=True)
        if "folder" in saved:            # 前に使ったことがある：設定はしまっておく
            self.v_set.set(True)
            self.toggle_settings()
        else:
            self.f_set.pack(fill="x", pady=4)
            self.b_set.config(text="▼ 設定")
        self.update_summary()
        self.draw_meter()
        self.update_space()

    def fit_canvas(self):
        """プレビューの枠の大きさに合わせて、絵の大きさ（4:3 のまま）と置く位置を決め直す"""
        try:
            cw, ch = self.pv_box.winfo_width(), self.pv_box.winfo_height()
        except tk.TclError:
            return
        if cw < 20 or ch < 20:
            return
        w = max(160, min(cw, int(ch * 4 / 3), REC_SHOW_MAX_W))
        w -= w % 4
        h = w * 3 // 4
        geom = (w, h)
        if geom == self.show_geom:
            return
        self.show_geom = geom
        self.show_w, self.show_h = w, h
        self.show_x, self.show_y = 0, 0
        self.canvas.place_configure(width=w, height=h)
        self.meter.config(width=w)
        self.tkimg = None                # 大きさが変わった：絵を作り直す
        self.pv_shown = None
        self.canvas.delete("all")

    def fit_wrap(self, width):
        """録画の枠の幅に合わせて、文の折り返しの幅を変える（窓を狭くしても、文が切れないように）"""
        try:
            wl = max(300, int(width) - 24)
            self.health.config(wraplength=wl)
            self.msg.config(wraplength=wl)
        except tk.TclError:
            pass

    def visible(self):
        """録画タブが、いま表に出ているか（裏にあるときは、絵を描かない。録画や機器との接続は続ける）"""
        try:
            return self.app.pages.select() == str(self.win)
        except (tk.TclError, AttributeError):
            return True

    def toggle_settings(self):
        """設定（機器・形式・保存先など）を、出す／しまう"""
        show = not self.v_set.get()
        self.v_set.set(show)
        if show:
            self.f_set.pack(fill="x", pady=4)
        else:
            self.f_set.pack_forget()
        self.b_set.config(text=("▼ " if show else "▶ ") + "設定")

    def update_summary(self):
        """しまってあるときにも分かるように、今の設定を1行で出す"""
        try:
            codec = self.v_codec.get().split("（")[0]
            text = f"{codec} ／ {self.v_dir.get().strip()} ／ 遅らせる {self.v_delay.get().strip() or '0'} ミリ秒"
            self.l_set.config(text=text)
        except tk.TclError:
            pass

    def out_path(self, folder):
        """録画するファイルの場所。テープの名前があれば、それを名前にする（同じ名前があれば番号を付ける。上書きしない）"""
        name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", self.v_name.get()).strip().rstrip(".")
        for ch in bad_chars(name):       # avs で扱えない文字（♡ など）も _ にする（あとでエンコードできなくなるため）
            name = name.replace(ch, "_")
        if not name:
            return os.path.join(folder, time.strftime("録画_%Y%m%d_%H%M%S.avi"))
        path, k = os.path.join(folder, name + ".avi"), 2
        while os.path.exists(path):
            path = os.path.join(folder, f"{name}_{k}.avi")
            k += 1
        return path

    def health_text(self, job):
        """録画中の様子を、ひとことで。戻り値は（文, 気をつける点があるか）"""
        p, notes, bad = job["prog"], [], False

        def num(key):
            try:
                return int(p.get(key, 0))
            except (TypeError, ValueError):
                return 0
        if job.get("direct"):
            feed, r = job["idle"]["feed"], job["r"]
            fills = feed.filled - job.get("fill0", 0)
            bads = feed.bad - job.get("bad0", 0)
            gaps = len(feed.agaps) - job.get("agap0", 0)
            if fills:
                notes.append(f"取得側が落としたコマ {fills}（前のコマで埋めました）")
            if bads:
                notes.append(f"乱れたコマ {bads}")
            if gaps:
                notes.append(f"音声の数え方の食い違い {gaps} 回")
            if r["vmax"] >= 60:
                notes.append(f"書き込み待ち 最大 {r['vmax']} コマ")
            sig = feed.signal_events(r["N"], r["M"] if r["M"] is not None else r["N"] + r["vsent"])
            if sig:
                notes.append(signal_summary(sig))
            bad = bool(fills or bads or gaps or sig or r["vmax"] >= 60)
        else:
            dup, drop = num("dup_frames"), num("drop_frames")
            if drop:
                notes.append(f"捨てたコマ {drop}")
            if job["overflow"]:
                notes.append(f"バッファ警告 {job['overflow']} 回")
            if job.get("live") and job["r"]["vmax"] >= 60:
                notes.append(f"書き込み待ち 最大 {job['r']['vmax']} コマ")
            bad = bool(notes)
            if dup > 1:
                notes.append(f"足したコマ {dup}")
            if job["audio"] and job["clock"].short:
                notes.append(f"音声の小さな欠け {job['clock'].short} 回")
        if not notes:
            return "問題は起きていません。", False
        return ("気をつける点：" if bad else "参考：") + "／".join(notes), bad

    # ----- 機器
    def load_devices(self):
        if self.job:
            return
        if self.idle:                        # 映像を出している間は機器を調べられないので、いったん止める（読めたら、また自動で出す）
            self.stop_idle(wait=True)
        ff = self.app.tool("ffmpeg")
        if os.name != "nt" or not ff:
            self.msg.config(text="録画できるのは Windows だけです。" if os.name != "nt"
                            else "ffmpeg が見つかりません。メイン画面の「④ エンコード」で ffmpeg.exe を選んでください。")
            return
        self.b_load.config(state="disabled")
        self.msg.config(text="機器を読み込んでいます…")

        def work():
            listing = _run_dshow(ff, ["-list_devices", "true", "-f", "dshow", "-i", "dummy"])
            devices = parse_dshow_devices(listing)
            pins = {}
            for name, kind in devices:
                if kind == "video":
                    pins[name] = parse_crossbar(_run_dshow(ff, ["-list_options", "true", "-f", "dshow", "-i", f"video={name}"]))
            return devices, pins
        self.app.run_in_background(work, self.devices_loaded, lambda e: self.msg.config(text=f"機器を読み込めませんでした：{e}"))

    def devices_loaded(self, result):
        try:
            self.devices, self.pins = result
            if self.devices and not self.drivers and os.name == "nt":
                devs = list(self.devices)

                def got(found):
                    self.drivers = found
                self.app.run_in_background(lambda: parse_driver_report(driver_report(devs)), got, lambda e: None)
            self.b_load.config(state="normal")
            videos = [n for n, k in self.devices if k == "video"]
            audios = [n for n, k in self.devices if k == "audio"]
            self.combos["video"]["values"] = videos
            self.combos["audio"]["values"] = ["（音声なし）"] + audios
            # 入力端子を切り替えられる機器（ビデオキャプチャー）を優先して選ぶ
            best = next((v for v in videos if self.pins.get(v, {}).get("video")), videos[0] if videos else "")
            if self.v_video.get() not in videos:
                self.v_video.set(best)
            self.on_video()
            self.msg.config(text="" if videos else "映像の機器が見つかりません。キャプチャー機器をつないで、「機器を読み込み直す」を押してください。")
            self.auto_idle()
        except tk.TclError:
            pass

    def on_video(self):
        name = self.v_video.get()
        pins = self.pins.get(name, {}).get("video", [])
        labels = ["（変えない）"] + [crossbar_label(n) for _, n in pins]
        self.combos["pin"]["values"] = labels
        if self.v_pin.get() not in labels:
            self.v_pin.set(labels[0])
        pair = dshow_pair(name, self.devices) if name else None
        audios = [n for n, k in self.devices if k == "audio"]
        if self.v_audio.get() not in audios and self.v_audio.get() != "（音声なし）":
            self.v_audio.set(pair or "（音声なし）")

    def on_codec(self):
        for name, _, note in REC_CODECS:
            if name == self.v_codec.get():
                self.codec_note.config(text=note)
        self.update_space()

    def space_estimate(self):
        """(保存先の空き GB, この形式で録れる時間 秒, 1秒あたり MB)。フォルダが無い・分からないときは None"""
        folder = self.v_dir.get().strip()
        try:
            free = shutil.disk_usage(folder).free
        except OSError:
            return None
        rate = self.rate_seen.get(self.v_codec.get()) or REC_RATE_MB.get(self.v_codec.get(), 10.0)
        usable = max(0.0, free / 1024 ** 2 - REC_MIN_FREE_GB * 1024)
        return free / 1024 ** 3, usable / rate, rate

    def update_space(self):
        """録画を始める前に、この形式であと何時間録れるかを表示する"""
        if self.job:
            return
        est = self.space_estimate()
        try:
            if est is None:
                self.space_note.config(foreground=ui_color("bad"), text="保存するフォルダが見つかりません。")
                return
            free, secs, rate = est
            measured = self.v_codec.get() in self.rate_seen
            low = secs < 3600
            self.space_note.config(foreground=ui_color("bad") if low else ui_color("muted"), text=(
                f"空き {free:,.1f} GB：この形式で あと 約 {fmt_dur(secs)} 録れます"
                f"（毎秒 約 {rate:.1f} MB。{'この PC で録った実績' if measured else '目安'}。"
                f"空きが {REC_MIN_FREE_GB:g} GB を切ると、ファイルを閉じて自動で止めます）"))
        except tk.TclError:
            pass

    def choose_dir(self):
        d = filedialog.askdirectory(parent=self.win, initialdir=self.v_dir.get() or None, title="保存するフォルダ")
        if d:
            self.v_dir.set(os.path.normpath(d))
            self.update_space()
            bad = bad_chars(os.path.normpath(d))
            if bad:
                messagebox.showwarning(APP_TITLE, f"このフォルダの場所には、AviSynth で扱えない文字（{' '.join(bad)}）があります。\n\n{os.path.normpath(d)}\n\n"
                                                  "録画はできますが、このままではエンコードできません。別のフォルダを選ぶのがおすすめです。", parent=self.win)

    def abuf(self):
        """音声の受け取りの大きさ（ミリ秒）。指定なしなら 0"""
        try:
            return int(self.v_abuf.get().split()[0])
        except (ValueError, IndexError):
            return 0

    def selection(self):
        """今選ばれている (映像の機器, 音声の機器か None, 映像の端子の番号, 音声の端子の番号)"""
        video = self.v_video.get()
        audio = self.v_audio.get()
        audio = None if audio in ("", "（音声なし）") else audio
        pins = self.pins.get(video, {})
        vpin = next((num for num, n in pins.get("video", []) if crossbar_label(n) == self.v_pin.get()), None)
        apin = pins["audio"][0][0] if (vpin is not None and pins.get("audio")) else None
        return video, audio, vpin, apin

    # ----- プレビューと音量メーター（別スレッドで受け取る）
    def open_meter(self):
        """音量メーター用の受け口（このパソコンの中だけで使う通信）を開く。開けなければ None"""
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            srv.settimeout(20)
            return srv
        except OSError:
            return None

    def start_player(self):
        """音を出すための ffplay を動かす。ffplay.exe が無い・動かせないときは None（音量メーターだけになる）"""
        self.stop_player()
        if not self.v_sound.get():
            return None
        fp = find_tool("ffplay", self.app.vars["ffmpeg"].get()) or find_tool("ffplay", self.app.vars["ffmpeg24"].get())
        if not fp:
            self.sound_note = "音を出すには、ffmpeg.exe と同じフォルダに ffplay.exe が必要です（今は音量メーターだけ）。"
            return None
        try:
            self.player = subprocess.Popen(build_ffplay_cmd(fp), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, creationflags=NOCONSOLE)
            self.sound_note = ""
        except OSError as e:
            self.player = None
            self.sound_note = f"ffplay を動かせませんでした：{e}"
        return self.player

    def stop_player(self):
        pl, self.player = self.player, None
        if pl is not None:
            try:
                pl.kill()
            except OSError:
                pass

    def start_readers(self, proc, srv, owner, read_stderr=True):
        """ffmpeg から来るプレビューの映像と音量を、別スレッドで受け取り続ける。
        受け取る側が止まると ffmpeg の出力が詰まるので、画面の都合に関係なく、来た分はすぐ読み捨てる"""
        size = REC_PV_W * REC_PV_H * 3

        def read_video():
            try:
                while True:
                    buf = proc.stdout.read(size)
                    if len(buf) < size:
                        break
                    self.pv_dim = (REC_PV_W, REC_PV_H)
                    self.pv_frame = buf
                    self.pv_time = time.time()
            except (OSError, ValueError):
                pass
            try:
                proc.wait()
            except OSError:
                pass
            self.q.put(("end", owner, proc.returncode))

        def read_audio():
            import array
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            finally:
                try:
                    srv.close()
                except OSError:
                    pass
            player = self.player
            held, primed = bytearray(), False
            lead = int(REC_METER_RATE * 4 * REC_SOUND_LEAD)
            try:
                conn.settimeout(None)
                rest = b""
                while True:
                    data = conn.recv(8192)
                    if not data:
                        break
                    data = rest + data
                    n = len(data) // 4 * 4
                    rest = data[n:]
                    if n:
                        chunk = data[:n]
                        # 音を出す（ffplay へそのまま流す）。ffplay が止まっても、録画には関係しない
                        if player is not None and player is self.player and self.v_sound_on:
                            try:
                                if not primed:
                                    held += chunk
                                    if len(held) >= lead:
                                        player.stdin.write(bytes(held))
                                        player.stdin.flush()
                                        held, primed = bytearray(), True
                                else:
                                    player.stdin.write(chunk)
                                    player.stdin.flush()
                            except (OSError, ValueError):
                                player = None
                        elif primed or held:              # 「音を出す」を外した：次に入れたとき、またためてから出す
                            held, primed = bytearray(), False
                        a = array.array("h")
                        a.frombytes(chunk)
                        if sys.byteorder == "big":
                            a.byteswap()
                        self.meter_feed(a, 0.93)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

        def read_err():
            try:
                for raw in proc.stderr:
                    line = raw.decode("utf-8", errors="replace").rstrip()
                    if line:
                        self.q.put(("err", owner, line))
            except (OSError, ValueError):
                pass
        threading.Thread(target=read_video, daemon=True).start()
        if read_stderr:
            threading.Thread(target=read_err, daemon=True).start()
        if srv is not None:
            threading.Thread(target=read_audio, daemon=True).start()

    def meter_feed(self, a, decay):
        """音量メーター用に届いた音声（左右が交互に並んだ 16bit）から、音量・ピーク・左右の位相を出す。
        見るためだけの計算で、録画する音声には関係しない。別スレッドから呼ばれる"""
        if len(a) < 8:
            return
        now = time.time()
        left = max(abs(x) for x in a[0::8]) / 32768.0       # 4サンプルおき（メーターには十分）
        right = max(abs(x) for x in a[1::8]) / 32768.0
        self.level = [max(left, self.level[0] * decay), max(right, self.level[1] * decay)]
        self.level_time = now
        if max(left, right) >= END_QUIET:                   # テープの終わりを見つけるため：最後に音がした時刻
            self.loud_time = now
        self.sec_peak = max(self.sec_peak, left, right)     # 同じく：この 1 秒のピーク（end_watch が読んで 0 に戻す）
        for i, v in enumerate((left, right)):               # ピークの印：2 秒そのまま残す
            if v >= self.hold[i][0] or now - self.hold[i][1] > 2.0:
                self.hold[i] = [v, now]
        st = self.mstat
        if st.get("job") is not self.job:                   # 録画が始まった／終わった：数え直す（終わった分は、記録用にとっておく）
            self.mstat_last = st
            st = self.mstat = {"job": self.job, "peak": [0.0, 0.0], "full": 0, "csum": 0.0, "cn": 0, "anti": 0}
        st["peak"] = [max(st["peak"][0], left), max(st["peak"][1], right)]
        if max(left, right) >= 0.998:                       # ほぼ最大（0 dB）に届いた
            st["full"] += 1
            self.full_time = now
        if HAS_IMG:
            x = np.frombuffer(a, dtype=np.int16).astype(np.float32)
            L, R = x[0::2], x[1::2]
            n = min(len(L), len(R))
            L, R = L[:n], R[:n]
            pl, pr = float((L * L).sum()), float((R * R).sum())
            self.sec_sq += pl + pr                          # テープの終わりを見つけるため：この 1 秒の音の強さ
            self.sec_n += 2 * n
            if n and pl > n * 900 and pr > n * 900:         # 両方に音があるときだけ（−60 dB より小さい音は見ない）
                cor = float((L * R).sum()) / math.sqrt(pl * pr)
                self.phase = cor if self.phase is None or now - self.phase_time > 1.5 else self.phase * 0.85 + cor * 0.15
                self.phase_time = now
                st["csum"] += cor
                st["cn"] += 1
                if cor < -0.3:
                    st["anti"] += 1

    def draw_meter(self):
        c = self.meter
        try:
            c.delete("all")
            w = max(200, c.winfo_width())
            now = time.time()
            fresh = now - self.level_time < 1.5
            for i, name in enumerate(("左", "右")):
                y = 3 + i * 16
                c.create_text(4, y + 6, text=name, fill="#bbbbbb", anchor="w")
                c.create_rectangle(24, y, w - 60, y + 12, outline="#555555")
                v = self.level[i] if fresh else 0.0
                db = 20 * math.log10(v) if v > 1e-4 else -80.0
                frac = max(0.0, min(1.0, (db + 60) / 60))
                col = "#e04040" if db >= -1.0 else ("#e0c040" if db >= -9.0 else "#40c060")
                if frac > 0:
                    c.create_rectangle(25, y + 1, 25 + (w - 86) * frac, y + 11, fill=col, outline="")
                hv = self.hold[i][0] if fresh and now - self.hold[i][1] <= 2.0 else 0.0
                if hv > 1e-3:                               # ピークの印
                    hx = 25 + (w - 86) * max(0.0, min(1.0, (20 * math.log10(hv) + 60) / 60))
                    c.create_line(hx, y + 1, hx, y + 11, fill="#ffffff", width=2)
                full = fresh and hv >= 0.998                # この側が、ほぼ最大に届いた
                c.create_text(w - 4, y + 6, anchor="e", fill="#ff6b5e" if full else "#bbbbbb",
                              text=(f"{db:+.0f} dB" if fresh and db > -80 else "---"))
            # 位相（左右の音の似かた）：右端 +1 = 同じ音（モノラル）、まん中 0 = ばらばら、左端 −1 = 逆さま
            y = 36
            c.create_text(4, y + 6, text="位相", fill="#bbbbbb", anchor="w")
            x0, x1 = 40, w - 60
            c.create_rectangle(x0, y, x1, y + 12, outline="#555555")
            mid = (x0 + x1) / 2
            c.create_line(mid, y, mid, y + 12, fill="#555555")
            ph = self.phase if (fresh and self.phase is not None and now - self.phase_time < 1.5) else None
            if ph is not None:
                px = mid + (x1 - x0 - 4) / 2 * max(-1.0, min(1.0, ph))
                col = "#e04040" if ph < -0.3 else ("#e0c040" if ph < 0.0 else "#40c060")
                c.create_rectangle(min(mid, px), y + 2, max(mid, px), y + 10, fill=col, outline="")
                c.create_line(px, y + 1, px, y + 11, fill="#ffffff", width=2)
            c.create_text(w - 4, y + 6, anchor="e", fill="#ff6b5e" if (ph is not None and ph < -0.3) else "#bbbbbb",
                          text=(f"{ph:+.2f}" if ph is not None else "---"))
        except tk.TclError:
            pass

    # ----- 機器がつながっていない間のお遊び：「VHS」の文字が、枠の中を跳ね返る
    def saver_image(self, big, col):
        """文字・線・「V I D E O」を、地が透けた 1枚の絵にする（色ごとに 1回だけ作る）。
        1枚の絵なので、動かしたあとに跡が残らず、後ろにある文字（「映像を待っています…」など）も隠さない"""
        key = (big, col)
        if key in self.saver_imgs:
            return self.saver_imgs[key]
        from PIL import ImageDraw, ImageFont
        fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

        def font(names, size):
            for n in names:
                for q in (os.path.join(fdir, n), n):
                    try:
                        return ImageFont.truetype(q, size)
                    except OSError:
                        pass
            try:
                return ImageFont.load_default(size=size)
            except TypeError:                               # 古い Pillow
                return ImageFont.load_default()
        small = max(9, big // 4)
        fb = font(("impact.ttf", "ariblk.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"), big)
        fs = font(("consolab.ttf", "consola.ttf", "DejaVuSansMono-Bold.ttf"), small)
        probe = ImageDraw.Draw(Image.new("L", (8, 8)))
        l, t, r, b = probe.textbbox((0, 0), "VHS", font=fb)
        cw, ch = r - l, b - t
        lean = 0.22                                         # 字の傾き（自分で傾ける。書体の斜体は使わない）
        pad = 6
        w0 = cw + int(ch * lean) + pad * 2 + 4
        mask = Image.new("L", (w0, ch + pad * 2), 0)
        ImageDraw.Draw(mask).text((pad - l, pad - t), "VHS", font=fb, fill=255)
        mask = mask.transform(mask.size, Image.AFFINE, (1, lean, -lean * (ch + pad), 0, 1, 0), Image.BICUBIC)
        gap = max(3, big // 14)
        tw, th = w0 + 4, ch + pad * 2 + gap * 4 + small + 10
        img = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        img.paste((0, 0, 0, 255), (3, 3), mask)             # 影
        img.paste(SAVER_COLORS[col], (0, 0), mask)
        d = ImageDraw.Draw(img)
        y0 = ch + pad * 2
        for k in range(3):                                  # 文字の下の 3本の線（色ちがい）
            d.rectangle((4, y0 + k * gap, tw - 6, y0 + k * gap + 1), fill=SAVER_COLORS[(col + k + 1) % len(SAVER_COLORS)])
        sub = "V I D E O"
        sl, st, sr, sb = d.textbbox((0, 0), sub, font=fs)
        d.text(((tw - (sr - sl)) // 2 - sl, y0 + gap * 3 + 4 - st), sub, font=fs, fill="#dddddd")
        self.saver_imgs[key] = (ImageTk.PhotoImage(img), tw, th)
        return self.saver_imgs[key]

    def saver_tick(self):
        """録画も映像の表示もしていない間だけ動かす。文字は、ふつうの書体で自分で組んだもの"""
        c = self.canvas
        on = bool(self.v_saver.get()) and not self.job and not self.idle and HAS_PREVIEW
        if not on:
            if self.saver:
                c.delete("saver")
                self.saver = None
            return
        w, h = self.show_w, self.show_h
        sv = self.saver
        if sv is None or sv["size"] != (w, h) or not c.find_withtag("saver"):
            c.delete("saver")
            big = max(18, h // 6)
            if any(k[0] != big for k in self.saver_imgs):   # 枠の大きさが変わったら、作り直す
                self.saver_imgs = {}
            col = sv["col"] if sv else 0
            im, tw, th = self.saver_image(big, col)
            if sv is None or sv["size"] != (w, h):
                sv = {"size": (w, h), "x": float((w - tw) * 0.3), "y": float((h - th) * 0.4),
                      "dx": 1.7, "dy": 1.2, "col": col, "t": time.time()}
            sv = self.saver = dict(sv, tw=tw, th=th, big=big)
            c.create_image(self.show_x + int(sv["x"]), self.show_y + int(sv["y"]), anchor="nw", image=im, tags="saver")
        now = time.time()
        k = min(3.0, (now - sv["t"]) / 0.033)               # 止まっていた分は、少しだけまとめて進める
        sv["t"] = now
        nx, ny, hit = sv["x"] + sv["dx"] * k, sv["y"] + sv["dy"] * k, False
        if nx < 0 or nx + sv["tw"] > w:
            sv["dx"], hit = -sv["dx"], True
            nx = max(0.0, min(float(w - sv["tw"]), nx))
        if ny < 0 or ny + sv["th"] > h:
            sv["dy"], hit = -sv["dy"], True
            ny = max(0.0, min(float(h - sv["th"]), ny))
        sv["x"], sv["y"] = nx, ny
        c.coords("saver", self.show_x + int(nx), self.show_y + int(ny))
        c.tag_raise("saver")                                # 後ろの文字（「映像を待っています…」など）より手前に
        if hit:                                             # 壁に当たるたびに、色が変わる
            sv["col"] = (sv["col"] + 1) % len(SAVER_COLORS)
            c.itemconfigure("saver", image=self.saver_image(sv["big"], sv["col"])[0])

    def show_preview(self):
        active = bool(self.idle) or bool(self.job and self.job.get("preview"))
        try:
            if active and self.pv_frame is not None and self.pv_frame is not self.pv_shown and HAS_PREVIEW:
                first = self.pv_shown is None or self.tkimg is None
                frame, dim = self.pv_frame, self.pv_dim
                if len(frame) != dim[0] * dim[1] * 3:           # 録り方を切り替えた瞬間など：大きさが合わない絵は出さない
                    dim = (REC_PV_W, REC_PV_H) if len(frame) == REC_PV_W * REC_PV_H * 3 else (REC_SHOW_W, REC_SHOW_H)
                    if len(frame) != dim[0] * dim[1] * 3:
                        return
                self.pv_shown = frame
                img = Image.frombytes("RGB", dim, frame)
                if dim != (self.show_w, self.show_h):
                    img = img.resize((self.show_w, self.show_h), Image.BILINEAR)
                if first:
                    self.tkimg = ImageTk.PhotoImage(img)
                    self.canvas.delete("all")
                    self.canvas.create_image(self.show_x, self.show_y, anchor="nw", image=self.tkimg, tags="pv")
                else:
                    self.tkimg.paste(img)             # 画像を作り直さず、中身だけ入れ替える（毎秒30回でも軽い）
                    self.canvas.delete("note")
            elif not active and self.pv_shown is not None:
                self.pv_shown = self.pv_frame = None
                self.canvas.delete("all")
            if active and self.pv_frame is None:
                self.canvas.delete("all")
                self.canvas.create_text(self.show_x + self.show_w // 2, self.show_y + self.show_h // 2, fill="#cccccc",
                                        text="映像を待っています…")
            elif active and time.time() - self.pv_time > 3 and not self.canvas.find_withtag("note"):
                self.canvas.create_text(self.show_x + self.show_w // 2, self.show_y + self.show_h - 14, fill="#ffd24d", tags="note",
                                        text="プレビューが止まっています（録画は続いています）" if self.job else "映像が来ていません")
        except tk.TclError:
            pass

    # ----- 映像の確認（録画しない）
    def toggle_idle(self):
        """ボタン：映像を出す／止める。止めたら、自動では出し直さない（もう一度押すまで）"""
        if self.idle:
            self.want_idle = False
            self.stop_idle()
            return
        self.want_idle = True
        self.start_idle()

    def auto_idle(self):
        """録画していない間は、何もしなくても機器の映像を出しておく（窓を開いたとき・録画が終わったとき・機器を選び直したとき）"""
        try:
            if self.want_idle and HAS_PREVIEW and not self.job and not self.idle and os.name == "nt" \
                    and not (self.switcher is not None and self.switcher.poll() is None):
                self.start_idle(quiet=True)
        except tk.TclError:
            pass

    def restart_idle(self):
        """機器・入力端子を選び直したら、その設定で映像を出し直す"""
        if self.job or not self.idle:
            return
        self.stop_idle(wait=True)
        self.win.after(400, self.auto_idle)

    def check_devices(self):
        """機器をくわしく調べる。調べる間は機器を開けないので、出している映像は止める"""
        if self.idle:
            self.stop_idle(wait=True)
            self.pv_note.config(text="機器を調べるため、映像を止めました。調べ終わったら、「映像を出す」で出し直せます。")
        self.app.check_capture_devices()

    # ----- ドライバを通さない取り込み
    def show_direct_path(self):
        if self.v_down.get():
            p = self.direct_script
            self.l_direct.config(text=(p if len(p) <= 60 else "…" + p[-58:]) if p else "（取得プログラムが選ばれていません）")
        else:
            self.l_direct.config(text=f"本体に入っているものを使います（{capture_versions()}）")

    def capture_script(self):
        """使う取得プログラム（gvusb2_capture.py）の場所。ふだんは、本体に入っているものを書き出した場所"""
        if self.v_down.get() and os.path.isfile(self.direct_script):
            return self.direct_script
        return capture_install()

    def on_direct_own(self):
        """「別の場所のものを使う」を切り替えた"""
        if self.v_down.get() and not os.path.isfile(self.direct_script):
            if not self.choose_direct():
                self.v_down.set(False)
            return
        self.show_direct_path()
        self.save_settings()
        if self.v_direct.get():
            self.on_direct()

    def choose_direct(self):
        path = filedialog.askopenfilename(parent=self.win, title="取得プログラム（gvusb2_capture.py）を選ぶ",
                                          initialdir=os.path.dirname(self.direct_script) if self.direct_script else None,
                                          filetypes=[("取得プログラム", "*.py"), ("すべて", "*.*")])
        if not path:
            return False
        self.direct_script = path
        self.v_down.set(True)
        self.show_direct_path()
        self.save_settings()
        if self.v_direct.get():
            self.on_direct()
        return True

    def on_dinput(self):
        """ドライバを通さないときの入力端子を変えた：値を覚えて、取得プログラムを動かし直す"""
        val = dict(DIRECT_INPUTS).get(self.v_dinput.get())
        if val is None or val == self.direct_input or self.job:
            return
        self.direct_input = val
        self.save_settings()
        if self.v_direct.get():
            self.on_direct()

    def on_dvstart(self):
        val = dict(DIRECT_VSTARTS).get(self.v_dvstart.get())
        if val is None or val == self.direct_vstart or self.job:
            return
        self.direct_vstart = val
        self.save_settings()
        if self.v_direct.get():
            self.on_direct()

    def toggle_more(self):
        """くわしい設定・調べる道具を、出す／しまう"""
        show = not self.v_more.get()
        self.v_more.set(show)
        if show:
            self.more.grid(row=12, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        else:
            self.more.grid_forget()
        self.b_more.config(text=("▼ " if show else "▶ ") + "くわしい設定・調べる道具")

    def apply_mode(self):
        """録り方に合わせて、使わない欄を出さない（ドライバを通さないとき：純正用の欄。純正のとき：取得プログラムの欄）"""
        direct = bool(self.v_direct.get())
        if direct:
            self.g_vendor.grid_forget()
            self.more_vendor.pack_forget()
            self.g_direct.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        else:
            self.g_direct.grid_forget()
            self.g_vendor.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(6, 4))
            self.more_vendor.pack(fill="x", side="top", before=self.more_common)
        if not self.job:
            for key, cb in self.combos.items():
                cb.config(state="disabled" if (key != "codec" and direct) else "readonly")

    def on_direct(self):
        """録り方を切り替えたら、その方式で映像を出し直す"""
        self.apply_mode()
        self.save_settings()
        self.want_idle = True
        if self.job:
            return
        self.stop_idle(wait=True)
        self.win.after(400, self.auto_idle)

    def open_switcher(self):
        """ドライバの切り替えの画面（取得プログラムと同じフォルダの gvusb2_gui.pyw）を開く。切り替えそのものは、その画面が行う"""
        if self.job:
            return
        if self.switcher is not None and self.switcher.poll() is None:
            messagebox.showinfo(APP_TITLE, "切り替えの画面は、もう開いています。", parent=self.win)
            return
        # 切り替えの画面は、前に選んだフォルダにあれば、それを使う（その画面は、自分のフォルダの中の純正ドライバの配布物を探すので）。
        # 無ければ、本体に入っているものを使う
        gui = os.path.join(os.path.dirname(self.direct_script), "gvusb2_gui.pyw") if self.direct_script else ""
        if not os.path.isfile(gui):
            try:
                gui = os.path.join(os.path.dirname(capture_install()), "gvusb2_gui.pyw")
            except (OSError, ValueError) as e:
                messagebox.showwarning(APP_TITLE, f"切り替えの画面を用意できませんでした。\n\n{e}", parent=self.win)
                return
        self.stop_idle(wait=True)        # 切り替えの間は、機器を放しておく
        try:
            self.switcher = subprocess.Popen([sys.executable or "python", gui], cwd=os.path.dirname(gui))
        except OSError as e:
            self.switcher = None
            messagebox.showwarning(APP_TITLE, f"切り替えの画面を開けませんでした。\n\n{e}", parent=self.win)
            return
        self.pv_note.config(text="ドライバの切り替えの画面を開いています。切り替えの間は、映像を止めています。\n"
                                 "切り替えが終わったら、その画面を閉じてください（閉じると、また映像を出します）。")

    def offer_capture_update(self, script):
        """取得プログラムが古い版なら、置きかえるかを聞く（アプリを起動してから 1回だけ）。取得プログラムを動かす前に呼ぶ"""
        if getattr(self, "capture_asked", False):
            return
        self.capture_asked = True
        folder = os.path.dirname(os.path.abspath(script))
        try:
            todo = capture_updates(folder)
        except OSError:
            return
        if not todo:
            return
        rows = "\n".join(f"・{name}：" + (f"v{have} → v{ver}" if have is not None else f"（無い）→ v{ver}") for name, have, ver in todo)
        if not messagebox.askyesno(APP_TITLE, "取得プログラムに、新しい版があります。置きかえますか？\n\n" + rows
                                   + f"\n\nフォルダ：{folder}\n\n"
                                   "・今のファイルは、「(名前).old-v(版)」という名前で、同じフォルダに残します\n"
                                   "・配っている場所（GitHub）から取ってきて、中身を確かめてから置きかえます\n\n"
                                   "「いいえ」なら、今のまま使います（新しい機能の一部は、古い版では働きません）。", parent=self.win):
            return
        try:
            done = capture_replace(folder, todo)
            self.pv_note.config(text="取得プログラムを置きかえました：" + "・".join(done))
        except Exception as e:
            messagebox.showwarning(APP_TITLE, f"取得プログラムを置きかえられませんでした（今のまま使います）。\n\n{e}", parent=self.win)

    def start_direct_idle(self, quiet=False):
        """取得プログラムを動かして、映像と音声を受け取り始める（録画はしない）"""
        try:
            script = self.capture_script()
        except (OSError, ValueError) as e:
            if not quiet:
                messagebox.showwarning(APP_TITLE, f"取得プログラムを用意できませんでした。\n\n{e}", parent=self.win)
            else:
                self.pv_note.config(text=f"取得プログラムを用意できませんでした：{e}")
            return
        if not HAS_IMG:
            self.pv_note.config(text="ドライバを通さない取り込みには、numpy と Pillow が必要です。")
            return
        if self.v_down.get():                # 別の場所のものを使うときだけ：古い版なら、置きかえるかを聞く
            self.offer_capture_update(script)
        try:
            feed = DirectFeed()
        except OSError as e:
            self.pv_note.config(text=f"受け口を開けませんでした：{e}")
            return
        fd, prog_path = tempfile.mkstemp(prefix="avs_maker_direct_", suffix=".txt")
        os.close(fd)
        fd, log_path = tempfile.mkstemp(prefix="avs_maker_direct_", suffix=".log")
        logf = os.fdopen(fd, "wb")
        cmd = build_direct_cmd(direct_python(), script, feed.vport, feed.aport, self.direct_input, self.direct_status,
                               self.direct_vstart)
        try:
            # 取得プログラムは libusbK.dll を名前で探す。前に選んだフォルダに置いてある場合に備えて、そのフォルダも探す場所に足す
            env = None
            old = os.path.dirname(self.direct_script) if self.direct_script else ""
            if old and os.path.isdir(old):
                env = dict(os.environ)
                env["PATH"] = env.get("PATH", "") + os.pathsep + old
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=logf,
                                    cwd=os.path.dirname(script) or None, env=env, creationflags=NOCONSOLE)
        except OSError as e:
            feed.close()
            self.pv_note.config(text=f"取得プログラムを動かせませんでした：{e}")
            return
        finally:
            logf.close()
        feed.start(audio=True)
        clock = AudioClock()
        clock.keep_rows = False
        clock.feed_values(0.0, 48000, 0)
        idle = {"proc": proc, "err": [], "kind": "idle", "live": True, "direct": True, "feed": feed, "cmd": cmd, "t0": time.time(),
                "prog_path": prog_path, "prog_pos": 0, "prog_cur": {}, "prog": {}, "log_path": log_path,
                "log_pos": 0, "clock": clock, "overflow": 0, "video": DIRECT_NAME, "audio": DIRECT_NAME,
                "pin": "-", "tap": None, "abuf": 0, "off0": None, "ready": False, "fps_mark": (time.time(), 0), "fps": "-"}
        self.idle = idle
        self.pv_frame = self.pv_shown = None

        def on_preview(rgb):
            self.pv_dim = (REC_SHOW_W, REC_SHOW_H)
            self.pv_frame = rgb
            self.pv_time = time.time()
        feed.on_preview = on_preview
        self.start_player()

        def read_out():
            try:
                for raw in proc.stdout:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if line == "READY" or line.startswith("READY "):
                        m = re.match(r"READY (\d+)x(\d+)(?: (yuyv|yvyu))?$", line)
                        feed.set_size(*((int(m.group(1)), int(m.group(2)), m.group(3) or "") if m else ()))
                        idle["ready"] = True
                    elif line:
                        self.q.put(("err", idle, line))
            except (OSError, ValueError):
                pass
            feed.size_evt.set()
            try:
                proc.wait()
            except OSError:
                pass
            self.q.put(("end", idle, proc.returncode))

        def read_meter():
            import array
            player = self.player
            held, primed = bytearray(), False
            lead = int(REC_METER_RATE * 4 * REC_SOUND_LEAD)
            while feed.alive:
                try:
                    chunk = feed.mq.get(timeout=0.5)
                except queue.Empty:
                    continue
                if player is not None and player is self.player and self.v_sound_on:
                    try:
                        if not primed:
                            held += chunk
                            if len(held) >= lead:
                                player.stdin.write(bytes(held))
                                player.stdin.flush()
                                held, primed = bytearray(), True
                        else:
                            player.stdin.write(chunk)
                            player.stdin.flush()
                    except (OSError, ValueError):
                        player = None
                elif primed or held:
                    held, primed = bytearray(), False
                a = array.array("h")
                a.frombytes(chunk)
                if sys.byteorder == "big":
                    a.byteswap()
                self.meter_feed(a, 0.985)
        threading.Thread(target=read_out, daemon=True).start()
        threading.Thread(target=read_meter, daemon=True).start()
        self.b_idle.config(text="映像を止める")
        self.pv_note.config(text="録画はしていません。ドライバを通さない取り込みの映像と音量を表示しています。")

    def direct_tick(self, idle):
        """ドライバを通さない取り込みの様子を、今までの表示・記録のしくみに合わせて写す。
        ・足したコマ ＝ 取得側が落としたので、前のコマで埋めた数
        ・音声の時計 ＝ 映像と音声の位置の差（off）の変わり方。2 秒ごとに1点（プラス＝映像のわりに音が足りない）"""
        feed = idle["feed"]
        t0, n0 = idle["fps_mark"]
        now = time.time()
        if now - t0 >= 1.0:
            idle["fps"] = f"{(feed.vframes - n0) / (now - t0):.2f}"
            idle["fps_mark"] = (now, feed.vframes)
        idle["prog"] = {"dup_frames": str(feed.filled), "drop_frames": "0", "fps": idle["fps"], "speed": "-"}
        for off in feed.take_blocks():
            if idle["off0"] is None:
                idle["off0"] = off
            ck = idle["clock"]
            ck.feed_values(ck.samples / 48000 + (off - idle["off0"]), 48000, feed.BLOCK)
            tap = idle.get("tap")
            if tap:
                c = tap["clock"]
                c.feed_values(c.samples / 48000 + (off - tap["off0"]), 48000, feed.BLOCK)

    def start_idle(self, quiet=False):
        if self.job or self.idle:
            return
        if self.switcher is not None and self.switcher.poll() is None:
            self.pv_note.config(text="ドライバの切り替えの画面を開いている間は、映像を出せません。切り替えの画面を閉じてください。")
            return
        if self.v_direct.get():
            self.start_direct_idle(quiet)
            return
        ff = self.app.tool("ffmpeg")
        video, audio, vpin, apin = self.selection()
        if not ff or not video:
            if not quiet:
                messagebox.showwarning(APP_TITLE, "映像の機器が選ばれていません。", parent=self.win)
            return
        srv = self.open_meter() if audio else None
        abuf = self.abuf()
        live = bool(self.v_live.get()) and not self.live_broken
        if live:
            # つなぎっぱなし：この ffmpeg が、窓を開いている間ずっと機器につながる。録画は、ここから受け取ったものを書くだけ
            try:
                feed = LiveFeed()
            except OSError:
                live = False
        if live:
            fd, prog_path = tempfile.mkstemp(prefix="avs_maker_live_", suffix=".txt")
            os.close(fd)
            fd, log_path = tempfile.mkstemp(prefix="avs_maker_live_", suffix=".log")
            logf = os.fdopen(fd, "wb")
            cmd = build_live_capture_cmd(ff, video, audio, vpin, apin, feed.vport, feed.aport,
                                         srv.getsockname()[1] if srv else None, progress=prog_path, audio_buf=abuf)
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=logf,
                                        creationflags=NOCONSOLE)
            except OSError as e:
                feed.close()
                if not quiet:
                    messagebox.showwarning(APP_TITLE, f"ffmpeg を動かせませんでした。\n\n{e}", parent=self.win)
                return
            finally:
                logf.close()
            feed.start(audio=bool(audio))
            clock = AudioClock()
            clock.keep_rows = False
            self.idle = {"proc": proc, "err": [], "kind": "idle", "live": True, "feed": feed, "cmd": cmd, "t0": time.time(),
                         "prog_path": prog_path, "prog_pos": 0, "prog_cur": {}, "prog": {}, "log_path": log_path,
                         "log_pos": 0, "clock": clock, "overflow": 0, "video": video, "audio": audio,
                         "pin": self.v_pin.get(), "tap": None, "abuf": abuf}
        else:
            cmd = build_preview_cmd(ff, video, audio, vpin, apin, srv.getsockname()[1] if srv else None, audio_buf=abuf)
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        creationflags=NOCONSOLE)
            except OSError as e:
                if not quiet:
                    messagebox.showwarning(APP_TITLE, f"ffmpeg を動かせませんでした。\n\n{e}", parent=self.win)
                return
            self.idle = {"proc": proc, "err": [], "kind": "idle", "t0": time.time()}
        self.pv_frame = self.pv_shown = None
        if srv is not None:
            self.start_player()
        self.start_readers(proc, srv, self.idle, read_stderr=not live)
        self.b_idle.config(text="映像を止める")
        self.pv_note.config(text="録画はしていません。機器から来ている映像と音量を表示しています。")

    def on_live(self):
        """「つなぎっぱなしで録る」を切り替えたら、その方式で映像を出し直す"""
        self.live_broken = False
        self.restart_idle()

    @staticmethod
    def drop_idle_files(idle):
        """つなぎっぱなしの ffmpeg の後片づけ（受け口を閉じ、一時ファイルを消す）"""
        if idle.get("live"):
            idle["feed"].close()
            for path in (idle["prog_path"], idle["log_path"]):
                try:
                    os.remove(path)
                except OSError:
                    pass

    def stop_idle(self, wait=False):
        idle = self.idle
        if not idle:
            return
        self.idle = None
        self.stop_player()
        proc = idle["proc"]
        if idle.get("direct") and proc.poll() is None:
            try:                             # 取得プログラムには、後片づけ（USB を止める）をしてから終わってもらう
                proc.stdin.write(b"quit\n")
                proc.stdin.flush()
                proc.stdin.close()
                proc.wait(timeout=3)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        try:
            proc.kill()                      # ファイルを書いていないので、そのまま止めてよい
        except OSError:
            pass
        if wait or idle.get("live"):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self.drop_idle_files(idle)
        try:
            self.b_idle.config(text="映像を出す（録画しない）")
            self.pv_note.config(text="")
        except tk.TclError:
            pass

    # ----- 録画
    def start(self, preview=None, retried=False):
        if self.job:
            return
        ff = self.app.tool("ffmpeg")
        video, audio, vpin, apin = self.selection()
        folder = self.v_dir.get().strip()
        direct = bool(self.v_direct.get())
        if direct:
            idle = self.idle
            if not ff:
                return
            if not (idle and idle.get("direct") and idle["feed"].alive and idle["feed"].vframes > 0):
                messagebox.showwarning(APP_TITLE, "ドライバを通さない取り込みの映像が、まだ来ていません。\n\n"
                                       "「映像を出す」を押して、プレビューに映像が出てから、録画を始めてください。", parent=self.win)
                return
        elif not ff or not video:
            messagebox.showwarning(APP_TITLE, "映像の機器が選ばれていません。", parent=self.win)
            return
        if not os.path.isdir(folder):
            messagebox.showwarning(APP_TITLE, "保存するフォルダがありません。「選ぶ…」で選んでください。", parent=self.win)
            return
        try:
            minutes = float(self.v_limit.get() or 0)
        except ValueError:
            minutes = 0
        codec = next(c for c in REC_CODECS if c[0] == self.v_codec.get())
        try:
            delay = int(float(self.v_delay.get() or 0))
        except ValueError:
            messagebox.showwarning(APP_TITLE, "音声を遅らせる量は、数字（ミリ秒）で入れてください。", parent=self.win)
            return
        if abs(delay) > REC_DELAY_MAX:
            messagebox.showwarning(APP_TITLE, f"音声を遅らせる量は、−{REC_DELAY_MAX}〜{REC_DELAY_MAX} ミリ秒の範囲で入れてください。", parent=self.win)
            return
        if not retried:
            self.save_settings()
            bad = bad_chars(folder)
            if bad and folder != getattr(self, "bad_dir_ok", None):      # 同じフォルダでは、アプリを起動してから 1回だけ聞く
                if not messagebox.askyesno(
                        APP_TITLE, f"保存するフォルダの場所に、AviSynth で扱えない文字（{' '.join(bad)}）があります。\n\n{folder}\n\n"
                                   "録画はできますが、このままではエンコードできません\n（あとでフォルダの名前を変えるか、動画を別のフォルダへ移せば、できます）。\n\n"
                                   "このまま録画を始めますか？", icon="warning", parent=self.win):
                    return
                self.bad_dir_ok = folder
            est = self.space_estimate()
            if est is not None:
                free_gb, secs, rate = est
                want = minutes * 60
                if want > 0 and secs < want:
                    if not messagebox.askyesno(
                            APP_TITLE, f"{minutes:g} 分の録画には 約 {want * rate / 1024:,.1f} GB 必要ですが、"
                                       f"保存先の空きは {free_gb:,.1f} GB です（録れるのは 約 {fmt_dur(secs)}）。\n\n"
                                       f"空きが {REC_MIN_FREE_GB:g} GB を切った所で、ファイルを閉じて自動で止まります。録画を始めますか？",
                            icon="warning", default="no", parent=self.win):
                        return
                elif secs < 600 and not messagebox.askyesno(
                        APP_TITLE, f"保存先の空きが {free_gb:,.1f} GB しかありません（録れるのは 約 {fmt_dur(secs)}）。録画を始めますか？",
                        icon="warning", default="no", parent=self.win):
                    return
            if self.app.running and not messagebox.askyesno(
                    APP_TITLE, "エンコード中です。同時に録画すると、コマ落ちしやすくなります。録画を始めますか？", parent=self.win):
                return
        idle = self.idle
        if direct:
            if idle and idle.get("direct") and idle["feed"].alive:
                self.start_live(ff, idle, folder, minutes, codec, delay)
            return
        if idle and idle.get("live") and idle["feed"].alive and not retried and idle["video"] == video \
                and (idle["audio"] or None) == (audio or None) and idle.get("abuf", 0) == self.abuf():
            self.start_live(ff, idle, folder, minutes, codec, delay)
            return
        # 「つなぎっぱなしで録る」に印があるのに、今までの方式で録ることになった理由（結果に出す。調べるため）
        why = ""
        if self.v_live.get() and not retried:
            if self.live_broken:
                why = "つなぎっぱなしでは映像が出なかった：" + " / ".join(self.live_err[-6:])
            elif not idle:
                why = "録画を始めたとき、機器の映像を出していなかった（止めていた）"
            elif not idle.get("live"):
                why = "機器の映像を、今までの方式で出していた"
            elif not idle["feed"].alive:
                why = "受け取りが止まっていた：" + (idle["feed"].error or "理由は分からない")
            else:
                why = "機器の選択が、映像を出したときと変わっていた"
        self.why_not_live = why
        if self.idle:                        # 1つの機器を同時に2つは開けないので、確認を止めてから録画を始める
            self.stop_idle(wait=True)
            time.sleep(0.5)
        if preview is None:
            preview = bool(self.v_preview.get()) and HAS_PREVIEW
        out = self.out_path(folder)
        fd, prog_path = tempfile.mkstemp(prefix="avs_maker_rec_", suffix=".txt")
        os.close(fd)
        # ffmpeg の知らせ（エラー出力）も一時ファイルに書かせて、続きから読む。
        # 音声の時刻を知らせてもらうので量が多い。パイプで受けると、こちらが読むのを止めたときに ffmpeg まで止まってしまう
        fd, log_path = tempfile.mkstemp(prefix="avs_maker_rec_", suffix=".log")
        logf = os.fdopen(fd, "wb")
        srv = self.open_meter() if (preview and audio) else None
        cmd = build_record_cmd(ff, video, audio, out, codec[1], vpin, apin, minutes * 60, progress=prog_path,
                               preview=preview, meter_port=srv.getsockname()[1] if srv else None, measure=True,
                               delay_ms=delay, audio_buf=self.abuf(), meta=deck_meta(self.v_deck.get()))
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE if preview else subprocess.DEVNULL,
                                    stderr=logf, creationflags=NOCONSOLE)
        except OSError as e:
            logf.close()
            messagebox.showwarning(APP_TITLE, f"ffmpeg を動かせませんでした。\n\n{e}", parent=self.win)
            return
        finally:
            if not logf.closed:
                logf.close()                 # ffmpeg が自分で開いているので、こちらの分は閉じてよい
        job = {"proc": proc, "out": out, "cmd": cmd, "t0": time.time(), "prog": {}, "err": [], "overflow": 0,
               "stopping": False, "codec": codec[0], "video": video, "audio": audio, "pin": self.v_pin.get(),
               "limit": minutes, "folder": folder, "preview": preview, "retried": retried,
               "prog_path": prog_path, "prog_pos": 0, "prog_cur": {}, "kind": "rec",
               "log_path": log_path, "log_pos": 0, "clock": AudioClock(), "started": time.strftime("%Y-%m-%d %H:%M:%S"),
               "detail": bool(self.v_detail.get()), "delay": delay,
               "dup_log": [], "dup_last": (0, 0), "why_not_live": getattr(self, "why_not_live", ""),
               "abuf": self.abuf()}
        self.job = job
        self.pv_frame = self.pv_shown = None
        if preview:
            if srv is not None:
                self.start_player()
            self.start_readers(proc, srv, job, read_stderr=False)
        else:
            q = self.q

            def wait_end():
                proc.wait()
                q.put(("end", job, proc.returncode))
            threading.Thread(target=wait_end, daemon=True).start()
        self.last_file, self.report = None, ""
        self.set_busy(True)
        self.msg.config(foreground="", text=f"録画しています：{out}"
                        + ("\n（プレビューなしで録画し直しています）" if retried else ""))
        self.pv_note.config(text="録画中です。" + ("" if preview else "プレビューは出していません。"))
        self.update_stat()

    def start_live(self, ff, idle, folder, minutes, codec, delay):
        """つなぎっぱなしで録画を始める：機器は開き直さず、今のコマから、ファイルに書く ffmpeg へ渡し始める"""
        feed, audio = idle["feed"], idle["audio"]
        self.read_progress(idle)
        self.read_log(idle)
        out = self.out_path(folder)
        fd, prog_path = tempfile.mkstemp(prefix="avs_maker_rec_", suffix=".txt")
        os.close(fd)
        fd, log_path = tempfile.mkstemp(prefix="avs_maker_rec_", suffix=".log")
        logf = os.fdopen(fd, "wb")
        try:
            asrv = LiveFeed._server() if audio else None
        except OSError:
            asrv = None
        fsize = getattr(feed, "size", None)      # ドライバを通さないとき：取得側が知らせてきた大きさ（フルなら 720x484）
        rec_size = "%dx%d" % fsize if fsize and fsize != (720, 480) else None
        cmd = build_live_writer_cmd(ff, out, codec[1], asrv.getsockname()[1] if asrv else None, progress=prog_path,
                                    size=rec_size, pixfmt=getattr(feed, "pixfmt", None), meta=deck_meta(self.v_deck.get()))
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=logf,
                                    creationflags=NOCONSOLE)
        except OSError as e:
            messagebox.showwarning(APP_TITLE, f"ffmpeg を動かせませんでした。\n\n{e}", parent=self.win)
            return
        finally:
            logf.close()
        ck = idle["clock"]
        drift = (ck.drift or 0.0) if (audio and asrv) else 0.0
        direct = bool(idle.get("direct"))
        off = feed.offset() if direct else None
        if direct:
            drift = off or 0.0           # ドライバを通さないとき：映像と音声の位置の差（届いた時刻から出したもの）
        r = feed.begin(bool(audio and asrv), delay, drift, int(round(minutes * 60 * feed.FPS)) if minutes > 0 else 0)
        live_writers(r, proc, asrv)
        ip = idle["prog"]

        def num(key):
            try:
                return int(ip.get(key, 0))
            except ValueError:
                return 0
        job = {"proc": proc, "out": out, "cmd": cmd, "t0": time.time(), "prog": {}, "err": [], "overflow": 0,
               "stopping": False, "codec": codec[0], "video": idle["video"], "audio": audio if asrv else None,
               "pin": idle["pin"], "limit": minutes, "folder": folder, "preview": False, "retried": False,
               "prog_path": prog_path, "prog_pos": 0, "prog_cur": {}, "kind": "rec",
               "log_path": log_path, "log_pos": 0, "clock": AudioClock(), "started": time.strftime("%Y-%m-%d %H:%M:%S"),
               "detail": bool(self.v_detail.get()), "delay": delay, "dup_log": [], "dup_last": (0, 0),
               "live": True, "r": r, "idle": idle, "base": (num("dup_frames"), num("drop_frames")),
               "head": ck.start, "drift0": drift, "capture_cmd": idle["cmd"], "connected": r["N"] / feed.FPS,
               "abuf": idle.get("abuf", 0), "direct": direct}
        idle["tap"] = {"t0": r["N"] / feed.FPS, "clock": job["clock"], "err": job["err"], "job": job, "off0": drift}
        if direct:
            job["clock"].keep_rows = False
            job["clock"].feed_values(0.0, 48000, 0)
            job["head"] = -drift
            job["off_known"] = off is not None
            job["fill0"], job["bad0"], job["agap0"] = feed.filled, feed.bad, len(feed.agaps)
        self.job = job
        q = self.q

        def wait_end():
            proc.wait()
            q.put(("end", job, proc.returncode))
        threading.Thread(target=wait_end, daemon=True).start()
        self.last_file, self.report = None, ""
        self.set_busy(True)
        self.msg.config(foreground="", text=f"録画しています：{out}")
        self.pv_note.config(text="録画中です。")
        self.update_stat()

    def save_settings(self):
        """録画の窓の設定を、録画用の設定ファイルに残す（本体の設定ファイルには触らない）"""
        try:
            delay = max(-REC_DELAY_MAX, min(REC_DELAY_MAX, int(float(self.v_delay.get() or 0))))
        except (ValueError, tk.TclError):
            delay = 0
        data = {"audio_delay_ms": delay, "live": bool(self.v_live.get()), "folder": self.v_dir.get().strip(), "codec": self.v_codec.get(),
                "direct": bool(self.v_direct.get()), "direct_script": self.direct_script, "direct_own": bool(self.v_down.get()), "direct_input": self.direct_input,
                "direct_status": self.direct_status, "direct_vstart": self.direct_vstart,
                "auto_add": bool(self.v_auto_add.get()), "auto_end": bool(self.v_auto_end.get()), "last_tab": self.app.tab_name(),
                "deck": self.v_deck.get().strip(), "saver": bool(self.v_saver.get())}
        try:
            with open(REC_SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def read_log(self, job):
        """ffmpeg の知らせのファイルを、前に読んだ所の続きから読む。音声の時刻の行は測るのに使い、それ以外を知らせとして残す"""
        if job.get("direct") and job.get("kind") == "idle":
            self.direct_tick(job)
        try:
            with open(job["log_path"], "rb") as f:
                f.seek(job["log_pos"])
                data = f.read()
        except OSError:
            return
        cut = data.rfind(b"\n")
        if cut < 0:
            return
        job["log_pos"] += cut + 1
        for line in data[:cut].decode("utf-8", errors="replace").replace("\r", "\n").splitlines():
            line = line.rstrip()
            if not line:
                continue
            tap = job.get("tap")                 # つなぎっぱなしで録画中：その録画の分としても数える
            if job["clock"].feed(line):
                last = job["clock"].last
                if tap and last and last[0] >= tap["t0"]:
                    tap["clock"].feed_values(last[0] - tap["t0"], last[1], last[2])
                continue
            job["err"].append(line)
            if tap:
                tap["err"].append(line)
            if "real-time buffer" in line:
                job["overflow"] += 1
                if tap:
                    tap["job"]["overflow"] += 1
        del job["err"][:-300]

    def read_progress(self, job):
        """ffmpeg が書き出している進み具合のファイルを、前に読んだ所の続きから読む"""
        try:
            with open(job["prog_path"], "rb") as f:
                f.seek(job["prog_pos"])
                data = f.read()
        except OSError:
            return
        cut = data.rfind(b"\n")
        if cut < 0:
            return
        job["prog_pos"] += cut + 1
        for line in data[:cut].decode("utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                job["prog_cur"][k.strip()] = v.strip()
                if k.strip() == "progress":
                    job["prog"] = dict(job["prog_cur"])
                    if "dup_log" in job:          # 録画の分だけ。つなぎっぱなしの ffmpeg（録画ではない）には、この記録はない
                        self.note_dup(job)

    @staticmethod
    def note_dup(job):
        """足したコマ・捨てたコマの数が増えたら、そのときの録画の位置を覚える（いつ起きたかを、あとで見るため）"""
        p = job["prog"]
        try:
            dup, drop = int(p.get("dup_frames", 0)), int(p.get("drop_frames", 0))
            pos = int(p.get("frame", 0)) * 1001 / 30000
        except ValueError:
            return
        last = job.get("dup_last", (0, 0))
        if (dup, drop) != last:
            if len(job["dup_log"]) < 500:
                job["dup_log"].append((round(pos, 1), dup - last[0], drop - last[1]))
            job["dup_last"] = (dup, drop)

    def set_busy(self, busy):
        self.b_start.config(state="disabled" if busy else "normal")
        self.b_stop.config(state="normal" if busy else "disabled")
        self.b_load.config(state="disabled" if busy else "normal")
        self.b_idle.config(state="disabled" if (busy or not HAS_PREVIEW) else "normal")
        self.c_preview.config(state="disabled" if (busy or not HAS_PREVIEW) else "normal")
        self.c_detail.config(state="disabled" if busy else "normal")
        self.c_live.config(state="disabled" if busy else "normal")
        self.c_direct.config(state="disabled" if busy else "normal")
        self.e_name.config(state="disabled" if busy else "normal")
        self.s_limit.config(state="disabled" if busy else "normal")
        self.b_switch.config(state="disabled" if busy else "normal")
        self.b_direct.config(state="disabled" if busy else "normal")
        self.c_down.config(state="disabled" if busy else "normal")
        self.c_dinput.config(state="disabled" if busy else "readonly")
        self.c_dvstart.config(state="disabled" if busy else "readonly")
        self.s_delay.config(state="disabled" if busy else "normal")
        self.c_vendor.config(state="disabled" if busy else "normal")
        for key, cb in self.combos.items():
            off = busy or (key != "codec" and bool(self.v_direct.get()))
            cb.config(state="disabled" if off else "readonly")
        if busy:
            self.b_add.config(state="disabled")
            self.b_copy.config(state="disabled")

    def stop(self):
        job = self.job
        if not job or job["stopping"]:
            return
        job["stopping"] = True
        self.b_stop.config(state="disabled")
        self.msg.config(text="止めています…（ファイルを閉じています）")
        proc = job["proc"]
        if job.get("live"):
            # つなぎっぱなし：ここまでのコマで渡すのをやめる。書く側の ffmpeg は、入力が終わるとファイルを閉じて終わる
            job["stop_t"] = time.time()
            job["idle"]["feed"].end(job["r"])
            return
        try:                                  # q を送ると、ffmpeg がファイルをきちんと閉じてから終わる
            proc.stdin.write(b"q")
            proc.stdin.flush()
        except (OSError, ValueError):
            pass

        def unblock():                        # プレビューの出力が詰まって終われないときは、受け口を閉じて先へ進ませる
            if self.job is job and proc.poll() is None and job["preview"]:
                try:
                    os.close(proc.stdout.fileno())
                except (OSError, ValueError):
                    pass

        def force():                          # それでも終わらなければ、強制的に止める
            if self.job is job and proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
        self.win.after(4000, unblock)
        self.win.after(15000, force)

    def show_live_note(self):
        """つなぎっぱなしのとき：つないでからの時間と、少ないかたまりの数を出す（録画していない間も数えている）"""
        idle = self.idle
        if not (idle and idle.get("live")):
            if self.live_note.cget("text"):
                self.live_note.config(text="")
            return
        ck = idle["clock"]
        now = idle["feed"].vframes / LiveFeed.FPS
        if idle.get("direct"):
            feed = idle["feed"]
            off = feed.offset()
            text = (f"ドライバを通さない取り込み ／ つないでから {fmt_clock(now)} ／ 落としたコマ（前のコマで埋めた）{feed.filled:,} ／ "
                    f"乱れたコマ {feed.bad:,}\n音声の数え方の食い違い {len(feed.agaps)} 回 ／ 映像と音声の位置の差 "
                    + (f"{-off * 1000:+.1f} ミリ秒（音声が先なら ＋）" if off is not None else "（測っています…）")
                    + (f" ／ つないでからの変わり方 {ck.drift * 1000:+.1f} ミリ秒" if ck.count > 1 else ""))
            if feed.sig_now:
                text = ("※今、映像の信号が来ていません（デッキとケーブルを見てください）\n" if feed.sig_now == 2 else
                        "※今、映像の同期が外れています\n") + text
            if not idle.get("ready") and not feed.vframes:
                text = "取得プログラムの準備を待っています…"
            if self.live_note.cget("text") != text:
                self.live_note.config(text=text)
            return
        recent = sum(1 for t in reversed(ck.short_list[-400:]) if t >= now - 60)
        text = f"機器につないでから {fmt_clock(now)}"
        if idle["audio"]:
            text += f" ／ 音声の少ないかたまり：合計 {ck.short:,} 個（この 1 分 {recent} 個）"
            if idle.get("abuf"):
                # 調べているとき：かたまりの大きさが違うと「個数」では比べられないので、足りないサンプルの合計と、大きさの内訳も出す
                text += (f"\n受け取りの大きさ {idle['abuf']} ミリ秒 ／ 足りないサンプル：合計 {ck.short_samples:,}"
                         f" ／ かたまり：{ck.size_text(3) or '-'}")
        if self.live_note.cget("text") != text:
            self.live_note.config(text=text)

    def live_state(self, job):
        """つなぎっぱなしの録画が、今どこまで進んでいるか（止まらないときに、どこで止まっているかを見るため）"""
        r, proc = job["r"], job["proc"]
        code = proc.poll()
        left = (r["E"] - r["apos"]) if (r["E"] is not None and r["audio"]) else 0
        return (f"書く側の ffmpeg: {'動いている' if code is None else f'終わった（{code}）'} ／ {r.get('vstate', '-')}"
                f"（待ち {r['vq'].qsize()} コマ）／ {r.get('astate', '-')}"
                + (f"（あと {left:,} サンプル・待ち {r['aq'].qsize()} 個）" if r["audio"] else "")
                + (f" ／ 受け取りの失敗: {job['idle']['feed'].error}" if job["idle"]["feed"].error else ""))

    def watch_live_stop(self, job):
        """止めてから、書く側の ffmpeg が終わるのを見張る。ためてある分を書いている間は待つ。
        渡し終えたのに 20 秒たっても終わらなければ、強制的に終わらせて、どこで止まっていたかを結果に残す"""
        if not job.get("stop_t") or job.get("killed"):
            return
        waited = time.time() - job["stop_t"]
        r = job["r"]
        busy = r["vq"].qsize() > 0                       # まだ書く分が残っている（遅いディスクなど）
        # v1.55.1：ファイルがまだ大きくなっている間（この 30 秒に増えた）も待つ。
        # （書き込みが遅いディスクで、映像を渡し終えた 20 秒後に、あと少しで書き終わる ffmpeg を止めてしまい、
        #   索引の無いファイルになったことがあった）
        try:
            fr = os.path.getsize(job["out"])             # ファイルがまだ大きくなっている ＝ ffmpeg はまだ書いている
        except OSError:
            fr = -1
        if fr != job.get("stop_fr"):
            job["stop_fr"], job["stop_fr_t"] = fr, time.time()
        if time.time() - job.get("stop_fr_t", 0) < 30:
            busy = True
        if waited > 3:
            try:
                self.msg.config(text=f"止めています…（{waited:.0f} 秒）\n" + self.live_state(job))
            except tk.TclError:
                pass
        if (waited > 20 and not busy) or waited > 900:
            job["killed"] = True
            job["bad"] = True
            job["stuck"] = self.live_state(job)
            job["stop_reason"] = (job.get("stop_reason") or "止めるボタン") + f"。書く側の ffmpeg が {waited:.0f} 秒たっても終わらなかったので、強制的に終わらせました（ファイルの索引がなく、開けないことがあります）"
            try:
                job["proc"].kill()
            except OSError:
                pass

    def update_stat(self):
        job = self.job
        if not job:
            return
        live = job.get("live")
        if live:
            idle, r = job["idle"], job["r"]
            self.read_progress(idle)
            self.read_log(idle)
            ip = idle["prog"]

            def cnt(key, base):
                try:
                    return str(max(0, int(ip.get(key, 0)) - base))
                except ValueError:
                    return "0"
            job["prog"] = {"frame": str(r["vsent"]), "fps": ip.get("fps", "-"), "speed": ip.get("speed", "-"),
                           "dup_frames": cnt("dup_frames", job["base"][0]), "drop_frames": cnt("drop_frames", job["base"][1])}
            self.note_dup(job)
            self.watch_live_stop(job)
            if not job["stopping"]:
                if r["lost"]:
                    job["stop_reason"] = "機器との接続が切れたので、そこまでを保存しました"
                    job["stopping"] = True
                elif r["overflow"] or r.get("failed"):
                    job["bad"] = True
                    job["stop_reason"] = ("ファイルに書くのが追いつかなかったので、そこで録画を止めました" if r["overflow"] else
                                          "ファイルに書く ffmpeg が途中で止まったので、録画を止めました")
                    self.stop()
                elif r["auto"]:
                    job["stop_reason"] = f"指定した長さ（{job['limit']:g} 分）になったので、止めました"
                    self.stop()
        else:
            self.read_progress(job)
            self.read_log(job)
        p = job["prog"]
        ck = job["clock"]
        if not job["audio"]:
            sync = "（音声なし）"
        elif ck.start is None:
            sync = "（測っています…）"
        else:
            sync = (("" if live else f"出だし {ck.start:+.3f} 秒・") + f"時刻とのずれ {ck.drift:+.3f} 秒"
                    f"（飛び {ck.gaps} 回・短いかたまり {ck.short} 個）")
        el = time.time() - job["t0"]
        try:
            size = os.path.getsize(job["out"])
        except OSError:
            size = 0
        try:
            free = shutil.disk_usage(job["folder"]).free
        except OSError:
            free = None
        rate = size / el / 1024 ** 2 if el > 1 else 0.0
        left = f"（この調子で あと 約 {fmt_dur(free / (size / el))}）" if free and size and el > 5 else ""
        if free is not None and free < REC_MIN_FREE_GB * 1024 ** 3 and not job["stopping"]:
            # 空きを使い切ると、ファイルを閉じられずに壊れる。余裕のあるうちに、きちんと閉じて止める
            job["stop_reason"] = f"保存先の空きが {REC_MIN_FREE_GB:g} GB を切ったので、自動で止めました"
            self.stop()

        def num(key, default="-"):
            return p.get(key, default)
        lines = [
            f"録画時間      {fmt_dur(el)}" + (f" ／ {job['limit']:g} 分で止まります" if job["limit"] else ""),
            f"ファイル      {size / 1024 ** 2:,.1f} MB（毎秒 {rate:.1f} MB）",
            f"コマ          {num('frame')}（毎秒 {num('fps')} コマ）",
            f"足したコマ    {num('dup_frames', '0')}  ← アマレコの Drop (+)",
            f"捨てたコマ    {num('drop_frames', '0')}  ← アマレコの Drop (-)",
            f"バッファ警告  {job['overflow']} 回" + ("  ※機器から来るコマを受け止めきれていません" if job["overflow"] else ""),
            f"処理の速さ    {num('speed')}",
            f"音声          {sync}",
            "ディスクの空き " + (f"{free / 1024 ** 3:,.1f} GB {left}" if free is not None else "-"),
        ]
        if live:
            lines.insert(7, f"書き込み待ち  {job['r']['vq'].qsize()} コマ（最大 {job["r"]["vmax"]}。{LiveFeed.VQ_MAX} を超えると、録画を止めます）")
        if not self.v_verbose_on:
            # 録画時間は、プレビューの上の赤い表示に出している（ここには出さない）
            lines = [f"ファイル      {size / 1024 ** 2:,.0f} MB"
                     + (f" ／ 空き {free / 1024 ** 3:,.1f} GB {left}" if free is not None else "")]
        try:
            text, bad = self.health_text(job)
            ew = job.get("endw")
            if ew and ew["found"] is not None and not job["stopping"]:
                text += (f"\nテープが終わったようです：{fmt_clock(ew['found'])} ごろから（{ew['why']}。目安）。"
                         + (f"あと {max(0, ew['stop_at'] - time.time()):.0f} 秒録ってから、自動で止めます"
                            "（その間に、絵や音が 5 秒続けて戻ったら、止めるのをやめます。チェックを外しても、止めません）。" if ew.get("stop_at") and self.v_auto_end.get() else
                            "よければ「■ 止める」を押してください。"))
            self.stat.config(text="\n".join(lines))
            self.health.config(text=text, foreground=ui_color("bad") if bad else ui_color("good"))
        except tk.TclError:
            pass

    def poll(self):
        try:
            while True:
                kind, owner, data = self.q.get_nowait()
                if owner is self.idle and owner is not None:
                    if kind == "err":
                        owner["err"].append(data)
                    elif kind == "end":             # 確認が自分で終わった（機器を開けなかった、など）
                        self.idle = None
                        self.stop_player()
                        if owner.get("live"):
                            self.read_log(owner)
                        self.drop_idle_files(owner)
                        retry = owner.get("live") and not self.live_broken and time.time() - owner["t0"] < 8 and not self.job \
                            and not owner.get("direct")
                        if owner.get("direct"):
                            self.want_idle = False          # 勝手に何度もやり直さない（「映像を出す」を押したら、もう一度試す）
                        try:
                            self.b_idle.config(text="映像を出す（録画しない）")
                            if retry:
                                # つなぎっぱなしでは始まらなかった：この窓を開いている間は、今までの方式に切り替える
                                self.live_broken = True
                                self.live_err = list(owner["err"][-15:])
                                self.live_err = self.live_err or [f"ffmpeg が {time.time() - owner['t0']:.1f} 秒で終わった（知らせなし）"]
                                if owner["feed"].error:
                                    self.live_err.append(owner["feed"].error)
                                self.pv_note.config(text="つなぎっぱなしでは映像が出なかったので、今までの方式で出し直します。")
                                self.win.after(600, self.auto_idle)
                            else:
                                self.pv_note.config(text=("取得プログラムが終わりました（ドライバが libusbK になっているか、機器がつながっているかを確かめて、"
                                                          "「映像を出す」を押してください）：" if owner.get("direct") else
                                                          "映像を確認できませんでした：") + " / ".join(owner["err"][-3:]))
                        except tk.TclError:
                            pass
                    continue
                if owner is not self.job or owner is None:
                    continue
                if kind == "err":
                    owner["err"].append(data)
                    del owner["err"][:-200]
                    if "real-time buffer" in data:
                        owner["overflow"] += 1
                elif kind == "end":
                    try:
                        self.finish(owner, data)
                    except Exception:
                        # 結果をまとめる途中の失敗で、画面が止まったままにならないようにする（内容は結果に残す）
                        import traceback
                        tb = traceback.format_exc()
                        self.job = None
                        if owner.get("live"):
                            try:
                                owner["idle"]["feed"].detach(owner["r"])
                                owner["idle"]["tap"] = None
                            except Exception:
                                pass
                        self.report = (f"avs-maker v{APP_VERSION} ／ 録画：結果をまとめる途中で失敗しました\n"
                                       f"ファイル: {owner.get('out')}\nffmpeg の終わり方: {data}\n\n{tb}")
                        try:
                            self.set_busy(False)
                            self.b_copy.config(state="normal")
                            self.msg.config(foreground=ui_color("bad"), text="録画は終わりましたが、結果をまとめる途中で失敗しました。"
                                            "「結果をコピー」を押して、内容を貼り付けてください。\n" + tb.strip().splitlines()[-1])
                        except tk.TclError:
                            pass
        except queue.Empty:
            pass
        try:
            self.tick += 1
            self.v_sound_on = bool(self.v_sound.get())      # 別スレッドから tkinter の変数を読まないように、ここで写しておく
            self.v_verbose_on = bool(self.v_verbose.get())
            if self.switcher is not None and self.tick % 20 == 0 and self.switcher.poll() is not None:
                self.switcher = None                        # 切り替えの画面が閉じた：機器を読み直して、映像を出し直す
                self.pv_note.config(text="")
                self.want_idle = True
                self.load_devices()
                self.win.after(1500, self.auto_idle)
            if self.tick % 7 == 0:                          # 録画中は、プレビューの上に赤く出す
                self.canvas.delete("rec")
                if self.job:
                    el = time.time() - self.job["t0"]
                    lim = self.job.get("limit")
                    x0, y0 = self.show_x + 8, self.show_y + 8
                    self.canvas.create_rectangle(x0, y0, x0 + (364 if lim else 188), y0 + 30, fill="#000000", outline="",
                                                 stipple="gray50", tags="rec")
                    self.canvas.create_text(x0 + 8, y0 + 15, anchor="w", fill="#ff3b30", tags="rec", font=self.app.font_bold,
                                            text=f"● 録画中 {fmt_clock(el)}" + (f" ／ {lim:g} 分で止まります" if lim else ""))
            if self.tick % 200 == 0 and not self.job:
                self.update_space()
            if self.tick % 20 == 0:
                if self.job:
                    self.update_stat()
                elif self.idle and self.idle.get("live"):
                    self.read_progress(self.idle)
                    self.read_log(self.idle)
                self.show_live_note()
                self.end_watch()
                note = getattr(self, "sound_note", "")
                if note and (self.job or self.idle) and note not in self.pv_note.cget("text"):
                    self.pv_note.config(text=(self.pv_note.cget("text") + "\n" + note).strip())
            if self.tick % 20 == 0:
                self.app.mark_recording(bool(self.job))     # タブの名前に、録画中の印を付ける
            if self.visible():                              # 裏にあるときは描かない（録画・機器との接続は続いている）
                if self.tick % 4 == 0:
                    self.draw_meter()
                self.show_preview()
                if self.tick % 2 == 0:
                    self.saver_tick()
            self.win.after(15, self.poll)                   # プレビューを滑らかにするため、細かく見に行く
        except tk.TclError:
            pass
        except Exception:
            # 表示の途中の思わぬ失敗で、見張りが止まったままにならないようにする（1回だけ知らせて、続ける）
            import traceback
            if not getattr(self, "poll_err", ""):
                self.poll_err = traceback.format_exc()
                try:
                    self.msg.config(foreground=ui_color("bad"), text="表示の途中で失敗しました（録画は続いています）：" + self.poll_err.strip().splitlines()[-1])
                except tk.TclError:
                    pass
            try:
                self.win.after(15, self.poll)
            except tk.TclError:
                pass

    def finish(self, job, code):
        self.update_stat()
        self.read_log(job)
        self.job = None
        live = job.get("live")
        if live:
            idle = job["idle"]
            if job.get("direct"):
                self.read_log(idle)
                with idle["feed"].alock:
                    job["received"] = idle["feed"].asamples
                    job["sent_samples"] = idle["feed"].sent_samples
            elif job["audio"] and idle["feed"].alive:
                # 無加工の確かめ算：受け取った数を先に控えてから、知らせを読む（知らせが少し遅れて届くことがあるので、数回見る）
                with idle["feed"].alock:
                    job["received"] = idle["feed"].asamples
                for _ in range(5):
                    self.read_log(idle)
                    job["untouched"] = live_untouched_check(job["received"], idle["clock"])
                    if job["untouched"][3] == 0:
                        break
                    time.sleep(0.08)
            idle["feed"].detach(job["r"])
            idle["tap"] = None
        else:
            self.stop_player()
        for path in (job["prog_path"], job["log_path"]):
            try:
                os.remove(path)
            except OSError:
                pass
        el = time.time() - job["t0"]
        ok = os.path.isfile(job["out"]) and os.path.getsize(job["out"]) > 100_000
        # プレビュー付きで、始まってすぐ失敗したとき：この ffmpeg がプレビューの出し方に対応していないのかもしれないので、
        # 1回だけ、プレビューなしでやり直す
        if not ok and job["preview"] and not job["retried"] and not job["stopping"] and el < 8:
            try:
                os.remove(job["out"])
            except OSError:
                pass
            self.first_err = list(job["err"])
            self.set_busy(False)
            self.start(preview=False, retried=True)
            return
        self.set_busy(False)
        p = job["prog"]
        lines = [f"avs-maker v{APP_VERSION} ／ 録画の結果",
                 f"映像の機器: {job['video']} ／ 入力端子: {job['pin']}",
                 f"音声の機器: {job['audio'] or '（なし）'}",
                 f"形式: {job['codec']} ／ " + ("録り方: ドライバを通さない取り込み（取得プログラムから受け取ったものを、切り出して書いた）"
                                                if job.get("direct") else
                                                "録り方: つなぎっぱなし（機器を開き直さずに、録画を始めて終えた）" if live else
                                                f"プレビュー: {'あり' if job['preview'] else 'なし'}")
                 + ("（プレビュー付きでは始まらなかったので、なしでやり直した）" if job["retried"] else ""),
                 f"録画した時間（時計）: {el:.1f} 秒 ／ ffmpeg の終わり方: {code}"
                 + ((f"（{job['stop_reason']}）" if job.get("stop_reason") else "（止めるボタン）") if job["stopping"] else ""),
                 f"音声を遅らせる: {job.get('delay', 0):+d} ミリ秒",
                 *([f"音声の受け取りの大きさ（調べる用）: {job['abuf']} ミリ秒"] if job.get("abuf") else []),
                 *(["ドライバ: " + " ／ ".join(f"{d['name']} {d['version']}（{d['date']}）" for d in self.drivers[:4])]
                   if self.drivers else []),
                 *([f"つなぎっぱなしで録らなかった理由: {job['why_not_live']}"] if job.get("why_not_live") else []),
                 f"ffmpeg の数え方: コマ {p.get('frame', '-')}・足したコマ {p.get('dup_frames', '0')}・"
                 f"捨てたコマ {p.get('drop_frames', '0')}・バッファ警告 {job['overflow']} 回"]
        if job.get("dup_log"):
            lines.append("コマを足した・捨てた位置: " + "、".join(
                f"{fmt_clock(t)}（" + "・".join(x for x in (f"足す {a}" if a else "", f"捨てる {b}" if b else "") if x) + "）"
                for t, a, b in job["dup_log"][:24]) + (f" ほか {len(job['dup_log']) - 24} 回" if len(job["dup_log"]) > 24 else ""))
        if ok:
            self.last_file = job["out"]
            size = os.path.getsize(job["out"])
            if el > 30:
                self.rate_seen[job["codec"]] = size / el / 1024 ** 2
            lines.append(f"ファイル: {os.path.basename(job['out'])}（{size / 1024 ** 2:,.1f} MB・毎秒 {size / max(el, 1) / 1024 ** 2:.1f} MB）")
            tn = self.tape_note(job)
            if tn["tape_name"] or tn["deck"] or tn["memo"]:
                lines.append(f"テープ: {tn['tape_name'] or '-'} ／ デッキ: {tn['deck'] or '-'} ／ メモ: {tn['memo'] or '-'}")
            if tn["meter_peak_db"][0] is not None or tn["meter_peak_db"][1] is not None:
                lines.append("音量（メーターで見た目安）: ピーク 左 " + ("-" if tn["meter_peak_db"][0] is None else f"{tn['meter_peak_db'][0]:+.1f} dB")
                             + "・右 " + ("-" if tn["meter_peak_db"][1] is None else f"{tn['meter_peak_db'][1]:+.1f} dB")
                             + f" ／ ほぼ最大に届いた回数 {tn['meter_full_scale_hits']}"
                             + ("" if tn["meter_phase_mean"] is None else f" ／ 位相の平均 {tn['meter_phase_mean']:+.2f}"
                                f"（マイナスだった割合 {tn['meter_phase_negative_ratio'] * 100:.1f}%）"))
            if tn["end_candidate_seconds"] is not None:
                lines.append(f"終わりの候補: {fmt_clock(tn['end_candidate_seconds'])} ごろ（ここから、{end_phrase(tn['end_candidate_kind'])}が続いていました。"
                             "目安です。ファイルは切っていません）")
            fp = find_tool("ffprobe", self.app.vars["ffmpeg"].get()) or self.app.tool("ffprobe")
            job["flushed"] = settle_file(job["out"])
            if fp:
                info = probe_recording(fp, job["out"])
                want = info["vdur"] or (info["frames"] or 0) * 1001 / 30000
                job["read_check"] = read_check(self.app.tool("ffmpeg"), job["out"], want)
                badr = [t for t, ok in job["read_check"] if not ok]
                if badr:
                    job["bad"] = True
                    lines.append("【注意】録れたファイルを読んでみたら、読めない所がありました: "
                                 + "、".join(fmt_clock(t) for t in badr)
                                 + "。ファイルがこわれているおそれがあります。テープを片づける前に、動画を再生して確かめてください")
                elif job["read_check"]:
                    lines.append("読めるかの確かめ: " + "、".join(fmt_clock(t) for t, _ in job["read_check"]) + " のコマを読めました"
                                 + ("" if job["flushed"] else "（ディスクへ書き切ったかは、確かめられませんでした）"))
                if info["frames"] is not None:
                    lines.append(f"映像: {info['frames']:,} コマ（29.97fps なら {info['frames'] * 1001 / 30000:.3f} 秒）・形式 {info['codec']}")
                if info["vdur"] is not None and info["adur"] is not None:
                    lines.append(f"長さ: 映像 {info['vdur']:.3f} 秒 ／ 音声 {info['adur']:.3f} 秒 ／ 差（音声 − 映像） {info['adur'] - info['vdur']:+.3f} 秒")
            ck = job["clock"]
            if job.get("direct"):
                self.direct_report(job, lines, info if fp else None)
            elif job["audio"] and ck.start is not None:
                if live:
                    r = job["r"]
                    lines.append(f"録り始めたのは、機器につないでから {fmt_clock(job['connected'])}（{job['connected']:.1f} 秒）の時点")
                    sess = job["idle"]["clock"].short_list
                    if sess:
                        lines.append("  つないでからの、音声の少ないかたまりの出方（録画の前も含む。何分台に何個）: " + minute_counts(sess))
                    lines.append(f"つないだときの音声の出だし: 映像より {job['head'] or 0:+.3f} 秒 ／ 録画を始めた時点でたまっていたずれ: "
                                 f"{job['drift0']:+.3f} 秒（その分は、切り出す位置で合わせてある）")
                else:
                    lines.append(f"音声の出だし: 映像より {ck.start:+.3f} 秒（遅れた分は、無音を入れて合わせてある）")
                lines.append(f"機器の時刻と、届いた音声の量のずれ（始めと終わりの差）: {ck.drift:+.3f} 秒"
                             f"（プラス＝時刻のわりに音が足りない。{el / 60:.0f} 分で）")
                lines.append(f"  内訳: 時刻の飛び {ck.gaps} 回（合計 {ck.gap_total:+.3f} 秒）／ "
                             f"サンプルの少ないかたまり {ck.short:,} 個（合計 {ck.short_total:.3f} 秒）／ 音声のかたまり {ck.count:,} 個")
                if job.get("abuf"):
                    lines.append(f"  かたまりの大きさの内訳（調べる用。足りないサンプルの合計 {ck.short_samples:,}）: {ck.size_text(6)}")
                if ck.short_list:
                    lines.append("  サンプルの少ないかたまりの出方（音がプツッとなりうる所。録画の中の位置で、何分台に何個）: "
                                 + minute_counts(ck.short_list))
                    lines.append("    最初の位置: " + "、".join(fmt_clock(t) for t in ck.short_list[:8])
                                 + (" …（全部の位置は、録画の記録 .json の audio_short_list に入っています）" if len(ck.short_list) > 8 else ""))
                if ck.gap_list:
                    lines.append("  時刻が飛んだ位置: " + "、".join(f"{fmt_clock(t)}（{d:+.3f}）" for t, d in ck.gap_list[:24])
                                 + (f" ほか {len(ck.gap_list) - 24} 回" if len(ck.gap_list) > 24 else ""))
                if ck.slope is not None:
                    lines.append(f"  参考: 全体をならした傾き 1時間あたり {ck.slope * 3600:+.3f} 秒"
                                 "（ずれは一定の速さで進むとは限らないので、目安）")
                lines.append("音声の保存のしかた: 機器から届いたまま（伸び縮みなし・途中の無音の追加なし。"
                             + ("つないだままの音声から、録画の範囲を切り出しただけ）。" if live else "頭の無音で出だしだけ合わせた）。")
                             + "上のずれは、映像と音声のずれとして、ファイルの中にそのまま残る")
                chk = None if live else audio_untouched_check(ck, job.get("delay", 0), info["adur"] if fp else None)
                if live:
                    r = job["r"]
                    vsec, asec = r["vsent"] / LiveFeed.FPS, r["asent"] / LiveFeed.RATE
                    fa, ff_ = (info["adur"], info["frames"]) if fp else (None, None)
                    bad = (fa is not None and abs(fa - asec) > 0.0005) or (ff_ is not None and ff_ != r["vsent"]) \
                        or abs(asec - vsec) > 0.002
                    lines.append(f"切り出しの確かめ算: 渡した映像 {r['vsent']:,} コマ（{vsec:.3f} 秒）・渡した音声 {r['asent']:,} サンプル（{asec:.3f} 秒）"
                                 + (f" ／ ファイルの映像 {ff_:,} コマ・音声 {fa:.3f} 秒" if (fa is not None and ff_ is not None) else "")
                                 + (f" ／ 頭を無音で埋めた {r['pad']} サンプル" if r["pad"] else "")
                                 + ("  ※数が合いません。この結果を貼って知らせてください" if bad else "（合っています）"))
                    if job.get("stop_t"):
                        lines.append(f"止めてから、ファイルが閉じるまで: {time.time() - job['stop_t']:.1f} 秒")
                    lines.append(f"書き込み待ちの最大: {r['vmax']} コマ（{LiveFeed.VQ_MAX} を超えると、録画をそこで止めます）"
                                 + ("  ※超えたので、録画は途中までです" if r["overflow"] else "")
                                 + ("  ※書く側の ffmpeg が途中で止まりました" if r.get("failed") else ""))
                    lines.extend(write_log_lines(r))
                    if job.get("untouched"):
                        head, got, pending, off = job["untouched"]
                        lines.append(f"無加工の確かめ算: つないでから受け取った音声 {job['received']:,} サンプル ＝ 頭の無音 {head:,} ＋ "
                                     f"機器から届いた分 {got:,}（うち、届く途中のかたまり {pending} 個）"
                                     + ("（合っています）" if off == 0 else f"  ※{off:+,} サンプル合いません。この結果を貼って知らせてください"))
                if chk is not None:
                    head, got, extra = chk
                    lines.append(f"無加工の確かめ算: ファイルの音声 {info['adur']:.3f} 秒 ＝ 頭の無音 {head:.3f} 秒 ＋ 届いた音声 {got:.3f} 秒"
                                 f"（差 {extra:+.3f} 秒）" + ("" if abs(extra) < 0.003 else
                                 "  ※差があります。途中で何かが足されたか、終わりの切れ目の違いです。この結果を貼って知らせてください"))
            elif job["audio"]:
                lines.append("音声の時刻は測れませんでした（ffmpeg から知らせが来ませんでした）。")
            self.write_sidecar(job, code, el, info if fp else None)
        else:
            lines.append("ファイルができませんでした（または、小さすぎます）。")
        if job.get("stuck"):
            lines.append("止まっていた所: " + job["stuck"])
        if getattr(self, "poll_err", ""):
            lines += ["表示の途中の失敗:", self.poll_err]
        lines.append("")
        def quote(cmd):
            return " ".join(f'"{c}"' if (" " in c or "," in c) else c for c in cmd)
        if live:
            lines.append(("取得プログラムのコマンド: " if job.get("direct") else "機器につないでいる ffmpeg のコマンド: ") + quote(job["capture_cmd"]))
            lines.append("")
        lines.append(("ファイルに書く ffmpeg のコマンド: " if live else "ffmpeg のコマンド: ") + quote(job["cmd"]))
        if job["err"]:
            lines += ["", "ffmpeg からの知らせ（最後の 30 行）:"] + job["err"][-30:]
        if job["retried"] and getattr(self, "first_err", None):
            lines += ["", "プレビュー付きで始まらなかったときの知らせ:"] + self.first_err[-15:]
        self.report = "\n".join(lines) + "\n"
        try:
            self.win.after(800, self.auto_idle)      # 録画が終わったら、また機器の映像を出しておく（機器が閉じるのを少し待つ）
        except tk.TclError:
            pass
        took = el                                    # 録れた長さ（ファイルの映像の長さ。調べられなければ、かかった時間）
        try:
            if info and info.get("vdur"):
                took = info["vdur"]
        except Exception:
            pass
        added = False
        if ok and not job.get("bad") and self.v_auto_add.get():
            try:
                self.app.add_files([job["out"]])
                added = True
            except Exception:
                pass
        try:
            self.b_copy.config(state="normal")
            self.b_add.config(state="normal" if ok else "disabled")
            self.pv_note.config(text="")
            self.msg.config(foreground="" if (ok and not job.get("bad")) else ui_color("bad"), text=(
                (f"{job['stop_reason']}。\n" if job.get("stop_reason") else "")
                + f"録画が終わりました（{fmt_dur(took)}）：{job['out']}\n"
                + ("一覧に追加しました。" if added else "「録れた動画を一覧に追加」で、一覧に入れられます。")
                + (f"\nテープの終わりの候補（{fmt_clock(job['endw']['found'])} ごろ）から後ろは、一覧に入れたときに、"
                   "エンコードから外す区間として入ります（録画したファイルは切りません。「カット編集」で直せます）。"
                   if (job.get("endw") or {}).get("found") is not None else "")
                + (f"\n※{signal_summary(job['direct_signal'])}がありました。「結果をコピー」で位置を見られます。"
                   if job.get("direct_signal") else "")
                + ("\n※プレビュー付きでは始まらなかったので、プレビューなしで録画しました。" if job["retried"] else "") if ok else
                "録画できませんでした。「結果をコピー」を押して、内容を貼り付けてください。\n" + "\n".join(job["err"][-3:])))
        except tk.TclError:
            pass

    def direct_report(self, job, lines, info):
        """ドライバを通さない取り込みで録ったときの、結果の文（映像と音声の合わせ方・確かめ算・落としたコマ）"""
        r, ck, feed = job["r"], job["clock"], job["idle"]["feed"]
        N, M = r["N"], (r["M"] if r["M"] is not None else r["N"] + r["vsent"])
        fills = [n - N for n in feed.fill_log if N <= n < M]
        bads = [n - N for n in feed.bad_log if N <= n < M]
        agaps = feed.agaps[job.get("agap0", 0):]
        job["direct_fills"], job["direct_bads"], job["direct_agaps"] = fills, bads, agaps
        sig = feed.signal_events(N, M)
        job["direct_signal"], job["direct_signal_known"] = sig, feed.sig_known
        job["direct_vstart"] = 1 if feed.size == DIRECT_FULL_SIZE else (3 if feed.vshift else 2)
        job["size"] = "%dx%d" % feed.size
        job["pixfmt"] = feed.pixfmt

        def at(n):
            return fmt_clock(n / LiveFeed.FPS)
        lines.append(f"録り始めたのは、取得プログラムにつないでから {fmt_clock(job['connected'])}（{job['connected']:.1f} 秒）の時点")
        if job.get("off_known"):
            lines.append(f"映像と音声の位置合わせ（届いた時刻からの見積もり。数ミリ秒の誤差あり）: 音声は、映像より {job['head'] * 1000:+.1f} ミリ秒"
                         "（＋なら音声が先に届いている）。その分は、切り出す位置で合わせてある")
        else:
            lines.append("【注意】映像と音声の位置合わせ: つないですぐだったので、見積もれませんでした（合わせていません）")
            job["bad"] = True
        if ck.count > 1:
            lines.append(f"録画の間の、映像と音声のずれの変わり方（始めと終わりの差）: {ck.drift * 1000:+.1f} ミリ秒"
                         f"（プラス＝映像のわりに音が足りない。{ck.samples / 48000 / 60:.1f} 分で。2 秒ごとに測った）"
                         + (f" ／ 急に変わった所 {ck.gaps} 回: " + "、".join(f"{fmt_clock(t)}（{d * 1000:+.0f} ミリ秒）" for t, d in ck.gap_list[:12])
                            if ck.gaps else ""))
            if ck.slope is not None:
                lines.append(f"  参考: 全体をならした傾き 1時間あたり {ck.slope * 3600 * 1000:+.0f} ミリ秒（目安）")
        lines.append("音声の保存のしかた: 取得プログラムから届いたまま（伸び縮みなし・途中の無音の追加なし。録画の範囲を番号で切り出しただけ）。"
                     "上のずれは、映像と音声のずれとして、ファイルの中にそのまま残る")
        vsec, asec = r["vsent"] / LiveFeed.FPS, r["asent"] / LiveFeed.RATE
        fa, ff_ = (info["adur"], info["frames"]) if info else (None, None)
        bad = (fa is not None and abs(fa - asec) > 0.0005) or (ff_ is not None and ff_ != r["vsent"]) or abs(asec - vsec) > 0.002
        lines.append(f"切り出しの確かめ算: 渡した映像 {r['vsent']:,} コマ（{vsec:.3f} 秒）・渡した音声 {r['asent']:,} サンプル（{asec:.3f} 秒）"
                     + (f" ／ ファイルの映像 {ff_:,} コマ・音声 {fa:.3f} 秒" if (fa is not None and ff_ is not None) else "")
                     + (f" ／ 頭を無音で埋めた {r['pad']} サンプル" if r["pad"] else "")
                     + ("  ※数が合いません。この結果を貼って知らせてください" if bad else "（合っています）"))
        if job.get("received") is not None:
            lines.append(f"無加工の確かめ算: つないでから受け取った音声 {job['received']:,} サンプル ／ 取得プログラムの数え方との食い違い "
                         + ("0 回（途中で抜けていません）" if not agaps else
                            f"{len(agaps)} 回  ※音声が抜けた可能性があります: " + "、".join(f"{d:+,} サンプル" for _, d in agaps[:12])))
        if agaps:
            job["bad"] = True
        if job.get("stop_t"):
            lines.append(f"止めてから、ファイルが閉じるまで: {time.time() - job['stop_t']:.1f} 秒")
        lines.append(f"書き込み待ちの最大: {r['vmax']} コマ（{LiveFeed.VQ_MAX} を超えると、録画をそこで止めます）"
                     + ("  ※超えたので、録画は途中までです" if r["overflow"] else "")
                     + ("  ※書く側の ffmpeg が途中で止まりました" if r.get("failed") else ""))
        lines.extend(write_log_lines(r))
        lines.append(f"取得側が落としたコマ（前のコマをもう1回入れて、長さを保った）: {len(fills)} コマ"
                     + ("（" + "、".join(at(n) for n in fills[:24]) + ("…" if len(fills) > 24 else "") + "）" if fills else ""))
        lines.append(f"乱れた可能性のあるコマ（大きさが違う・USB のエラー）: {len(bads)} コマ"
                     + ("（" + "、".join(at(n) for n in bads[:24]) + ("…" if len(bads) > 24 else "") + "）" if bads else ""))
        if feed.size != (720, 480):
            lines.append("取り込みの位置: フル（%dx%d。機器が出す行を全部録った。" % feed.size
                         + "エンコードでも全部の行を出すので、縦幅が少し大きくなる。例：1440x1056 → 1440x1064）")
        elif self.direct_vstart == 1:
            lines.append("【注意】取り込みの位置: 設定は「フル」ですが、720x480 で録れています（取得プログラムが古い版です）")
        elif feed.vshift:
            lines.append("取り込みの位置: 1 行下（上の黒い行のかわりに、下の絵を多く録った。今までの録画とは、絵の位置が 2 行ずれる）")
        elif self.direct_vstart == 3:
            lines.append("【注意】取り込みの位置: 設定は「1行下」ですが、今までどおりの位置で録れています（取得プログラムが古い版です）")
        else:
            lines.append("取り込みの位置: 今までどおり")
        if not feed.sig_known:
            lines.append("映像の信号の乱れ（信号なし・同期の外れ）: 見ていません（"
                         + ("取得プログラムが、機器から状態を読めませんでした" if feed.sig_fail else
                            "設定で切ってあります" if not self.direct_status else
                            "取得プログラムが古いようです。gvusb2_serve.py を新しいものに置きかえると、見られます") + "）")
        elif not sig:
            lines.append("映像の信号の乱れ（信号なし・同期の外れ）: 0 回（0.2 秒おきに見ました）")
        else:
            lines.append(f"【注意】{signal_summary(sig)}。その間も、コマは途切れずに録れています（機器が代わりの絵を出します）。"
                         "位置は 0.2 秒おきに見た目安: "
                         + "、".join(f"{at(a)}〜{at(b)}（{SIG_NAMES[k]}・{(b - a) / LiveFeed.FPS:.1f} 秒）" for a, b, k in sig[:24])
                         + ("…" if len(sig) > 24 else ""))

    def end_watch(self):
        """テープの終わりを見つける（目安）。1 秒に 1回、プレビューの絵と音量メーターを見るだけ。録画する中身には触らない"""
        job, now = self.job, time.time()
        if not job or job["stopping"] or not HAS_IMG or now - self.endw_time < 1.0:
            return
        self.endw_time = now
        ew = job.setdefault("endw", {"since": None, "miss": 0, "found": None, "kind": "", "auto": False,
                                     "prev": None, "peaks": [], "notice": 0, "why": "", "nlist": [], "wait": 0, "kinds": {}})
        ew["peaks"] = (ew["peaks"] + [self.sec_peak])[-30:]
        ew["rms"] = (ew.get("rms", []) + [math.sqrt(self.sec_sq / self.sec_n) / 32768.0 if self.sec_n else 0.0])[-30:]
        self.sec_peak, self.sec_sq, self.sec_n = 0.0, 0.0, 0
        frame, dim, kind, plain = self.pv_frame, self.pv_dim, None, False
        quiet, tone = now - self.loud_time > 1.0, steady_tone(ew["peaks"])
        if frame is not None and now - self.pv_time < 3 and now - self.level_time < 3:
            if len(frame) != dim[0] * dim[1] * 3:
                dim = (REC_PV_W, REC_PV_H) if len(frame) == REC_PV_W * REC_PV_H * 3 else (REC_SHOW_W, REC_SHOW_H)
            if len(frame) == dim[0] * dim[1] * 3:
                kind, ew["prev"] = end_scene(frame, dim, ew["prev"])
                plain = kind == "砂嵐" or (kind is not None and end_plain(frame, dim))
        else:
            ew["prev"] = None
        # 終わりらしい 1 秒か： 黒・単色 ＋ 小さい音 ／ 砂嵐 ＋ 小さい音か一定の音 ／ 暗くて止まった絵（黒・単色も）＋ 一定の音（おしらせ）
        kind, notice, wait = end_judge(kind, quiet, tone, pure_tone(ew["rms"], ew["peaks"]))
        ew["nlist"] = (ew["nlist"] + [notice])[-END_NOTICE_SPAN:]
        ew["notice"] = sum(ew["nlist"])
        ew["wait"] = ew["wait"] + 1 if wait else 0
        # 終わりの候補にする位置：何も写っていない画面（か砂嵐）が始まった所。黒い地にロゴなどの絵がある所は、数えない。
        # おしらせの画面（と、音が一定かどうかを待っている間）は、そのまま持ち越す
        if notice or wait:
            if ew.get("notice_from") is None:
                ew["notice_from"] = now
        else:
            ew["notice_from"] = None
            if kind and plain:
                if ew.get("plain_from") is None:
                    ew["plain_from"] = now
                ew["plain_miss"] = 0
            else:
                ew["plain_miss"] = ew.get("plain_miss", 0) + 1
                if ew["plain_miss"] >= 3:           # 1〜2 秒の乱れでは、数え直さない（ロゴなどの絵は、もっと長く出る）
                    ew["plain_from"] = None
        if kind:
            if ew["since"] is None:
                ew["since"], ew["kind"], ew["kinds"] = now, kind, {}
            ew["kinds"][kind] = ew["kinds"].get(kind, 0) + 1
            ew["miss"] = 0
        elif wait and ew["wait"] <= END_TONE_SECS + 4:      # 暗い絵に音が付いた所：一定の音かどうかが分かるまで、数え直さずに待つ
            pass
        else:
            ew["miss"] += 1
            if ew["miss"] >= 5:                             # 5 秒続けて外れたら、数え直す（1コマだけの乱れでは数え直さない）
                ew["since"] = ew["found"] = None
                ew["stop_at"] = None                        # 止めるのを待っている間に絵や音が戻ったら、止めない
                ew["plain_from"] = ew["notice_from"] = None
        if ew["since"] and not ew["miss"] and ew["found"] is None and now - job["t0"] >= END_AFTER \
                and (now - ew["since"] >= END_HOLD or ew["notice"] >= END_NOTICE):
            ew["found"] = end_candidate(ew, job["t0"])
            if ew["notice"] >= END_NOTICE:
                ew["kind"] = "おしらせの画面"
                ew["why"] = f"止まった暗い絵と、大きさが一定の音（おしらせの画面）が {END_NOTICE} 秒続いた"
            else:
                ew["kind"] = max(ew["kinds"], key=ew["kinds"].get)      # いちばん長く続いた絵の名前
                ew["why"] = f"{end_phrase(ew['kind'])}が {END_HOLD // 60} 分続いた"
            if not self.v_auto_end.get():
                try:
                    self.win.bell()
                except tk.TclError:
                    pass
        # 自動で止める：終わりと見てから END_STOP_WAIT 秒たっても、終わりらしいままなら止める（すぐには止めない。見まちがいに備えて）。
        # 待つかどうかは、毎秒、チェックに合わせる：外したら待ちを取り消す／入れた（入れ直した）ら、そこから END_STOP_WAIT 秒待つ。
        # 終わりの候補の位置（found）は、見つけたときのまま（待った分だけ後ろにずれたりしない）
        if ew["found"] is None or not self.v_auto_end.get():
            ew["stop_at"] = None
        elif not ew.get("stop_at"):
            ew["stop_at"] = now + END_STOP_WAIT
        elif now >= ew["stop_at"]:
            ew["stop_at"] = None
            ew["auto"] = True
            job["stop_reason"] = (f"{ew['why']}ので、テープの終わりと見て、{END_STOP_WAIT} 秒待ってから止めました"
                                  f"（終わりの候補 {fmt_clock(ew['found'])}）")
            self.stop()

    def tape_note(self, job):
        """テープごとの記録に足す分：テープの名前・デッキ・メモと、メーターで見た音声のまとめ（目安）"""
        st = next((x for x in (self.mstat, getattr(self, "mstat_last", {})) if x.get("job") is job), {})

        def db(v):
            return round(20 * math.log10(v), 1) if v and v > 1e-5 else None
        peak = st.get("peak", [0.0, 0.0])
        ew = job.get("endw") or {}
        return {"tape_name": self.v_name.get().strip(), "deck": self.v_deck.get().strip(), "memo": self.v_memo.get().strip(),
                "input": (self.v_dinput.get() if job.get("direct") else job.get("pin")),
                "meter_peak_db": [db(peak[0]), db(peak[1])], "meter_full_scale_hits": st.get("full", 0),
                "meter_phase_mean": round(st["csum"] / st["cn"], 3) if st.get("cn") else None,
                "meter_phase_negative_ratio": round(st["anti"] / st["cn"], 4) if st.get("cn") else None,
                "end_candidate_seconds": round(ew["found"], 1) if ew.get("found") is not None else None,
                "end_candidate_kind": ew.get("kind", "") if ew.get("found") is not None else "",
                "end_auto_stopped": bool(ew.get("auto"))}

    def append_tape_list(self, job, data):
        """保存するフォルダの「録画の一覧.csv」に、1行足す（表計算ソフトで開ける。無ければ作る）"""
        try:
            path = os.path.join(os.path.dirname(job["out"]), "録画の一覧.csv")
            new = not os.path.exists(path)
            import csv
            with open(path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                wr = csv.writer(f)
                if new:
                    wr.writerow(["録画した日時", "テープの名前", "ファイル", "長さ", "デッキ", "録り方", "入力端子", "形式",
                                 "音声を遅らせた量(ミリ秒)", "足したコマ", "捨てたコマ", "音量のピーク(dB 左/右)", "位相の平均", "メモ", "テープ工房の版"])
                sec = data.get("video_seconds") or data.get("seconds") or 0
                pk = data.get("meter_peak_db") or [None, None]
                wr.writerow([data.get("started", ""), data.get("tape_name", ""), os.path.basename(job["out"]), fmt_clock(sec),
                             data.get("deck", ""), "ドライバを通さない" if data.get("direct") else "純正ドライバ", data.get("input", ""),
                             str(data.get("codec", "")).split("（")[0], data.get("audio_delay_ms", ""),
                             data.get("dup_frames", ""), data.get("drop_frames", ""),
                             " / ".join("-" if v is None else f"{v:+.1f}" for v in pk),
                             "" if data.get("meter_phase_mean") is None else f"{data['meter_phase_mean']:+.2f}",
                             data.get("memo", ""), APP_VERSION])
        except Exception:
            pass

    def write_sidecar(self, job, code, el, info):
        """録画ファイルの横に、小さな記録（.json）を残す。あとで音ずれやコマ落ちを調べるときの手がかりにする"""
        ck, p = job["clock"], job["prog"]

        def to_int(v):
            try:
                return int(v)
            except (TypeError, ValueError):
                return None
        data = {
            "avs_maker": APP_VERSION, "started": job["started"], "seconds": round(el, 1),
            "video_device": job["video"], "audio_device": job["audio"], "input_pin": job["pin"],
            "codec": job["codec"], "size": job.get("size", REC_SIZE), "fps": REC_FPS, "field_order": "TFF（機器のまま。解除していない）",
            "preview": job["preview"], "stopped_by_button": bool(job["stopping"] and not job.get("stop_reason")), "ffmpeg_exit": code,
            "frames": to_int(p.get("frame")), "dup_frames": to_int(p.get("dup_frames")) or 0,
            "drop_frames": to_int(p.get("drop_frames")) or 0, "buffer_warnings": job["overflow"],
            "file_frames": info["frames"] if info else None,
            "disk_flushed": job.get("flushed"),
            "read_check": [[round(t, 1), bool(ok)] for t, ok in job.get("read_check") or []],
            "video_seconds": info["vdur"] if info else None, "audio_seconds": info["adur"] if info else None,
            "audio_start": ck.start, "audio_clock_drift": ck.drift, "audio_time_jumps": ck.gaps,
            "audio_clock_slope_per_hour": (ck.slope * 3600 if ck.slope is not None else None),
            "audio_time_jitter": ck.jitter, "stop_reason": job.get("stop_reason", ""),
            "audio_time_jump_total": round(ck.gap_total, 4),
            "audio_time_jump_list": ck.gap_list, "audio_short_packets": ck.short,
            "audio_short_seconds": round(ck.short_total, 4), "audio_packet_samples": ck.nominal,
            "audio_short_list": ck.short_list,
            "audio_delay_ms": job.get("delay", 0), "audio_untouched": True,
            "audio_samples_received": ck.samples, "audio_sample_rate": ck.rate, "audio_sync_curve": ck.curve,
            "dup_drop_log": job.get("dup_log", []), "command": job["cmd"],
            "live": bool(job.get("live")), "why_not_live": job.get("why_not_live", ""),
            "drivers": self.drivers, "connected_seconds_at_start": round(job.get("connected", 0.0), 2),
            "audio_buffer_ms": job.get("abuf") or None,
            "audio_packet_sizes": {str(k): v for k, v in sorted(ck.sizes.items())},
        }
        if job.get("live"):
            r = job["r"]
            data.update({"capture_command": job["capture_cmd"], "live_start_frame": r["N"], "live_frames_sent": r["vsent"],
                         "live_samples_sent": r["asent"], "live_head_pad_samples": r["pad"],
                         "live_drift_at_start": round(job["drift0"], 4), "live_queue_max": r["vmax"], "live_queue_limit": LiveFeed.VQ_MAX,
                         "live_write_slowest_seconds": round(r.get("wslow", 0.0), 3),
                         "live_audio_send_slowest_seconds": round(r.get("aslow", 0.0), 3),
                         "live_audio_queue_max": r.get("amax", 0), "live_write_log": list(r.get("wlog", [])),
                         "live_write_summary": [list(e) for e in r.get("wsum", [])],
                         "audio_start": job["head"], "live_overflow": r["overflow"],
                         "live_received_samples": job.get("received"), "live_untouched": job.get("untouched"),
                         "session_short_list": list(job["idle"]["clock"].short_list),
                         "session_packet_sizes": {str(k): v for k, v in sorted(job["idle"]["clock"].sizes.items())}})
        if job.get("direct"):
            # ドライバを通さない取り込み：ずれの曲線は「映像と音声の位置の差の変わり方」。少ないかたまり・時刻の飛びという考え方はない
            data.update({"direct": True, "audio_start": job.get("head"), "audio_samples_received": job["r"]["asent"],
                         "audio_packet_samples": None, "audio_packet_sizes": {}, "session_short_list": [], "session_packet_sizes": {},
                         "live_untouched": None, "direct_offset_known": bool(job.get("off_known")),
                         "direct_filled_frames": job.get("direct_fills", []), "direct_bad_frames": job.get("direct_bads", []),
                         "direct_signal_watched": bool(job.get("direct_signal_known")),
                         "direct_vstart": job.get("direct_vstart", 2),
                         "crop_480": list(DIRECT_FULL_CROP) if job.get("direct_vstart") == 1 else None,
                         "received_as": job.get("pixfmt", "yuyv422"),
                         "direct_signal_events": [{"start_frame": a, "end_frame": b, "kind": SIG_NAMES[k]}
                                                  for a, b, k in job.get("direct_signal", [])],
                         "direct_audio_count_mismatch": job.get("direct_agaps", []), "drivers": []})
        data.update(self.tape_note(job))
        try:
            path = os.path.splitext(job["out"])[0] + ".録画の記録.json"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            self.append_tape_list(job, data)
            if job.get("detail") and ck.rows:
                with open(os.path.splitext(job["out"])[0] + ".音声の時刻.csv", "w", encoding="utf-8", newline="\n") as f:
                    f.write("pts_time,nb_samples\n")
                    f.writelines(f"{t:.6f},{n}\n" for t, n in ck.rows)
        except OSError:
            pass

    def extract_wav(self):
        """録画した動画から、音声だけを .wav に取り出す（調べるため。値はそのまま写す）"""
        ff = self.app.tool("ffmpeg")
        if not ff:
            return
        start = self.last_file if (self.last_file and os.path.isfile(self.last_file)) else None
        path = filedialog.askopenfilename(parent=self.win, title="音声を取り出す動画を選ぶ",
                                          initialdir=os.path.dirname(start) if start else self.v_dir.get(),
                                          initialfile=os.path.basename(start) if start else "",
                                          filetypes=[("録画した動画", "*.avi"), ("すべて", "*.*")])
        if not path:
            return
        out = os.path.splitext(path)[0] + ".音声.wav"
        self.msg.config(foreground="", text="音声を取り出しています…")

        def work():
            r = subprocess.run([ff, "-hide_banner", "-y", "-loglevel", "error", "-nostdin", "-i", path, "-vn", "-map", "0:a:0",
                                "-c:a", "copy", out], capture_output=True, timeout=1800, creationflags=NOCONSOLE)
            if r.returncode != 0 or not os.path.isfile(out):
                raise RuntimeError(r.stderr.decode("utf-8", errors="replace")[-300:] or "取り出せませんでした")
            return out

        def done(o):
            try:
                self.msg.config(foreground="", text=f"音声を取り出しました：{o}（{os.path.getsize(o) / 1024 ** 2:,.0f} MB）")
            except (tk.TclError, OSError):
                pass
        self.app.run_in_background(work, done, lambda e: self.msg.config(foreground=ui_color("bad"), text=f"音声を取り出せませんでした：{e}"))

    def find_streaks(self):
        """録画した動画から、横に走る筋（乱れ）のある所を探す。見るだけ（動画は変えない）"""
        job = getattr(self, "streak_job", None)
        if job:                                             # 動いている途中でもう一度押した：やめる
            job["stop"] = True
            return
        if not HAS_IMG:
            messagebox.showinfo(APP_TITLE, "この機能には、Pillow と numpy が要ります。", parent=self.win)
            return
        ff = self.app.tool("ffmpeg")
        if not ff:
            return
        start = self.last_file if (self.last_file and os.path.isfile(self.last_file)) else None
        path = filedialog.askopenfilename(parent=self.win, title="乱れを調べる動画を選ぶ",
                                          initialdir=os.path.dirname(start) if start else self.v_dir.get(),
                                          initialfile=os.path.basename(start) if start else "",
                                          filetypes=[("録画した動画", "*.avi"), ("すべて", "*.*")])
        if not path:
            return
        info = probe_video(find_tool("ffprobe", self.app.vars["ffmpeg"].get()), path)
        prog = self.streak_job = {"done": 0, "total": info["nframes"] if info else 0, "stop": False, "t0": time.time()}
        self.b_streak.config(text="調べるのをやめる")

        def tick():
            if getattr(self, "streak_job", None) is not prog:
                return
            try:
                pct = f"{prog['done'] * 100 // prog['total']}%・" if prog["total"] else ""
                self.msg.config(foreground="", text=f"映像の乱れを調べています…（{pct}{prog['done']:,} コマ）　録画しながらでも動きますが、録画中は避けるのが安全です。")
                self.win.after(500, tick)
            except tk.TclError:
                pass

        def work():
            res = scan_streaks(ff, path, prog)
            res["stopped"] = bool(prog["stop"])
            if not res["stopped"]:
                try:
                    with open(os.path.splitext(path)[0] + ".乱れの記録.json", "w", encoding="utf-8") as f:
                        json.dump({"app_version": APP_VERSION, "file": os.path.basename(path), "frames": res["frames"],
                                   "threshold": {"diff": STREAK_TH, "run": STREAK_RUN, "big_rows": STREAK_BIG},
                                   "big": res["big"], "small": res["small"][:20000]}, f, ensure_ascii=False)
                except OSError:
                    pass
            return res

        def end():
            self.streak_job = None
            try:
                self.b_streak.config(text="映像の乱れを調べる…")
            except tk.TclError:
                pass

        def done(res):
            end()
            try:
                if res["stopped"]:
                    self.msg.config(foreground="", text=f"調べるのをやめました（{res['frames']:,} コマまで）。")
                    return
                if not self.job:
                    self.report = streak_report(path, res)
                    self.b_copy.config(state="normal")
                self.msg.config(foreground="", text=(
                    f"調べ終わりました（{time.time() - prog['t0']:.0f} 秒）：大きな乱れの候補 {len(res['big'])} か所"
                    + ("（" + "、".join(fmt_clock(a / STREAK_FPS) for a, _, _ in res["big"][:6]) + (" …" if len(res["big"]) > 6 else "") + "）"
                       if res["big"] else "")
                    + f" ／ 細い筋の候補 {len(res['small'])} コマ（絵の中の光や線でも出ます）。"
                    + ("「結果をコピー」で、位置の一覧を見られます。" if not self.job else "一覧は、動画の横の「.乱れの記録.json」にあります。")))
            except tk.TclError:
                pass

        def fail(e):
            end()
            try:
                self.msg.config(foreground=ui_color("bad"), text=f"乱れを調べられませんでした：{e}")
            except tk.TclError:
                pass
        tick()
        self.app.run_in_background(work, done, fail)

    def import_capture(self):
        """外で取り込んだ .avi・.wav・.json を、1つの AVI にまとめる（映像はそのまま写す。音声は値を変えない）"""
        if self.job or getattr(self, "importing", False):
            messagebox.showinfo(APP_TITLE, "録画中・まとめている途中は使えません。終わってから押してください。", parent=self.win)
            return
        ff = self.app.tool("ffmpeg")
        if not ff:
            return
        try:
            delay = int(float(self.v_delay.get() or 0))
        except ValueError:
            messagebox.showwarning(APP_TITLE, "音声を遅らせる量は、数字（ミリ秒）で入れてください。", parent=self.win)
            return
        if abs(delay) > REC_DELAY_MAX:
            messagebox.showwarning(APP_TITLE, f"音声を遅らせる量は、−{REC_DELAY_MAX}〜{REC_DELAY_MAX} ミリ秒の間で入れてください。", parent=self.win)
            return
        path = filedialog.askopenfilename(parent=self.win, title="取り込みの記録（.json）を選ぶ（同じ名前の .avi と .wav を使います）",
                                          initialdir=getattr(self, "import_dir", None) or self.v_dir.get(),
                                          filetypes=[("取り込みの記録", "*.json"), ("取り込んだ映像・音声", "*.avi *.wav"), ("すべて", "*.*")])
        if not path:
            return
        self.import_dir = os.path.dirname(path)
        paths = import_paths(path)
        missing = [os.path.basename(p) for p in paths.values() if not os.path.isfile(p)]
        if missing:
            messagebox.showwarning(APP_TITLE, "同じフォルダに、次のファイルがありません。\n\n" + "\n".join(missing)
                                   + "\n\n取り込みでできた .avi・.wav・.json の3つを、同じフォルダに置いてください。", parent=self.win)
            return
        try:
            with open(paths["json"], encoding="utf-8") as f:
                meta = json.load(f)
            if not isinstance(meta, dict) or "frame_times" not in meta or "audio_marks" not in meta:
                raise ValueError("取り込みの記録の形ではありません")
        except (OSError, ValueError) as e:
            messagebox.showwarning(APP_TITLE, f"記録（.json）を読めません。\n\n{e}", parent=self.win)
            return
        base = os.path.splitext(paths["avi"])[0]
        out = filedialog.asksaveasfilename(parent=self.win, title="まとめた動画の保存先", initialdir=os.path.dirname(base),
                                           initialfile=os.path.basename(base) + "_まとめ.avi", defaultextension=".avi",
                                           filetypes=[("AVI", "*.avi")])
        if not out:
            return
        if os.path.normcase(os.path.abspath(out)) in (os.path.normcase(os.path.abspath(p)) for p in paths.values()):
            messagebox.showwarning(APP_TITLE, "もとのファイルと同じ名前には保存できません。", parent=self.win)
            return
        try:
            need = os.path.getsize(paths["avi"]) + os.path.getsize(paths["wav"])
            free = shutil.disk_usage(os.path.dirname(out) or ".").free
            if free < need * 1.02 and not messagebox.askyesno(
                    APP_TITLE, f"保存先の空きが足りない見込みです（必要 約 {need / 1024 ** 3:.1f}GB、空き {free / 1024 ** 3:.1f}GB）。\n\nそれでも始めますか？",
                    parent=self.win):
                return
        except OSError:
            pass
        an = import_analyze(meta)
        fp = find_tool("ffprobe", self.app.vars["ffmpeg"].get()) or self.app.tool("ffprobe")
        prog = {"stage": "映像のコマ数を調べています", "done": 0, "total": 0}
        self.importing = True
        self.b_import.config(state="disabled")

        def tick():
            if not getattr(self, "importing", False):
                return
            try:
                pct = f"（{prog['done'] * 100 // prog['total']}%）" if prog.get("total") else ""
                self.msg.config(foreground="", text=f"{prog['stage']}…{pct}　大きなファイルでは数分かかります。")
                self.win.after(400, tick)
            except tk.TclError:
                pass

        def work():
            src = probe_recording(fp, paths["avi"]) if fp else {"frames": None}
            frames = src.get("frames") or (an["frames"] - len(an["dropped"]))
            if not frames:
                raise RuntimeError("映像のコマ数が分かりません。")
            cut = merge_capture(ff, paths["avi"], paths["wav"], out, an["head"], delay, frames, prog)
            info = probe_recording(fp, out) if fp else {}
            text, warn = import_report(paths, out, meta, an, cut, delay, info, frames)
            try:
                with open(os.path.splitext(out)[0] + ".取り込みの記録.json", "w", encoding="utf-8") as f:
                    json.dump({"app_version": APP_VERSION, "source": {k: os.path.basename(v) for k, v in paths.items()},
                               "frames": frames, "audio_delay_ms": delay, "head_samples": an["head"],
                               "audio_skip": cut["skip"], "audio_pad": cut["pad"], "audio_copy": cut["copy"], "audio_tail_cut": cut["tail"],
                               "audio_sha256": cut["sha_sent"], "audio_unchanged": cut["sha_sent"] == cut["sha_file"],
                               "dropped_frames": an["dropped"], "bad_frames": an["bad"][:1000], "frame_gaps": an["gaps"][:1000],
                               "samples_per_frame": an["spf"], "capture_elapsed": meta.get("elapsed"), "warnings": warn},
                              f, ensure_ascii=False, indent=2)
            except OSError:
                pass
            return text, warn

        def end():
            self.importing = False
            try:
                self.b_import.config(state="normal")
            except tk.TclError:
                pass

        def done(res):
            end()
            text, warn = res
            self.report, self.last_file = text, out
            try:
                self.b_copy.config(state="normal")
                self.b_add.config(state="normal")
                self.msg.config(foreground=ui_color("bad") if warn else "", text=(
                    f"まとめました：{out}\n"
                    + ("気をつける点：" + "／".join(warn) + "。「結果をコピー」でくわしい内容を見られます。" if warn else
                       "音声は1サンプルも変わっていません（読み直して確かめました）。「録れた動画を一覧に追加」で一覧に入れられます。")))
            except tk.TclError:
                pass

        def fail(e):
            end()
            try:
                self.msg.config(foreground=ui_color("bad"), text=f"まとめられませんでした：{e}")
            except tk.TclError:
                pass
        tick()
        self.app.run_in_background(work, done, fail)

    def copy_report(self):
        if self.report:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(self.report)
            self.msg.config(text="結果をコピーしました。")

    def add_to_list(self):
        if self.last_file and os.path.isfile(self.last_file):
            self.app.add_files([self.last_file])
            self.msg.config(text=f"一覧に追加しました：{self.last_file}")

    def close(self):
        if self.job:
            if not messagebox.askyesno(APP_TITLE, "録画中です。録画を止めますか？", parent=self.win):
                return
            proc = self.job["proc"]
            preview = self.job["preview"]
            self.stop()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                if preview:
                    try:
                        os.close(proc.stdout.fileno())
                    except (OSError, ValueError):
                        pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self.stop_idle()
        self.stop_player()
        self.save_settings()


class AssistWindow:
    """別ウインドウ：覚えた場面を大きく表示して、白飛び・黒潰れの判定、おすすめの明るさ、肌の色を見る"""

    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root)
        sw, sh = app.root.winfo_screenwidth(), app.root.winfo_screenheight()
        self.win.geometry(f"{min(1340, sw - 40)}x{min(900, sh - 110)}")
        self.win.minsize(900, 600)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.raws = {}            # フレーム → 1コマ
        self.yuvs = {}            # フレーム → 動画に入っている値のままの 1コマ（Y, U, V。スコープと同じ取り出し方）
        self.scope_key = None     # 今出しているスコープの絵が、どの場面・どの設定のものか
        self.scope_img = None
        self.rec_all = None       # 動画全体からの「入力 黒」「入力 白」
        self.stats = {}           # フレーム → 判定
        self.cur = None           # 表示中の場面（フレーム番号）
        self.key = None           # 読み込んだ条件（動画・インターレース解除など）
        self.q = queue.Queue()
        self.loading = set()
        self.tkimg = None
        self.img_box = None       # 画像を描いた位置 (x, y, 幅, 高さ)
        self._render_job = None
        self._refresh_job = None
        self.rec = None
        self.hue_rec = None
        self.rq = queue.Queue()   # 実際の AviSynth で確かめる：別スレッドからの知らせ
        self.real_job = None      # 確かめている最中の情報
        self.real = {}            # フレーム → {"key": 確かめたときの avs, "img": 画像, "st": 比べた結果, "count": 出てきたコマ数}
        self.real_note = ""
        self.sq = queue.Queue()   # 動画全体を調べる：別スレッドからの知らせ
        self.scan_job = None      # 調べている最中の情報（path / stop / holder / t0 / done / total）
        self.scan_note = ""       # 最後の結果のひとこと（中止した・エラーなど）
        self.build()
        self.refresh(reload=True)
        self.win.after(150, self.poll)

    # ----- 画面
    def build(self):
        w = self.win
        top = ttk.Frame(w)
        top.pack(fill="x", padx=10, pady=(8, 4))
        self.title_label = ttk.Label(top, text="", font=self.app.font_bold)
        self.title_label.pack(side="left")
        self.mode = tk.StringVar(value="split")
        self.pick = tk.StringVar(value="skin")       # 画像をクリックしたときに登録するもの（skin＝肌 / white＝白・グレー）
        self.zebra = tk.BooleanVar(value=True)
        right = ttk.Frame(top)
        right.pack(side="right")
        ttk.Label(right, text="表示").pack(side="left")
        for val, text in (("after", "補正後"), ("before", "補正前"), ("split", "左右で比べる"), ("real", "実際の結果と比べる")):
            ttk.Radiobutton(right, text=text, value=val, variable=self.mode,
                            command=self.schedule_render).pack(side="left", padx=3)
        ttk.Checkbutton(right, text="白飛び・黒潰れ・色の張り付きを色で表示", variable=self.zebra,
                        command=self.schedule_render).pack(side="left", padx=(10, 0))

        body = ttk.PanedWindow(w, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=4)

        left = ttk.Frame(body)
        body.add(left, weight=3)
        self.canvas = tk.Canvas(left, background="#1b1b1b", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.schedule_render())
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<Button-3>", self.on_right_click)
        srow = ttk.Frame(left)
        srow.pack(fill="x", pady=(4, 0))
        ttk.Label(srow, text="左右の境目").pack(side="left")
        self.split = tk.DoubleVar(value=0.5)
        self.split_scale = ttk.Scale(srow, from_=0.0, to=1.0, variable=self.split,
                                     command=lambda e: self.render())   # 待たずに、バーと同時に線を動かす
        self.split_scale.pack(side="left", fill="x", expand=True, padx=6)
        self.legend = ttk.Label(left, foreground=ui_color("muted"), text=(
            "赤の斜線＝白飛び ／ 青の斜線＝黒潰れ ／ オレンジの横線＝色の張り付き ／ 黄色の点線の外＝判定しない所（VHSの端の縁など）\n"
            "画像をクリック＝下で選んだ見本に登録（○＝肌 ／ □＝白・グレー） ／ 右クリック＝近くの見本を消す"))
        self.legend.pack(anchor="w", pady=(2, 0))
        prow = ttk.Frame(left)
        prow.pack(anchor="w", pady=(2, 0))
        ttk.Label(prow, text="クリックで登録するもの：").pack(side="left")
        for val, text in (("skin", "肌の見本"), ("white", "白・グレーの見本（色かぶり用）")):
            ttk.Radiobutton(prow, text=text, value=val, variable=self.pick,
                            command=self.show_pick_section).pack(side="left", padx=(0, 10))

        rrow = ttk.Frame(left)
        rrow.pack(fill="x", pady=(4, 0))
        self.b_real = ttk.Button(rrow, text="この場面を、実際の AviSynth で確かめる", command=self.start_real)
        self.b_real.pack(side="left", anchor="n")
        self.real_label = ttk.Label(rrow, text="", wraplength=560, justify="left", foreground=ui_color("muted"))
        self.real_label.pack(side="left", padx=8, fill="x", expand=True)
        rrow.bind("<Configure>", lambda e: self.real_label.config(wraplength=max(240, e.width - self.b_real.winfo_width() - 24)))

        # 右の列は項目が多いので、画面が低いときは縦にスクロールできるようにする
        try:
            bg = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        except Exception:
            bg = "#f0f0f0"
        self.scol = ScrollColumn(body, bg, fill_width=True)
        self.scol.canvas.configure(width=470)
        body.add(self.scol.outer, weight=1)
        side = self.scol.inner
        self.body = body
        self.win.after(200, self.fit_side)

        f1 = ttk.LabelFrame(side, text="覚えた場面と判定")
        f1.pack(fill="both", expand=True, pady=(0, 6))
        cols = ("t", "white", "black", "dark", "cc", "b", "w")
        tbox = ttk.Frame(f1)
        tbox.pack(fill="both", expand=True, padx=6, pady=(6, 2))
        self.tree = ttk.Treeview(tbox, columns=cols, show="headings", height=6, selectmode="browse")
        for c, text, wid in (("t", "場面", 72), ("white", "白飛び", 52), ("black", "黒潰れ", 52),
                             ("dark", "最暗部", 48), ("cc", "色の張り付き", 86),
                             ("b", "黒は演出", 60), ("w", "白は演出", 60)):
            self.tree.heading(c, text=text)
            self.tree.column(c, width=wid, minwidth=40, anchor="center", stretch=(c == "t"))
        self.tree.tag_configure("warn", foreground=ui_color("bad"))
        self.tree.tag_configure("muted", foreground=ui_color("faint"))
        tsb = ttk.Scrollbar(tbox, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        tsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_tree_select())
        self.tree.bind("<Button-1>", self.on_tree_click, add="+")
        brow = ttk.Frame(f1)
        brow.pack(fill="x", padx=6, pady=(0, 4))
        ttk.Button(brow, text="メイン画面の今の場面を追加", command=self.add_current).pack(side="left")
        ttk.Button(brow, text="選んだ場面を忘れる", command=self.forget_scene).pack(side="left", padx=4)
        self.summary_box = ttk.Frame(f1)        # まとめ（1行ずつ色を変えられるように、行ごとのラベルにする）
        self.summary_box.pack(fill="x", padx=6, pady=(0, 6))

        f7 = ttk.LabelFrame(side, text="スコープ（選んだ場面。左＝補正前／右＝補正後）")
        f7.pack(fill="x", pady=(0, 6))
        self.scope_blank = ImageTk.PhotoImage(Image.new("RGB", (SCOPE_PW * 2 + 10, SCOPE_WH + 8 + SCOPE_VS), "#181818"))
        self.scope_on = tk.BooleanVar(value=True)       # 保存しない（窓を開くたびに、出す）
        self.scope_check = ttk.Checkbutton(f7, text="スコープを出す（外すと、下の欄が上に詰まります）", variable=self.scope_on,
                                           command=self.toggle_scope)
        self.scope_check.pack(anchor="w", padx=6, pady=(4, 0))
        self.scope_label = tk.Label(f7, bg="#181818", image=self.scope_blank, bd=0)
        self.scope_label.pack(padx=6, pady=(4, 2))
        self.scope_text = ttk.Label(f7, text="", wraplength=430, justify="left", foreground=ui_color("muted"))
        self.scope_text.pack(anchor="w", padx=6, pady=(0, 6))

        f6 = ttk.LabelFrame(side, text="動画全体を調べる（場面を自動で選ぶ）")
        f6.pack(fill="x", pady=(0, 6))
        self.scan_label = ttk.Label(f6, text="", wraplength=430, justify="left")
        self.scan_label.pack(anchor="w", padx=6, pady=(6, 2))
        self.scan_bar = ttk.Progressbar(f6, maximum=1000)
        r6 = ttk.Frame(f6)
        r6.pack(fill="x", padx=6, pady=(0, 6))
        self.scan_row = r6
        self.b_scan = ttk.Button(r6, text="動画全体を調べる", command=self.start_scan)
        self.b_scan.pack(side="left")
        self.b_scan_stop = ttk.Button(r6, text="中止", command=self.stop_scan, state="disabled")
        self.b_scan_stop.pack(side="left", padx=4)
        self.b_repick = ttk.Button(r6, text="場面を選び直す", command=self.repick, state="disabled")
        self.b_repick.pack(side="left")

        f2 = ttk.LabelFrame(side, text="おすすめの明るさ（Levels）")
        f2.pack(fill="x", pady=(0, 6))
        self.rec_label = ttk.Label(f2, text="", wraplength=430, justify="left")
        self.rec_label.pack(anchor="w", padx=6, pady=(6, 2))
        self.b_rec = ttk.Button(f2, text="この値を使う", command=self.apply_rec, state="disabled")
        self.b_rec.pack(anchor="w", padx=6, pady=(0, 6))
        self.rec_all_label = ttk.Label(f2, text="", wraplength=430, justify="left")
        self.rec_all_label.pack(anchor="w", padx=6, pady=(2, 2))
        self.b_rec_all = ttk.Button(f2, text="動画全体からの値を使う", command=self.apply_rec_all, state="disabled")
        self.b_rec_all.pack(anchor="w", padx=6, pady=(0, 6))

        f4 = ttk.LabelFrame(side, text="色の濃さ（色相・彩度・色かぶり）")
        f4.pack(fill="x", pady=(0, 6))
        self.inherit_label = ttk.Label(f4, text="", wraplength=430, justify="left", foreground=ui_color("note"))
        self.color_label = ttk.Label(f4, text="", wraplength=430, justify="left")
        self.color_label.pack(anchor="w", padx=6, pady=(6, 2))
        r4 = ttk.Frame(f4)
        r4.pack(fill="x", padx=6, pady=(0, 6))
        self.b_sat = ttk.Button(r4, text="おすすめの彩度にする", command=self.apply_sat, state="disabled")
        self.b_sat.pack(side="left")
        self.b_notweak = ttk.Button(r4, text="色の補正をなしに戻す", command=self.reset_tweak, state="disabled")
        self.b_notweak.pack(side="left", padx=4)
        self.sat_rec = None

        f3 = ttk.LabelFrame(side, text="肌の色")
        f3.pack(fill="x")
        self.skin_label = ttk.Label(f3, text="", wraplength=430, justify="left")
        self.skin_label.pack(anchor="w", padx=6, pady=(6, 2))
        r3 = ttk.Frame(f3)
        r3.pack(fill="x", padx=6, pady=(0, 6))
        self.b_hue = ttk.Button(r3, text="おすすめの色相にする", command=self.apply_hue, state="disabled")
        self.b_hue.pack(side="left")
        ttk.Button(r3, text="肌の見本を全部消す", command=self.clear_skins).pack(side="left", padx=4)

        f5 = ttk.LabelFrame(side, text="色かぶり（白・グレーの見本）")
        f5.pack(fill="x", pady=(6, 0))
        self.white_label = ttk.Label(f5, text="", wraplength=430, justify="left")
        self.white_label.pack(anchor="w", padx=6, pady=(6, 2))
        r5 = ttk.Frame(f5)
        r5.pack(fill="x", padx=6, pady=(0, 6))
        self.b_cast = ttk.Button(r5, text="提案の値を使う", command=self.apply_cast, state="disabled")
        self.b_cast.pack(side="left")
        ttk.Button(r5, text="白・グレーの見本を全部消す", command=self.clear_whites).pack(side="left", padx=4)
        self.cast_rec = None
        self.white_bad = {}           # 見本の番号（0〜） → 使えない理由
        self.auto_marks = {}          # 自動で見つけた白っぽい所：フレーム → [(xr, yr), …]
        self.cast_warn = []           # 提案の値を使う前に確かめてもらうこと
        self.hue_warn = []
        self.cc_grown = False         # 色の補正（色相・彩度・色かぶり）で、色の張り付きが増えている

        for wdg, tip in (
            (self.tree, "覚えた場面ごとの判定です。行を選ぶと左に大きく表示します。\n"
                        "白飛び・黒潰れ：模様が消えている部分の割合（判定する範囲の中で）。赤字は多めです。\n"
                        "最暗部：補正後の一番暗い所の明るさ（0＝真っ黒）。大きいと黒が浮いています。\n"
                        "色の張り付き：補正で色が濃くなりすぎて、赤・緑・青のどれかが上限・下限に張り付きそうな部分の割合（目安）。\n"
                        "　　　　　　　そこは濃淡が平らになります（明るさ補正と彩度で増えます）。赤字は多めです。\n"
                        "　　　　　　　元の絵ですでに上限いっぱいの色は、補正のせいではないので数えません。\n"
                        "「黒は演出」「白は演出」の欄を押すと ☑ になり、その場面のその判定を、おすすめ値の計算から外します\n"
                        "（夜の場面の真っ黒な空、光っている物など、潰れていて正しい場面に使います）。"),
            (self.b_rec, "おすすめの値を、メイン画面の「明るさ補正」に入れます（選んでいる動画に反映）。"),
            (self.b_rec_all, "「動画全体を調べる」の記録から出した値を、メイン画面の「明るさ補正」に入れます（選んでいる動画に反映）。\n"
                             "覚えた場面に入っていない所の、いちばん暗い所・明るい所も見た値です（目安）。\n"
                             "ボタンを押したときだけ入ります。"),
            (self.scope_label, "選んでいる場面の、波形（上。明るさ）とベクトルスコープ（下。色）です。メイン画面の「スコープ」と同じものです。\n"
                               "動画に入っている値のまま測るので、16 未満・235 超えの所も見えます。\n"
                               "この窓の判定（白飛び・黒潰れ・おすすめの明るさ）も、同じ値から出しています。"),
            (self.b_real, "今の設定どおりの avs を、表示している場面のまわりだけ実際に AviSynth で動かして、1コマ取り出します。\n"
                          "プレビュー（このソフトの計算）と実際の結果を見比べて、明るさ・色の濃さ・色相がどのくらい違うかを数字で出します。\n"
                          "インターレース解除・リサイズ・色空間変換・CCD も、実際のとおりに掛かります。\n"
                          "確かめるだけで、設定・avs・エンコードには何も影響しません。数秒〜数十秒かかります。"),
            (self.b_scan, "動画を最初から最後まで読んで（「残す区間」があればその中だけ）、判定に向いた場面を自動で選び、\n"
                          f"上の一覧に足します（{SCAN_PICKS} つ前後）。いちばん暗い所・明るい所がある場面、色が濃い場面、白っぽい所がある場面などを、\n"
                          "似た場面ばかりにならないように選びます。設定は変わりません。\n"
                          "時間がかかります（動画の長さとパソコンによります。長い動画だと10分以上）。調べている間も、ほかの操作はできます。\n"
                          "真っ黒・単色のコマ、フェードや場面の変わり目、砂嵐のようなノイズは、候補から外します。"),
            (self.b_scan_stop, "調べるのをやめます。途中までの結果は残しません（一覧も変わりません）。"),
            (self.b_repick, "調べた結果をもう一度使って、足りない分の場面を選び直します（動画は読み直しません）。\n"
                            "自動で選ばれた場面のうち、いらないものを「選んだ場面を忘れる」で消してから押すと、別の場面が入ります。"),
            (self.b_hue, "肌の見本が自然な肌色の範囲に入る色相を、メイン画面の「色相・彩度の補正」に入れます。"),
            (self.b_cast, "提案された値を、メイン画面の「色かぶり補正」に入れます（チェックも入ります。選んでいる動画に反映）。\n"
                          "見本をクリックしただけでは、設定は変わりません。このボタンを押したときだけ入ります。"),
            (self.white_label, "「クリックで登録するもの」を「白・グレーの見本」にして、本当は白や灰色のはずの所をクリックします\n"
                               "（白い服、紙、壁、雲、灰色の道路など）。そこが無彩色になる色かぶり補正の値を計算して、提案します。\n"
                               "明るすぎる所（白飛び）・暗すぎる所・色が濃い所・模様や輪郭にかかった所は、計算に使いません。\n"
                               "アニメでは、白い物にわざと色が付けてあることがあります（夕方の場面など）。提案は目安です。"),
            (self.b_sat, "彩度による色の張り付きがほぼ出ない、いちばん大きい彩度（目安）を、メイン画面の「色相・彩度の補正」に入れます。\n"
                         "覚えた場面の、プレビュー用の画像と、動画に入っている値のままの 1コマ（スコープと同じ）の両方から計算して、\n"
                         "小さいほうを出します。目安です。最後は見た目で決めてください。"),
            (self.b_notweak, "「色相・彩度の補正」と「色かぶり補正」のチェックを外して、値を 0（彩度は 1.0）に戻します（選んでいる動画に反映）。"),
        ):
            ToolTip(wdg, tip)

    def fit_side(self):
        """右の列（判定・おすすめ）が狭くなりすぎないように、仕切りの位置を決める"""
        try:
            total = self.body.winfo_width()
            if total > 900:
                self.body.sashpos(0, total - 480)
        except tk.TclError:
            pass

    # ----- 状態
    def path(self):
        return self.app.cur_path

    def frames(self):
        return list(self.app.marks.get(self.path(), [])) if self.path() else []

    def flags(self):
        return self.app.mflags.setdefault(self.path(), {}) if self.path() else {}

    def skins(self):
        return self.app.skins.setdefault(self.path(), []) if self.path() else []

    def whites(self):
        return self.app.whites.setdefault(self.path(), []) if self.path() else []

    def options(self):
        return self.app.options()

    def load_key(self):
        o = self.options()
        return (self.path(), o["deint"], o["field"], self.app.tool("ffmpeg"))

    def on_app_change(self):
        """メイン画面で設定や場面が変わったとき"""
        if self._refresh_job:
            self.win.after_cancel(self._refresh_job)
        self._refresh_job = self.win.after(200, lambda: self.refresh(reload=self.load_key() != self.key))

    def refresh(self, reload=False):
        self._refresh_job = None
        if not self.win.winfo_exists():
            return
        path = self.path()
        self.win.title(f"補正アシスタント － {os.path.basename(path)}" if path else "補正アシスタント")
        if reload:
            self.key = self.load_key()
            self.raws, self.stats = {}, {}
            self.yuvs, self.scope_key = {}, None
            self.real, self.real_note = {}, ""
            self.loading = set()
        frames = self.frames()
        for n in list(self.raws):
            if n not in frames:
                self.raws.pop(n, None)
                self.yuvs.pop(n, None)
                self.stats.pop(n, None)
        if self.cur not in frames:
            self.cur = frames[0] if frames else None
        self.start_loading()
        self.analyze_all()
        self.update_scan_ui()

    # ----- 実際の AviSynth で確かめる
    def real_plan(self, n):
        """場面 n を確かめるための (ffmpeg, avs の文字列, 開始, 終了, 24p側か, 設定)。作れないときは理由の文字列"""
        path, info = self.path(), self.app.cur_info()
        if not (path and info):
            return "動画の長さがまだ分かりません。"
        o = self.options()
        plan = plan_real(path, dict(o, _flick=self.app.flick_fixes(path), _head=head_fix(path)), self.app.cuts.get(path), info["nframes"], n)
        return plan if isinstance(plan, str) else plan + (o,)

    def update_real_ui(self):
        try:
            n = self.cur
            if self.real_job:
                self.b_real.config(state="disabled")
                self.real_label.config(foreground=ui_color("muted"), text="実際の AviSynth で動かしています…（数秒〜数十秒かかります。ほかの操作はできます）")
                return
            self.b_real.config(state="normal" if (n is not None and n in self.raws) else "disabled")
            res = self.real.get(n) if n is not None else None
            if not res:
                self.real_label.config(foreground=ui_color("bad") if self.real_note else ui_color("muted"), text=self.real_note or (
                    "今の設定の avs を、この場面のまわりだけ実際に動かして、プレビューと見比べます（設定・avs・エンコードには影響しません）。"))
                return
            st = res["st"]
            plan = self.real_plan(n)
            stale = isinstance(plan, str) or plan[1] != res["key"]
            ok = real_verdict(st)
            thin = st["chroma"] < REAL_CHROMA_MIN
            text = (f"実際 − プレビュー：明るさ {st['dy']:+.1f}（傾き {st['slope']:.2f}）"
                    + (f"・色のずれ {st.get('cdiff', 0.0):.1f}（色が薄い場面なので、色の濃さの比と色相は出しません）" if thin else
                       f"・色の濃さ {st['sat']:.2f} 倍・色相のずれ {st['hue']:+.1f}°")
                    + f"・赤 {st['rgb'][0]:+.1f} 緑 {st['rgb'][1]:+.1f} 青 {st['rgb'][2]:+.1f}。"
                    + ("プレビューとほぼ同じです（目安）。" if ok else
                       "プレビューとの差が大きめです。上の「実際の結果と比べる」で見比べてください。"))
            clip = res.get("clip")
            if clip:
                text += ("\n実際の結果の" + real_clip_summary(clip) + "。"
                         + ("色が濃すぎる（彩度が高い）か、明るすぎる（「入力 白」が低い）かもしれません（目安）。" if real_clip_many(clip) else ""))
            if res.get("mixed"):
                text += "\n※24p化する区間が混ざった動画です。通常の区間は、実際のエンコードとは別のインターレース解除で確かめています（色の処理は同じです）。"
            if stale:
                text += "\n※このあと設定が変わっています。今の設定で確かめるには、もう一度押してください。"
            else:
                text += "\n※輪郭や細かい所は、インターレース解除・リサイズ・CCD の分だけプレビューと違います。"
            self.real_label.config(foreground=ui_color("bad") if not ok else (ui_color("note") if stale else ui_color("muted")), text=text)
        except tk.TclError:
            pass

    def start_real(self):
        n = self.cur
        if self.real_job or n is None or n not in self.raws:
            return
        plan = self.real_plan(n)
        if isinstance(plan, str):
            self.real_note = plan
            self.update_real_ui()
            return
        if self.app.running and not messagebox.askyesno(
                APP_TITLE, "エンコード中です。同時に動かすと、遅くなったり、メモリが足りなくなったりすることがあります。確かめますか？",
                parent=self.win):
            return
        ff, text, s, e, flag, o = plan
        path = self.path()
        segs = normalize_cuts(self.app.cuts.get(path) or [])
        mixed = len({f for _, _, f in segs}) == 2 and not flag
        job = {"n": n, "path": path, "holder": {}}
        self.real_job = job
        self.real_note = ""
        raw, q = self.raws[n], self.rq

        def work():
            try:
                img, count = real_frame(ff, text, o, n, s, e, job["holder"])
                q.put((job, {"key": text, "img": img, "count": count, "mixed": mixed,
                             "st": compare_real(raw, img, o), "clip": real_clip(img)}, None))
            except Exception as ex:
                q.put((job, None, str(ex)))
        threading.Thread(target=work, daemon=True).start()
        self.update_real_ui()

    def stop_real(self):
        job = self.real_job
        proc = job["holder"].get("proc") if job else None
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass

    def poll_real(self):
        try:
            while True:
                job, res, err = self.rq.get_nowait()
                if job is not self.real_job:
                    continue
                self.real_job = None
                if res is not None and job["path"] == self.path():
                    self.real[job["n"]] = res
                    self.real_note = ""
                    if job["n"] == self.cur:
                        self.mode.set("real")
                elif err:
                    self.real_note = "確かめられませんでした：" + err
                self.update_real_ui()
                self.schedule_render()
        except queue.Empty:
            pass

    # ----- 動画全体を調べる
    def scan_cover(self, scan, ranges):
        """今の「残す区間」のうち、調べ終わっているコマの割合（0〜1）"""
        total = ranges_frames(ranges)
        got = 0
        for s, e in ranges:
            for a, b in scan["ranges"]:
                got += max(0, min(e, b) - max(s, a) + 1)
        return got / total if total else 1.0

    def update_scan_ui(self):
        job, path = self.scan_job, self.path()
        info = self.app.cur_info()
        try:
            if job:
                frac = job["done"] / job["total"] if job["total"] else 0.0
                el = time.time() - job["t0"]
                rate = job["done"] / el if el > 0.5 else 0.0
                left = f"・残り 約 {fmt_dur((job['total'] - job['done']) / rate)}" if rate > 0 and job["done"] else ""
                who = "" if job["path"] == path else f"「{os.path.basename(job['path'])}」を"
                self.scan_label.config(foreground="", text=nb(
                    f"{who}調べています… {frac * 100:.0f}%（{job['done']:,} / {job['total']:,} コマ"
                    + (f"・毎秒 {rate:.0f} コマ" if rate else "") + left + "）\n"
                    "調べている間も、ほかの操作はできます。"))
                self.scan_bar.configure(value=int(frac * 1000))
                if not self.scan_bar.winfo_ismapped():
                    self.scan_bar.pack(fill="x", padx=6, pady=(0, 4), before=self.scan_row)
                self.b_scan.config(state="disabled")
                self.b_scan_stop.config(state="normal")
                self.b_repick.config(state="disabled")
                return
            if self.scan_bar.winfo_ismapped():
                self.scan_bar.pack_forget()
            self.b_scan_stop.config(state="disabled")
            scan = self.app.get_scan(path) if path else None
            ok = bool(path and info and self.app.tool("ffmpeg"))
            lines, warn = [], False
            if not scan:
                self.b_scan.config(state="normal" if ok else "disabled", text="動画全体を調べる")
                self.b_repick.config(state="disabled")
                lines.append(f"動画を最初から最後まで読んで、判定に向いた場面を {SCAN_PICKS} つ前後、自動で選んで上の一覧に足します"
                             "（設定は変わりません）。時間がかかります。")
                if info and path:
                    ranges = scan_ranges(self.app.cuts.get(path), info["nframes"])
                    part = "「残す区間」の中だけ" if self.app.cuts.get(path) else "動画全体"
                    lines.append(f"調べる範囲：{part}（{ranges_frames(ranges):,} コマ）")
            else:
                ranges = scan_ranges(self.app.cuts.get(path), info["nframes"]) if info else scan["ranges"]
                when = time.strftime("%m/%d %H:%M", time.localtime(scan["when"])) if scan["when"] else ""
                lines.append(f"調べ終わっています（{when}・{len(scan['frames']):,} コマ・かかった時間 {fmt_dur(scan['elapsed'])}）。"
                             "場面を選び直すときは、動画を読み直しません。")
                marks = self.frames()
                fps = info["fps"] if info else scan["fps"]
                mine = [(int(k), v) for k, v in scan["picked"].items() if int(k) in marks]
                if mine:
                    lines.append("自動で選んだ場面：" + " ／ ".join(f"{fmt_tc(n, fps)}＝{v}" for n, v in sorted(mine)))
                if self.scan_cover(scan, ranges) < 0.98:
                    lines.append("「残す区間」が変わって、まだ調べていない所があります。その分も見るには、もう一度調べてください。")
                    warn = True
                self.b_scan.config(state="normal" if ok else "disabled", text="もう一度調べる")
                self.b_repick.config(state="normal")
            if self.scan_note:
                lines.append(self.scan_note)
            self.scan_label.config(foreground=ui_color("note") if warn else "", text=nb("\n".join(lines)))
        except tk.TclError:
            pass

    def start_scan(self):
        if self.scan_job:
            return
        path, info, ffmpeg = self.path(), self.app.cur_info(), self.app.tool("ffmpeg")
        sig = self.app._file_sig(path) if path else None
        if not (path and info and ffmpeg and sig):
            messagebox.showinfo(APP_TITLE, "動画の長さがまだ分かりません（ffmpeg が見つからないか、動画を読めません）。", parent=self.win)
            return
        ranges = scan_ranges(self.app.cuts.get(path), info["nframes"])
        total = ranges_frames(ranges)
        if total <= 0:
            return
        if self.app.running and not messagebox.askyesno(
                APP_TITLE, "エンコード中です。同時に調べると、どちらも遅くなります。調べ始めますか？", parent=self.win):
            return
        job = {"path": path, "stop": threading.Event(), "holder": {}, "t0": time.time(), "done": 0, "total": total}
        self.scan_job = job
        self.scan_note = ""
        fps, nframes, q = info["fps"], info["nframes"], self.sq

        def work():
            last = [0.0]

            def prog(done, tot):
                now = time.time()
                if now - last[0] >= 0.25:
                    last[0] = now
                    q.put(("prog", job, done))
            try:
                frames, feats = scan_video(ffmpeg, path, fps, ranges, prog, job["stop"], job["holder"])
                q.put(("done", job, {
                    "format": SCAN_FORMAT, "base": scan_cache_base(path, sig), "name": os.path.basename(path),
                    "size": sig[0], "mtime": sig[1], "fps": fps, "nframes": nframes,
                    "ranges": [(int(s), int(e)) for s, e in ranges],
                    "elapsed": time.time() - job["t0"], "when": time.time(), "skip": [], "picked": {},
                    "frames": frames, "feats": feats}))
            except ScanCancelled:
                q.put(("cancel", job, None))
            except Exception as e:
                q.put(("error", job, str(e)))
        threading.Thread(target=work, daemon=True).start()
        self.update_scan_ui()

    def stop_scan(self):
        job = self.scan_job
        if not job:
            return
        job["stop"].set()
        proc = job["holder"].get("proc")
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            self.b_scan_stop.config(state="disabled")
        except tk.TclError:
            pass

    def poll_scan(self):
        """別スレッドからの知らせを受け取る（poll から呼ぶ）"""
        try:
            while True:
                kind, job, data = self.sq.get_nowait()
                if job is not self.scan_job:
                    continue
                if kind == "prog":
                    job["done"] = data
                    self.update_scan_ui()
                    continue
                self.scan_job = None
                path = job["path"]
                if kind == "done":
                    old = self.app.scans.get(path)
                    if old:                          # 前に外した場面は、調べ直しても覚えておく
                        data["skip"] = list(old.get("skip", []))
                        data["picked"] = dict(old.get("picked", {}))
                    self.app.scans[path] = data
                    saved = save_scan(data)
                    self.scan_note = "" if saved else "※調べた結果をファイルに残せませんでした（このソフトを閉じるまでは使えます）。"
                    self.pick_from_scan(path)
                elif kind == "cancel":
                    self.scan_note = "中止しました（一覧は変わっていません）。"
                else:
                    self.scan_note = f"調べられませんでした：{data}"
                self.update_scan_ui()
                self.update_rec_all()
        except queue.Empty:
            pass

    def repick(self):
        if self.scan_job or not self.path():
            return
        self.scan_note = ""
        self.pick_from_scan(self.path())
        self.update_scan_ui()

    def pick_from_scan(self, path):
        """調べた結果から場面を選んで、覚えた場面に足す（動画は読み直さない。設定は変えない）"""
        scan = self.app.get_scan(path)
        if not scan:
            return
        info = self.app.info_for(path) if path != self.path() else self.app.cur_info()
        fps = info["fps"] if info else scan["fps"]
        ranges = scan_ranges(self.app.cuts.get(path), info["nframes"]) if info else scan["ranges"]
        marks = list(self.app.marks.get(path, []))
        scan["picked"] = {k: v for k, v in scan["picked"].items() if int(k) in marks}
        want = min(SCAN_PICKS - len(scan["picked"]), MARK_MAX - len(marks))
        if want <= 0:
            self.scan_note = (f"自動で選んだ場面が、もう {len(scan['picked'])} つあります。"
                              "入れ替えたい場面を「選んだ場面を忘れる」で消してから押すと、別の場面が入ります。"
                              if len(scan["picked"]) >= SCAN_PICKS else
                              f"覚えた場面がいっぱいです（{MARK_MAX} まで）。いらない場面を消してから押してください。")
            save_scan_meta(scan)
            return
        picks, why = pick_scenes(scan["frames"], scan["feats"], fps, ranges, marks, scan["skip"], want)
        for n, label in picks:
            scan["picked"][str(n)] = label
        save_scan_meta(scan)
        out = (f"候補から外したコマ：真っ黒・単色 {why['flat']:,}、ノイズ {why['noise']:,}、"
               f"フェード・場面の変わり目・動きの大きい所 {why['moving']:,}（調べた {len(scan['frames']):,} コマのうち）")
        if picks:
            self.scan_note = f"{len(picks)} 場面を足しました。" + out
            self.app.add_scan_marks(path, [n for n, _ in picks])
        else:
            self.scan_note = ("足せる場面が見つかりませんでした（残っているのは、もう一覧にある場面と似た場面だけです）。" if why.get("cand")
                              else "場面の候補が見つかりませんでした（真っ黒・単色・ノイズ・フェードのコマしかありません）。") + out

    def start_loading(self):
        path, info = self.path(), self.app.cur_info()
        _, deint, field, ffmpeg = self.key or (None, None, None, None)
        need = []
        for n in self.frames():
            if n in self.loading:
                continue
            if n not in self.raws:
                cached = self.app.frame_cache.get((path, n, deint, field, ffmpeg))
                if cached is not None:
                    self.raws[n] = cached
            if n not in self.yuvs:
                cached = self.app.scope_cache.get((path, n, ffmpeg))
                if cached is not None:
                    self.yuvs[n] = cached
            if n not in self.raws or n not in self.yuvs:
                need.append((n, n not in self.raws, n not in self.yuvs))
        if not need or not ffmpeg or not path:
            return
        self.loading.update(n for n, _, _ in need)
        key = self.key

        def work():
            for n, want_img, want_yuv in need:
                t = max(0.0, (n - 0.3) / info["fps"]) if info else 0.0
                yuv = None
                if want_yuv:                 # 取れなくても止めない（そのときは、今までどおり画面用の絵から測る）
                    try:
                        yuv = grab_yuv(ffmpeg, path, t)
                    except Exception:
                        yuv = False
                try:
                    self.q.put((key, n, grab_frame(ffmpeg, path, t, deint, field) if want_img else None, None, yuv))
                except Exception as e:
                    self.q.put((key, n, None, e, yuv))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            if not self.win.winfo_exists():
                return
        except tk.TclError:
            return
        changed = False
        try:
            while True:
                key, n, img, err, yuv = self.q.get_nowait()
                if key != self.key:
                    continue
                self.loading.discard(n)
                if yuv is not None:
                    self.yuvs[n] = yuv           # False ＝ 取り出せなかった（もう試さない）
                    if yuv is not False:
                        cache = self.app.scope_cache
                        cache[(key[0], n, key[3])] = yuv
                        while len(cache) > 24:
                            cache.pop(next(iter(cache)))
                    changed = True
                if img is not None:
                    self.raws[n] = img
                    self.app.cache_frame((key[0], n, key[1], key[2], key[3]), img)
                    changed = True
        except queue.Empty:
            pass
        try:
            self.poll_scan()
            self.poll_real()
            if changed:
                self.analyze_all()
            self.scol.fit()          # 文が増えて右の列が長くなったとき、いちばん下までスクロールできるようにする
            self.win.after(150, self.poll)
        except tk.TclError:          # ウインドウを閉じた
            pass

    # ----- 判定
    def analyze_all(self):
        o = self.options()
        try:
            parse_color(o)
        except ValueError as e:
            self.set_summary([(f"設定にまちがいがあります：{e}", True)])
            return
        self.stats = {n: analyze_scene(img, o, self.yuvs.get(n) or None) for n, img in self.raws.items() if n in self.frames()}
        self.update_tree()
        self.update_recommend(o)
        self.update_rec_all(o)
        self.update_scope(o)
        self.update_color(o)
        self.update_skin(o)
        self.update_white(o)
        self.update_real_ui()
        self.schedule_render()

    def set_summary(self, lines):
        """まとめを表示する。lines = [(文, 問題あり？)]。問題のある行だけ赤くする"""
        for w in self.summary_box.winfo_children():
            w.destroy()
        for text, bad in lines:
            ttk.Label(self.summary_box, text=nb(text), wraplength=430, justify="left",
                      foreground=ui_color("bad") if bad else "").pack(anchor="w")

    def update_tree(self):
        info = self.app.cur_info()
        flags = self.flags()
        sel = self.cur
        self.tree.delete(*self.tree.get_children())
        for n in self.frames():
            f = flags.get(n, {})
            s = self.stats.get(n)
            t = fmt_tc(n, info["fps"]) if info else str(n)
            if s is None:
                vals = (t, "…", "…", "…", "…", "☑" if f.get("b") else "☐", "☑" if f.get("w") else "☐")
                tags = ("muted",)
            else:
                w_txt = "なし" if s["white"] < 0.1 else f"{s['white']:.1f}%"
                b_txt = "なし" if s["black"] < 0.3 else f"{s['black']:.1f}%"
                if f.get("w"):
                    w_txt = "（演出）"
                if f.get("b"):
                    b_txt = "（演出）"
                c_txt = "なし" if s["cclip"] < 0.3 else f"{s['cclip']:.1f}%"
                vals = (t, w_txt, b_txt, f"{s['darkest']:.0f}", c_txt,
                        "☑" if f.get("b") else "☐", "☑" if f.get("w") else "☐")
                bad = ((not f.get("w") and s["white"] >= 0.5) or (not f.get("b") and s["black"] >= 2.0)
                       or s["cclip"] >= COLOR_CLIP_WARN)
                tags = ("warn",) if bad else ()
            self.tree.insert("", "end", iid=str(n), values=vals, tags=tags)
        if sel is not None and self.tree.exists(str(sel)):
            self.tree.selection_set(str(sel))
            self.tree.see(str(sel))

        if not self.frames():
            self.set_summary([(
                "覚えた場面がありません。メイン画面で見比べたい場面を表示して「この場面を覚える」"
                "（またはここの「メイン画面の今の場面を追加」）を押してください。\n"
                "一番明るい場面・一番暗い場面・顔のアップを入れると、判定が正確になります。", True)])
            return
        if self.loading:
            self.set_summary([(f"場面を読み込んでいます…（残り {len(self.loading)}）", False)])
            return
        flags = self.flags()
        nw = sum(1 for n, s in self.stats.items() if not flags.get(n, {}).get("w") and s["white"] >= 0.5)
        nb = sum(1 for n, s in self.stats.items() if not flags.get(n, {}).get("b") and s["black"] >= 2.0)
        darks = [s["darkest"] for n, s in self.stats.items() if not flags.get(n, {}).get("b")]
        nc = sum(1 for s in self.stats.values() if s["cclip"] >= COLOR_CLIP_WARN)
        lines = [(f"白飛び：{'多めの場面が ' + str(nw) + ' つ' if nw else '問題なし'}", bool(nw)),
                 (f"黒潰れ：{'多めの場面が ' + str(nb) + ' つ' if nb else '問題なし'}", bool(nb))]
        if darks and min(darks) > 30:
            lines.append((f"黒の浮き：どの場面も一番暗い所が {min(darks):.0f} 以上です。黒が浮いています"
                          "（「入力 黒」を上げる余地があります）", True))
        else:
            lines.append(("黒の浮き：問題なし", False))
        lines.append((f"色の張り付き：{'多めかもしれない場面が ' + str(nc) + ' つ（下の「色の濃さ」を見てください）' if nc else '問題なし'}",
                      bool(nc)))
        raws = [s for s in self.stats.values() if s.get("raw")]
        if raws and len(raws) == len(self.stats):
            no = sum(1 for s in raws if s["over"] >= 0.1)
            nu = sum(1 for s in raws if s["under"] >= 0.1)
            lines.append(("測り方：動画に入っている値のまま（スコープと同じ）。"
                          + (f"235 を超える明るい所がある場面 {no} つ（いちばん明るい所 {max(s['src_hi'] for s in raws):.0f}）。" if no else "235 を超える所はありません。")
                          + (f"16 未満の所がある場面 {nu} つ。" if nu else ""), False))
        elif self.stats:
            lines.append(("測り方：画面用の絵から（動画の値のままの 1コマを取り出せなかった場面があります。16 未満・235 超えは見えていません）。", False))
        self.set_summary(lines)

    def update_recommend(self, o):
        if not self.stats or self.loading:
            self.rec = None
            self.rec_label.config(text="（場面を読み込むと表示されます）")
            self.b_rec.config(state="disabled")
            return
        lo, hi, nl, nh, lo_by, hi_by = recommend_levels(self.stats, self.flags())
        self.rec = (lo, hi)
        il, g, ih, ol, oh = levels_params(o)
        info = self.app.cur_info()
        tc = (lambda n: fmt_tc(n, info["fps"])) if info else str
        now = f"今：入力 黒 {il:.0f}・入力 白 {ih:.0f}" if o.get("levels") else "今：明るさ補正なし"
        text = (f"入力 黒 {lo}・入力 白 {hi}\n（{now}）\n"
                f"覚えた場面のうち、黒は {nl} 場面、白は {nh} 場面をもとに、どれも潰れにくい値を出しています。")
        if lo_by is not None:
            text += (f"\n黒の値は {tc(lo_by)} の場面、白の値は {tc(hi_by)} の場面で決まっています。"
                     "その場面の暗さ・明るさが演出なら、「黒は演出」「白は演出」に ☑ を入れると、ほかの場面に合わせた値になります。")
        if nl == 0 or nh == 0:
            text += "\n※演出のチェックで、計算に使える場面がなくなっています。"
        if len(self.stats) < 3:
            text += "\n※場面が少ないと当てにならないので、明るい場面と暗い場面を足してください。"
        if hi > 235:
            text += ("\n※235 を超える明るい所が入っている場面があるので、「入力 白」が 235 より上になっています"
                     "（その明るい所の濃淡を、白飛びさせずに残す値です）。")
        self.rec_label.config(text=nb(text))
        self.b_rec.config(state="normal")

    def update_rec_all(self, o=None):
        """動画全体を調べた記録からの「入力 黒」「入力 白」（表示だけ。ボタンを押したときだけ入れる）"""
        path = self.path()
        scan = self.app.get_scan(path) if path else None
        self.rec_all = None
        try:
            if not scan:
                self.rec_all_label.config(foreground=ui_color("muted"), text=nb(
                    "動画全体から：上の「動画全体を調べる」を押すと、動画全体のいちばん暗い所・明るい所からの値も、ここに出ます。"))
                self.b_rec_all.config(state="disabled")
                return
            lv = scan_levels(scan)
            if not lv:
                self.rec_all_label.config(foreground=ui_color("muted"), text=nb(
                    "動画全体から：前に調べた記録には、動画の値のままの明るさが入っていません。"
                    "「もう一度調べる」を押すと、ここに値が出ます。" if scan["feats"].shape[1] < SCAN_COLS else
                    "動画全体から：値を出せるコマが足りません。"))
                self.b_rec_all.config(state="disabled")
                return
            self.rec_all = (lv["lo"], lv["hi"])
            part = "「残す区間」の中" if len(scan["ranges"]) != 1 or scan["ranges"][0][0] > 0 or scan["ranges"][0][1] < scan["nframes"] - 1 else "動画全体"
            text = (f"動画全体から：入力 黒 {lv['lo']}・入力 白 {lv['hi']}\n"
                    f"調べた {lv['all']:,} コマ（{part}）から、真っ黒・単色、乱れ、明るさが変わる途中のコマを外した {lv['n']:,} コマで見ています。"
                    f"暗いほうから {SCAN_LV_LO:g}% のコマの暗い所 {lv['dark']:.0f}・"
                    f"明るいほうから {100 - SCAN_LV_HI:g}% のコマの明るい所 {lv['bright']:.0f} で決めています"
                    f"（いちばん暗い所 {lv['min']:.0f}・いちばん明るい所 {lv['max']:.0f}）。")
            if lv["above"]:
                text += f"\nこの「入力 白」より明るい所があるコマ：{lv['above']:,} コマ（光・フラッシュなど。そこは白飛びします）。"
            text += f"\n235 を超える所があるコマ {lv['over']:.1f}%・16 未満の所があるコマ {lv['under']:.1f}%。"
            if self.rec and self.rec != self.rec_all:
                text += ("\n※上の値（覚えた場面から）と違うときは、覚えた場面に入っていない明るい所・暗い所があるか、演出の ☑ で外した場面があります。"
                         "テープの頭や終わりの乱れが入っていると、その明るさで決まることもあります（「残す区間」で外してから調べ直すと入りません）。目安です。")
            self.rec_all_label.config(foreground="", text=nb(text))
            self.b_rec_all.config(state="normal")
        except tk.TclError:
            pass

    def apply_rec_all(self):
        if not self.rec_all:
            return
        lo, hi = self.rec_all
        v = self.app.vars
        v["levels"].set(True)
        v["in_low"].set(str(lo))
        v["in_high"].set(str(hi))
        self.app.status.config(text=f"明るさ補正を 入力 黒 {lo}・入力 白 {hi}（動画全体から）にしました")

    def toggle_scope(self):
        if self.scope_on.get():
            self.scope_label.pack(padx=6, pady=(4, 2))
            self.scope_text.pack(anchor="w", padx=6, pady=(0, 6))
            self.scope_key = None
            self.update_scope()
        else:
            self.scope_label.pack_forget()
            self.scope_text.pack_forget()

    def update_scope(self, o=None):
        """選んでいる場面のスコープ（メイン画面の「スコープ」と同じ絵）。同じ場面・同じ設定なら描き直さない"""
        if not self.scope_on.get():
            return
        n = self.cur
        yuv = self.yuvs.get(n) if n is not None else None
        try:
            if not yuv:
                self.scope_key = None
                self.scope_label.config(image=self.scope_blank)
                self.scope_text.config(text="（場面を読み込むと表示されます）" if yuv is None else "この場面は、スコープ用の 1コマを取り出せませんでした。")
                return
            try:
                c = parse_color(o if o is not None else self.options())
            except ValueError:
                c = {}
            key = (n, repr(sorted(c.items())))
            if key == self.scope_key:
                return
            after = scope_after(*yuv, c) if c else yuv
            self.scope_img = ImageTk.PhotoImage(scope_image(yuv, after))
            self.scope_label.config(image=self.scope_img)
            a, b = scope_stats(*yuv), scope_stats(*after)
            line = lambda name, s_: (f"{name}  黒 {s_['lo']:5.1f} ／ 白 {s_['hi']:5.1f} ／ 16 未満 {s_['under']:4.1f}% ／ "
                                     f"235 超え {s_['over']:4.1f}% ／ 色の濃さ {s_['sat']:4.1f}")
            self.scope_text.config(text=line("補正前", a) + "\n" + line("補正後", b))
            self.scope_key = key
        except tk.TclError:
            pass

    def update_color(self, o):
        """色の濃さ：引き継いだ値の注意と、色の張り付きの判定（覚えた場面の映像を実際に計算して判断する）"""
        path = self.path()
        fs = self.app.fsets.get(path, {}) if path else {}
        active = tweak_active(o) or cast_active(o)
        self.cc_grown = False
        self.sat_rec = None
        self.b_sat.config(state="disabled", text="おすすめの彩度にする")
        self.b_notweak.config(state="normal" if active else "disabled")
        if fs.get(INHERIT_KEY) and active:
            what = []
            if tweak_active(o):
                what.append(f"色相 {o.get('hue')}・彩度 {o.get('sat')}")
            if cast_active(o):
                what.append(f"色かぶり補正（青黄 {o.get('cast_by')}・緑マゼンタ {o.get('cast_gm')}）")
            self.inherit_label.config(text=nb(
                f"{'、'.join(what)} は、前の動画（前回の設定）から引き継いだ値です。"
                "この動画に合わせて決めた値ではありません。合わないときは「色の補正をなしに戻す」を押してください。"))
            self.inherit_label.pack(anchor="w", padx=6, pady=(6, 0), before=self.color_label)
        else:
            self.inherit_label.pack_forget()
        if not self.stats or self.loading:
            self.color_label.config(foreground="", text="（場面を読み込むと表示されます）")
            return
        try:
            c = parse_color(o)
        except ValueError:
            return
        info = self.app.cur_info()
        tc = (lambda n: fmt_tc(n, info["fps"])) if info else str
        k = levels_chroma_scale(c)
        sat = c["tweak"][1] if "tweak" in c else 1.0
        lines = []
        if abs(k * sat - 1) >= 0.02:
            parts = []
            if abs(k - 1) >= 0.005:
                parts.append(f"明るさ補正で {k:.2f} 倍")
            if abs(sat - 1) >= 0.005:
                parts.append(f"彩度 {fmt_sat(sat)}")
            lines.append(f"実際の色の濃さ：元の約 {k * sat:.2f} 倍（{' × '.join(parts)}）")
        worst = max(self.stats, key=lambda n: self.stats[n]["cclip"])
        now = self.stats[worst]["cclip"]
        # 色相・彩度の補正で、いちばん増えた場面
        grown = max(self.stats, key=lambda n: self.stats[n]["cclip"] - self.stats[n]["cclip_base"])
        g_now, g_base = self.stats[grown]["cclip"], self.stats[grown]["cclip_base"]
        bad = now >= COLOR_CLIP_WARN
        if not bad:
            lines.append("色の張り付き：問題なし" + (f"（多い場面でも {now:.1f}%）" if now >= 0.3 else ""))
        else:
            lines.append(f"色の張り付きの可能性：{tc(worst)} の場面で {now:.1f}%（色が濃すぎて、濃淡が平らになりそうな部分）。")
            by_tweak = active and g_now - g_base >= 0.5 and g_now >= COLOR_CLIP_WARN
            if by_tweak:
                self.cc_grown = True
                lines.append(f"色の補正（色相・彩度・色かぶり）で増えています（{tc(grown)} の場面：補正なしなら {g_base:.1f}% → 今 {g_now:.1f}%）。")
                rec = suggest_sat([self.raws[n] for n in self.stats if n in self.raws], o)
                if rec is not None and rec < sat - 0.001:
                    self.sat_rec = rec
                    self.b_sat.config(state="normal", text=f"彩度を {fmt_sat(rec)} にする")
                    lines.append(f"目安：彩度を {fmt_sat(rec)} くらいまで下げると、彩度による分はほぼ出ない見込みです。" if rec > 1.0 else
                                 "目安：彩度は 1.0（そのまま）にすると、彩度による分は出ません。")
                elif sat <= 1.0:
                    lines.append("色かぶり補正の分で増えています（明るい所の色が上限を超えています）。"
                                 "気になるときは、色かぶり補正の値を 0 に近づけてください。" if cast_active(o) else
                                 "色相を回した分で増えています（元から上限いっぱいの色がある場面です）。"
                                 "気になるときは、色相を 0 に近づけてください。")
            if now - (g_now - g_base if by_tweak else 0) >= COLOR_CLIP_WARN and abs(k - 1) >= 0.02:
                lines.append("明るさ補正でも色が濃くなっています（「入力 白」を下げた分・「入力 黒」を上げた分だけ濃くなります）。")
            elif not by_tweak:
                lines.append("元から色が上限に近い場面です。気になるときは、彩度を 1.0 より少し下げると減ります。")
        if bad:
            lines.append("※プレビュー用の画像から計算した目安です（実際の結果とは少し違うことがあります）。"
                         "元の絵で、すでに上限いっぱいの色は数えていません。")
        # スコープと同じ測り方（動画に入っている値のまま）でも見る：色の濃さと、色の範囲（RGB の 0〜255）を出る所
        ys = {n: s_ for n, s_ in self.stats.items() if s_.get("raw")}
        if ys and len(ys) == len(self.stats):
            deep = max(ys, key=lambda n: ys[n]["satmax"])
            wy = max(ys, key=lambda n: ys[n]["gout"] - ys[n]["gout_base"])
            y_now, y_base = ys[wy]["gout"], ys[wy]["gout_base"]
            most = max(s_["gout"] for s_ in ys.values())
            lines.append(f"動画の値のまま測ると（スコープと同じ）：色の濃さの平均 {np.mean([s_['sat0'] for s_ in ys.values()]):.1f} → "
                         f"{np.mean([s_['sat1'] for s_ in ys.values()]):.1f}（補正前 → 補正後）、いちばん濃い場面は {tc(deep)}（濃い所で {ys[deep]['satmax']:.0f}）。"
                         f"補正で色の範囲（赤・緑・青の 0〜255）を出る所は、多い場面で {most:.1f}%"
                         f"（元の絵でもう出ている所は、多い場面で {max(s_['gout_src'] for s_ in ys.values()):.1f}%）。")
            y_grown = sat > 1.0 and y_now - y_base >= 0.5 and y_now >= COLOR_CLIP_WARN
            if y_grown:
                rec2 = suggest_sat_yuv([yuv_area(self.yuvs[n]) for n in ys], o)
                if rec2 is not None and rec2 < sat - 0.001 and (self.sat_rec is None or rec2 < self.sat_rec - 0.001):
                    self.cc_grown = True
                    self.sat_rec = rec2
                    self.b_sat.config(state="normal", text=f"彩度を {fmt_sat(rec2)} にする")
                    lines.append(f"色の補正で、色の範囲を出る所が増えています（{tc(wy)} の場面：補正なしなら {y_base:.1f}% → 今 {y_now:.1f}%）。"
                                 + (f"目安：彩度を {fmt_sat(rec2)} くらいまで下げると、彩度による分はほぼ出ない見込みです。" if rec2 > 1.0 else
                                    "目安：彩度は 1.0（そのまま）にすると、彩度による分は出ません。"))
                    bad = True
        self.color_label.config(foreground=ui_color("bad") if bad else "", text=nb("\n".join(lines)))

    def apply_sat(self):
        if self.sat_rec is None:
            return
        v = self.app.vars
        kept = [fs for fs in (self.app.fsets.get(p, {}) for p in self.app.sel_paths()) if fs.get(INHERIT_KEY)]
        v["tweak"].set(True)
        v["sat"].set(fmt_sat(self.sat_rec))
        for fs in kept:                  # 彩度だけ直した。色相や色かぶりは引き継いだままなので、印は残す
            if tweak_active(fs) or cast_active(fs):
                fs[INHERIT_KEY] = True
        self.app.update_inherit_note()
        self.app.notify_assistant()
        self.app.status.config(text=f"彩度を {fmt_sat(self.sat_rec)} にしました")

    def reset_tweak(self):
        v = self.app.vars
        v["tweak"].set(False)
        v["hue"].set("0")
        v["sat"].set("1.0")
        v["cast"].set(False)
        v["cast_by"].set("0")
        v["cast_gm"].set("0")
        self.app.status.config(text="色の補正（色相・彩度・色かぶり）をなしに戻しました")

    def update_skin(self, o):
        means = []
        for n, xr, yr in self.skins():
            if n in self.raws:
                means.append(patch_mean(self.raws[n], xr, yr))
        total = len(self.skins())
        if not total:
            self.hue_rec = None
            self.b_hue.config(state="disabled")
            self.skin_label.config(foreground="", text=(
                "左の画像で、顔や手など肌の部分をクリックしてください（場面をまたいで何点でも）。\n"
                f"自然な肌色の目安は {SKIN_RANGE[0]:.0f}〜{SKIN_RANGE[1]:.0f}° です（0°＝赤、60°＝黄色）。"))
            return
        if not means:
            self.skin_label.config(text="（場面を読み込むと表示されます）")
            return
        before = skin_hue(means, dict(o, levels=False, tweak=False))
        now = skin_hue(means, o)
        h, v = suggest_hue(means, o)
        cur_h = int(float(o.get("hue", 0))) if o.get("tweak") else 0
        ok = SKIN_RANGE[0] <= now <= SKIN_RANGE[1]
        self.hue_warn = []
        grown = False
        text = (f"肌の見本 {len(means)} 点：元の色 {before:.0f}° → 今の設定 {now:.0f}°"
                f"（{'自然な肌色の範囲です' if ok else f'自然な肌色（{SKIN_RANGE[0]:.0f}〜{SKIN_RANGE[1]:.0f}°）から外れています'}）\n")
        if abs(h - cur_h) >= 3 and not ok:
            text += f"色相を {h:+d} にすると、{v:.0f}° になります。"
            self.hue_rec = h
            self.b_hue.config(state="normal", text=f"色相を {h:+d} にする")
            if len(means) < 2:
                self.hue_warn.append("肌の見本が1点だけです（その1点に、全体が引っぱられます）。")
            if abs(h) >= HUE_BIG:
                self.hue_warn.append(f"色相 {h:+d} は大きな値です。ほかの色（髪・服・背景）も一緒に変わります。")
                text += "\n※大きな値です。見本が本当に肌か（明るい所や服にかかっていないか）確かめてください。"
        else:
            grown = ok and self.cc_grown and tweak_active(o)
            text += ("肌の色は範囲に入っていますが、色の補正で色の張り付きが増えています（上の「色の濃さ」を見てください）。"
                     if grown else "今の色相のままで大丈夫です。")
            self.hue_rec = None
            self.b_hue.config(state="disabled", text="おすすめの色相にする")
        if len(means) < 2:
            text += "\n※1点だけだと当てにならないことがあります。別の場面の肌も足してください。"
        text += "\n※作品によって肌の塗りは違います。参考画像があれば、そちらに合わせるのが確実です。"
        self.skin_label.config(foreground=ui_color("bad") if (not ok or grown) else "", text=nb(text))

    # ----- 操作
    def on_tree_select(self):
        sel = self.tree.selection()
        if sel:
            n = int(sel[0])
            if n != self.cur:
                self.cur = n
                self.schedule_render()
                self.update_scope()

    def on_tree_click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        col = self.tree.identify_column(event.x)
        row = self.tree.identify_row(event.y)
        if not row or col not in ("#6", "#7"):
            return
        n = int(row)
        f = self.flags().setdefault(n, {})
        k = "b" if col == "#6" else "w"
        f[k] = not f.get(k)
        self.app.schedule_save()
        self.analyze_all()

    def add_current(self):
        self.app.add_mark()
        self.app.root.after(50, lambda: self.refresh())

    def forget_scene(self):
        if self.cur is None:
            return
        self.app.forget_mark(self.cur)
        self.refresh()

    def on_click(self, event):
        n = self.cur
        if n is None or n not in self.raws or not self.img_box:
            return
        x, y, w, h = self.img_box
        if not (x <= event.x < x + w and y <= event.y < y + h):
            return
        point = [n, round((event.x - x) / w, 4), round((event.y - y) / h, 4)]
        if self.pick.get() == "white":        # 登録するだけ。設定は変えない（提案を使うかどうかは、ボタンで選ぶ）
            self.whites().append(point)
            self.app.schedule_save()
            self.update_white(self.options())
            self.show_pick_section()
        else:
            self.skins().append(point)
            self.app.schedule_save()
            self.update_skin(self.options())
        self.schedule_render()

    def on_right_click(self, event):
        if not self.img_box or self.cur is None:
            return
        x, y, w, h = self.img_box
        white = self.pick.get() == "white"
        points = self.whites() if white else self.skins()
        best, bi = 18 ** 2, None
        for i, (n, xr, yr) in enumerate(points):
            if n != self.cur:
                continue
            d = (x + xr * w - event.x) ** 2 + (y + yr * h - event.y) ** 2
            if d <= best:
                best, bi = d, i
        if bi is not None:
            del points[bi]
            self.app.schedule_save()
            if white:
                self.update_white(self.options())
            else:
                self.update_skin(self.options())
            self.schedule_render()

    def clear_skins(self):
        if self.path() and self.app.skins.get(self.path()):
            if messagebox.askyesno(APP_TITLE, "この動画の肌の見本を全部消しますか？", parent=self.win):
                self.app.skins[self.path()] = []
                self.app.schedule_save()
                self.update_skin(self.options())
                self.schedule_render()

    def show_pick_section(self):
        """「白・グレーの見本」を選んだら、右の列のいちばん下（提案の欄）が見えるようにスクロールする"""
        try:
            if self.pick.get() == "white":
                self.win.update_idletasks()
                self.scol.fit()
                self.scol.canvas.yview_moveto(1.0)
        except tk.TclError:
            pass

    def clear_whites(self):
        if self.path() and self.app.whites.get(self.path()):
            if messagebox.askyesno(APP_TITLE, "この動画の白・グレーの見本を全部消しますか？", parent=self.win):
                self.app.whites[self.path()] = []
                self.app.schedule_save()
                self.update_white(self.options())
                self.schedule_render()

    def update_white(self, o):
        """色かぶり補正の値を提案する（表示するだけ。設定は変えない）。
        白・グレーの見本があればそこから、なければ、覚えた場面の白っぽい所を自動で探して判定する"""
        self.cast_rec = None
        self.cast_warn = []
        self.white_bad = {}
        self.auto_marks = {}
        self.b_cast.config(state="disabled", text="提案の値を使う")
        pts = self.whites()
        try:
            c = parse_color(o)
        except ValueError:
            return
        lines, bad, auto = [], False, not pts
        colors, values, waiting, reasons = [], [], 0, {}
        if auto:
            for n in sorted(self.raws):
                found = auto_white(self.raws[n], o)
                if found:
                    colors.append(found[0])
                    self.auto_marks[n] = found[1]
            if not self.raws:
                self.white_label.config(foreground="", text="（場面を読み込むと表示されます）")
                return
            lines.append(f"自動の判定：覚えた {len(self.raws)} 場面のうち、{len(colors)} 場面で白っぽい所が見つかりました"
                         "（画像の点線の四角）。" if colors else
                         f"自動の判定：覚えた {len(self.raws)} 場面に、白っぽい所（明るくて色の薄い所）が見つかりませんでした。")
            unit = "場面"
        else:
            for i, (n, xr, yr) in enumerate(pts):
                if n not in self.raws:
                    waiting += 1
                    continue
                color, reason = white_sample(self.raws[n], xr, yr, o)
                if reason:
                    self.white_bad[i] = reason
                    reasons[reason] = reasons.get(reason, 0) + 1
                else:
                    colors.append(color)
            if waiting and not colors and not reasons:
                self.white_label.config(foreground="", text="（場面を読み込むと表示されます）")
                return
            lines.append(f"白・グレーの見本 {len(pts)} 点：使える点 {len(colors)}"
                         + (f"・使えない点 {sum(reasons.values())}（" + "、".join(f"{k} {v}" for k, v in reasons.items()) + "）"
                            if reasons else ""))
            unit = "点"
        if not colors:
            if auto:
                lines.append("色かぶりがあるかどうかは、自動では分かりません。白い物が映っている場面を足すか、"
                             "「白・グレーの見本」で本当は白や灰色のはずの所をクリックしてください。")
            else:
                lines.append("計算に使える点がありません。白飛びしていない、明るめの白や灰色の所を選んでください。")
                bad = True
        else:
            values = [cast_value(col) for col in colors]
            by, gm = suggest_cast(colors)
            now_g = c.get("cast", (1.0, 1.0, 1.0))
            try:
                cur = (int(round(float(o.get("cast_by", 0)))), int(round(float(o.get("cast_gm", 0))))) if cast_active(o) else (0, 0)
            except (TypeError, ValueError):
                cur = (0, 0)
            uneven = cast_spread(values) > WHITE_SPREAD
            small = abs(by) <= CAST_SMALL and abs(gm) <= CAST_SMALL
            if auto and uneven:
                # 場面によって向きが違う＝全体にかかった色かぶりではない。提案は出さない
                each = "、".join(f"{fmt_signed(int(round(v[0])))}・{fmt_signed(int(round(v[1])))}" for v in values[:6])
                lines.append(f"場面によって、白っぽい所の色の向きがそろっていません（{each}）。"
                             "全体にかかった色かぶりではなく、塗りの色（照明や影の色）と考えられます。色かぶり補正はおすすめしません。")
                if cur != (0, 0):
                    lines.append(f"今は 青↔黄 {fmt_signed(cur[0])}・緑↔マゼンタ {fmt_signed(cur[1])} が入っています。"
                                 "合わないときは、上の「色の補正をなしに戻す」を押してください。")
                    bad = True
            elif auto and small:
                lines.append(f"色かぶりは見当たりません（白っぽい所のかたより：青↔黄 {fmt_signed(by)}・緑↔マゼンタ {fmt_signed(gm)} 相当）。"
                             "補正しなくて大丈夫です。")
                if cur != (0, 0):
                    lines.append(f"今は 青↔黄 {fmt_signed(cur[0])}・緑↔マゼンタ {fmt_signed(cur[1])} が入っています。")
            else:
                t_now, t_new = cast_tint(colors, now_g), cast_tint(colors, cast_gains(by, gm))
                head = "色かぶりがあるかもしれません。提案（参考）" if auto else ("提案（参考）" if uneven or len(colors) < 2 else "提案")
                lines.append(f"{head}：青↔黄 {fmt_signed(by)}・緑↔マゼンタ {fmt_signed(gm)}　（今：{fmt_signed(cur[0])}・{fmt_signed(cur[1])}）")
                lines.append(f"{'白っぽい所' if auto else '見本'}の色のかたより：今 {t_now:.1f}% → 提案の値で {t_new:.1f}%（0% が完全な無彩色）")
                if not auto and abs(by) <= 2 and abs(gm) <= 2:
                    lines.append("色かぶりは、ほとんどありません。補正しなくて大丈夫です。")
                if uneven:
                    lines.append("見本の色がそろっていません（点によって、色の向きが違います）。"
                                 "色かぶりではなく、塗りの色（照明や影の色）かもしれません。")
                    self.cast_warn.append("見本の色がそろっていません（色かぶりではなく、塗りの色かもしれません）。")
                    bad = True
                if len(colors) < 2:
                    lines.append(f"※1{unit}だけだと当てにならないことがあります。別の場面の白い所も足してください。")
                    self.cast_warn.append(f"もとにした所が1{unit}だけです（その1{unit}に、全体が引っぱられます）。")
                if abs(by) >= CAST_BIG or abs(gm) >= CAST_BIG:
                    lines.append("※大きな値です。もとにした所が本当に白・灰色か（色の付いた影や、色の付いた服ではないか）確かめてください。")
                    self.cast_warn.append(f"青↔黄 {fmt_signed(by)}・緑↔マゼンタ {fmt_signed(gm)} は大きな値です。画面全体の色が変わります。")
                if auto:
                    self.cast_warn.append("自動で見つけた所は、本当は白ではないことがあります（クリーム色の服や、色の付いた壁など）。")
                if (by, gm) == cur:
                    lines.append("今の値は、提案と同じです。" + ("ただし、色の補正で色の張り付きが増えています（上の「色の濃さ」を見てください）。"
                                                     if self.cc_grown else ""))
                    bad = bad or self.cc_grown
                else:                 # 提案を表示するだけ。使うかどうかは、ボタンで選ぶ
                    self.cast_rec = (by, gm)
                    self.b_cast.config(state="normal", text=f"提案の値を使う（{fmt_signed(by)}・{fmt_signed(gm)}）")
                lines.append("※作品によっては、白い物にわざと色が付けてあります。使う前に、比較画像で確かめてください。")
        if auto:
            lines.append("自分で選ぶときは、下の「クリックで登録するもの」を「白・グレーの見本」にして、白や灰色のはずの所をクリックしてください。")
        self.white_label.config(foreground=ui_color("bad") if bad else "", text=nb("\n".join(lines)))

    def apply_cast(self):
        if self.cast_rec is None:
            return
        by, gm = self.cast_rec
        if self.cast_warn and not messagebox.askyesno(
                APP_TITLE, "この提案は、当てにならないかもしれません。\n\n・" + "\n・".join(self.cast_warn)
                + f"\n\n色かぶり補正を 青↔黄 {fmt_signed(by)}・緑↔マゼンタ {fmt_signed(gm)} にしますか？\n"
                "（入れたあとで、比較画像で確かめてください。「色の補正をなしに戻す」で元に戻せます）",
                icon="warning", default="no", parent=self.win):
            return
        v = self.app.vars
        v["cast"].set(True)
        v["cast_by"].set(str(by))
        v["cast_gm"].set(str(gm))
        self.app.status.config(text=f"色かぶり補正を 青↔黄 {fmt_signed(by)}・緑↔マゼンタ {fmt_signed(gm)} にしました")

    def apply_rec(self):
        if not self.rec:
            return
        lo, hi = self.rec
        v = self.app.vars
        v["levels"].set(True)
        v["in_low"].set(str(lo))
        v["in_high"].set(str(hi))
        self.app.status.config(text=f"明るさ補正を 入力 黒 {lo}・入力 白 {hi} にしました")

    def apply_hue(self):
        if self.hue_rec is None:
            return
        if self.hue_warn and not messagebox.askyesno(
                APP_TITLE, "この提案は、当てにならないかもしれません。\n\n・" + "\n・".join(self.hue_warn)
                + f"\n\n色相を {self.hue_rec:+d} にしますか？\n"
                "（入れたあとで、比較画像で確かめてください。「色の補正をなしに戻す」で元に戻せます）",
                icon="warning", default="no", parent=self.win):
            return
        v = self.app.vars
        if not v["tweak"].get():
            v["sat"].set("1.0")
        v["tweak"].set(True)
        v["hue"].set(str(self.hue_rec))
        self.app.status.config(text=f"色相を {self.hue_rec:+d} にしました")

    # ----- 描画
    def schedule_render(self):
        if self._render_job:
            self.win.after_cancel(self._render_job)
        self._render_job = self.win.after(60, self.render)

    def render(self):
        self._render_job = None
        c = self.canvas
        if not c.winfo_exists():
            return
        c.delete("all")
        cw, ch = max(c.winfo_width(), 50), max(c.winfo_height(), 50)
        n = self.cur
        raw = self.raws.get(n) if n is not None else None
        info = self.app.cur_info()
        if n is not None:
            self.title_label.config(text=f"場面 {self.frames().index(n) + 1}/{len(self.frames())}　"
                                         f"フレーム {n}" + (f"（{fmt_tc(n, info['fps'])}）" if info else ""))
        else:
            self.title_label.config(text="")
        if raw is None:
            self.img_box = None
            msg = "読み込んでいます…" if n is not None else "覚えた場面がありません"
            c.create_text(cw // 2, ch // 2, text=msg, fill="#bbb")
            return
        o = self.options()
        aspect = display_aspect(raw.width, raw.height, o)
        if cw / ch > aspect:
            h = ch - 8
            w = int(h * aspect)
        else:
            w = cw - 8
            h = int(w / aspect)
        w, h = max(w, 10), max(h, 10)
        mode = self.mode.get()
        self.update_real_ui()
        real = self.real.get(n) if mode == "real" else None
        if mode == "real" and real is None:
            mode = "split"
            note_real = True
        else:
            note_real = False
        # 画像の計算（縮小・補正・色の印）は重いので、同じ条件のあいだは使い回す。
        # 境目のバーを動かしたときは、左右をつなぎ直すだけにして、バーと同時に線が動くようにする
        key = (n, id(raw), w, h, mode, bool(self.zebra.get()), id(real["img"]) if real else None,
               json.dumps(o, sort_keys=True, default=str))
        cache = getattr(self, "_img_cache", None)
        if cache is None or cache[0] != key:
            b = np.asarray(raw.resize((w, h), Image.BILINEAR))
            try:
                a = simulate(b, o)
            except ValueError:
                a = b
            if mode == "real":
                # 左＝プレビュー（このソフトの計算）、右＝実際の AviSynth の結果。色の印（斜線など）は付けない
                left, right = a, np.asarray(real["img"].resize((w, h), Image.BILINEAR))
            else:
                if self.zebra.get():
                    a = a.copy()
                    yv = video_luma(b)
                    il, g, ih, ol, oh = levels_params(o)
                    yy, xx = np.mgrid[0:h, 0:w]
                    stripe = ((xx + yy) // 4) % 2 == 0
                    a[(yv >= ih - 0.5) & stripe] = (235, 40, 40)
                    a[(yv <= il + 0.5) & stripe] = (40, 120, 255)
                    try:
                        a[color_clip_mask(b, o) & ((yy // 3) % 2 == 0)] = (255, 150, 0)
                    except ValueError:
                        pass
                left, right = b, a
            cache = self._img_cache = (key, left, right)
        _, left, right = cache
        if mode == "before":
            out = left
        elif mode == "after":
            out = right
        else:
            sx = int(w * self.split.get())
            out = np.concatenate([left[:, :sx], right[:, sx:]], axis=1)
        self.tkimg = ImageTk.PhotoImage(Image.fromarray(np.ascontiguousarray(out)))
        x0, y0 = (cw - w) // 2, (ch - h) // 2
        self.img_box = (x0, y0, w, h)
        c.create_image(x0, y0, anchor="nw", image=self.tkimg)
        if mode in ("split", "real"):
            sx = x0 + int(w * self.split.get())
            c.create_line(sx, y0, sx, y0 + h, fill="#ffffff", width=2)
            c.create_text(x0 + 8, y0 + 8, anchor="nw", text="プレビュー（補正後）" if mode == "real" else "補正前", fill="#fff")
            c.create_text(x0 + w - 8, y0 + 8, anchor="ne", text="実際（AviSynth）" if mode == "real" else "補正後", fill="#fff")
        if note_real:
            c.create_text(x0 + w // 2, y0 + h - 14, fill="#ffd24d",
                          text="この場面は、まだ実際の AviSynth で確かめていません（下のボタンを押してください）")
        ay0, ay1, ax0, ax1 = judge_area(h, w)
        c.create_rectangle(x0 + ax0, y0 + ay0, x0 + ax1, y0 + ay1, outline="#ffd24d", dash=(4, 4))
        k = 0
        for sn, xr, yr in self.skins():
            k += 1
            if sn != n:
                continue
            px, py = x0 + xr * w, y0 + yr * h
            c.create_oval(px - 7, py - 7, px + 7, py + 7, outline="#ffffff", width=2)
            c.create_oval(px - 8, py - 8, px + 8, py + 8, outline="#000000", width=1)
            c.create_text(px + 11, py - 11, text=str(k), fill="#ffffff", anchor="sw")
        for i, (sn, xr, yr) in enumerate(self.whites()):      # 白・グレーの見本は四角。使えない点は × を付ける
            if sn != n:
                continue
            px, py = x0 + xr * w, y0 + yr * h
            bad = i in self.white_bad
            col = "#ff9d9d" if bad else "#ffffff"
            c.create_rectangle(px - 7, py - 7, px + 7, py + 7, outline=col, width=2)
            c.create_rectangle(px - 8, py - 8, px + 8, py + 8, outline="#000000", width=1)
            if bad:
                c.create_line(px - 6, py - 6, px + 6, py + 6, fill=col, width=2)
                c.create_line(px - 6, py + 6, px + 6, py - 6, fill=col, width=2)
            c.create_text(px + 11, py - 11, text=f"白{i + 1}", fill=col, anchor="sw")
        for xr, yr in self.auto_marks.get(n, []):             # 自動で見つけた白っぽい所（点線の四角）
            px, py = x0 + xr * w, y0 + yr * h
            c.create_rectangle(px - 8, py - 8, px + 8, py + 8, outline="#000000", width=1)
            c.create_rectangle(px - 7, py - 7, px + 7, py + 7, outline="#ffffff", width=1, dash=(3, 2))
            c.create_text(px + 11, py - 11, text="自動", fill="#ffffff", anchor="sw")

    def close(self):
        self.stop_scan()
        self.stop_real()
        self.app.assistant = None
        self.win.destroy()


# ---------------------------------------------------------------- GUI
class ScrollColumn:
    """縦にスクロールできる列。中身が収まるときはスクロールバーを出さない。
    fill_width=True なら幅は枠いっぱい、False なら中身の幅に合わせる"""

    def __init__(self, parent, bg, fill_width):
        self.fill_width = fill_width
        self.outer = ttk.Frame(parent)
        self.canvas = tk.Canvas(self.outer, highlightthickness=0, borderwidth=0, background=bg)
        self.vsb = ttk.Scrollbar(self.outer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb_shown = False
        self.inner = ttk.Frame(self.canvas)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.fit())
        self.inner.bind("<Configure>", lambda e: self.fit())
        self._need = None
        self.canvas.after(300, self._watch)

    def _watch(self):
        """中身が増えたり減ったりしたら、スクロールの範囲を直す
        （中の枠は、こちらで高さを決めているので、中身が変わっても知らせが来ない）"""
        try:
            need = (self.inner.winfo_reqheight(), self.inner.winfo_reqwidth())
            if need != self._need:
                self.fit()
            self.canvas.after(300, self._watch)
        except tk.TclError:          # 窓を閉じた
            pass

    def fit(self):
        try:
            c = self.canvas
            need_h, need_w = self.inner.winfo_reqheight(), self.inner.winfo_reqwidth()
            self._need = (need_h, need_w)
            if not self.fill_width and int(c.cget("width")) != need_w:
                c.configure(width=need_w)
            w, h = c.winfo_width(), c.winfo_height()
            w = max(w if self.fill_width else need_w, 1)
            c.itemconfigure(self.win, width=w, height=max(h, need_h))
            c.configure(scrollregion=(0, 0, w, max(h, need_h)))
            want = need_h > h > 1
            if want != self.vsb_shown:
                self.vsb_shown = want
                if want:
                    self.vsb.pack(side="right", fill="y", before=c)
                else:
                    self.vsb.pack_forget()
                    c.yview_moveto(0)
        except tk.TclError:
            pass

    def owns(self, widget):
        return str(widget).startswith(str(self.canvas))

    def scroll(self, delta):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if delta > 0 else 1, "units")


# ---- ならした結果の検査（v1.65.0。見るだけ。ならした動画・範囲・設定は変えない）
# ならす前と後を全部のフィールドで比べて、直しが作ってしまったものを探す：
#   縁 ＝ 絵の無い黒い縁（上下の行・左右の列）の明るさが変わった
#   帯 ＝ 直した量が、上下の行の並びから外れている（横の帯）。元にその帯が無い所だけ
#   段 ＝ 元は前後のフィールドと同じ明るさなのに、ならした後だけ外れている
#   小さい所 ＝ 画面のほとんどは変わっていないのに、小さな所（月・灯り・字 など）だけが大きく変わっている（v1.66.1）
#   傾き ＝ 元は平らな色の面（縦に並ぶマスが同じ明るさ）なのに、後だけ、上と下で明るさが違う（v1.66.2）
# どれも目安（絵が大きく動く所・場面の切りかわりの近くは、調べない）。
FLICK_C_EDGE = 4.0          # 縁：これより大きく変わっていたら「要確認」
FLICK_C_BAND = 4.0          # 帯：これより大きく外れていたら
FLICK_C_BANDD = 2.0         # 帯と見るには、直した量そのものも、上下の並びからこれより外れていること
FLICK_C_STEP = 3.0          # 段：これより大きく外れていたら
FLICK_C_MORE = 1.5          # 帯・段：元の外れ方より、これだけ大きいときだけ数える
FLICK_C_BUSY = 12.0         # 元がこれより大きく動いている所（切りかわり・光）は、調べない
FLICK_C_STRIP = 8           # 行を、この数ずつまとめて見る
FLICK_C_SIDE = 16           # 左右の縁として見る列の数
FLICK_C_BLACK = 24          # 縁と見るのは、範囲の中でずっとこれ以下の行・列（絵の端のにじみ[26〜]は、絵として扱う）
FLICK_C_SHOW = 8            # 確認シートに出すコマの数
FLICK_C_CELL = 16           # 小さい所：横は、この画素数ずつのマスにして見る（縦は FLICK_C_STRIP 行ずつ）
FLICK_C_SPOT = 6.0          # 小さい所：ほかのマスより、これより大きく変わっているマスがあったら
FLICK_C_FEW = 0.03          # 小さい所：そういうマスが、画面のこの割合まで（これより多ければ、小さい所ではない）
FLICK_C_SPOT1 = 9.0         # 小さい所：マスが 1つだけのときは、これより大きいときだけ数える
FLICK_C_CUT = 0.4           # 場面の切りかわり：同じ側の前のフィールドから 12 より大きく変わったマスが、この割合より多い
FLICK_C_TILT = 4.0          # 傾き：元は平らな色の面（縦に並ぶマス）の中で、後だけ、明るさの差がこれより大きくなっていたら（v1.66.2）
FLICK_C_TILTN = 4           # 傾き：縦にこの数のマス（FLICK_C_STRIP 行ずつ）が続く面で見る
FLICK_C_FLAT = 3.0          # 傾き：平らな面と見るのは、マスの中のばらつき・マスどうしの差が、これ以下のとき


def _check_med(x, k, axis):
    """前後 k 個のまん中の値（端は、端の値をくり返す）"""
    pad = [(0, 0)] * x.ndim
    pad[axis] = (k // 2, k // 2)
    p = np.pad(x, pad, mode="edge")
    n = x.shape[axis]
    return np.median(np.stack([np.take(p, range(i, i + n), axis=axis) for i in range(k)]), axis=0)


def flick_check(ffmpeg, path, s, e, fix, w, h, fps, stop=None):
    """ならした範囲 s〜e を、元（path）と ならした動画（fix）で全部のフィールドを比べる。
    戻り値：dict（frames ＝ [(コマ番号, 点数, 理由, 前の明るさ, 後の明るさ)] を点数の高い順、bad ＝ 要確認のコマの数 ほか）。
    点数は 1 以上で「要確認」"""
    n, fh, st, sd = e - s + 1, h // 2, FLICK_C_STRIP, FLICK_C_SIDE
    ns = fh // st
    rmax, rdo, mo, mf, cmax, cdo, co, cf, cs = [], [], [], [], [], [], [], [], []
    cw = FLICK_C_CELL
    nc = (w - 2 * sd) // cw
    a, b = _flick_frames(ffmpeg, path, s, n, w, h, fps), _flick_frames(ffmpeg, fix, 0, n, w, h, fps)
    try:
        for bo, bf in zip(a, b):
            if stop and stop():
                raise InterruptedError
            yo = np.frombuffer(bo, np.uint8, w * h).reshape(h, w)
            yf = np.frombuffer(bf, np.uint8, w * h).reshape(h, w)
            for k in (0, 1):
                o, f = yo[k::2], yf[k::2]
                d = f.astype(np.int16) - o
                rmax.append(o.max(1))
                rdo.append(d.mean(1, dtype=np.float32))
                mo.append(o[:ns * st, sd:w - sd].reshape(ns, st, -1).mean((1, 2), dtype=np.float32))
                mf.append(f[:ns * st, sd:w - sd].reshape(ns, st, -1).mean((1, 2), dtype=np.float32))
                side = np.concatenate([o[:ns * st, :sd], o[:ns * st, w - sd:]], 1).reshape(ns, st, 2 * sd)
                cmax.append(side.max((0, 1)))
                cdo.append(np.concatenate([d[:ns * st, :sd], d[:ns * st, w - sd:]], 1).reshape(ns, st, 2 * sd).mean(1, dtype=np.float32))
                co.append(o[:ns * st, sd:sd + nc * cw].reshape(ns, st, nc, cw).mean((1, 3), dtype=np.float32))
                cs.append(o[:ns * st, sd:sd + nc * cw].reshape(ns, st, nc, cw).std((1, 3), dtype=np.float32))
                cf.append(f[:ns * st, sd:sd + nc * cw].reshape(ns, st, nc, cw).mean((1, 3), dtype=np.float32))
    finally:
        a.close()
        b.close()
    m = len(mo)
    if m < 2 or m % 2:
        raise RuntimeError("ならした動画を読めませんでした")
    rmax, rdo, mo, mf = np.array(rmax), np.array(rdo), np.array(mo), np.array(mf)
    cmax, cdo, co, cf, cs = np.array(cmax), np.array(cdo), np.array(co), np.array(cf), np.array(cs)
    edge, band, step, spot, skip = np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m), np.zeros(m, bool)
    cut = np.zeros(m, bool)                                      # 場面の切りかわり（このフィールドから、次の場面）
    cut[2:] = (np.abs(co[2:] - co[:-2]) > 12.0).mean((1, 2)) > FLICK_C_CUT
    cut[3:] &= ~cut[2:-1]                                        # 上の側で切りかわったら、すぐ次の下の側は数えない
    for k in (0, 1):
        sl = slice(k, m, 2)
        rows = rmax[sl].max(0) <= FLICK_C_BLACK                  # どのフィールドでも真っ黒な行
        cols = cmax[sl].max(0) <= FLICK_C_BLACK                  # どのフィールドでも真っ黒な列（左右の端の sd 列ずつの中で）
        er = np.abs(rdo[sl][:, rows]).max(1) if rows.any() else np.zeros(m // 2)
        ec = np.abs(cdo[sl][:, :, cols]).max((1, 2)) if cols.any() else np.zeros(m // 2)
        edge[sl] = np.maximum(er, ec)
        o, f = mo[sl], mf[sl]
        eo, ef = o - _check_med(o, 7, 0), f - _check_med(f, 7, 0)           # 同じ側の前後 3 フィールドのまん中からの外れ
        quiet = np.abs(eo) <= FLICK_C_BUSY
        bo, bf = np.abs(eo - _check_med(eo, 9, 1)), np.abs(ef - _check_med(ef, 9, 1))
        dd = f - o
        bd = np.abs(dd - _check_med(dd, 9, 1))                  # 直した量そのものの、上下の並びからの外れ
        moved = np.abs(dd) > FLICK_C_MORE                       # 直しが実際に変えた所だけを数える（変えていない所は、前後が変わっただけ）
        hit = quiet & moved & (((bf > FLICK_C_BAND) & (bf > bo + FLICK_C_MORE) & (bd > FLICK_C_BANDD)) | ((bd > FLICK_C_BAND) & (bo < 1.0)))
        # bd も見る：直しが帯を作ったなら、直した量が上下の並びから外れている。外れていなければ、絵の中の動き（人物が通る など）
        hit[:, [0, -2, -1]] = False                             # いちばん上と、下の 2つのまとまりは見ない（縁の行・いちばん下の乱れた行が混ざる）
        band[sl] = np.where(hit, np.maximum(bf, bd), 0.0).max(1)
        go, gf = eo.mean(1), ef.mean(1)
        ok = ((np.abs(go) <= FLICK_C_BUSY) & (np.abs(gf) > FLICK_C_STEP) & (np.abs(gf) > np.abs(go) + FLICK_C_MORE)
              & (np.abs(dd.mean(1)) > FLICK_C_MORE))
        step[sl] = np.where(ok, np.abs(gf), 0.0)
        skip[sl] = (np.abs(go) > FLICK_C_BUSY) | ((~quiet).mean(1) > 0.5)       # 帯・段を調べなかったフィールド（切りかわりの近く・光 など）
    # 段：元にも同じ所に同じ向きの段差があるなら、直しが作った段ではない（階段のように明るくなる絵 など。v1.66.1）
    ao, af = mo.mean(1), mf.mean(1)

    def same_jump(i):                                            # フィールド i−1 → i の変わり方が、元と後で同じ向き・元が後の半分以上
        if i <= 0 or i >= m:
            return False
        jo, jf = float(ao[i] - ao[i - 1]), float(af[i] - af[i - 1])
        return abs(jf) < FLICK_C_MORE or (jo * jf > 0 and abs(jo) >= 0.5 * abs(jf))
    idx = np.nonzero(step > 0)[0]
    for run in (np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1) if len(idx) else []):
        if same_jump(int(run[0])) and same_jump(int(run[-1]) + 1):
            step[run] = 0.0
    # 小さい所：画面のほとんどは変わっていないのに、少しのマスだけが大きく変わっているフィールド（月・灯り・字 などが、暗く・明るくなった）
    dd = cf - co
    calm = np.median(np.abs(dd), (1, 2)) < FLICK_C_MORE          # 画面のほとんどは、変わっていない
    dev = np.abs(dd - np.median(dd, (1, 2), keepdims=True))
    hit = dev > FLICK_C_SPOT
    cnt, top = hit.sum((1, 2)), np.where(hit, dev, 0.0).max((1, 2))
    spot = np.where(calm & ((cnt >= 2) | (top >= FLICK_C_SPOT1)) & (cnt <= FLICK_C_FEW * hit[0].size), top, 0.0)
    # 傾き：元は平らな色の面（縦に並ぶマスが、どれも同じ明るさ）なのに、後だけ、上と下で明るさが違う（v1.66.2）
    tilt = np.zeros(m)
    tn = FLICK_C_TILTN
    if ns - 3 >= tn:
        win = np.lib.stride_tricks.sliding_window_view
        wo, wf = win(co[:, 1:-2], tn, axis=1), win(cf[:, 1:-2], tn, axis=1)          # いちばん上と、下の 2つのまとまりは見ない
        ro, rf = wo.max(-1) - wo.min(-1), wf.max(-1) - wf.min(-1)
        flat = (win(cs[:, 1:-2], tn, axis=1).max(-1) <= FLICK_C_FLAT) & (ro <= FLICK_C_FLAT) & (wo.min(-1) > FLICK_C_BLACK)
        tilt = np.where(flat, rf - ro, 0.0).max((1, 2))
    before, after = mo.mean(1), mf.mean(1)
    chg = np.abs(cf - co).mean((1, 2))                           # 前後の差の大きさ（マスの平均）
    frames, detail, change = [], {}, {}
    for i in range(m // 2):
        ev, bv, sv = edge[2 * i:2 * i + 2].max(), band[2 * i:2 * i + 2].max(), step[2 * i:2 * i + 2].max()
        pv, tv = spot[2 * i:2 * i + 2].max(), tilt[2 * i:2 * i + 2].max()
        detail[s + i] = (float(ev), float(bv), float(sv), float(pv), float(tv))
        change[s + i] = float(chg[2 * i:2 * i + 2].max())
        score = max(ev / FLICK_C_EDGE, bv / FLICK_C_BAND, sv / FLICK_C_STEP, pv / FLICK_C_SPOT, tv / FLICK_C_TILT)
        why = []
        if ev >= FLICK_C_EDGE:
            why.append(f"黒い縁が変わっている（{ev:.0f}）")
        if bv >= FLICK_C_BAND:
            why.append(f"横の帯（{bv:.1f}）")
        if sv >= FLICK_C_STEP:
            why.append(f"後だけの段差（{sv:.1f}）")
        if pv >= FLICK_C_SPOT:
            why.append(f"小さい所だけが変わっている（{pv:.0f}）")
        if tv >= FLICK_C_TILT:
            why.append(f"平らな色の中に、縦の明るさの差（{tv:.1f}）")
        frames.append((s + i, float(score), "・".join(why), float(before[2 * i:2 * i + 2].mean()), float(after[2 * i:2 * i + 2].mean())))
    frames.sort(key=lambda t: (-t[1], t[0]))
    skipped = sorted({s + int(i) // 2 for i in np.nonzero(skip)[0]})
    heads = sorted({s + int(i) // 2 for i in np.nonzero(cut)[0]})
    return {"frames": frames, "detail": detail, "bad": sum(1 for t in frames if t[1] >= 1.0), "n": m // 2,
            "edge": float(edge.max()), "band": float(band.max()), "step": float(step.max()), "spot": float(spot.max()),
            "tilt": float(tilt.max()),
            "skipped": skipped, "heads": heads, "change": change}


def _frame_runs(nums, limit=8):
    """コマ番号の並びを「#a〜#b・#c」の形にする（長いときは、頭 limit 個まで）"""
    runs = []
    for n in nums:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    out = "・".join(f"#{a}" if a == b else f"#{a}〜#{b}" for a, b in runs[:limit])
    return out + (f" ほか {len(runs) - limit} か所" if len(runs) > limit else "")


def flick_check_skipped(res):
    """検査の結果から、帯・段を調べなかったコマの 1行（無ければ空）"""
    sk = res.get("skipped") or []
    if not sk:
        return ""
    return f"帯・段を調べなかったコマ：{len(sk)} コマ（{_frame_runs(sk)}。元の絵が大きく動く所・切りかわりの近く。縁と小さい所は調べています）"


def flick_check_text(res, fps, limit=12):
    """検査の結果を、文にする"""
    sk = flick_check_skipped(res)
    if not res["bad"]:
        return (f"問題なし（{res['n']} コマを調べました。縁 {res['edge']:.1f}・帯 {res['band']:.1f}・段 {res['step']:.1f}・小さい所 {res.get('spot', 0.0):.1f}・傾き {res.get('tilt', 0.0):.1f}）"
                + (f"\n  {sk}" if sk else ""))
    lines = [f"要確認：{res['bad']} コマ（{res['n']} コマのうち。目安です）"]
    for n, sc, why, b, a in res["frames"][:limit]:
        if sc < 1.0:
            break
        lines.append(f"  #{n}（{fmt_tc(n, fps)}）：{why}・明るさ {b:.1f} → {a:.1f}")
    if res["bad"] > limit:
        lines.append(f"  …ほか {res['bad'] - limit} コマ")
    if sk:
        lines.append("  " + sk)
    return "\n".join(lines)


def flick_check_frame(res, n, fps):
    """検査の結果から、コマ n の 1行（要確認でなくても、数字を出す）"""
    t = next((x for x in res["frames"] if x[0] == n), None)
    if t is None:
        return f"コマ #{n}：この範囲の検査に入っていません。"
    d = (res.get("detail") or {}).get(n)
    num = f"縁 {d[0]:.1f}・帯 {d[1]:.1f}・段 {d[2]:.1f}・" + (f"小さい所 {d[3]:.1f}・" if len(d) > 3 else "") + (f"傾き {d[4]:.1f}・" if len(d) > 4 else "") if d else ""
    if n in (res.get("skipped") or []):
        num += "帯と段は調べていません（元の絵が大きく動く所）・"
    rank = 1 + sum(1 for x in res["frames"] if x[1] > t[1])
    verdict = f"要確認（{t[2]}。悪い順で {rank} 番目）" if t[1] >= 1.0 else "問題なし"
    return (f"指定のコマ #{n}（{fmt_tc(n, fps)}）：{verdict}・{num}点数 {t[1]:.2f}（1 以上で要確認。"
            f"しきい：縁 {FLICK_C_EDGE:.0f}・帯 {FLICK_C_BAND:.0f}・段 {FLICK_C_STEP:.0f}・小さい所 {FLICK_C_SPOT:.0f}・傾き {FLICK_C_TILT:.0f}）・明るさ {t[3]:.1f} → {t[4]:.1f}")


def _sheet_rgb(buf, w, h):
    """取り出した 1コマ（yuv422p）を、見るための絵（RGB）にする"""
    a = np.frombuffer(buf, np.uint8)
    y = Image.fromarray(a[:w * h].reshape(h, w))
    u = Image.fromarray(a[w * h:w * h + w * h // 2].reshape(h, w // 2)).resize((w, h), Image.BILINEAR)
    v = Image.fromarray(a[w * h + w * h // 2:].reshape(h, w // 2)).resize((w, h), Image.BILINEAR)
    return Image.merge("YCbCr", (y, u, v)).convert("RGB")


def _sheet_jpeg(img, limit=700000):
    """絵を JPEG にする（AI に渡す用。大きすぎるときは、画質と大きさを下げる）"""
    for q, k in ((85, 1.0), (75, 1.0), (70, 0.8), (60, 0.65)):
        im = img if k == 1.0 else img.resize((int(img.width * k), int(img.height * k)), Image.BILINEAR)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q)
        if buf.tell() <= limit:
            break
    return buf.getvalue()


def flick_sheet_picks(res, show=None):
    """確認シートに出すコマを選ぶ：要確認（点数の悪い順）→ 場面の頭（2 つまで。必ず入れる）→ 前後の差が大きい順（となりのコマは続けて選ばない）。
    戻り値：(frames の並び, {コマ番号: 選んだ理由})"""
    show = show or FLICK_C_SHOW
    by = {t[0]: t for t in res["frames"]}
    change = res.get("change") or {}
    heads = []
    for n in (res.get("heads") or []):                           # 近くに続く切りかわり（絵が重なって変わる所 など）は、ひとまとめ
        if n in by and (not heads or n - heads[-1][-1] > 12):
            heads.append([n])
        elif n in by:
            heads[-1].append(n)
    heads = [max(g, key=lambda n: (change.get(n, 0.0), -n)) for g in heads]              # まとまりの中で、前後の差がいちばん大きいコマ
    heads = sorted(sorted(heads, key=lambda n: (-change.get(n, 0.0), n))[:2])               # 2 つまで（前後の差が大きい所から）
    out, note = [], {}
    for t in res["frames"]:
        if t[1] >= 1.0 and len(out) < show - len([n for n in heads if n not in [x[0] for x in out]]):
            out.append(t)
    for n in heads:
        if n not in [x[0] for x in out] and len(out) < show:
            out.append(by[n])
        note[n] = "場面の頭"
    for n in sorted(change, key=lambda k: (-change[k], k)):
        if len(out) >= show or change[n] < 0.5:
            break
        if all(abs(n - x[0]) > 1 for x in out):
            out.append(by[n])
            note[n] = f"前後の差が大きい（平均 {change[n]:.1f}）"
    if not out:
        out = res["frames"][:show]
    return out, note


def flick_sheet(ffmpeg, path, s, e, fix, w, h, fps, res, fpsv, title=""):
    """確認シート：8 コマまで。要確認のコマ（点数の悪い順）→ 場面の頭 → 前後の差が大きい順（v1.66.1。前は、点数が全部 0 だと範囲の頭の 8 コマが並ぶだけだった）。
    1コマにつき、ならす前・ならした後・差を強調した絵・縁の拡大"""
    from PIL import ImageDraw
    picks, note = flick_sheet_picks(res)
    want, got, n = {t[0] for t in picks}, {}, e - s + 1
    a, b = _flick_frames(ffmpeg, path, s, n, w, h, fps), _flick_frames(ffmpeg, fix, 0, n, w, h, fps)
    try:
        for i, (bo, bf) in enumerate(zip(a, b)):
            if s + i in want:
                got[s + i] = (bo, bf)
                if len(got) == len(want):
                    break
    finally:
        a.close()
        b.close()
    picks = [t for t in picks if t[0] in got]
    sk = flick_check_skipped(res)
    pw, ph, ew, gap, top, rowh = 352, 264, 232, 8, 58 + (20 if sk else 0), 264 + 30
    W, H = 3 * pw + ew + 5 * gap, top + rowh * max(1, len(picks)) + 6
    sheet = Image.new("RGB", (W, H), (28, 30, 34))
    d = ImageDraw.Draw(sheet)
    f1, f2 = _load_font(16)[0], _load_font(13)[0]
    d.text((gap, 6), f"確認シート：{title} #{s} 〜 #{e}（要確認 {res['bad']} コマ／{res['n']} コマ。要確認 → 場面の頭 → 前後の差が大きい順）", fill=(240, 240, 240), font=f1)
    heads = ("ならす前", "ならした後", "", "縁の拡大（上の端・左の端。前／後）")
    for k, t in enumerate(heads):
        x = gap + k * (pw + gap)
        d.text((x, top - 24), t if k != 2 else "差を強調した絵（灰 ＝ 同じ・白 ＝ 明るく・黒 ＝ 暗く）", fill=(170, 176, 186), font=f2)
    if sk:
        d.text((gap, 30), sk, fill=(200, 190, 150), font=f2)
    for r, (n0, sc, why, bm, am) in enumerate(picks):
        y0 = top + r * rowh
        bo, bf = got[n0]
        yo = np.frombuffer(bo, np.uint8, w * h).reshape(h, w)
        yf = np.frombuffer(bf, np.uint8, w * h).reshape(h, w)
        sheet.paste(_sheet_rgb(bo, w, h).resize((pw, ph), Image.BILINEAR), (gap, y0))
        sheet.paste(_sheet_rgb(bf, w, h).resize((pw, ph), Image.BILINEAR), (gap + pw + gap, y0))
        dv = yf.astype(np.int16) - yo
        mul = max(1.0, min(6.0, 110.0 / max(1.0, float(np.percentile(np.abs(dv), 99.5)))))      # 大きく直したコマは、白黒に振り切れないよう倍率を下げる
        diff = np.clip(128 + dv * mul, 0, 255).astype(np.uint8)
        sheet.paste(Image.fromarray(diff).resize((pw, ph), Image.BILINEAR).convert("RGB"), (gap + 2 * (pw + gap), y0))
        ex = gap + 3 * (pw + gap)
        for k, yy in enumerate((yo, yf)):          # 上の端（12 行を 4 倍）・左の端（16 列を 6 倍）
            sheet.paste(Image.fromarray(yy[:12]).resize((ew, 44), Image.NEAREST).convert("RGB"), (ex, y0 + k * 48))
            sheet.paste(Image.fromarray(yy[:, :16]).resize((96, ph - 104), Image.NEAREST).convert("RGB"), (ex + k * 104, y0 + 104))
        d.text((ex + 210, y0 + 110), "前 後", fill=(170, 176, 186), font=f2, anchor="ra")
        bad = sc >= 1.0
        d.text((gap, y0 + ph + 5), f"#{n0}（{fmt_tc(n0, fpsv)}）　明るさ {bm:.1f} → {am:.1f}　差の絵は {mul:.1f} 倍　"
                                   + (f"要確認：{why}" if bad else "問題は見つかっていません") + (f"　［{note[n0]}］" if note.get(n0) else ""),
               fill=(255, 190, 120) if bad else (150, 210, 160), font=f2)
    return sheet


def flick_cand_sheet(ffmpeg, path, n, nframes, w, h, fps, fpsv, title=""):
    """候補の確認シート：直前・頭・+1・+3・+8・+15 コマの絵と、フィールドごとの明るさの折れ線。
    フェード・重ね合わせ・点滅と、本当の揺れを見分けるため（見るだけ）"""
    from PIL import ImageDraw
    offs = [k for k in (-1, 0, 1, 3, 8, 15) if 0 <= n + k < nframes]
    a0, a1 = max(0, n - 20), min(nframes - 1, n + 40)
    imgs, means = {}, []
    for i, buf in enumerate(_flick_frames(ffmpeg, path, a0, a1 - a0 + 1, w, h, fps)):
        y = np.frombuffer(buf, np.uint8, w * h).reshape(h, w)
        means += [float(y[0::2, 16:w - 16].mean()), float(y[1::2, 16:w - 16].mean())]
        if a0 + i - n in offs:
            imgs[a0 + i - n] = _sheet_rgb(buf, w, h)
    if not means:
        raise RuntimeError("コマを取り出せませんでした")
    pw, ph, gap, gh = 236, 177, 8, 230
    W, H = 6 * pw + 7 * gap, 40 + ph + 26 + gh + 34
    sheet = Image.new("RGB", (W, H), (28, 30, 34))
    d = ImageDraw.Draw(sheet)
    f1, f2 = _load_font(16)[0], _load_font(13)[0]
    d.text((gap, 8), f"候補の確認シート：{title} #{n}（{fmt_tc(n, fpsv)}）の前後", fill=(240, 240, 240), font=f1)
    names = {-1: "直前", 0: "頭", 1: "+1", 3: "+3", 8: "+8", 15: "+15"}
    for k, off in enumerate((-1, 0, 1, 3, 8, 15)):
        x = gap + k * (pw + gap)
        if off in imgs:
            sheet.paste(imgs[off].resize((pw, ph), Image.BILINEAR), (x, 40))
            j = 2 * (n + off - a0)
            d.text((x, 40 + ph + 4), f"{names[off]}　#{n + off}　明るさ {means[j]:.1f}／{means[j + 1]:.1f}", fill=(200, 205, 214), font=f2)
    gx0, gy0, gw = gap + 44, 40 + ph + 30, W - 2 * gap - 50
    lo, hi = min(means) - 3.0, max(means) + 3.0
    d.rectangle((gx0, gy0, gx0 + gw, gy0 + gh), fill=(16, 18, 22), outline=(70, 74, 84))
    px = lambda j: gx0 + gw * j / max(1, len(means) - 1)
    py = lambda v: gy0 + gh - gh * (v - lo) / (hi - lo)
    for v in (lo + 3.0, (lo + hi) / 2, hi - 3.0):
        d.line((gx0, py(v), gx0 + gw, py(v)), fill=(44, 48, 56))
        d.text((gx0 - 6, py(v)), f"{v:.0f}", fill=(150, 156, 166), font=f2, anchor="rm")
    for off in imgs:
        x = px(2 * (n + off - a0))
        d.line((x, gy0, x, gy0 + gh), fill=(120, 110, 50) if off else (230, 200, 70))
        d.text((x + 3, gy0 + 3), names[off], fill=(230, 200, 70), font=f2)
    d.line([(px(j), py(v)) for j, v in enumerate(means)], fill=(110, 200, 255), width=2)
    d.text((gx0, gy0 + gh + 8), f"フィールドごとの画面全体の明るさ（#{a0} 〜 #{a1}。値のまま）。黄色の線 ＝ 上の絵の位置。"
                                "行って戻るのが揺れ・片方へ進むだけならフェード、という目安です。", fill=(170, 176, 186), font=f2)
    return sheet


class SheetWindow:
    """確認シート（1枚の絵）を見る窓。見るだけ"""
    def __init__(self, app, img, title, name):
        self.app, self.img, self.name = app, img, name
        self.win = w = tk.Toplevel(app.root)
        w.title(title)
        w.transient(app.root)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        k = min(1.0, (sw - 80) / img.width)
        self.show = img if k >= 1.0 else img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
        foot = ttk.Frame(w, padding=(10, 6))
        foot.pack(side="bottom", fill="x")
        ttk.Button(foot, text="絵を保存…", command=self.save).pack(side="left")
        ttk.Button(foot, text="絵をコピー", command=self.copy).pack(side="left", padx=6)
        ttk.Button(foot, text="閉じる", command=w.destroy).pack(side="right")
        ttk.Label(foot, text="見るだけです（ならした動画・範囲・設定は変わりません）。検査は目安です。", foreground=ui_color("muted")).pack(side="left", padx=8)
        box = ttk.Frame(w)
        box.pack(fill="both", expand=True)
        vh = min(self.show.height, sh - 170)
        self.canvas = c = tk.Canvas(box, width=self.show.width, height=vh, highlightthickness=0, bg="#1c1e22",
                                    scrollregion=(0, 0, self.show.width, self.show.height))
        sb = ttk.Scrollbar(box, orient="vertical", command=c.yview)
        c.configure(yscrollcommand=sb.set)
        c.pack(side="left", fill="both", expand=True)
        if self.show.height > vh:
            sb.pack(side="left", fill="y")
        self.photo = ImageTk.PhotoImage(self.show)
        c.create_image(0, 0, anchor="nw", image=self.photo)
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        add_tips(w, {"絵を保存…": "この確認シートを、PNG の絵として保存します（だれかに見せる・AI に相談するとき用）。",
                     "絵をコピー": "この確認シートを、クリップボードに入れます（チャットに貼れます）。",
                     "閉じる": "この窓を閉じます。"})
        w.update_idletasks()
        w.geometry(f"+{max(0, (sw - w.winfo_width()) // 2)}+10")

    def save(self):
        p = filedialog.asksaveasfilename(parent=self.win, defaultextension=".png", initialfile=self.name + ".png",
                                         filetypes=[("PNG", "*.png")])
        if p:
            try:
                self.img.save(p)
            except OSError as e:
                messagebox.showerror(APP_TITLE, f"保存できませんでした：{e}", parent=self.win)

    def copy(self):
        try:
            copy_image_to_clipboard(self.img)
        except Exception as e:
            messagebox.showinfo(APP_TITLE, f"コピーできませんでした（「絵を保存…」を使ってください）：{e}", parent=self.win)


# ---- 明るさの揺れの窓の、部品ごとの説明（v1.64.0。add_tips で付ける。部品の文字を変えたら、ここも直す）
TIPS_FSCAN = {
    "場面の切りかわり・動き・光の演出らしい候補も出す（揺れが入っていることもあります）":
        "ふだんは、揺れらしい候補だけを出しています。\n☑ にすると、場面の切りかわり・絵の動き・光の演出らしい候補も一覧に出します。\n"
        "探している揺れが一覧に無いときに、入れてみてください。",
    "その場所へ移動": "選んだ候補の頭へ、メインの画面のプレビューを移します。何も変えません。",
    "確認シート…": "選んだ候補の頭の、直前・頭・+1・+3・+8・+15 コマの絵と、明るさの折れ線を、1枚の絵で出します（見るだけ）。\n"
                   "だんだん明るく・暗くなるだけ（フェード）、前の絵と次の絵が重なる、光の点滅、と、本当の揺れを見分けるためのものです。",
    "開始点〜終了点に入れる": "選んだ候補の前後 約 1.5 秒を足した範囲を、「明るさの揺れ」のタブの開始点・終了点に入れます。\n"
                              "入れるだけで、まだ何も直しません（範囲を自分で少し動かしたいとき用）。",
    "この候補をならす…": "選んだ候補の前後 約 1.5 秒を足した範囲で、ならす窓を開きます。\n"
                          "そこで前と後を見比べて、「この直しを使う」を押したときだけ、使われます。",
    "調べ直す": "動画を最初から読み直します（数分かかります）。ソフトを更新したあと・動画を録り直したあとに使います。",
    "見本を書き出す…": "ならした所と候補の、粗い明るさの記録を、動画の横に 1つのファイル（.揺れの見本.zip）で書き出します。\n"
                        "直し方の調整のために、作った人に渡すためのものです。絵そのもの・音声は入りません。",
    "閉じる": "この窓を閉じます。調べた結果は、ソフトを終了するまで覚えています。",
}
TIPS_FSCAN_NAMED = {
    "graph": "動画全体の明るさです。下の印が候補の場所で、押すとその場所へ移ります。\n黄色 ＝ まだ何もしていない・緑 ＝ 直しを使う・茶色 ＝ 切りかわりなど。",
    "tree": "候補の一覧です。行を選ぶと、下のボタンが使えます。ダブルクリックで、その場所へ移ります。\n"
            "「直し」の列 ＝ その候補に、もう直しを使っているか。\n「見立て」は目安です。絵の側の演出（光の点滅など）が混ざることがあります。",
}
TIPS_FLICK = {
    "範囲を変える ▼": "ならす範囲を、この窓の中で動かす欄を開きます。\n揺れが範囲の端にかかっているとき・範囲が長すぎるときに使います。残す区間は変わりません。",
    "◀1秒": "1 秒ぶん、前へ動かします。",
    "1秒▶": "1 秒ぶん、後ろへ動かします。",
    "今の位置": "下の絵で今見ているコマを、ここに入れます。",
    "この範囲で作り直す": "欄の範囲で、ならした動画を作り直します。\n「この直しを使う」を押すまでは、前のものがそのまま残ります。",
    FLICK_MODES[0][1]: "白い地に字が流れる場面など、地の明るさが変わらないはずの場面に使います。行ごとに明るさを整えます。\n"
                       "絵が動く場面に使うと、横の帯が出るなど、かえっておかしくなります。\n色・音声・コマ数は変えません。",
    FLICK_MODES[1][1]: "絵のある場面で、画面全体が一瞬暗く・明るくなる揺れに使います。前後の「ふだんの明るさ」に合わせて戻します。\n"
                       "本編の演出（画面全体が光る・だんだん明るくなる）も同じように消してしまうので、揺れの前後だけの短い範囲で使います。\n"
                       "色・音声・コマ数は変えません。",
    FLICK_MODES[2][1]: "場面が変わった直後に、画面全体が浮いて（沈んで）、数コマ〜1 秒ほどで落ちつく所に使います。カメラが動く場面でも使えます。\n"
                       "範囲の間ずっと同じ物が映っている平らな所（壁・天井・空 など）を自動で選び、そこの明るさを、範囲の終わりの落ちついた明るさに合わせます。\n"
                       "範囲は、場面が切りかわるコマから、落ちついたあとまでにします。平らな所が無い場面は直せません（そう知らせます）。\n"
                       "だんだん明るくなる・暗くなる演出にかけると、平らにしてしまいます。黒い縁・色・音声・コマ数は変えません。",
    "▶ 再生（くり返し）": "前（左）と後（右）を並べて、くり返し再生します。点滅が残っていないか・線や帯が出ていないかを見ます。",
    "この直しを使う": "このならした動画を、エンコードで使うようにします（avs で、この範囲のコマだけが差しかわります）。\n"
                      "元の動画は変えません。あとで「明るさの揺れ」のタブの一覧から、やめられます。",
    "やめる（何も変えない）": "作りかけを捨てて、窓を閉じます。前に使っていた直しがあれば、それはそのまま残ります。",
}
TIPS_FLICK_NAMED = {
    "canvas": "左 ＝ 今のまま・右 ＝ ならしたあと。",
    "graph": "画面の明るさの動きです（赤 ＝ 今のまま・水色 ＝ ならしたあと）。押すと、その位置の絵に移ります。\n"
             "水色がなめらかになっていれば、揺れは取れています。",
}
TIPS_HEAD = {
    "調べて直す": "動画を最初から読んで、場面が変わった直後だけ明るすぎる・暗すぎる所を探し、直したコマを作ります（数分かかります）。\n"
                  "作っただけでは使われません。「この直しを使う」を押したときに、使われます。",
    "この直しを使う": "☑ の付いた所の直しを、エンコードで使うようにします。元の動画は変えません。\nもう一度押すと、やめられます。",
    "その場所へ移動": "選んだ所へ、メインの画面のプレビューを移します。",
    "全部 ☑": "見つかった所の全部に ☑ を付けます（一覧に出ていない所も）。",
    "全部 ☐": "全部の ☑ を外します。",
    "▶ 続けて見る": "一覧の上から順に、2回ずつ再生して、自動で次へ進みます。まとめて確かめるとき用です。",
    "全部の所を一覧に出す": "ふだんは、変え方の大きい 20 か所だけを出しています。☑ にすると、全部を時刻の順に出します。\n"
                            "出ていない所も、☑ のままなら直しに使われます。",
    "閉じる": "この窓を閉じます。",
}
TIPS_HEAD_NAMED = {
    "tree": "見つかった所の一覧です。行を選ぶと、下に前と後が出ます。\n左の ☑ を外すと、その所は直しません（演出の光を直してしまった所など）。",
    "canvas": "左 ＝ 今のまま・右 ＝ 直したあと。切りかわりの前後を、ゆっくりくり返します。",
}
TIPS_REDO = {
    "☑ の所をやり直す": "☑ の付いた所を、同じ範囲・同じ直し方で、今の版の計算で作り直します。\n"
                        "始める前に、何作品・何か所・だいたい何分かを出します。動いている間は、このボタンが「中止」になります。\n"
                        "出来た所から入れかわります。前のものは、この窓を閉じるまで残ります。",
    "選んだ所を、前の直しに戻す": "やり直した結果より、前のほうがよかった所を、前の直しに戻します。",
    "その場所へ移動": "選んだ所へ、メインの画面のプレビューを移します。",
    "古い計算の所だけ ☑": "前の版の計算で作った所にだけ ☑ を付けます。\n今の版の計算の所と、見比べて前の直しに戻した所には付けません。",
    "全部 ☑": "一覧の全部に ☑ を付けます。",
    "全部 ☐": "全部の ☑ を外します。",
    "▶ 見比べる": "元・前の直し・今の直しを並べて、くり返し再生します。",
    "閉じる": "この窓を閉じます。前の直しを残してあるときは、消すかを聞きます。",
}
TIPS_REDO_NAMED = {
    "c_keep": "やり直したとき、入れかえる前の直し（….前）をいくつ残すか。\n"
              "残さない ＝ 入れかえたらすぐ消します（見比べて戻すことは、できなくなります）。\n"
              "1つ前だけ ＝ 今までどおり。全部 ＝ もっと前のものも「.前.2」「.前.3」…として残します（場所を多く使います）。",
    "r_one": "この窓を開いたときに選んでいた作品の、ならした所だけを並べます（ほかの作品は読みません）。",
    "r_all": "「①」の一覧の全部の作品の、ならした所を並べます。\n作品が多いと、並べるのに時間がかかります。",
    "tree": "一覧の動画の、ならした所です。左の ☑ を付けた所だけ、やり直します。\n"
            "開いたときは、☑ は 1つも付いていません（今の仕上がりでよい所を、うっかり作り直さないため）。\n"
            "「※前より大きめ」は、やり直したあとの揺れの残りが前より大きい、という目安です。",
    "canvas": "左から、元の動画・前の直し・今の直し。一覧から選んで「見比べる」を押すと、くり返し再生します。",
}


TIPS_CLEAN = {
    "録画の横にあるものを、「明るさ直し」フォルダへ移す": "前の版で録画の横に作った直しの動画を、録画の横の「明るさ直し」フォルダの、作品ごとのフォルダへ移します。\n"
                                                          "名前はそのまま。一覧・エンコードは、移した先のものを使います。\n"
                                                          "途中で移せないものがあっても、移したものは新しい場所・残りは前の場所で、そのまま使えます。",
    "前の直しに ☑": "「前の直し（.前）」の全部に ☑ を付けます。",
    "外した直しに ☑": "「一覧から外した直し」の全部に ☑ を付けます。",
    "全部 ☐": "全部の ☑ を外します。",
    "☑ のものを、ごみ箱へ": "☑ の付いた直しの動画を、ごみ箱へ入れます（完全には消しません）。\n使用中のものには、☑ を付けられません。",
    "選んだ作品の直しを、全部片づける…": "一覧で選んでいる行の作品の、直しの動画を全部（使用中のものも）ごみ箱へ入れます。\n"
                                          "エンコードが終わって、出来上がりを確かめた作品に使います。\n"
                                          "範囲と直し方の記録は残るので、あとで同じ範囲・同じ直し方で作り直せます（作り直すまで、その範囲は元の絵のままエンコードされます）。",
    "調べ直す": "フォルダを読み直して、一覧を作り直します。",
    "閉じる": "この窓を閉じます。",
}
TIPS_CLEAN_NAMED = {
    "tree": "「①」の一覧の作品の、直しの動画です。\n"
            "使用中 ＝ 今の一覧にある範囲の直し（エンコードで使います。☑ は付けられません）。\n"
            "前の直し ＝ やり直したときに残した、入れかえる前のもの（….前）。\n"
            "一覧から外した直し ＝ 範囲を「やめる」にしたあと、残っているもの。\n"
            "名前の形が合わないファイルと、録画の動画は、ここには出ません（触りません）。",
}


class FlickCleanWindow:
    """「直しの動画を片づける」の窓（v1.72.0）。録画の動画には触らない。消すときは、ごみ箱へ入れる"""
    KIND = {"use": "使用中", "old": "前の直し", "off": "一覧から外した直し"}

    def __init__(self, app):
        self.app, self.rows = app, {}
        w = self.win = tk.Toplevel(app.root)
        w.title("直しの動画を片づける")
        w.transient(app.root)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.close)
        W = 860
        foot = ttk.Frame(w); foot.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        ttk.Button(foot, text="閉じる", command=self.close).pack(side="right")
        ttk.Button(foot, text="☑ のものを、ごみ箱へ", command=self.trash).pack(side="right", padx=6)
        ttk.Button(foot, text="選んだ作品の直しを、全部片づける…", command=self.tidy_work).pack(side="left")
        ttk.Label(w, text="直しの動画（ならした動画・前の直し）を整理します。録画の動画には触りません。消すときは、ごみ箱へ入れます。\n"
                          "部品にマウスを置くと、説明が出ます。", foreground=ui_color("muted"), justify="left", wraplength=W).pack(anchor="w", padx=10, pady=(8, 2))
        mrow = ttk.Frame(w); mrow.pack(fill="x", padx=10, pady=2)
        self.b_move = ttk.Button(mrow, text="録画の横にあるものを、「明るさ直し」フォルダへ移す", command=self.move_in)
        self.b_move.pack(side="left")
        self.move_note = ttk.Label(mrow, text=""); self.move_note.pack(side="left", padx=8)
        self.note = ttk.Label(w, text="", justify="left", wraplength=W)
        self.note.pack(anchor="w", padx=10, pady=2)
        srow = ttk.Frame(w); srow.pack(fill="x", padx=10)
        ttk.Button(srow, text="前の直しに ☑", command=lambda: self.mark("old")).pack(side="left")
        ttk.Button(srow, text="外した直しに ☑", command=lambda: self.mark("off")).pack(side="left", padx=6)
        ttk.Button(srow, text="全部 ☐", command=lambda: self.mark(None)).pack(side="left")
        ttk.Button(srow, text="調べ直す", command=self.fill).pack(side="right")
        lrow = ttk.Frame(w); lrow.pack(fill="x", padx=10, pady=4)
        self.tree = ttk.Treeview(lrow, columns=("on", "name", "kind", "at", "size", "where"), show="headings", height=12, selectmode="browse")
        for c, t, wd in (("on", "片づける", 70), ("name", "作品", 210), ("kind", "種類", 140), ("at", "範囲（コマ）", 170), ("size", "大きさ", 90), ("where", "場所", W - 700)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=wd, anchor="w", stretch=False)
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Button-1>", self.on_click)
        self.win.after(1, lambda: add_tips(self.win, TIPS_CLEAN, self, TIPS_CLEAN_NAMED))
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        for path in self.app.files:
            for r in flick_files(path, self.app.flicks.get(path, [])):
                i = str(len(self.rows))
                self.rows[i] = dict(r, path=path, on=False)
                self.tree.insert("", "end", iid=i)
                self.show_row(i)
        rs = list(self.rows.values())
        mb = lambda k: f"{sum(1 for r in rs if r['kind'] == k)} 本・{sum(r['size'] for r in rs if r['kind'] == k) / 1e6:,.0f}MB"
        self.note.config(text=f"使用中：{mb('use')}　／　前の直し（.前）：{mb('old')}　／　一覧から外した直し：{mb('off')}"
                         if rs else "「①」の一覧の作品には、直しの動画がありません。", foreground="")
        n = sum(1 for r in rs if r["beside"])
        self.b_move.config(state="normal" if n else "disabled")
        self.move_note.config(text=f"録画の横に {n} 本あります。" if n else "録画の横には、もうありません。")

    def show_row(self, i):
        r = self.rows[i]
        self.tree.item(i, values=("" if r["kind"] == "use" else "☑" if r["on"] else "☐", os.path.basename(r["path"]), self.KIND[r["kind"]],
                                  f"#{r['s']} 〜 #{r['e']}", f"{r['size'] / 1e6:,.0f}MB", ("録画の横（同じものがフォルダにもあります）" if r.get("twin") else "録画の横") if r["beside"] else "「明るさ直し」フォルダ"))

    def on_click(self, ev):
        i = self.tree.identify_row(ev.y)
        if i and self.tree.identify_column(ev.x) == "#1" and self.rows[i]["kind"] != "use":
            self.rows[i]["on"] = not self.rows[i]["on"]
            self.show_row(i)

    def mark(self, kind):
        for i, r in self.rows.items():
            r["on"] = kind is not None and (r["on"] or r["kind"] == kind) and r["kind"] != "use"
            self.show_row(i)

    def busy(self):
        t = self.app.flick_busy_text()
        if t:
            messagebox.showinfo(APP_TITLE, t, parent=self.win)
        return bool(t)

    def after_change(self):
        self.app._flick_how = {}
        self.app.scan_marks()
        self.app.flick_changed()
        self.fill()

    def move_in(self):
        if self.busy():
            return
        moved, errs, keep = [], [], self.app.flick_keep
        for path in self.app.files:
            m, e1 = flick_move_in(path)
            moved += m
            errs += [e1] if e1 else []
        err = "\n".join(errs)
        for a, b in moved:                        # 「前の直しに戻した所」の覚えも、新しい場所に付けかえる
            if a in keep:
                keep[b] = keep.pop(a)
        self.app.save_settings()
        self.after_change()
        if err:
            messagebox.showwarning(APP_TITLE, f"{len(moved)} 本を移しました。移せなかったものがあります。\n\n{err[:600]}\n\n"
                                              "移したものは新しい場所、残りは前の場所で、そのまま使えます。", parent=self.win)
        else:
            self.move_note.config(text=f"{len(moved)} 本を移しました。")

    def trash(self):
        todo = [r for r in self.rows.values() if r["on"] and r["kind"] != "use"]
        if not todo:
            self.note.config(text="片づけるものに ☑ を付けてください（使用中のものには、付けられません）。", foreground="")
            return
        if self.busy():
            return
        mbs = sum(r["size"] for r in todo) / 1e6
        if not messagebox.askokcancel(APP_TITLE, f"{len(todo)} 本（約 {mbs:,.0f}MB）を、ごみ箱へ入れます。\n\n"
                                                 "使用中の直しと、録画の動画には触りません。", parent=self.win):
            return
        left = trash_files([r["file"] for r in todo])
        self.after_change()
        self.note.config(text=f"{len(todo) - len(left)} 本を、ごみ箱へ入れました。" + (f"入れられなかったもの：{len(left)} 本（そのまま残っています）。" if left else ""),
                         foreground=ui_color("note") if left else "")

    def tidy_work(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, "一覧から、片づけたい作品の行を 1つ選んでください。", parent=self.win)
            return
        if self.busy():
            return
        path = self.rows[sel[0]]["path"]
        rows = [r for r in self.rows.values() if r["path"] == path]
        use = [r for r in rows if r["kind"] == "use"]
        mbs = sum(r["size"] for r in rows) / 1e6
        if not messagebox.askokcancel(
                APP_TITLE, f"{os.path.basename(path)} の直しの動画を、全部（{len(rows)} 本・約 {mbs:,.0f}MB。使用中 {len(use)} 本も）ごみ箱へ入れます。\n\n"
                           "エンコードが終わって、出来上がりを確かめた作品に使ってください。\n"
                           "範囲と直し方の記録は残るので、あとで作り直せます。作り直すまで、その範囲は元の絵のままエンコードされます。", parent=self.win):
            return
        try:
            flick_note_add(path, [(r["s"], r["e"], r["file"]) for r in use])
        except OSError as ex:
            messagebox.showerror(APP_TITLE, f"記録を書けなかったので、何も片づけていません：\n{ex}", parent=self.win)
            return
        left = trash_files([r["file"] for r in rows])
        self.after_change()
        self.note.config(text=f"{os.path.basename(path)}：{len(rows) - len(left)} 本を、ごみ箱へ入れました。範囲と直し方の記録は残しました。"
                         + (f"入れられなかったもの：{len(left)} 本。" if left else ""), foreground=ui_color("note") if left else "")

    def close(self):
        self.app.flick_clean_win = None
        self.win.destroy()


class FlickScanWindow:
    """「動画全体から、明るさの揺れを探す」の窓（v1.53.0）。見るだけ。候補を選んで、その場所へ移ったり、ならす窓へ進んだりできる"""
    GW, GH = 760, 110

    def __init__(self, app, path):
        self.app, self.path = app, path
        info = app.finfo.get(path) or {}
        self.fps = info.get("fps") or 29.97
        self.nframes = info.get("nframes") or 0
        self.ff, self.probe = app.tool("ffmpeg"), app.tool("ffprobe")
        self.q = queue.Queue()
        self.stop = False
        self.job = False
        self.cands, self.rows, self.kinds, self.states, self.found = [], [], {}, {}, ""
        w = self.win = tk.Toplevel(app.root)
        w.title("動画全体から、明るさの揺れを探す")
        w.transient(app.root)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.close)
        pad = dict(padx=10, pady=4)
        ttk.Label(w, text=os.path.basename(path), font=app.font_bold).pack(anchor="w", **pad)
        ttk.Label(w, text="動画全体を読んで、明るさが短い間に何度も上がり下がりする所（揺れの候補）を探します。見るだけで、何も変えません。\n"
                          "目安です（演出の光を拾う・ゆるい揺れを見逃すことがあります）。部品にマウスを置くと、説明が出ます。",
                  foreground=ui_color("muted"), justify="left", wraplength=self.GW).pack(anchor="w", **pad)
        self.bar = ttk.Progressbar(w, maximum=1.0, length=self.GW)
        self.bar.pack(**pad)
        self.note = ttk.Label(w, text="", justify="left", wraplength=self.GW)
        self.note.pack(anchor="w", **pad)
        self.graph = tk.Canvas(w, width=self.GW, height=self.GH, bg="#101418", highlightthickness=0)
        self.graph.pack(padx=10)
        self.graph.bind("<Button-1>", self.on_graph)
        ttk.Label(w, text="印：黄色 ＝ まだ・緑 ＝ 直しを使う・茶色 ＝ 切りかわりなど（押すと移動）",
                  foreground=ui_color("muted")).pack(anchor="w", padx=10)
        lrow = ttk.Frame(w); lrow.pack(fill="x", **pad)
        self.tree = ttk.Treeview(lrow, columns=("fix", "at", "len", "size", "kind"), show="headings", height=8, selectmode="browse")
        for c, t, wd in (("fix", "直し", 120), ("at", "場所", 200), ("len", "長さ", 70), ("size", "揺れの大きさ", 130), ("kind", "見立て", 230)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=wd, anchor="w")
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-Button-1>", lambda e: self.goto())
        self.v_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(w, text="場面の切りかわり・動き・光の演出らしい候補も出す（揺れが入っていることもあります）",
                        variable=self.v_all, command=self.fill).pack(anchor="w", padx=10)
        row = ttk.Frame(w); row.pack(fill="x", padx=10, pady=(6, 10))
        ttk.Button(row, text="その場所へ移動", command=self.goto).pack(side="left")
        ttk.Button(row, text="確認シート…", command=self.sheet).pack(side="left", padx=(6, 0))
        ttk.Button(row, text="開始点〜終了点に入れる", command=self.to_pend).pack(side="left", padx=6)
        ttk.Button(row, text="この候補をならす…", command=self.fix).pack(side="left")
        ttk.Button(row, text="閉じる", command=self.close).pack(side="right")
        self.win.after(1, lambda: add_tips(self.win, TIPS_FSCAN, self, TIPS_FSCAN_NAMED))      # 部品ごとの説明（v1.64.0）
        self.b_again = ttk.Button(row, text="調べ直す", command=self.start)
        self.b_again.pack(side="right", padx=6)
        self.b_out = ttk.Button(row, text="見本を書き出す…", command=self.export, state="disabled")     # v1.59.0
        self.b_out.pack(side="right")
        if path in app.flick_scans:
            self.show_result()
            self.b_out.config(state="normal")
        else:
            self.start()
        self.tick()

    def start(self):
        if self.job:
            return
        if not self.ff:
            self.note.config(text="「通常用ffmpeg」が見つかりません。「④ エンコード」で選んでください。", foreground=ui_color("bad"))
            return
        self.job, self.stop = True, False
        self.app.flick_scan_job = True
        self.b_again.config(state="disabled")
        self.b_out.config(state="disabled")
        self.note.config(text="調べています…（ほかの操作をしていてかまいません。閉じると中止します）", foreground="")
        self.t0 = time.time()
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            res = flick_scan(self.ff, self.path, self.nframes,
                             progress=lambda f: self.q.put(("prog", f)), stop=lambda: self.stop)
            self.q.put(("done", res))
        except InterruptedError:
            self.q.put(("stopped",))
        except Exception as ex:
            self.q.put(("error", str(ex)))

    def tick(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "prog":
                    self.bar.config(value=m[1])
                    el = time.time() - self.t0
                    if m[1] > 0.02:
                        self.note.config(text=f"調べています… {m[1] * 100:.0f}%（あと 約{fmt_dur(el / m[1] * (1 - m[1]))}。閉じると中止します）")
                elif m[0] == "xprog":
                    self.bar.config(value=m[1])
                    self.note.config(text=f"見本を書き出しています… {m[1] * 100:.0f}%（閉じると中止します）")
                else:
                    self.job = False
                    self.app.flick_scan_job = False
                    self.b_again.config(state="normal")
                    self.b_out.config(state="normal" if m[0] == "done" or self.path in self.app.flick_scans else "disabled")
                    if m[0] == "done":
                        self.app.flick_scans[self.path] = m[1]
                        self.show_result()
                    elif m[0] == "exported":
                        self.exported(*m[1:])
                    elif m[0] == "error":
                        self.note.config(text="できませんでした：" + m[1], foreground=ui_color("bad"))
        except queue.Empty:
            pass
        try:
            self.win.after(150, self.tick)
        except tk.TclError:
            pass

    def show_result(self):
        self.bar.config(value=1.0)
        scan = self.app.flick_scans[self.path]
        self.app.update_flick_button()
        self.cands = flick_candidates(scan)
        self.kinds = dict(zip([c[:2] for c in self.cands], flick_kinds(scan, self.cands)))
        num = [sum(1 for k in self.kinds.values() if k[0] == x) for x in ("flick", "head", "other")]
        self.states = self.fix_states()
        text = (f"調べ終わりました。揺れらしい所：{num[0]} か所・場面の頭だけの所：{num[1]} か所" if num[0] or num[1]
                else "調べ終わりました。揺れらしい所は、見つかりませんでした")
        if num[2]:
            text += f"（場面の切りかわり・動きらしい候補：{num[2]} か所。下のチェックで出せます）"
        self.found = text + "。"
        short = scan_short_text(scan)
        if short:
            self.found = short + "\n" + self.found
        self.draw_graph(scan)
        self.fill()

    # ---- ならした所の見本を書き出す（v1.59.0）
    def export(self):
        if self.job or self.path not in self.app.flick_scans:
            return
        ranges = [(a, b) for a, b, _f in self.app.flick_fixes(self.path)]
        if not ranges:
            messagebox.showinfo(APP_TITLE, "この動画には、ならした所がまだありません。\n\n"
                                           "「この候補をならす…」で直して「この直しを使う」を押した所が、見本になります。", parent=self.win)
            return
        if not messagebox.askokcancel(
                APP_TITLE, f"ならした {len(ranges)} か所を、見本として 1つのファイルに書き出します。\n\n"
                           f"{os.path.basename(sample_path(self.path))}（動画と同じフォルダ）\n\n"
                           "入るもの：明るさと色を粗い区画にした数字・直したあとの明るさ・動画全体を調べた結果（候補の所は、粗い区画の明るさも）\n"
                           "入らないもの：動画の名前・細かい絵・音声\n\n"
                           "動画や設定は変わりません。同じ名前の見本があれば、新しいものに入れかわります。", parent=self.win):
            return
        self.job, self.stop = True, False
        self.app.flick_scan_job = True
        self.b_again.config(state="disabled")
        self.b_out.config(state="disabled")
        self.note.config(text="見本を書き出しています…（閉じると中止します）", foreground="")
        self.bar.config(value=0)
        threading.Thread(target=self.export_work, args=(ranges, self.app.flick_scans[self.path], list(self.cands)), daemon=True).start()

    def export_work(self, ranges, scan, cands):
        try:
            st = flick_stream(self.probe or "ffprobe", self.path)
            if isinstance(st, str):
                raise RuntimeError(st)
            out, size = flick_sample(self.ff, self.path, ranges, self.nframes, *st, scan, cands,
                                     progress=lambda f: self.q.put(("xprog", f)), stop=lambda: self.stop)
            self.q.put(("exported", out, size, ranges))
        except InterruptedError:
            self.q.put(("stopped",))
        except Exception as ex:
            self.q.put(("error", str(ex)))

    def exported(self, out, size, ranges):
        self.bar.config(value=1.0)
        self.refresh_fixes()
        f = sample_found(ranges, self.cands)
        miss = [fmt_tc(r[0], self.fps) for r, ok in zip(ranges, f) if not ok]
        text = (f"見本を書き出しました：{os.path.basename(out)}（{size / 1e6:.1f}MB・動画と同じフォルダ）\n"
                f"ならした {len(ranges)} か所のうち、この窓の候補に出ていた所：{sum(f)} か所・出ていなかった所：{len(miss)} か所")
        if miss:
            text += "（" + "、".join(miss[:4]) + (" ほか" if len(miss) > 4 else "") + "）"
        self.note.config(text=text, foreground=ui_color("good"))

    def shown(self):
        """今、一覧に出している候補（fill で決める。直しを使う・やめるで行が入れかわらないように、次の fill まで変えない）"""
        return self.rows

    def pick_rows(self):
        return [c for c in self.cands if self.v_all.get() or self.kinds[c[:2]][0] != "other"
                or self.states.get(c[:2]) in ("use", "part", "todo")]          # 直しを使っている所は、いつも出す

    # 候補ごとの、直しの様子（v1.58.2）。一覧の「直し」の列と、グラフの印の色に使う
    FIX_TEXT = {"use": "☑ 使う", "part": "☑ 一部だけ", "todo": "☑ まだ作成前", "head": "場面の頭だけ", "": "―"}

    def fix_states(self):
        """候補 → 直しの様子。use ＝ ならした動画があって、エンコードで使う・part ＝ 候補の一部だけ・
        todo ＝ 印だけで、ならした動画がまだ無い・head ＝ 「場面の頭」の直しだけが入る・空 ＝ 何も使わない"""
        ready = [(a, b) for a, b, _f in self.app.flick_fixes(self.path)]
        todo = self.app.flick_missing(self.path)
        h = head_fix(self.path)
        heads = [(f, f + n - 1) for f, n, _at in h[1]] if h else []
        out = {}
        for c in self.cands:
            s, e = c[0], c[1]
            hit = lambda lst: any(a <= e and s <= b for a, b in lst)
            out[c[:2]] = ("use" if any(a <= s and e <= b for a, b in ready) else "part" if hit(ready)
                          else "todo" if hit(todo) else "head" if hit(heads) else "")
        return out

    def refresh_fixes(self):
        """直しを使う・やめるが変わったとき、一覧とグラフの印だけを直す（選んでいる行・スクロールは変えない）"""
        if self.job or self.path not in self.app.flick_scans:
            return
        old, self.states = self.states, self.fix_states()
        for k, c in enumerate(self.shown()):
            if self.tree.exists(str(k)):
                self.tree.set(str(k), "fix", self.FIX_TEXT[self.states[c[:2]]])
        if old != self.states:
            self.draw_graph(self.app.flick_scans[self.path])
        self.count_fixes()

    def count_fixes(self):
        lst = self.shown()
        st = [self.states[c[:2]] for c in lst]
        text = self.found
        if lst:
            text += f"\n下の一覧の {len(lst)} か所のうち、直しを使う所：{sum(x in ('use', 'part') for x in st)} か所・何もしていない所：{st.count('')} か所"
            if st.count("head"):
                text += f"・場面の頭の直しだけ入る所：{st.count('head')} か所"
            if st.count("todo"):
                text += f"・ならした動画がまだ無い所：{st.count('todo')} か所"
        self.note.config(text=text, foreground="")

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = []
        if self.job or not self.cands and self.path not in self.app.flick_scans:
            return
        self.rows = self.pick_rows()
        for k, (s, e, _n, _size, flat) in enumerate(self.shown()):
            kind, size, n = self.kinds[(s, e)]
            self.tree.insert("", "end", iid=str(k), values=(
                self.FIX_TEXT[self.states[(s, e)]],
                f"{fmt_tc(s, self.fps)} 〜 {fmt_tc(e, self.fps)}", f"{(e - s + 1) / self.fps:.1f} 秒",
                f"最大 {size:.0f}%" if n else "―",
                {"flick": "揺れらしい" + ("（地が 1色）" if flat else "（絵のある場面）"), "head": "場面の頭だけ",
                 "other": "切りかわり・動き・演出らしい"}[kind]))
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])
        self.count_fixes()

    def draw_graph(self, scan):
        g, W, H = self.graph, self.GW, self.GH
        g.delete("all")
        m = scan["mean"]
        n = len(m)
        cols = np.minimum((np.arange(n) * W // max(n, 1)), W - 1)
        lo = np.full(W, 255.0); hi = np.zeros(W)
        np.minimum.at(lo, cols, m); np.maximum.at(hi, cols, m)
        y = lambda v: H - 14 - (min(max(v, 16.0), 235.0) - 16.0) / 219.0 * (H - 20)
        for x in range(W):
            if hi[x] >= lo[x]:
                g.create_line(x, y(lo[x]), x, y(hi[x]) - 1, fill="#7fb4d8")
        for s, e, _n, _size, _flat in self.cands:
            a, b = s * 2 * W / max(n, 1), e * 2 * W / max(n, 1)
            done = self.states[(s, e)] in ("use", "part")
            g.create_rectangle(a - 1, H - 10, max(b, a + 2) + 1, H - 2, width=0,
                               fill="#4fd08a" if done else "#8a7a3a" if self.kinds[(s, e)][0] == "other" else "#ffd54a")

    def on_graph(self, event):
        if self.nframes:
            self.app.goto_frame(max(0, min(self.nframes - 1, int(event.x / self.GW * self.nframes))))

    def picked(self):
        sel = self.tree.selection()
        lst = self.shown()
        if not sel or int(sel[0]) >= len(lst):
            messagebox.showinfo(APP_TITLE, "先に、一覧から候補を選んでください。", parent=self.win)
            return None
        return lst[int(sel[0])]

    def ready(self):
        """メインの画面が、まだこの動画を出しているか"""
        if self.app.cur_path != self.path:
            messagebox.showinfo(APP_TITLE, "メインの画面で、この動画を選び直してから押してください。", parent=self.win)
            return False
        return True

    def goto(self):
        c = self.picked()
        if c and self.ready():
            self.app.goto_frame(c[0])

    def sheet(self):
        """選んだ候補の頭の前後を、1枚の絵で見る（v1.65.0。見るだけ）"""
        c = self.picked()
        if c and self.ready():
            self.app.open_cand_sheet(c[0])

    def to_pend(self, quiet=False):
        """候補の前後に約 1.5 秒ずつ足して、メインの「開始点」「終了点」に入れる（残す区間は変えない）"""
        c = self.picked()
        if not (c and self.ready()):
            return False
        s = max(0, c[0] - FSCAN_PAD)
        e = min(max(self.nframes - 1, 0), c[1] + FSCAN_PAD)
        self.app.pend = {"s": s, "e": e}
        self.app.goto_frame(s)
        if not quiet:
            self.app.status.config(text="揺れの候補を、開始点〜終了点に入れました（前後に約 1.5 秒ずつ足してあります。"
                                        "揺れていない所から始まって終わるように、前後を見て直してください）。")
        return True

    def fix(self):
        if self.to_pend(quiet=True):
            self.app.flick_from_pend()

    def close(self):
        self.stop = True
        self.app.flick_scan_win = None
        if self.job:
            self.app.flick_scan_job = False
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class HeadWindow:
    """「場面の頭の明るさを直す」の窓（v1.58.0）。動画全体から探して直し、前と後を見比べてから、使うかを決める。元の動画は変えない"""
    TOP = 20                                      # ふだん一覧に出す数（変え方の大きい順。v1.58.1）
    SLOW = 70                                     # 再生の間隔（ミリ秒。1フィールドずつ。ふつうの約 4 分の 1 の速さ）

    def __init__(self, app, path):
        self.app, self.path = app, path
        info = app.finfo.get(path) or {}
        self.fps = info.get("fps") or 29.97
        self.nframes = info.get("nframes") or 0
        self.ff, self.probe = app.tool("ffmpeg"), app.tool("ffprobe")
        self.q = queue.Queue()
        self.stop, self.job = False, False
        self.data, self.shots, self.pos, self.want = None, [], 0, None
        self.flicks, self.t_pick = [], 0.0
        w = self.win = tk.Toplevel(app.root)
        w.title("場面の頭の明るさを直す")
        w.transient(app.root)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.close)
        low = w.winfo_screenheight() < 1000
        self.pw = 280 if low else FLICK_PV_W
        self.ph = int(self.pw * 3 / 4)
        W = max(700, 2 * self.pw)
        pad = dict(padx=10, pady=4)
        foot = ttk.Frame(w); foot.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        self.b_use = ttk.Button(foot, text="この直しを使う", command=self.use, state="disabled")
        self.b_use.pack(side="right")
        ttk.Button(foot, text="閉じる", command=self.close).pack(side="right", padx=6)
        self.win.after(1, lambda: add_tips(self.win, TIPS_HEAD, self, TIPS_HEAD_NAMED))      # 部品ごとの説明（v1.64.0）
        self.b_run = ttk.Button(foot, text="調べて直す", command=self.start)
        self.b_run.pack(side="left")
        ttk.Button(foot, text="その場所へ移動", command=self.goto).pack(side="left", padx=6)
        ttk.Button(foot, text="全部 ☑", command=lambda: self.mark_all(True)).pack(side="left")
        ttk.Button(foot, text="全部 ☐", command=lambda: self.mark_all(False)).pack(side="left", padx=6)
        ttk.Label(w, text=os.path.basename(path), font=app.font_bold).pack(anchor="w", **pad)
        ttk.Label(w, text="場面が切りかわった直後の一瞬だけ明るすぎる・暗すぎる所を探して、すぐあとの明るさにそろえます。元の動画は変えません。\n"
                          "目安です（演出の光を直してしまうことがあります）。部品にマウスを置くと、説明が出ます。",
                  foreground=ui_color("muted"), justify="left", wraplength=W).pack(anchor="w", **pad)
        self.bar = ttk.Progressbar(w, maximum=1.0, length=W)
        self.bar.pack(**pad)
        self.note = ttk.Label(w, text="", justify="left", wraplength=W)
        self.note.pack(anchor="w", **pad)
        # 全部を見なくて済むように、ふだんは変え方の大きい所だけを出す（v1.58.1）
        self.v_all = tk.BooleanVar(value=False)
        self.auto, self.loops = False, 0
        srow = ttk.Frame(w); srow.pack(fill="x", padx=10)
        self.b_auto = ttk.Button(srow, text="▶ 続けて見る", command=self.toggle_auto, state="disabled")
        self.b_auto.pack(side="left")
        self.c_all = ttk.Checkbutton(srow, text="全部の所を一覧に出す", variable=self.v_all, command=self.fill)
        self.c_all.pack(side="left", padx=10)
        self.state = ttk.Label(srow, text="", font=app.font_bold)       # 今、使っているか（v1.58.2）
        self.state.pack(side="right")
        lrow = ttk.Frame(w); lrow.pack(fill="x", **pad)
        self.tree = ttk.Treeview(lrow, columns=("on", "at", "how"), show="headings", height=6 if low else 9, selectmode="browse")
        for c, t, wd in (("on", "直す", 60), ("at", "場所", 280), ("how", "切りかわった瞬間の明るさ", 320)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=wd, anchor="w")
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.pick())
        self.tree.bind("<Double-Button-1>", lambda e: self.goto())
        cap = ttk.Frame(w); cap.pack(fill="x", padx=10)
        ttk.Label(cap, text="今のまま", font=app.font_bold).pack(side="left")
        ttk.Label(cap, text="直したあと", font=app.font_bold).pack(side="right")
        self.canvas = tk.Canvas(w, width=2 * self.pw, height=self.ph, bg="black", highlightthickness=0)
        self.canvas.pack(padx=10)
        self.pos_label = ttk.Label(w, text="一覧から選ぶと、切りかわりの前後を、4 分の 1 くらいの速さでくり返します。", foreground=ui_color("muted"))
        self.pos_label.pack(anchor="w", padx=10)
        self.data = head_load(path)
        self.show_result()
        self.tick()
        self.play()

    # ---- 調べて直す
    def start(self):
        if self.job:
            self.stop = True
            return
        if not self.ff:
            self.note.config(text="「通常用ffmpeg」が見つかりません。「④ エンコード」で選んでください。", foreground=ui_color("bad"))
            return
        if self.data and not messagebox.askyesno(
                APP_TITLE, "もう調べてあります。調べ直して、作り直しますか？\n\n（一覧の ☑・☐ も、始めからになります）", parent=self.win):
            return
        self.job, self.stop, self.t0 = True, False, time.time()
        self.app.head_job = True
        self.b_run.config(text="中止")
        self.b_use.config(state="disabled")
        self.auto_off()
        self.b_auto.config(state="disabled")
        self.shots, self.want = [], None
        self.canvas.delete("all")
        self.note.config(text="調べています…", foreground="")
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            st = flick_stream(self.probe or "ffprobe", self.path)
            if isinstance(st, str):
                raise RuntimeError(st)
            w, h, fps = st
            res = head_make(self.ff, self.path, self.nframes, w, h, fps,
                            progress=lambda f, t: self.q.put(("prog", f, t)), stop=lambda: self.stop)
            self.q.put(("done", res))
        except InterruptedError:
            self.q.put(("stopped",))
        except Exception as ex:
            self.q.put(("error", str(ex)))

    def tick(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "prog":
                    self.bar.config(value=m[1])
                    el = time.time() - self.t0
                    left = f"（あと 約{fmt_dur(el / m[1] * (1 - m[1]))}）" if m[1] > 0.02 else ""
                    self.note.config(text=f"{m[2]} {m[1] * 100:.0f}%{left}　ほかの操作をしていてかまいません。閉じると中止します。")
                elif m[0] == "shots":
                    if m[1] == self.want:
                        self.shots, self.pos = m[2], 0
                else:
                    self.job = False
                    self.app.head_job = False
                    self.b_run.config(text="調べて直す")
                    self.data = m[1] if m[0] == "done" else head_load(self.path)
                    self.show_result()
                    self.app.head_changed(self.path)
                    if m[0] == "error":
                        self.note.config(text="できませんでした：" + m[1], foreground=ui_color("bad"))
                    elif m[0] == "stopped":
                        self.note.config(text="中止しました。", foreground="")
        except queue.Empty:
            pass
        try:
            self.win.after(100, self.tick)
        except tk.TclError:
            pass

    # ---- 結果
    def in_flick(self, r):
        return any(a < r["frame"] + r["count"] and r["frame"] <= b for a, b in self.flicks)

    def fill(self):
        """一覧を書き直す。ふだんは、変え方の大きい TOP か所だけ（ならした範囲の中は、この直しを使わないので出さない）"""
        self.auto_off()
        self.tree.delete(*self.tree.get_children())
        self.flicks = [x[:2] for x in self.app.flick_fixes(self.path)]     # 行ごとに調べ直すと、数が多いとき遅い
        runs = self.data["runs"]
        ids = list(range(len(runs)))
        if not self.v_all.get() and len(ids) > self.TOP:
            ids = sorted((i for i in ids if not self.in_flick(runs[i])), key=lambda i: -abs(runs[i]["amount"]))[:self.TOP]
        for i in ids:
            self.tree.insert("", "end", iid=str(i), values=self.row(runs[i]))
        self.b_auto.config(state="normal" if ids else "disabled")
        if ids:
            self.tree.selection_set(str(ids[0]))
            self.tree.see(str(ids[0]))

    # ---- 続けて見る：一覧の上から順に、2回ずつくり返して次へ進む
    def toggle_auto(self):
        if self.auto:
            self.auto_off()
        elif self.tree.get_children() and not self.job:
            self.auto, self.loops = True, 0
            self.b_auto.config(text="■ 止める")
            sel, ids = self.tree.selection(), self.tree.get_children()
            if not sel or sel[0] == ids[-1]:
                self.tree.selection_set(ids[0])
                self.tree.see(ids[0])

    def auto_off(self):
        self.auto = False
        self.b_auto.config(text="▶ 続けて見る")

    def auto_next(self):
        sel, ids = self.tree.selection(), self.tree.get_children()
        k = ids.index(sel[0]) + 1 if sel else 0
        if k >= len(ids):
            self.auto_off()
            return
        self.loops = 0
        self.tree.selection_set(ids[k])
        self.tree.see(ids[k])

    def row(self, r):
        am = r["amount"]
        return ("☑" if r.get("on", True) else "☐", f"{fmt_tc(r['frame'], self.fps)}（#{r['frame']}）",
                f"{abs(am):.0f} {'明るすぎ' if am > 0 else '暗すぎ'}" + ("（ならした範囲の中：そちらを使います）" if self.in_flick(r) else ""))

    def show_result(self):
        d = self.data
        if not d:
            self.auto_off()
            self.b_auto.config(state="disabled")
            self.show_state()
            self.tree.delete(*self.tree.get_children())
            self.bar.config(value=0)
            self.note.config(text="まだ調べていません。「調べて直す」を押すと、動画を最初から最後まで読みます（45 分の動画で数分。ディスクの速さによります）。", foreground="")
            self.b_use.config(state="disabled", text="この直しを使う")
            return
        self.bar.config(value=1.0)
        self.update_note()
        self.fill()

    def show_state(self):
        d = self.data
        use = bool(d and d["runs"] and d.get("use") and any(r.get("on", True) for r in d["runs"]))
        self.state.config(text="" if not (d and d["runs"]) else "☑ エンコードで使います" if use else "☐ まだ使っていません",
                          foreground=ui_color("good") if use else ui_color("bad"))

    def update_note(self):
        d = self.data
        self.show_state()
        n, on = len(d["runs"]), sum(1 for r in d["runs"] if r.get("on", True))
        if not n:
            self.note.config(text="直す所は、見つかりませんでした。", foreground="")
            self.b_use.config(state="disabled", text="この直しを使う")
            return
        self.note.config(text=f"{n} か所を直しました（そのうち ☑ は {on} か所）。"
                              + ("今、使っています（エンコードのとき、☑ の所だけ差しかわります）。" if d.get("use") else
                                 "おかしい所は ☑ を外して、よければ「この直しを使う」を押します。")
                              + (f"\n全部を見る必要はありません。一覧には、変え方の大きい {self.TOP} か所だけを出しています"
                                 "（まちがえていたときに目立つのは、大きい所です）。" if n > self.TOP else ""),
                         foreground=ui_color("good") if d.get("use") else "")
        self.b_use.config(state="normal", text="使うのをやめる" if d.get("use") else "この直しを使う")

    def save(self):
        try:
            head_save(self.path, self.data)
        except OSError as ex:
            messagebox.showerror(APP_TITLE, f"記録できませんでした：\n{ex}", parent=self.win)
        self.update_note()
        self.app.head_changed(self.path)

    def on_click(self, event):
        iid = self.tree.identify_row(event.y)
        if self.job or not iid or self.tree.identify_column(event.x) != "#1":
            return None
        r = self.data["runs"][int(iid)]
        r["on"] = not r.get("on", True)
        self.tree.item(iid, values=self.row(r))
        self.tree.selection_set(iid)
        self.save()
        return "break"

    def mark_all(self, on):
        if self.job or not (self.data and self.data["runs"]):
            return
        for i, r in enumerate(self.data["runs"]):
            r["on"] = on
            if self.tree.exists(str(i)):
                self.tree.item(str(i), values=self.row(r))
        self.save()

    def use(self):
        self.data["use"] = not self.data.get("use")
        self.save()
        self.app.status.config(text="場面の頭の明るさの直しを、エンコードのとき使います。" if self.data["use"]
                               else "場面の頭の明るさの直しを、使わないようにしました（作ったファイルは残っています）。")

    def goto(self):
        sel = self.tree.selection()
        if not sel or not self.data:
            return
        if self.app.cur_path != self.path:
            messagebox.showinfo(APP_TITLE, "メインの画面で、この動画を選び直してから押してください。", parent=self.win)
            return
        self.app.goto_frame(self.data["runs"][int(sel[0])]["frame"])

    # ---- 前と後の絵
    def pick(self):
        sel = self.tree.selection()
        if self.job or not sel or not self.data:
            return
        r = dict(self.data["runs"][int(sel[0])])
        self.want = r["frame"]
        self.shots, self.loops, self.t_pick = [], 0, time.time()
        threading.Thread(target=self.load_shots, args=(r,), daemon=True).start()

    def load_shots(self, r):
        try:
            st = flick_stream(self.probe or "ffprobe", self.path)
            if isinstance(st, str) or not self.ff:
                return
            w, h, fps = st
            a = max(0, r["frame"] - 4)
            src = list(_flick_frames(self.ff, self.path, a, min(self.nframes - a, r["count"] + 10), w, h, fps))
            new = list(_flick_frames(self.ff, head_paths(self.path)[0], r["at"], r["count"], w, h, fps))
            if len(new) != r["count"]:
                return
            shots = []
            for i, b in enumerate(src):
                k = a + i - r["frame"]
                c = new[k] if 0 <= k < len(new) else b
                for side in (0, 1):
                    im = np.concatenate([_head_small(b, w, h, side), _head_small(c, w, h, side)], axis=1)
                    shots.append((2 * (a + i) + side, Image.fromarray(im).resize((2 * self.pw, self.ph))))
            self.q.put(("shots", r["frame"], shots))
        except Exception:
            pass                                 # 絵が出ないだけ（直しの中身には関係しない）

    def play(self):
        if self.shots and not self.job:
            f, im = self.shots[self.pos % len(self.shots)]
            self.pos = (self.pos + 1) % len(self.shots)
            self.photo = ImageTk.PhotoImage(im)
            self.canvas.delete("all")
            self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
            self.canvas.create_line(self.pw, 0, self.pw, self.ph, fill="#ffffff")
            if self.pos == 0:
                self.loops += 1
                if self.auto and self.loops >= 2:
                    self.auto_next()
        elif self.auto and not self.job and time.time() - self.t_pick > 15:
            self.auto_next()                     # 絵を読めない所は、とばす
        try:
            self.win.after(self.SLOW, self.play)
        except tk.TclError:
            pass

    def close(self):
        self.stop = True
        self.app.head_win = None
        self.app.head_job = False
        try:
            self.win.destroy()
        except tk.TclError:
            pass


def flick_result_text(res, guide=""):
    """ならした結果の文と、気をつける点（ならす窓と AI連携の両方が、ここから出す）"""
    b, a = np.array(res["before"]), np.array(res["after"])
    text = (f"できました。明るさの細かい動き（最大）：今のまま {flick_wob(b):.1f} → ならしたあと {flick_wob(a):.1f}"
            f"　／　掛けた倍率 {res['gain_min']:.2f}〜{res['gain_max']:.2f} 倍\n")
    if res.get("mode") == "lift":
        lo, hi = res["lift_min"], res["lift_max"]
        how = {"add": "足し算（黒の浮き）に近いので、同じ量を引いています",
               "mul": "掛け算に近いので、黒を軸にした倍率で戻しています",
               "add?": "足し算か掛け算かは確かめられませんでした（明るさの違う平らな所が足りません）。足し算（黒の浮き）として、同じ量を引いています"}[res["kind"]]
        text = (f"できました。明るさの細かい動き（最大）：今のまま {flick_wob(b):.1f} → ならしたあと {flick_wob(a):.1f}"
                f"　／　引いた量 {lo:+.1f}〜{hi:+.1f}（平らな所の落ちついた明るさ {res['base']:.0f}）\n"
                f"直したフィールド {res['touched']:,} ／ {2 * res['frames']:,}。測った平らな所：区画 {res['blocks']:,} ／ {res['of']:,}"
                + ("（決めた四角の中。場面の切りかわりも、四角の中だけで見ています）" if res.get("rect") else "") + "。"
                + (f"範囲の終わりの {res['fade']} コマで、引く量を少しずつ 0 に近づけています。" if res.get("fade") else "")
                + (f"場面の切りかわり #{res['cut'][0]:,} の{'後' if res['cut'][1] else '先'}のフィールドから直しています。" if res.get("cut") else "範囲の中に場面の切りかわりは無く、範囲の頭から直しています。")
                + f"\n{how}" + (f"（明るい所の動きは、平らな所の {res['slope']:.1f} 倍。掛け算なら {res['want']:.1f} 倍）" if res.get("slope") is not None and res.get("want") else "") + "。\n")
    if res.get("mode") == "picture":
        text += (f"直したフィールド {res['touched']:,} ／ {2 * res['frames']:,}（場面 {res['scenes']} つ）。"
                 + (f"合わせられずに、そのままにしたフィールド {res['unfit']:,}（字が消えている間・動きの大きい所 など）。" if res["unfit"] else "")
                 + (f"薄い横の線を消したフィールド {res['lines']:,}。" if res.get("lines") else "")
                 + (f"場面の頭の沈みを戻したフィールド {res['settled']:,}（だんだん明るくなる演出なら、使わないでください）。" if res.get("settled") else "")
                 + "\n")
    if res.get("cutoff"):
        c0, c1 = res["cutoff"]
        text += ("範囲の" + "・".join(x for x in (f"手前（#{c0:,} より前）" if c0 is not None else "", f"先（#{c1:,} から）" if c1 is not None else "") if x)
                 + "は別の場面なので、計算に入れていません。\n")
    text += guide
    warn = []
    if res.get("mode") == "picture" and res["touched"] == 0:
        warn.append("直す所が見つかりませんでした。場面が切りかわった瞬間だけ光る（暗くなる）所は、"
                    "「明るさの揺れ」のタブの「場面の頭の明るさを直す…」で直せます。")
    if res.get("mode") == "picture" and res["unfit"] > 0.3 * 2 * res["frames"]:
        warn.append("合わせられないフィールドが多い範囲です（動きの大きい場面のようです）。揺れている所の前後だけの、短い範囲にしてください。")
    if res.get("mode") == "lift" and res["touched"] == 0:
        warn.append("直す所が見つかりませんでした（平らな所の明るさは、範囲の終わりとほとんど同じです）。")
    if res.get("mode") == "lift" and res["calm"] > 1.5:
        warn.append("範囲の終わりで、平らな所の明るさがまだ動いています。浮きが落ちついたあとまで、範囲を後ろへ広げてください。")
    if res["edge"] > 0.03:
        warn.append(f"区間の端で、明るさを {res['edge'] * 100:.0f}% 変えています。前後とのつなぎ目で明るさが変わって見えるかもしれません"
                    "（区間の端を、揺れていない所まで広げると、なめらかにつながります）。")
    if res.get("mode") in ("flat", "picture") and (res["edge"] > 0.03 or (flick_wob(b) >= 1.5 and flick_wob(a) > 0.7 * flick_wob(b))):
        warn.append("場面が変わった直後に全体が浮いて（沈んで）すぐ落ちつく所なら、直し方「動く場面の頭の浮き」（AI連携では mode=lift）も試せます。")
    if res.get("mode") not in ("picture", "lift") and (res["gain_min"] <= FLICK_GAIN_MIN + 1e-3 or res["gain_max"] >= FLICK_GAIN_MAX - 1e-3):
        warn.append("倍率が上限・下限に届いています。この場面には合っていない可能性があります。")
    if warn:
        text += "気をつける点（目安）：" + " ".join(warn)
    return text, warn


class FlickWindow:
    """「この範囲の明るさの揺れをならす」の窓（v1.52.0）。ならした動画を作って、前と後を見比べてから、使うかを決める。
    元の動画は変えない。使うと決めるまで、エンコードには何も影響しない"""

    def __init__(self, app, path, s, e, drop_on_cancel=False, replaces=()):
        self.replaces = [tuple(x) for x in replaces]   # 「この直しを使う」で入れかわる、前の範囲（重なる範囲を 1つにまとめたとき。v1.56.3）
        self.app, self.path, self.s, self.e = app, path, int(s), int(e)
        self.orig = (int(s), int(e))              # 窓を開いたときの範囲（窓の中で範囲を変えても、「この直しを使う」までは、印はこのまま。v1.57.0）
        self.drop_on_cancel = drop_on_cancel      # 「やめる」で、この範囲の印も消すか（開始点〜終了点から、新しく決めた範囲のとき）
        self.final = flick_path(path, s, e)
        # 作りかけの名前は、窓ごとに別にする（v1.54.2）。同じ範囲を「やめる」→ すぐ作り直したとき、
        # 前の窓のあと片づけ（少し遅れて消す）が、新しい窓の作りかけを消してしまうことがあった
        FlickWindow.serial = getattr(FlickWindow, "serial", 0) + 1
        self.sn = FlickWindow.serial
        self.run = 0                              # 直し方を選び直すたびに 1つ増える（前の回の作りかけ・知らせと混ざらないように）
        self.tmp = f"{self.final}.{os.getpid()}-{self.sn}-0.part"
        self.q = queue.Queue()
        self.stop = False
        self.res = None
        self.note_full = ""                       # 出来たときの文の全文（fit が、画面に収めるために短くすることがある）
        self.pos = 0
        self.playing = False
        self.done = False
        info = app.finfo.get(path) or {}
        self.fps = info.get("fps") or 29.97
        self.nframes = info.get("nframes") or (self.e + 1)
        self.ff, self.probe = app.tool("ffmpeg"), app.tool("ffprobe")     # 画面の部品は、別スレッドから読まない
        w = self.win = tk.Toplevel(app.root)
        w.title("明るさの揺れをならす")
        w.transient(app.root)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.cancel)
        pad = dict(padx=10, pady=4)
        # 下のボタンは、いちばん先に下へ置く（窓が画面の高さに収まらないときも、ここは必ず見えるように。v1.57.1）
        row2 = ttk.Frame(w); row2.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        row = ttk.Frame(w); row.pack(side="bottom", fill="x", **pad)
        self.headf = ttk.Frame(w); self.headf.pack(fill="x", **pad)
        self.head = ttk.Label(self.headf, text="", justify="left")
        self.head.pack(side="left")
        self.b_more = ttk.Button(self.headf, text="範囲を変える ▼", command=self.toggle_range)
        self.b_more.pack(side="right", anchor="n")
        self.set_head()
        # 範囲を変える（v1.57.0）。この窓の中で、開始・終了を動かして作り直せる。残す区間は変えない
        rf = self.rangef = ttk.LabelFrame(w, text="範囲を変える（揺れていない所から始めて、揺れていない所で終えます）")
        self.v_s, self.v_e = tk.StringVar(value=str(self.s)), tk.StringVar(value=str(self.e))
        step = max(1, int(round(self.fps)))
        r1 = ttk.Frame(rf); r1.pack(fill="x", padx=8, pady=(2, 0))
        for name, var, key in (("開始", self.v_s, "s"), ("終了", self.v_e, "e")):
            ttk.Label(r1, text=name).pack(side="left", padx=(0 if key == "s" else 10, 2))
            ttk.Button(r1, text="◀1秒", width=5, command=lambda v=var: self.nudge(v, -step)).pack(side="left")
            sp = ttk.Spinbox(r1, textvariable=var, from_=0, to=max(self.nframes - 1, 1), increment=1, width=7)
            sp.pack(side="left", padx=1)
            sp.bind("<Return>", lambda ev: self.apply_range())
            ttk.Button(r1, text="1秒▶", width=5, command=lambda v=var: self.nudge(v, step)).pack(side="left")
            ttk.Button(r1, text="今の位置", width=7, command=lambda v=var: self.range_here(v)).pack(side="left", padx=(2, 0))
        r2 = ttk.Frame(rf); r2.pack(fill="x", padx=8, pady=(2, 4))
        self.b_range = ttk.Button(r2, text="この範囲で作り直す", command=self.apply_range, state="disabled")
        self.b_range.pack(side="right")
        self.range_note = ttk.Label(r2, text="", foreground=ui_color("muted"), justify="left")
        self.range_note.pack(side="left")
        self.v_s.trace_add("write", lambda *a: self.range_changed())
        self.v_e.trace_add("write", lambda *a: self.range_changed())
        self.range_changed()
        # 直し方（v1.55.0）。選び直すと、その直し方で作り直す。起動している間は、前に選んだものを覚えておく
        nt = flick_note_read(path).get(f"{int(s)}-{int(e)}") if not os.path.exists(self.final) else None
        if nt and nt.get("mode") in dict(FLICK_MODES):          # 片づけた直しを作り直すとき：前と同じ直し方から始める（v1.72.0）
            app.flick_mode = nt["mode"]
        self.mode = tk.StringVar(value=getattr(app, "flick_mode", "flat"))
        mf = ttk.LabelFrame(w, text="直し方（選び直すと、作り直します）")
        mf.pack(fill="x", **pad)
        for key, label in FLICK_MODES:
            ttk.Radiobutton(mf, text=label, value=key, variable=self.mode, command=self.restart).pack(anchor="w", padx=8)
        self.about = ttk.Label(w, text="", foreground=ui_color("muted"), justify="left", wraplength=2 * FLICK_PV_W)
        self.about.pack(anchor="w", **pad)
        self.set_about()
        self.bar = ttk.Progressbar(w, maximum=1.0, length=2 * FLICK_PV_W)
        self.bar.pack(**pad)
        self.note = ttk.Label(w, text="準備しています…", justify="left", wraplength=2 * FLICK_PV_W)
        self.note.pack(anchor="w", **pad)
        cap = ttk.Frame(w); cap.pack(fill="x", padx=10)
        ttk.Label(cap, text="今のまま", font=app.font_bold).pack(side="left")
        ttk.Label(cap, text="ならしたあと", font=app.font_bold).pack(side="right")
        self.pv_w, self.pv_h = FLICK_PV_W, int(FLICK_PV_W * 3 / 4)
        self.canvas = tk.Canvas(w, width=2 * FLICK_PV_W, height=self.pv_h, bg="black", highlightthickness=0)
        self.canvas.pack(padx=10)
        self.graph = tk.Canvas(w, width=2 * FLICK_PV_W, height=90, bg="#101418", highlightthickness=0)
        self.graph.pack(padx=10, pady=(4, 0))
        self.graph.bind("<Button-1>", self.on_graph)
        self.graph.bind("<B1-Motion>", self.on_graph)
        self.graph_cap = ttk.Label(w, text="グラフ：画面の明るさ（赤 ＝ 今のまま・水色 ＝ ならしたあと）",
                                   foreground=ui_color("muted"))
        self.graph_cap.pack(anchor="w", padx=10)
        self.b_play = ttk.Button(row, text="▶ 再生（くり返し）", command=self.toggle_play, state="disabled")
        self.b_play.pack(side="left")
        self.pos_label = ttk.Label(row, text="")
        self.pos_label.pack(side="left", padx=10)
        self.win.after(1, lambda: add_tips(self.win, TIPS_FLICK, self, TIPS_FLICK_NAMED))      # 部品ごとの説明（v1.64.0）
        self.b_use = ttk.Button(row2, text="この直しを使う", command=self.use, state="disabled")
        self.b_use.pack(side="right")
        ttk.Button(row2, text="やめる（何も変えない）", command=self.cancel).pack(side="right", padx=6)
        threading.Thread(target=self.work, args=(0, self.tmp, self.mode.get()), daemon=True).start()
        self.fit()
        self.tick()

    GUIDE = ("再生して、点滅が残っていないか・字や絵がおかしくなっていないかを見てください。"
             "よければ「この直しを使う」を押します（エンコードのとき、この区間だけ、ならした動画に差しかわります）。\n")

    def work_area(self):
        """画面の、タスクバーを除いた上と下（取れなければ目安）"""
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                r = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0) and r.bottom - r.top > 200:
                    return r.top, r.bottom
            except Exception:
                pass
        return 0, self.win.winfo_screenheight() - 50

    def fit(self):
        """窓を画面の高さに収める（v1.57.1）。足りない分だけ絵を小さくし、それでも足りなければ、直し方の説明文をしまう"""
        w = self.win
        top, bottom = self.work_area()
        room = bottom - top - 40                 # 40 = 窓の題の帯と、少しのゆとり
        full, low = int(FLICK_PV_W * 3 / 4), 200
        if not self.about.winfo_manager():
            self.about.pack(anchor="w", padx=10, pady=4, before=self.bar)
        if not self.graph_cap.winfo_manager():
            self.graph_cap.pack(anchor="w", padx=10, after=self.graph)
        if self.note_full:
            self.note.config(text=self.note_full)
        def others():                            # 絵のほかに要る高さ
            w.update_idletasks()
            return w.winfo_reqheight() - int(self.canvas.cget("height"))
        rest = others()
        if room - rest < low:
            self.about.pack_forget()
            rest = others()
        if room - rest < low:                    # まだ足りなければ、いつも同じ説明の文だけを省く（数字と、気をつける点は残す）
            self.graph_cap.pack_forget()
            if self.note_full:
                self.note.config(text=(self.note_full + "\n").replace(self.GUIDE, "").rstrip("\n"))
            rest = others()
        h = max(90, min(full, room - rest))
        if h != self.pv_h:
            self.pv_h, self.pv_w = h, int(round(h * 4 / 3))
            self.canvas.config(width=2 * self.pv_w, height=h)
            if self.res and self.res["shots"]:
                self.show()
        w.maxsize(w.winfo_screenwidth(), max(300, room))
        w.update_idletasks()
        need = min(w.winfo_reqheight(), room) + 40
        if w.winfo_ismapped() and w.winfo_y() + need > bottom:            # 下にはみ出す位置なら、上へずらす
            w.geometry(f"+{max(0, w.winfo_x())}+{max(top, bottom - need)}")

    def set_head(self):
        self.head.config(text=f"{os.path.basename(self.path)}\n区間：{fmt_tc(self.s, self.fps)} 〜 {fmt_tc(self.e, self.fps)}"
                              f"（#{self.s} 〜 #{self.e}・{self.e - self.s + 1} コマ）")

    def toggle_range(self):
        """「範囲を変える」の欄を出す／しまう。窓の高さは fit() が画面に収める"""
        if self.rangef.winfo_manager():
            self.rangef.pack_forget()
            self.b_more.config(text="範囲を変える ▼")
            self.fit()
            return
        self.rangef.pack(fill="x", padx=10, pady=4, after=self.headf)
        self.b_more.config(text="範囲を変える ▲")
        self.fit()

    def range_typed(self):
        """欄に入っている開始・終了（コマ番号か時間）。読めなければ None"""
        out = []
        for v in (self.v_s, self.v_e):
            try:
                out.append(parse_position(v.get().strip().lstrip("#"), self.fps, self.nframes))
            except ValueError:
                return None
        return tuple(out)

    def range_changed(self):
        t = self.range_typed()
        if t is None:
            self.range_note.config(text="コマ番号か、時間（例 0:25:57.5）で入れてください。")
            self.b_range.config(state="disabled")
            return
        s, e = t
        same = (s, e) == (self.s, self.e)
        if e <= s:
            self.range_note.config(text="終了が、開始より前になっています。")
        else:
            d = f"{s - self.s:+d}" if s != self.s else "そのまま"
            d2 = f"{e - self.e:+d}" if e != self.e else "そのまま"
            self.range_note.config(text=f"{fmt_tc(s, self.fps)} 〜 {fmt_tc(e, self.fps)}・{e - s + 1} コマ（{fmt_dur((e - s + 1) / self.fps)}）"
                                        + ("" if same else f"　開始 {d}・終了 {d2} コマ"))
        self.b_range.config(state="disabled" if same or e <= s else "normal")

    def nudge(self, var, d):
        try:
            n = parse_position(var.get().strip().lstrip("#"), self.fps, self.nframes)
        except ValueError:
            n = self.s if var is self.v_s else self.e
        var.set(str(max(0, min(self.nframes - 1, int(n) + d))))

    def range_here(self, var):
        """下の絵で今見ている位置を、開始（か終了）にする"""
        if self.res and self.res["shots"]:
            var.set(str(self.s + self.pos))

    def apply_range(self):
        """欄の範囲で作り直す。印（app.flicks）は、「この直しを使う」を押すまで変えない"""
        t = self.range_typed()
        if t is None or t[1] <= t[0] or t == (self.s, self.e):
            return
        s, e = t
        sec = (e - s + 1) / self.fps
        if sec > FLICK_MAX_SEC:
            messagebox.showinfo(APP_TITLE, f"この範囲は {fmt_dur(sec)} あります。1回にならせるのは {FLICK_MAX_SEC:.0f} 秒までです。", parent=self.win)
            return
        mine = [self.orig] + list(self.replaces)
        hit = [(a, b) for a, b in (tuple(x) for x in self.app.flicks.get(self.path, []))
               if (a, b) not in mine and a <= e and s <= b]
        if hit:
            names = "、".join(f"#{a} 〜 #{b}" for a, b in sorted(hit))
            messagebox.showinfo(APP_TITLE, f"ほかの「揺れをならす範囲」（{names}）と重なります。\n重ならない所までにしてください。", parent=self.win)
            return
        self.s, self.e = s, e
        self.final = flick_path(self.path, s, e)
        self.v_s.set(str(s)); self.v_e.set(str(e))
        self.set_head()
        self.restart()
        self.range_changed()

    def set_about(self):
        self.about.config(text=(
            "前後の「ふだんの明るさ」に合わせて戻します。本編の演出の光も消してしまうので、揺れの前後だけの短い範囲で使います。"
            if self.mode.get() == "picture" else
            "場面が変わった直後に全体が浮いて（沈んで）、すぐ落ちつく所に使います。範囲は、切りかわりのコマから、落ちついたあとまで。"
            "ずっと同じ物が映っている平らな所で測り、範囲の終わりの明るさに合わせます。"
            if self.mode.get() == "lift" else
            "地の明るさが変わらないはずの場面（白い地に字が流れる など）だけに使えます。絵が動く場面には向きません。"))

    def restart(self):
        """直し方を選び直した：今の作業をやめて、選んだ直し方で作り直す"""
        self.app.flick_mode = self.mode.get()
        self.set_about()
        old = self.tmp
        self.run += 1
        self.tmp = f"{self.final}.{os.getpid()}-{self.sn}-{self.run}.part"
        self.res, self.done, self.playing, self.pos = None, False, False, 0
        self.note_full = ""
        self.b_play.config(state="disabled", text="▶ 再生（くり返し）")
        self.b_use.config(state="disabled")
        self.bar.config(value=0)
        self.note.config(text="準備しています…", foreground="")
        self.canvas.delete("all")
        self.graph.delete("all")
        self.pos_label.config(text="")
        self.remove_later(old)
        threading.Thread(target=self.work, args=(self.run, self.tmp, self.mode.get()), daemon=True).start()

    def remove_later(self, name):
        # 書いている途中の ffmpeg が終わってから消す（少し待ってからも、もう一度）
        def rm(k=0):
            try:
                if os.path.exists(name):
                    os.remove(name)
            except OSError:
                if k < 10:
                    self.app.root.after(500, lambda: rm(k + 1))
        self.app.root.after(200, rm)
        self.app.root.after(3000, rm)

    def work(self, run, tmp, mode):
        try:
            ff, probe = self.ff, self.probe
            if not ff:
                raise RuntimeError("「通常用ffmpeg」が見つかりません。「④ エンコード」で選んでください。")
            st = flick_stream(probe or "ffprobe", self.path)
            if isinstance(st, str):
                raise RuntimeError(st)
            w, h, fps = st
            res = flick_make(ff, self.path, self.s, self.e, self.nframes, w, h, fps, tmp, mode=mode,
                             progress=lambda f, t: self.q.put(("prog", f, t, run)),
                             stop=lambda: self.stop or run != self.run)
            self.q.put(("done", res, run))
        except InterruptedError:
            self.q.put(("stopped", run))
        except Exception as ex:
            self.q.put(("error", str(ex), run))

    def tick(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[-1] != self.run:          # 選び直す前の回の知らせ
                    continue
                if m[0] == "prog":
                    self.bar.config(value=m[1])
                    self.note.config(text=m[2])
                elif m[0] == "done":
                    self.finish(m[1])
                elif m[0] == "error":
                    self.bar.config(value=0)
                    self.note.config(text="できませんでした：\n" + m[1], foreground=ui_color("bad"))
                    self.fit()
                elif m[0] == "stopped":
                    return
        except queue.Empty:
            pass
        if self.playing and self.res:
            self.pos = (self.pos + 1) % len(self.res["shots"])
            self.show()
        try:
            self.win.after(33 if self.playing else 100, self.tick)
        except tk.TclError:
            pass

    def finish(self, res):
        self.res = res
        self.done = True
        self.bar.config(value=1.0)
        text, warn = flick_result_text(res, self.GUIDE)
        text = self.note_full = text.rstrip("\n")
        self.note.config(text=text, foreground=ui_color("note") if warn else "")
        if res["shots"]:
            self.b_play.config(state="normal")
            self.draw_graph()
            self.show()
        self.b_use.config(state="normal")
        self.fit()

    def draw_graph(self):
        g, r = self.graph, self.res
        g.delete("all")
        W, H = 2 * FLICK_PV_W, 90
        b, a = r["before"], r["after"]
        lo, hi = min(min(b), min(a)) - 2, max(max(b), max(a)) + 2
        def pts(x):
            out = []
            for i, v in enumerate(x):
                out += [i * (W - 1) / max(len(x) - 1, 1), H - 4 - (v - lo) / (hi - lo) * (H - 8)]
            return out
        if len(b) > 1:
            g.create_line(*pts(b), fill="#ff6b6b")
            g.create_line(*pts(a), fill="#5fd0e8")
        g.create_line(0, 0, 0, H, fill="#ffffff", tags="cur")

    def on_graph(self, event):
        if not (self.res and self.res["shots"]):
            return
        n = len(self.res["shots"])
        self.pos = max(0, min(n - 1, int(event.x / (2 * FLICK_PV_W) * n)))
        self.show()

    def show(self):
        shots = self.res["shots"]
        if not shots:
            return
        img = Image.open(io.BytesIO(shots[self.pos])).resize((2 * self.pv_w, self.pv_h))
        self.photo = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        self.canvas.create_line(self.pv_w, 0, self.pv_w, self.pv_h, fill="#ffffff")
        x = self.pos * (2 * FLICK_PV_W - 1) / max(len(shots) - 1, 1)
        self.graph.coords("cur", x, 0, x, 90)
        n = self.s + self.pos
        self.pos_label.config(text=f"{fmt_tc(n, self.fps)}（#{n}）")

    def toggle_play(self):
        self.playing = not self.playing
        self.b_play.config(text="■ 止める" if self.playing else "▶ 再生（くり返し）")

    def use(self):
        try:
            os.replace(self.tmp, self.final)
        except OSError as ex:
            messagebox.showerror(APP_TITLE, f"ならした動画を置けませんでした：\n{ex}", parent=self.win)
            return
        olds = list(self.replaces)
        now = (self.s, self.e)
        if now != self.orig:               # 窓の中で範囲を変えた：前の範囲の印（と、ならした動画）を、新しい範囲に入れかえる
            olds.append(self.orig)
            fl = [tuple(x) for x in self.app.flicks.get(self.path, [])]
            if now not in fl:
                self.app.flicks[self.path] = fl + [now]
        self.app.flick_replaced(self.path, [x for x in olds if x != now])
        self.close()
        self.app.flick_changed(f"明るさの揺れをならした動画を作りました（{os.path.basename(self.final)}）。エンコードのとき、この区間に使います。")

    def cancel(self):
        self.stop = True
        self.close()
        if self.drop_on_cancel and self.app.cur_path == self.path and not flick_ready(self.path, *self.orig):
            self.app.flick_drop(*self.orig, ask=False)
        self.remove_later(self.tmp)

    def close(self):
        self.playing = False
        self.app.flick_win = None
        try:
            self.win.destroy()
        except tk.TclError:
            pass


FLICK_REDO_FPS = {"flat": 260.0, "picture": 26.0, "lift": 130.0}      # やり直しにかかる時間の見当（1 秒に何コマ。パソコンとディスクで大きく変わる）


def flick_redo_seconds(places):
    """やり直しにかかる時間の見当（秒）。places ＝ [(頭, 終わり, 直し方か None)]"""
    return sum((e - s + 1 + 2 * FLICK_MARGIN) / FLICK_REDO_FPS.get(m, 12.0) + (e - s + 1) / 300.0 + 2.0 for s, e, m in places)


def flick_redo_kind(app_keep, path, s, e):
    """ならした 1か所の様子：(作ってあるか, 直し方か None, 古い計算か, 前の直しに戻した所か)"""
    f, ready = flick_path(path, s, e), flick_ready(path, s, e)
    made = flick_made(f) if ready else None
    now = bool(made and FLICK_ALGO.get(made[0]) == made[1])
    kept = bool(ready and app_keep.get(f) == file_mtime(f))
    return ready, (made[0] if made else None), bool(ready and not now and not kept), kept


def flick_redo_one(ff, probe, path, s, e, n, mode, marked, say, prog, halt, keep="one"):
    """ならした 1か所を、同じ範囲・同じ直し方で作り直して、入れかえる（前のものは「….前」に残す）。やり直しの窓と AI連携の両方から使う。
    marked() ＝ まだその範囲の印があるか・say(dict) ＝ 途中の知らせ・prog(割合, 文)・halt() ＝ 止めるか"""
    final, old = flick_path(path, s, e), flick_old(path, s, e)
    say({"how": "作り直しています…"})
    prog(0.0, "動画の形式を調べています…")
    st = flick_stream(probe or "ffprobe", path)
    if isinstance(st, str):
        raise RuntimeError(st)
    w, h, fps = st
    if not n:
        raise RuntimeError("動画の長さを調べられませんでした")
    if not mode:
        prog(0.0, "前にどちらの直し方で作ったかを調べています…")
        mode = flick_which(ff, path, s, e, n, w, h, fps, final, halt)
        say({"mode": mode})
    tmp = f"{final}.{os.getpid()}-redo.part"
    try:
        res = flick_make(ff, path, s, e, n, w, h, fps, tmp, progress=prog, stop=halt, mode=mode, want_shots=False,
                         rect=flick_rect(final) if mode == "lift" else None, fade=flick_fade(final) if mode == "lift" else 0)      # 測る場所を決めてあった所は、同じ場所で
        if avi_total_frames(tmp) != e - s + 1:
            raise RuntimeError("出来た動画のコマ数が合いません")
        x0, x1, was = int(w * 0.08), int(w * 0.92), []
        for buf in _flick_frames(ff, final, 0, e - s + 1, w, h, fps):       # 前のものの、明るさの動き（比べるため）
            y = np.frombuffer(buf, np.uint8, w * h).reshape(h, w)
            was += [float(y[k::2, x0:x1].mean()) for k in (0, 1)]
        if halt():
            raise InterruptedError
        if not marked():
            raise RuntimeError("途中で、この範囲の印が外されました")
        if keep == "all" and os.path.exists(old):                         # 前の直しを全部残す：もっと前のものは「.前.2」「.前.3」…へ（v1.72.0）
            k = 2
            while os.path.exists(f"{old}.{k}"):
                k += 1
            os.replace(old, f"{old}.{k}")
        for t in range(6):                                                # ほかで読んでいる最中のことがあるので、少し待つ
            try:
                os.replace(final, old)
                break
            except OSError:
                if t == 5:
                    raise
                time.sleep(1.0)
        try:
            os.replace(tmp, final)
        except OSError:
            os.replace(old, final)
            raise
        if keep == "none":                                                # 前の直しを残さない（v1.72.0）
            try:
                os.remove(old)
            except OSError:
                pass
    finally:
        for t in range(6):
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
                break
            except OSError:
                time.sleep(0.5)
    b, c, a = flick_wob(res["before"]), flick_wob(was) if len(was) == len(res["after"]) else None, flick_wob(res["after"])
    same = c is not None and np.abs(np.array(was) - np.array(res["after"])).max() < 0.02
    worse = c is not None and a > c * 1.2 + 0.5
    how = "済・前と同じ" if same else "※前より大きめ" if worse else "済"
    how += f"　揺れ {b:.1f} → {a:.1f}" + ("" if c is None or same else f"（前 {c:.1f}）")
    return {"how": how, "on": False, "mode": mode,
            "done": True, "worse": worse, "bad": False}


class FlickRedoWindow:
    """「ならした所を、まとめてやり直す」の窓（v1.62.0）。一覧の動画の、ならした範囲を、同じ範囲・同じ直し方のまま、今の版の計算で作り直す。
    入れかえる前のものは、窓を閉じるまで横に残しておき、見比べて、前のものに戻せる。元の動画は変えない"""

    def __init__(self, app):
        self.app = app
        self.ff, self.probe = app.tool("ffmpeg"), app.tool("ffprobe")
        self.q = queue.Queue()
        self.stop, self.job, self.th = False, False, None
        self.rows, self.shots, self.pos, self.playing, self.view = {}, [], 0, False, 0
        self.path0 = app.cur_path if app.cur_path in app.files else None      # 開いたときに選んでいた作品（v1.71.0）
        self.scope = tk.StringVar(value="one" if self.path0 else "all")
        w = self.win = tk.Toplevel(app.root)
        w.title("ならした所を、まとめてやり直す")
        w.transient(app.root)
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.pw, self.ph = 280, 210
        W = 3 * self.pw
        pad = dict(padx=10, pady=4)
        foot = ttk.Frame(w); foot.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        self.win.after(1, lambda: add_tips(self.win, TIPS_REDO, self, TIPS_REDO_NAMED))      # 部品ごとの説明（v1.64.0）
        self.b_run = ttk.Button(foot, text="☑ の所をやり直す", command=self.start)
        self.b_run.pack(side="right")
        ttk.Button(foot, text="閉じる", command=self.close).pack(side="right", padx=6)
        self.b_back = ttk.Button(foot, text="選んだ所を、前の直しに戻す", command=self.back, state="disabled")
        self.b_back.pack(side="left")
        ttk.Button(foot, text="その場所へ移動", command=self.goto).pack(side="left", padx=6)
        ttk.Label(w, text="ならした所を、範囲と直し方はそのままで、今の版の計算で作り直します。元の動画は変えません。\n"
                          "前のものは、この窓を閉じるまで残るので、見比べて戻せます。部品にマウスを置くと、説明が出ます。",
                  foreground=ui_color("muted"), justify="left", wraplength=W).pack(anchor="w", **pad)
        self.bar = ttk.Progressbar(w, maximum=1.0, length=W)
        self.bar.pack(**pad)
        self.note = ttk.Label(w, text="", justify="left", wraplength=W)
        self.note.pack(anchor="w", **pad)
        crow = ttk.Frame(w); crow.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Label(crow, text="やり直す作品：").pack(side="left")
        nm = os.path.basename(self.path0) if self.path0 else ""
        self.r_one = ttk.Radiobutton(crow, text="今選んでいる作品だけ" + (f"（{nm if len(nm) <= 28 else nm[:26] + '…'}）" if nm else ""),
                                     variable=self.scope, value="one", command=self.rescope, state="normal" if self.path0 else "disabled")
        self.r_one.pack(side="left")
        self.r_all = ttk.Radiobutton(crow, text=f"一覧の全部（{len(app.files)} 作品）", variable=self.scope, value="all", command=self.rescope)
        self.r_all.pack(side="left", padx=10)
        srow = ttk.Frame(w); srow.pack(fill="x", padx=10)
        self.c_keep = ttk.Combobox(srow, state="readonly", width=10, values=[t for _k, t in FLICK_OLD_KEEPS])
        self.c_keep.set(dict(FLICK_OLD_KEEPS)[app.flick_old_keep])
        self.c_keep.pack(side="right")
        self.c_keep.bind("<<ComboboxSelected>>", lambda e: self.set_keep())
        ttk.Label(srow, text="前の直しを残す数：").pack(side="right")
        ttk.Button(srow, text="古い計算の所だけ ☑", command=self.mark_old).pack(side="left")
        ttk.Button(srow, text="全部 ☑", command=lambda: self.mark_all(True)).pack(side="left", padx=6)
        ttk.Button(srow, text="全部 ☐", command=lambda: self.mark_all(False)).pack(side="left")
        lrow = ttk.Frame(w); lrow.pack(fill="x", **pad)
        self.tree = ttk.Treeview(lrow, columns=("on", "name", "at", "mode", "how"), show="headings", height=8, selectmode="browse")
        for c, t, wd in (("on", "やり直す", 70), ("name", "動画", 170), ("at", "範囲", 180), ("mode", "直し方", 100), ("how", "様子", W - 540)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=wd, anchor="w", stretch=False)
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.pick())
        self.tree.bind("<Double-Button-1>", lambda e: self.goto())
        cap = ttk.Frame(w); cap.pack()
        self.caps = []
        for i in range(3):
            f = ttk.Frame(cap, width=self.pw, height=22); f.pack(side="left"); f.pack_propagate(False)
            lb = ttk.Label(f, text="", font=app.font_bold); lb.pack()
            self.caps.append(lb)
        self.canvas = tk.Canvas(w, width=W, height=self.ph, bg="black", highlightthickness=0)
        self.canvas.pack(padx=10)
        vrow = ttk.Frame(w); vrow.pack(fill="x", padx=10, pady=(4, 0))
        self.b_play = ttk.Button(vrow, text="▶ 見比べる", command=self.toggle_play, state="disabled")
        self.b_play.pack(side="left")
        self.pos_label = ttk.Label(vrow, wraplength=W - 130, justify="left", text="一覧から選んで「見比べる」を押すと、くり返し再生します。", foreground=ui_color("muted"))
        self.pos_label.pack(side="left", padx=10)
        self.fill()
        self.tick()

    MODE = {"flat": "地が 1色", "picture": "絵のある場面", "lift": "動く場面の頭の浮き"}

    # ---- 一覧
    def fill(self):
        """一覧を作り直す。☑ は、最初は 1つも付けない（v1.62.1。今の仕上がりで良い所を、うっかり作り直さないように）"""
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        one = self.scope.get() == "one" and self.path0
        for path in ([self.path0] if one else self.app.files):      # 今選んでいる作品だけなら、ほかの作品のファイルは読まない（v1.71.0）
            for s, e in sorted(tuple(x) for x in self.app.flicks.get(path, [])):
                ready, mode, old, kept = flick_redo_kind(self.app.flick_keep, path, s, e)
                now = ready and not old and not kept
                r = {"path": path, "s": s, "e": e, "ready": ready, "mode": mode, "on": False, "old": old,
                     "fps": (self.app.finfo.get(path) or {}).get("fps") or 29.97,
                     "how": "まだ作っていません（対象外）" if not ready else
                            "もう今の版の計算です" if now else "前の直しに戻した所" if kept else "前の版で作ったもの"}
                i = str(len(self.rows))
                self.rows[i] = r
                self.tree.insert("", "end", iid=i)
                self.show_row(i)
        n, m = len(self.rows), sum(r["old"] for r in self.rows.values())
        self.note.config(text=("この作品には、ならした所がまだありません。ほかの作品もやり直すなら、上で「一覧の全部」を選んでください。" if one else
                               "ならした所が、まだありません。") if not n else
                         f"ならした範囲は {n} か所。前の版の計算で作ったものは {m} か所です。今の仕上がりで良い所は、やり直さなくて大丈夫です。\n"
                         "やり直したい所にだけ ☑ を付けてください（新しい計算のほうが必ず良くなるとは限りません）。" if m else
                         f"ならした範囲は {n} か所。前の版の計算で作ったものは、ありません。", foreground="")

    def show_row(self, i):
        r = self.rows[i]
        self.tree.item(i, values=("" if not r["ready"] else "☑" if r["on"] else "☐", os.path.basename(r["path"]),
                                  f"{fmt_tc(r['s'], r['fps'])} 〜 {fmt_tc(r['e'], r['fps'])}",
                                  self.MODE.get(r["mode"], "調べて決めます") if r["ready"] else "", r["how"]))

    def on_click(self, ev):
        i = self.tree.identify_row(ev.y)
        if i and not self.job and self.tree.identify_column(ev.x) == "#1" and self.rows[i]["ready"]:
            self.rows[i]["on"] = not self.rows[i]["on"]
            self.show_row(i)

    def set_keep(self):
        """前の直しを残す数を変えた（次のやり直しから。設定に覚える）"""
        self.app.flick_old_keep = {t: k for k, t in FLICK_OLD_KEEPS}.get(self.c_keep.get(), "one")
        self.app.save_settings()

    def rescope(self):
        """やり直す作品の選び方を変えた（v1.71.0）"""
        if self.job:
            return
        self.unview()
        self.fill()
        self.pick()

    def mark_old(self):
        """古い計算で作った所にだけ ☑（前の直しに戻した所には付けない）"""
        if self.job:
            return
        for i, r in self.rows.items():
            r["on"] = bool(r["old"])
            self.show_row(i)
        if not any(r["old"] for r in self.rows.values()):
            self.note.config(text="古い計算で作った所は、ありません。", foreground="")

    def mark_all(self, on):
        if self.job:
            return
        for i, r in self.rows.items():
            r["on"] = on and r["ready"]
            self.show_row(i)

    # ---- やり直す
    def start(self):
        if self.job:
            self.stop = True
            self.note.config(text="中止しています…")
            return
        todo = [i for i in self.rows if self.rows[i]["on"]]
        if not todo:
            self.note.config(text="やり直す所に ☑ を付けてください。", foreground="")
            return
        if not self.ff:
            self.note.config(text="「通常用ffmpeg」が見つかりません。「④ エンコード」で選んでください。", foreground=ui_color("bad"))
            return
        if self.app.running:
            messagebox.showinfo(APP_TITLE, "エンコード中です。ならした動画を使っているので、終わってから押してください。", parent=self.win)
            return
        if self.app.flick_win:
            messagebox.showinfo(APP_TITLE, "「明るさの揺れをならす」の窓を閉じてから押してください。", parent=self.win)
            return
        if self.app.mcp_acts.busy():
            messagebox.showinfo(APP_TITLE, "AI連携の仕事が動いています。終わってから押してください。", parent=self.win)
            return
        rows = [self.rows[i] for i in todo]
        sec = flick_redo_seconds([(r["s"], r["e"], r["mode"]) for r in rows])
        if not messagebox.askokcancel(
                APP_TITLE, f"{len({r['path'] for r in rows})} 作品・{len(rows)} か所をやり直します。\n"
                           f"だいたい {fmt_dur(sec)} かかります（見当です。パソコンとディスクの速さで変わります）。\n\n"
                           "途中で「中止」を押すと、止められます（もう入れかわった所は、そのままです）。", parent=self.win):
            return
        self.unview()
        for i in todo:                            # 長さと速さは、画面のスレッドで調べておく（まだ開いていない動画のため）
            info = self.app.info_for(self.rows[i]["path"]) or {}
            self.rows[i]["n"] = info.get("nframes") or 0
            self.rows[i]["keep"] = self.app.flick_old_keep
            self.rows[i]["fps"] = info.get("fps") or self.rows[i]["fps"]
        self.job, self.stop, self.t0 = True, False, time.time()
        for b in (self.r_one, self.r_all):
            b.config(state="disabled")
        self.b_run.config(text="中止")
        self.b_back.config(state="disabled")
        self.th = threading.Thread(target=self.work, args=([(i, dict(self.rows[i])) for i in todo],), daemon=True)
        self.th.start()

    def work(self, todo):
        total = sum(r["e"] - r["s"] + 1 + 2 * FLICK_MARGIN for _i, r in todo)
        past, bad, good = 0, 0, 0
        try:
            for k, (i, r) in enumerate(todo):
                size = r["e"] - r["s"] + 1 + 2 * FLICK_MARGIN
                name = f"{k + 1} / {len(todo)} か所目（{os.path.basename(r['path'])}  {fmt_tc(r['s'], r['fps'])} 〜）"
                try:
                    out = self.one(i, r, lambda f, t: self.q.put(("prog", (past + size * f) / total, name, t)))
                    good += 1
                    self.q.put(("row", i, out))
                except InterruptedError:
                    raise
                except Exception as ex:      # 1か所の失敗で、残りを止めない（失敗した所は、前のものがそのまま残る）
                    bad += 1
                    self.q.put(("row", i, {"how": "できませんでした（前のまま）：" + " ".join(str(ex).split())[:120], "bad": True}))
                past += size
            self.q.put(("end", good, bad, False))
        except InterruptedError:
            self.q.put(("end", good, bad, True))

    def one(self, i, r, prog):
        """1か所を作り直して、入れかえる"""
        path, s, e = r["path"], r["s"], r["e"]
        return flick_redo_one(self.ff, self.probe, path, s, e, r["n"], r["mode"],
                              marked=lambda: (s, e) in [tuple(x) for x in self.app.flicks.get(path, [])],
                              say=lambda d: self.q.put(("row", i, d)), prog=prog, halt=lambda: self.stop, keep=r.get("keep", "one"))

    def tick(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "prog":
                    self.bar.config(value=m[1])
                    left = ""
                    if m[1] > 0.03 and time.time() - self.t0 > 5:
                        left = f"　残り およそ {fmt_dur((time.time() - self.t0) * (1 - m[1]) / m[1])}"
                    if not self.stop:
                        self.note.config(text=f"{m[2]}　{m[3]}{left}", foreground="")
                elif m[0] == "row":
                    r = self.rows[m[1]]
                    r.update(m[2])
                    self.show_row(m[1])
                    self.tree.see(m[1])
                    if m[2].get("done"):
                        self.changed(r["path"])
                elif m[0] == "end":
                    self.end(*m[1:])
                elif m[0] == "shots" and m[1] == self.view:
                    self.shots, self.pos = m[2], 0
                    if self.shots:
                        self.playing = True
                        self.b_play.config(text="■ 止める", state="normal")
                    else:
                        self.b_play.config(state="normal", text="▶ 見比べる")
                        self.pos_label.config(text="絵を取り出せませんでした。")
        except queue.Empty:
            pass
        if self.playing and self.shots:
            self.show()
            self.pos = (self.pos + 1) % len(self.shots)
        try:
            self.win.after(33 if self.playing else 100, self.tick)
        except tk.TclError:
            pass

    def changed(self, path):
        self.app.scan_marks()
        if path == self.app.cur_path:
            self.app.flick_changed()

    def end(self, good, bad, stopped):
        self.job = False
        self.r_all.config(state="normal")
        self.r_one.config(state="normal" if self.path0 else "disabled")
        self.b_run.config(text="☑ の所をやり直す")
        self.bar.config(value=0 if stopped else 1.0)
        for i, r in self.rows.items():
            if r["how"] == "作り直しています…":
                r["how"] = "中止しました（前のまま）"
                self.show_row(i)
        w = sum(bool(r.get("worse")) for r in self.rows.values())
        t = ("中止しました。" if stopped else "終わりました。") + f"やり直した所：{good} か所"
        t += f"・できなかった所：{bad} か所（前のまま使います）" if bad else ""
        t += f"\n揺れの残りが前より大きめの所が {w} か所あります（目安）。選んで「見比べる」で確かめてください。" if w else ""
        self.note.config(text=t, foreground=ui_color("note") if bad or w else "")
        self.app.status.config(text=f"ならした所をやり直しました（{good} か所）。エンコードには、新しいものを使います。" if good else "やり直しを中止しました。" if stopped else "")
        self.pick()

    # ---- 見比べる・戻す
    def picked(self):
        sel = self.tree.selection()
        return self.rows.get(sel[0]) if sel else None

    def unview(self):
        self.view += 1
        self.playing, self.shots, self.pos = False, [], 0
        self.canvas.delete("all")
        self.b_play.config(text="▶ 見比べる", state="disabled")
        self.pos_label.config(text="")

    def pick(self):
        if self.job:
            return
        self.unview()
        r = self.picked()
        old = bool(r and os.path.exists(flick_old(r["path"], r["s"], r["e"])))
        self.b_back.config(state="normal" if old else "disabled")
        self.b_play.config(state="normal" if r and r["ready"] and self.ff else "disabled")
        if r and r.get("bad"):                    # 長い理由は、一覧では切れるので下に出す
            self.pos_label.config(text=r["how"])
        for lb, t in zip(self.caps, ("元のまま", "前の直し", "今の直し") if old else ("元のまま", "今の直し", "")):
            lb.config(text=t)

    def toggle_play(self):
        if self.shots:
            self.playing = not self.playing
            self.b_play.config(text="■ 止める" if self.playing else "▶ 見比べる")
            return
        r = self.picked()
        if not r or self.job:
            return
        self.b_play.config(state="disabled")
        self.pos_label.config(text="絵を取り出しています…")
        threading.Thread(target=self.load, args=(self.view, dict(r)), daemon=True).start()

    def load(self, view, r):
        """元・前・今の絵を並べた、小さな絵の列を作る"""
        out = []
        try:
            st = flick_stream(self.probe or "ffprobe", r["path"])
            if not isinstance(st, str):
                w, h, fps = st
                n, old = r["e"] - r["s"] + 1, flick_old(r["path"], r["s"], r["e"])
                src = [(r["path"], r["s"])] + ([(old, 0)] if os.path.exists(old) else []) + [(flick_path(r["path"], r["s"], r["e"]), 0)]
                for bufs in zip(*(_flick_frames(self.ff, f, a, n, w, h, fps) for f, a in src)):
                    if view != self.view:
                        return
                    im = Image.fromarray(np.concatenate([_flick_small(b, w, h) for b in bufs], axis=1))
                    bio = io.BytesIO()
                    im.resize((self.pw * len(bufs), self.ph)).save(bio, "JPEG", quality=88)
                    out.append(bio.getvalue())
        except Exception:
            pass
        self.q.put(("shots", view, out))

    def show(self):
        r = self.picked()
        if not r:
            return
        self.photo = ImageTk.PhotoImage(Image.open(io.BytesIO(self.shots[self.pos])))
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        for k in (1, 2):
            self.canvas.create_line(k * self.pw, 0, k * self.pw, self.ph, fill="#ffffff")
        n = r["s"] + self.pos
        self.pos_label.config(text=f"{fmt_tc(n, r['fps'])}（#{n}）")

    def back(self):
        r = self.picked()
        if not r or self.job:
            return
        if self.app.running:
            messagebox.showinfo(APP_TITLE, "エンコード中です。終わってから押してください。", parent=self.win)
            return
        self.unview()
        self.win.update_idletasks()
        final, old = flick_path(r["path"], r["s"], r["e"]), flick_old(r["path"], r["s"], r["e"])
        for t in range(10):                       # 見比べるために読んでいた ffmpeg が終わるのを、少し待つ
            try:
                os.replace(old, final)
                break
            except OSError as ex:
                if t == 9:
                    messagebox.showerror(APP_TITLE, f"前の直しに戻せませんでした：\n{ex}", parent=self.win)
                    self.pick()
                    return
                time.sleep(0.2)
        r.update(how="前の直しに戻しました", worse=False)
        self.app.flick_keep[final] = file_mtime(final)        # 次に開いたとき、勝手に ☑ を付けない（作り直すと日時が変わるので、自然に消える）
        self.app.save_settings()
        self.show_row(self.tree.selection()[0])
        self.changed(r["path"])
        self.pick()

    def goto(self):
        r = self.picked()
        if not r or r["path"] not in self.app.files:
            return
        if self.app.cur_path != r["path"]:
            self.app.listbox.selection_set(())
            self.app.select_index(self.app.files.index(r["path"]))
        def go(k=0):
            if self.app.cur_path == r["path"] and self.app.cur_info():
                self.app.goto_frame(r["s"])
            elif k < 50:
                self.app.root.after(100, lambda: go(k + 1))
        go()

    # ---- 閉じる
    def halt(self):
        """やり直しを止めて、作りかけが片づくのを待つ（アプリを終わらせるとき）"""
        self.stop = True
        if self.th is not None:
            self.th.join(timeout=8)

    def close(self):
        if self.job:
            if messagebox.askyesno(APP_TITLE, "やり直しの途中です。中止しますか？\n\n（もう入れかわった所は、そのままです）", parent=self.win):
                self.stop = True
            return
        olds = [f for f in (flick_old(r["path"], r["s"], r["e"]) for r in self.rows.values()) if os.path.exists(f)]      # 一覧に出している作品の分
        if olds:
            mb = sum(os.path.getsize(f) for f in olds) / 1e6
            a = messagebox.askyesnocancel(
                APP_TITLE, f"入れかえる前の直しが {len(olds)} 本（約 {mb:,.0f}MB）残っています。消して閉じますか？\n\n"
                           "はい ＝ 消して閉じる（もう前の直しには戻せません）\n"
                           "いいえ ＝ 残して閉じる（この窓をもう一度開けば、見比べたり、戻したりできます）", parent=self.win)
            if a is None:
                return
            self.unview()
            if a:
                self.remove(olds)
        self.view += 1
        self.playing = False
        self.app.flick_redo_win = None
        self.win.destroy()

    def remove(self, names, k=0):
        left = []
        for f in names:
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
            except OSError:
                left.append(f)
        if left and k < 10:                       # 見比べるために読んでいた ffmpeg が終わってから、もう一度
            self.app.root.after(500, lambda: self.remove(left, k + 1))


class App:
    def __init__(self, root):
        apply_ui_theme(root, read_ui_theme())      # 部品を作る前に、見た目（色）を決める
        self.root = root
        root.title(APP_TITLE)
        # 画面に収まる大きさにする（ノートPCなど、画面が低くても下のボタンが隠れないように）
        global PREVIEW_MAX_W, PREVIEW_MAX_H
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        ww, wh = min(1720, sw - 30), min(980, sh - 110)   # 左の列（設定）と右の列（プレビュー）が並んで収まる幅
        root.geometry(f"{ww}x{wh}+10+10")
        root.minsize(min(1060, ww), min(600, wh))        # 録画タブのボタンが切れない幅（v1.24.2 までは 1000）
        PREVIEW_MAX_H = max(200, min(360, wh - 640))      # 低い画面では、プレビュー画像を小さくする
        PREVIEW_MAX_W = int(PREVIEW_MAX_H * 4 / 3)

        self.files = []
        self.cuts = {}             # 動画のパス → [(開始フレーム, 終了フレーム), ...]
        self.flicks = {}           # 動画のパス → 明るさの揺れをならす区間 [(開始, 終了)]（v1.52.0）
        self.flick_win = None
        self.flick_mode = "flat"   # 「明るさの揺れをならす」の直し方（起動している間だけ覚える。v1.55.0）
        self.flick_redo_win = None # 「ならした所を、まとめてやり直す」の窓（v1.62.0）
        self.flick_scans = {}      # 動画のパス → 「動画全体から、明るさの揺れを探す」の結果（起動している間だけ覚える。v1.53.0）
        self.flick_scan_win = None
        self.flick_scan_job = False
        self.head_win, self.head_job = None, False     # 「場面の頭の明るさを直す」の窓・調べている間（v1.58.0）
        self.covers = {}           # 動画のパス → mp4 に付けるサムネの画像（無ければ付けない）
        self.fsets = {}            # 動画のパス → その動画の設定（FILE_KEYS の分）
        self.marks = {}            # 動画のパス → チェックする場面（フレーム番号のリスト）
        self.mflags = {}           # 動画のパス → {フレーム: {"b": 黒は演出, "w": 白は演出}}
        self.skins = {}            # 動画のパス → 肌の見本 [[フレーム, x(0-1), y(0-1)], ...]
        self.whites = {}           # 動画のパス → 白・グレーの見本（色かぶり用。形は肌の見本と同じ）
        self.scans = {}            # 動画のパス → 動画全体を調べた結果（無いと分かったものは None）
        self.assistant = None      # 補正アシスタントのウインドウ
        self.frame_cache = {}      # 取り出した1コマの控え（同じ場面をすぐ出すため）
        self._batch_running = False
        self.clip = None           # 「設定をコピー」で覚えた設定
        self._loading = False      # 動画を選び替えて設定欄を書き換えている最中か
        self._save_job = None
        self.flick_old_keep = "one"   # やり直したとき、前の直しをいくつ残すか（none・one・all。v1.72.0）
        self.flick_clean_win = None
        self.flick_keep = {}          # 「まとめてやり直す」で前の直しに戻した、ならした動画 {場所: 更新日時}（v1.62.1）
        self.prev_list, self.prev_auto = [], False     # 前の一覧（load_settings が入れる）／次の起動で自動で戻すか
        self.mcp, self.mcp_win, self.mcp_q = None, None, queue.Queue()     # AI とつなぐ窓口（ベータ。v1.64.0）
        self.mcp_count, self.mcp_last, self.mcp_error = 0, "", ""
        self.mcp_act_last = ""
        self.mcp_act = read_mcp_act_setting()      # AI に操作も許すか（v1.68.0。はじめは切）
        self.mcp_acts = McpActs(self)              # AI からの操作（揺れを探す・ならす・外す）。読むだけの道具とは分けてある
        self.flick_checks, self.flick_checking, self.sheet_busy = {}, False, False     # ならした結果の検査（v1.65.0。起動している間だけ覚える）
        self.vars = {}
        for key, val in DEFAULTS.items():
            self.vars[key] = tk.BooleanVar() if isinstance(val, bool) else tk.StringVar()
            self.vars[key].set(val)
        self.load_settings()
        self.record = self.load_record()

        # プレビュー・カット編集用の状態
        self.raw = None            # 取り出した元の1コマ(PIL)
        self.frame_key = None
        self.cur_path = None
        self.finfo = {}            # パス → {"fps":…, "nframes":…}
        self.pend = {"s": None, "e": None}
        self.pos = tk.DoubleVar(value=0.0)
        self.before_img = self.after_img = None
        self.job = None

        # エンコード用の状態
        self.running = False
        self.cancel_flag = False
        self.proc = None
        self.cur_tmp = None       # エンコード中の、途中のファイル名
        self.q = queue.Queue()

        self._covering = False     # できている mp4 に、サムネを付けている最中か
        self._awake = False        # 自動のスリープを止めているか
        self._closing = False      # 録画を止めて、ファイルが閉じるのを待っているか（閉じたら、窓を閉じる）
        self.recorder = None       # 録画タブの中身（タブを初めて開いたときに作る。機器につなぐのも、そのとき）
        self._tab_saved = None
        self._rec_mark = False
        self.build_ui()
        self.add_tooltips()
        self.update_edit_label()
        self.update_states()
        self.refresh_preview()
        # 前回使っていたタブで開く（はじめては、エンコード）
        want = load_rec_settings().get("last_tab")
        self._tab_saved = "rec" if want == "rec" else "enc"
        self.pages.select(self.tab_rec if want == "rec" else self.tab_enc)
        self.pages.bind("<<NotebookTabChanged>>", lambda e: self.on_tab())
        if want == "rec":
            root.after(100, self.on_tab)

        for key, var in self.vars.items():
            var.trace_add("write", lambda *a, k=key: self.on_var(k))

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.watch_awake()

    # ---------- ツールチップ
    def add_tooltips(self):
        """画面の部品を順に見て、対応する説明をツールチップとして付ける"""
        var_names = {str(v): k for k, v in self.vars.items()}

        def var_key(w):
            try:
                return var_names.get(str(w.cget("textvariable")))
            except tk.TclError:
                return None

        def walk(w):
            yield w
            for c in w.winfo_children():
                yield from walk(c)

        for w in walk(self.root):
            cls = w.winfo_class()
            tip = None
            if cls in ("TButton", "TCheckbutton", "TRadiobutton", "Button", "Checkbutton"):
                try:
                    text = str(w.cget("text"))
                except tk.TclError:
                    text = ""
                if text == "選ぶ…":            # 同じ文字のボタンは、隣の入力欄で見分ける
                    for sib in w.master.winfo_children():
                        k = var_key(sib)
                        if k in TIP_CHOOSE:
                            tip = TIP_CHOOSE[k]
                            break
                else:
                    tip = TIPS_BY_TEXT.get(text)
            elif cls in ("TEntry", "Entry", "TSpinbox", "Spinbox", "TCombobox"):
                tip = TIPS_BY_VAR.get(var_key(w))
            if tip:
                ToolTip(w, tip)

        # 文字のない部品
        ToolTip(self.listbox, "追加した動画の一覧です。右の列は、その動画の設定の要約です。\n"
                              "選んだ動画の設定が ② に出て、② を変えると、選んでいる動画にだけ反映されます。\n"
                              "Ctrl／Shift で複数選ぶと、変えた項目だけ選んだ全部にまとめて反映されます（Ctrl+A で全部選択）。\n"
                              "設定はファイル名ごとに自動で記録され、同じ名前の動画を次に追加したときに戻ります。\n"
                              "ここに動画やフォルダをドラッグ＆ドロップしても追加できます。")
        ToolTip(self.e_jump, "移動したい場面を入れて Enter。\n"
                             "数字だけならフレーム番号（例：18743）、「:」を入れると時間（例：10:25.4、1:02:03）です。")
        ToolTip(self.marklist, "覚えた場面のリストです。クリックすると、その場面へ移動します。")
        ToolTip(self.cb_preset, "保存してあるプリセットです。選んでから「選んだ動画に適用」を押します。")
        ToolTip(self.edit_label, "② の設定が、どの動画に反映されるかを表示しています。")
        ToolTip(self.img_label, "押している間は「補正前」、離すと「補正後（Levels/Tweak/色かぶりの見本）」を表示します。\n"
                                "押したあとは ←→ キーで1コマ、Shift+←→ で1秒移動できます。")
        ToolTip(self.scale, "動画の中の位置です。動かして離すと、その場面を表示します。")
        ToolTip(self.seglist, "残す区間のリストです。開始点だけ決めて追加＝そこから最後まで／終了点だけ＝先頭からそこまで。\n"
                              "左端の □ を押すと、その区間だけ 24p化（QTGMC＋SRestore）が ☑ オン／□ オフになります。\n"
                              "下から上に流れる文字（警告文・スクロールするクレジット）の区間はオフのまま（59.94p）にします。\n"
                              "区間名をダブルクリックすると、その区間の開始位置へ移動します。右クリックで、直す・分ける・つなげる。")
        ToolTip(self.preview, "今の設定で作られる avs の中身です（一覧で選んだ動画の分）。")

    # ---------- プレビューの大きさ
    def schedule_fit_preview(self):
        if self._pv_job:
            self.root.after_cancel(self._pv_job)
        self._pv_job = self.root.after(120, self.fit_preview)

    def pane_limits(self):
        """境目を動かせる範囲と、動かしていないときの位置。表示がくずれない広さより、小さくはしない"""
        total_w, total_h = self.hpane.winfo_width(), self.vpane.winfo_height()
        f5, holder = self.pv_box, self.pv_holder
        other_h = f5.winfo_reqheight() - holder.winfo_reqheight()          # 絵のほか（つまみ・ボタン）の高さ
        rows_w = max([c.winfo_reqwidth() for c in f5.winfo_children() if c not in (holder, self.note)]
                     + [self.tabs.winfo_reqwidth()])
        side = PANE_PAD_L + PANE_PAD_R
        min_rw = rows_w + 16 + side                                        # ボタンの行が切れない幅
        max_rw = max(min_rw, total_w - PANE_LEFT_MIN)
        min_top = other_h + PANE_IMG_MIN_H
        max_top = max(min_top, total_h - PANE_TABS_MIN)
        # 自動：今までと同じ決め方（下のタブが全部見える高さを残して、絵をできるだけ大きく）
        h_auto = total_h - other_h - self.tabs.winfo_reqheight() - 14
        w_auto = max(320, min(int(h_auto * 4 / 3), self.root.winfo_width() - 1120, 960))
        rw = self.pane_w if self.pane_w else max(min_rw, w_auto + 24 + side)
        top = self.pane_h if self.pane_h else other_h + int(w_auto * 3 / 4) + 6
        rw = max(min_rw, min(rw, max_rw))
        top = max(min_top, min(top, max_top))
        return total_w, total_h, other_h, side, rw, top

    def fit_preview(self):
        """右の列の広さ（境目の位置）に合わせて、プレビューの絵をできるだけ大きくする"""
        self._pv_job = None
        try:
            if self.hpane.winfo_width() < 300 or self.vpane.winfo_height() < 150:
                return
            total_w, total_h, other_h, side, rw, top = self.pane_limits()
            if abs(self.hpane.sashpos(0) - (total_w - rw)) > 1:
                self.hpane.sashpos(0, total_w - rw)
            if abs(self.vpane.sashpos(0) - top) > 1:
                self.vpane.sashpos(0, top)
            w = min(rw - side - 24, int((top - other_h - 6) * 4 / 3), PANE_IMG_MAX_W)
            w = max(w, 160)
            h = int(w * 3 / 4)
            if abs(w - self.pv_w) < 6 and abs(h - self.pv_h) < 6:
                return
            self.pv_w, self.pv_h = w, h
            self.pv_holder.config(width=w, height=h)
            self.img_label.config(wraplength=max(120, w - 40))
            self.note.config(wraplength=max(200, rw - side - 30))
            self.render_preview()
            self.root.after_idle(self.fit_main)
        except (tk.TclError, AttributeError):
            pass

    def on_sash(self, which, done=False):
        """境目をつまんで動かした：その広さを覚えて、絵の大きさを合わせる（離したときに、設定に残す）"""
        try:
            if which == "w":
                self.pane_w = max(1, self.hpane.winfo_width() - self.hpane.sashpos(0))
            else:
                self.pane_h = max(1, self.vpane.sashpos(0))
        except tk.TclError:
            return
        if done:
            try:                                    # 覚えるのは、実際に取れる広さ（動かせる範囲に収めたあと）
                rw, top = self.pane_limits()[4:6]
                if which == "w":
                    self.pane_w = rw
                else:
                    self.pane_h = top
            except (tk.TclError, AttributeError):
                pass
            self.fit_preview()
            self.schedule_save()
        else:
            self.schedule_fit_preview()

    def reset_sash(self, which):
        """境目をダブルクリック：自動の広さに戻す"""
        if which == "w":
            self.pane_w = 0
        else:
            self.pane_h = 0
        self.root.after(150, lambda: (self.fit_preview(), self.schedule_save()))

    # ---------- ③④ をたたむ
    def toggle_enc(self):
        self.vars["show_enc"].set(not self.vars["show_enc"].get())
        self.apply_enc_visible()

    def apply_enc_visible(self):
        show = bool(self.vars["show_enc"].get())
        self.b_enc_toggle.config(text="▼" if show else "▶")
        if show:
            self.enc_body.pack(fill="x")
        else:
            self.enc_body.pack_forget()
        self.update_enc_summary()
        self.root.after_idle(self.fit_main)

    def update_enc_summary(self):
        if not hasattr(self, "enc_summary"):
            return
        v = self.vars
        if v["show_enc"].get():
            self.enc_summary.config(text="（▼ を押すとたためます）")
            return
        where = "動画と同じフォルダ" if v["out_mode"].get() == "same" else (v["out_dir"].get() or "（フォルダ未指定）")
        nff = sum(1 for k in ("ffmpeg", "ffmpeg24") if v[k].get() and os.path.isfile(v[k].get()))
        self.enc_summary.config(text=f"保存先：{where} ／ CQ {v['cq'].get()} ／ ffmpeg {nff}/2 指定済み")

    # ---------- 画面づくり
    def fit_main(self):
        self.lcol.fit()
        self.rcol.fit()

    def on_main_wheel(self, event):
        """マウスのある列だけを上下にスクロールする（数字欄・リスト・スライダーの上は除く）"""
        try:
            cls = event.widget.winfo_class()
            if cls in ("Spinbox", "TSpinbox", "Entry", "TEntry", "TCombobox", "Text",
                       "Treeview", "Listbox", "TScale", "Scale"):
                return
            cols = [self.lcol, self.rcol]
            if self.recorder is not None:           # 録画タブの右の列
                cols.append(self.recorder.scol)
            if self.assistant is not None:          # 補正アシスタントの右の列
                cols.append(self.assistant.scol)
            for col in cols:
                if col.owns(event.widget):
                    col.scroll(event.delta)
                    return
        except Exception:
            pass

    def build_ui(self):
        root = self.root
        # 太字の見出しは、画面のふつうの文字と同じ書体で太くする
        # （書体名を空にすると、古い書体が代わりに使われて字の間隔がおかしくなるため）
        self.font_bold = tkfont.nametofont("TkDefaultFont").copy()
        self.font_bold.configure(weight="bold")
        pad = {"padx": 10, "pady": 5}
        v = self.vars

        # 上にタブ：「録画」と「エンコード」（v1.25.0 から。エンコードのタブの中身は、今までのメインの画面のまま）
        self.style_main_tabs()
        self.pages = ttk.Notebook(self.root, style="Main.TNotebook")
        self.pages.pack(fill="both", expand=True)
        self.tab_rec = ttk.Frame(self.pages)
        self.tab_enc = ttk.Frame(self.pages)
        self.pages.add(self.tab_rec, text="録画")
        self.pages.add(self.tab_enc, text="エンコード")
        # タブの並びの右の空いた所に：更新・使い方・版番号（v1.38.0 から。どちらのタブからでも押せるように。前はエンコードのタブの下）
        top = ttk.Frame(self.root)
        top.place(relx=1.0, x=-10, y=5, anchor="ne")
        self.upd_note = ttk.Label(top, text="", foreground=ui_color("note"))
        self.upd_note.pack(side="left", padx=(0, 8))
        self.v_theme = tk.StringVar(value=UI_THEMES[ui_theme_key()]["label"])
        self.c_theme = ttk.Combobox(top, textvariable=self.v_theme, state="readonly", width=22,
                                    values=[UI_THEMES[k]["label"] for k in UI_THEME_ORDER])
        self.c_theme.pack(side="left", padx=(0, 8))
        self.c_theme.bind("<<ComboboxSelected>>", lambda e: self.set_ui_theme())
        ToolTip(self.c_theme, "見た目（色）を選びます。選ぶと、その場で変わります。\n"
                              "「これまでの見た目」にすると、v1.38.0 までと同じ見た目に戻ります。\n"
                              "録画やエンコードの中身には、関係しません。")
        self.b_mcp = ttk.Button(top, text="AI連携…", width=9, command=self.open_mcp)
        self.b_mcp.pack(side="left", padx=(0, 8))
        ToolTip(self.b_mcp, "Claude などの AI のアプリから、このソフトの状態を読めるようにします（ベータ版）。\n"
                            "AI ができるのは読むことだけで、設定・動画・録画は変えられません。はじめはオフです。")
        self.ver_label = ttk.Label(top, text=f"v{APP_VERSION}", foreground=ui_color("faint"))
        self.ver_label.pack(side="left", padx=(0, 6))
        self.b_update = ttk.Button(top, text="更新を確認", command=self.check_update)
        self.b_update.pack(side="left", padx=(0, 4))
        ttk.Button(top, text="使い方", command=self.open_help).pack(side="left")
        self.new_version = None        # 起動時の確認で見つけた、新しい版の番号（無ければ None）
        root = self.tab_enc           # ここから下は、エンコードのタブの中に作る

        # 一番下の実行ボタンは、画面が低くても必ず見えるよう、ウィンドウの下に固定する
        bottom = ttk.Frame(root)
        bottom.pack(side="bottom", fill="x", padx=10, pady=(2, 10))

        holder = ttk.Frame(root)
        holder.pack(side="top", fill="both", expand=True)
        try:
            bg = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        except Exception:
            bg = "#f0f0f0"
        # 左の列（動画・設定）と右の列（プレビュー・場面・カット編集）は、別々にスクロールする。
        # 右の列は、ふつうの画面なら全部収まるので、スクロールバーは出ない
        # v1.50.0 から：列の境目（左右）と、プレビューと下のタブの境目（上下）は、つまんで動かせる。
        # 動かしていない間は、今までどおり窓の大きさから自動で決める（境目をダブルクリックすると、自動に戻る）
        self.hpane = ttk.PanedWindow(holder, orient="horizontal")
        self.hpane.pack(side="top", fill="both", expand=True)
        self.lcol = ScrollColumn(self.hpane, bg, fill_width=True)
        self.hpane.add(self.lcol.outer, weight=1)
        rside = ttk.Frame(self.hpane)
        self.hpane.add(rside, weight=0)
        self.vpane = ttk.PanedWindow(rside, orient="vertical")
        self.vpane.pack(fill="both", expand=True, padx=(PANE_PAD_L, PANE_PAD_R), pady=5)
        self.right_top = ttk.Frame(self.vpane)          # 上：画像プレビュー
        self.vpane.add(self.right_top, weight=0)
        self.rcol = ScrollColumn(self.vpane, bg, fill_width=True)      # 下：タブ（収まらないときは、縦にスクロール）
        self.vpane.add(self.rcol.outer, weight=1)
        self.canvas, self.main = self.lcol.canvas, self.lcol.inner
        self.right = self.rcol.inner
        self.pane_w, self.pane_h = read_panes()         # 自分で決めた広さ（0 ＝ 自動）
        for pane, which in ((self.hpane, "w"), (self.vpane, "h")):
            pane.bind("<B1-Motion>", lambda e, k=which: self.on_sash(k), add="+")
            pane.bind("<ButtonRelease-1>", lambda e, k=which: self.on_sash(k, True), add="+")
            pane.bind("<Double-Button-1>", lambda e, k=which: self.reset_sash(k), add="+")
        root.bind_all("<MouseWheel>", self.on_main_wheel, add="+")
        main = self.main

        self.left = ttk.Frame(main)
        self.left.pack(side="left", fill="both", expand=True)
        left = self.left

        # --- 1. ファイル一覧
        f1 = ttk.LabelFrame(left, text="① 動画ファイル（ここにドラッグ＆ドロップ。複数OK）")
        f1.pack(fill="both", expand=False, **pad)

        inner = ttk.Frame(f1)
        inner.pack(fill="both", expand=True, padx=6, pady=6)

        cols = ("name", "mode", "levels", "tweak", "ccd")
        self.listbox = ttk.Treeview(inner, columns=cols, show="headings", height=6,
                                    selectmode="extended")
        for c, title, w, st in (("name", "ファイル名", 300, True), ("mode", "処理", 120, False),
                                ("levels", "明るさ", 90, False), ("tweak", "色", 130, False),
                                ("ccd", "CCD", 50, False)):
            self.listbox.heading(c, text=title, anchor="w")
            self.listbox.column(c, width=w, minwidth=40, stretch=st, anchor="w")
        sb = ttk.Scrollbar(inner, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        btns = ttk.Frame(inner)
        btns.grid(row=0, column=2, sticky="n", padx=(8, 0))
        ttk.Button(btns, text="ファイルを追加…", command=self.add_dialog).pack(fill="x", pady=2)
        ttk.Button(btns, text="選んだものを削除", command=self.remove_selected).pack(fill="x", pady=2)
        ttk.Button(btns, text="全部クリア", command=self.clear_all).pack(fill="x", pady=2)
        inner.columnconfigure(0, weight=1)

        self.hint = ttk.Label(f1, foreground=ui_color("muted"))
        self.hint.pack(anchor="w", padx=8, pady=(0, 6))
        self.b_prev = ttk.Button(f1, command=self.restore_prev_list)      # 前の一覧があるときだけ出す（v1.56.0）
        ToolTip(self.b_prev, "前にこのアプリを閉じたとき、一覧に入っていた動画を入れ直します。\n"
                             "動画ごとの設定・残す区間・覚えた場面は、いつもどおり記録から戻ります。\n"
                             "見つからない動画（ドライブを外している など）は飛ばします。")
        self.update_hint()
        self.root.after(400, self.offer_prev_list)

        self.listbox.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        self.listbox.bind("<Delete>", lambda e: self.remove_selected())
        self.listbox.bind("<Control-a>", lambda e: (self.listbox.selection_set(self.files), "break")[1])

        if HAS_DND:
            for w in (self.root, self.listbox):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self.on_drop)

        # --- 2. 設定
        f2 = ttk.LabelFrame(left, text="② 設定（チェックを外すとその処理はしません）")
        f2.pack(fill="x", **pad)
        f2.columnconfigure(1, weight=1)
        self.f2 = f2

        # どの動画の設定を編集しているか
        hrow = ttk.Frame(f2)
        hrow.grid(row=0, column=0, columnspan=3, sticky="ew", padx=8, pady=(4, 0))
        self.edit_label = ttk.Label(hrow, text="", font=self.font_bold)
        self.edit_label.pack(side="left")
        ttk.Button(hrow, text="補正アシスタント…", command=self.open_assistant).pack(side="right")
        mrow = ttk.Frame(f2)
        mrow.grid(row=1, column=0, columnspan=3, sticky="ew", padx=8)
        self.mixed_label = ttk.Label(mrow, text="", foreground=ui_color("bad"))
        self.mixed_label.pack(side="left")
        # v1.63.4 までここにあった「この範囲の明るさの揺れをならす…」は、右の列の「明るさの揺れ」のタブへ移した（v1.64.0）

        # コピー・貼り付け・全部に適用
        crow = ttk.Frame(f2)
        crow.grid(row=2, column=0, columnspan=3, sticky="w", padx=8, pady=(2, 2))
        ttk.Button(crow, text="設定をコピー", command=self.copy_settings).pack(side="left")
        self.b_paste = ttk.Button(crow, text="選んだ動画に貼り付け", command=self.paste_settings,
                                  state="disabled")
        self.b_paste.pack(side="left", padx=4)
        ttk.Button(crow, text="全部の動画に適用", command=self.apply_to_all).pack(side="left", padx=(4, 0))

        # プリセット
        prow = ttk.Frame(f2)
        prow.grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=(2, 6))
        ttk.Label(prow, text="プリセット").pack(side="left")
        self.preset_var = tk.StringVar()
        self.cb_preset = ttk.Combobox(prow, textvariable=self.preset_var, state="readonly", width=28)
        self.cb_preset.pack(side="left", padx=6)
        ttk.Button(prow, text="選んだ動画に適用", command=self.apply_preset).pack(side="left")
        ttk.Button(prow, text="今の設定を保存…", command=self.save_preset).pack(side="left", padx=4)
        ttk.Button(prow, text="プリセットを削除", command=self.delete_preset).pack(side="left")
        self.refresh_presets()

        ttk.Separator(f2).grid(row=4, column=0, columnspan=3, sticky="ew", padx=8, pady=(0, 4))

        r = 5
        ttk.Label(f2, text="読み込み方法").grid(row=r, column=0, sticky="w", padx=8, pady=4)
        ttk.Combobox(f2, textvariable=v["source"], values=SOURCE_CHOICES,
                     state="readonly", width=26).grid(row=r, column=1, sticky="w", pady=4)
        ttk.Label(f2, text="※aviならAviSource、mp4/mkvなどはLWLibavVideoSource",
                  foreground=ui_color("muted")).grid(row=r, column=2, sticky="w", padx=8)

        r += 1
        ttk.Checkbutton(f2, text="インターレース解除",
                        variable=v["deint"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        if v["deint_by"].get() not in DEINT_BYS:
            v["deint_by"].set(DEINT_BYS[0])
        self.cb_deint_by = ttk.Combobox(row, textvariable=v["deint_by"], values=DEINT_BYS, state="readonly", width=28)
        self.cb_deint_by.pack(side="left", padx=(0, 10))
        ToolTip(self.cb_deint_by,
                "インターレース解除のやり方です。\n\n"
                "KFMDeint：今までと同じ。NVIDIA のグラフィックボード（CUDA）と AviSynth Neo が要ります。\n\n"
                "QTGMC：NVIDIA が無くても動きます。24p化と同じく、AviSynth+ 3.7.5 の側で動かすので、\n"
                "「プラグインのフォルダ」と「24p用ffmpeg」を使います（SRestore は要りません）。\n"
                "CPU だけで動かすので遅く、絵の出方も KFMDeint と少し違います。\n"
                "24p化する区間がある動画は、どちらを選んでも QTGMC で処理します（今までと同じ）。")
        ttk.Label(row, text="フィールド順").pack(side="left")
        self.cb_field = ttk.Combobox(row, textvariable=v["field"], values=["TFF", "BFF"],
                                     state="readonly", width=6)
        self.cb_field.pack(side="left", padx=6)
        ttk.Label(row, text="（VHS は TFF）", foreground=ui_color("muted")).pack(side="left")

        r += 1
        ttk.Checkbutton(f2, text="アニメを24pにする（QTGMC＋SRestore）",
                        variable=v["anime24"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        ttk.Label(row, text="プラグインのフォルダ").pack(side="left")
        self.e_plug = ttk.Entry(row, textvariable=v["plug24"], width=22)
        self.e_plug.pack(side="left", padx=6)
        r += 1       # 説明は、欄の横ではなく下の行に出す（横に並べると、窓の幅によって右が切れた）
        ttk.Label(f2, text="※区間があるときは、右の「カット編集」の ☑ が優先です。"
                           "ここは、全体か、新しく登録する区間の初期値です。",
                  foreground=ui_color("muted"), justify="left", wraplength=480
                  ).grid(row=r, column=1, columnspan=2, sticky="w", pady=(0, 2))

        r += 1
        self.c_sync = ttk.Checkbutton(f2, text="映像を音声に合わせる（試験）", variable=v["av_sync"])
        self.c_sync.grid(row=r, column=0, sticky="w", padx=8, pady=4)
        self.c_sync_mode = ttk.Combobox(f2, textvariable=v["av_sync_mode"], values=SYNC_MODES, state="readonly", width=30)
        self.c_sync_mode.grid(row=r, column=1, columnspan=2, sticky="w")
        ToolTip(self.c_sync_mode, "合わせ方を選びます。どちらも、音声は変えません。録ったファイルも変えません。\n"
                                  "・コマを抜く・足す：ずれが 4 分の 3 コマを超えた所で、映像を 1 コマ抜きます（足します）。\n"
                                  "　できあがりの速さの表示は、ふつうの値（29.97 など）のままです\n"
                                  "・速さを合わせる：コマは 1 つも抜かず・足さず、映像の速さの表示を、録画のときに測った値にします\n"
                                  "　（たとえば 毎秒 29.97003 → 29.97015 コマ）。ずれが一定の速さで増える録画\n"
                                  "　（「ドライバを通さずに録る」の録画）に向いています。できあがりの速さの表示が、半端な値になります")
        r += 1
        self.sync_note = ttk.Label(f2, text="", foreground=ui_color("muted"), wraplength=560, justify="left")
        self.sync_note.grid(row=r, column=1, columnspan=2, sticky="w")
        ToolTip(self.c_sync, "「録画」で録った動画用です。録画ファイルの横にある録画の記録（.録画の記録.json）を使って、\n"
                             "映像と音声が少しずつずれていく分を、映像のコマを抜く・足すことで合わせます。\n"
                             "音声は変えません。録ったファイルも変えません（avs の中だけで行うので、外せば元に戻ります）。\n"
                             "コマを抜いた・足した所では、動きが一瞬カクッとすることがあります。\n"
                             "どこで何コマ調整するかは、右の説明と、作った avs の中に書かれます。\n"
                             "録画の記録がない動画（ほかのソフトで録ったものなど）では、何もしません。")

        r += 1
        ttk.Checkbutton(f2, text="明るさ補正（Levels）",
                        variable=v["levels"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        self.levels_entries = []
        def lv(label, key, step=1, lo=0, hi=255, dec=0):
            ttk.Label(row, text=label).pack(side="left", padx=(6, 2))
            e = make_spin(row, v[key], step, lo, hi, dec, width=5)
            e.pack(side="left")
            self.levels_entries.append(e)
        ttk.Label(row, text="入力").pack(side="left")
        lv("黒", "in_low"); lv("白", "in_high")
        lv("　ガンマ", "gamma", 0.05, 0.1, 5.0, 2)
        ttk.Label(row, text="　出力").pack(side="left")
        lv("黒", "out_low"); lv("白", "out_high")

        r += 1
        ttk.Checkbutton(f2, text="色相・彩度の補正（Tweak）",
                        variable=v["tweak"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        ttk.Label(row, text="色相").pack(side="left")
        self.e_hue = make_spin(row, v["hue"], 1, -180, 180, 0, width=6)
        self.e_hue.pack(side="left", padx=(2, 0))
        ttk.Label(row, text="（＋赤寄り／－緑寄り）", foreground=ui_color("muted")).pack(side="left", padx=(2, 12))
        ttk.Label(row, text="彩度").pack(side="left")
        self.e_sat = make_spin(row, v["sat"], 0.05, 0, 5, 2, width=6)
        self.e_sat.pack(side="left", padx=(2, 0))
        ttk.Label(row, text="（1.0＝そのまま）", foreground=ui_color("muted")).pack(side="left", padx=2)
        self.inherit_note = ttk.Label(row, text="", foreground=ui_color("note"))
        self.inherit_note.pack(side="left", padx=(8, 0))

        r += 1
        ttk.Checkbutton(f2, text="色かぶり補正",
                        variable=v["cast"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        self.cast_widgets = []
        for name_a, name_b, key in (("青", "黄", "cast_by"), ("緑", "マゼンタ", "cast_gm")):
            ttk.Label(row, text=name_a).pack(side="left")
            sc = make_cast_scale(row, v[key])
            sc.pack(side="left", padx=2)
            ttk.Label(row, text=name_b).pack(side="left")
            e = make_spin(row, v[key], 1, -100, 100, 0, width=5)
            e.pack(side="left", padx=(4, 14))
            self.cast_widgets += [sc, e]
        self.cast_note = ttk.Label(row, text="", foreground=ui_color("note"))
        self.cast_note.pack(side="left")

        r += 1
        ttk.Checkbutton(f2, text="色ノイズ除去（CCD）",
                        variable=v["ccd"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        ttk.Label(row, text="閾値").pack(side="left")
        self.e_ccd = make_spin(row, v["ccd_th"], 1, 0, 100, 0, width=6)
        self.e_ccd.pack(side="left", padx=(2, 0))
        ttk.Label(row, text="（VirtualDubのCCDと同じもの・ツールに内蔵。大きいほど強く効く）",
                  foreground=ui_color("muted")).pack(side="left", padx=6)

        r += 1
        ttk.Checkbutton(f2, text="リサイズ（Spline36Resize）",
                        variable=v["resize"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        row = ttk.Frame(f2); row.grid(row=r, column=1, columnspan=2, sticky="w")
        self.e_w = make_spin(row, v["width"], 8, 16, 8192, 0, width=7); self.e_w.pack(side="left")
        ttk.Label(row, text=" × ").pack(side="left")
        self.e_h = make_spin(row, v["height"], 8, 16, 8192, 0, width=7); self.e_h.pack(side="left")
        ttk.Label(row, text="（横 × 縦）", foreground=ui_color("muted")).pack(side="left", padx=6)

        r += 1
        ttk.Checkbutton(f2, text="色空間変換（BT.601 → BT.709）",
                        variable=v["color"]).grid(row=r, column=0, sticky="w", padx=8, pady=4)

        r += 1
        ttk.Label(f2, text="※数字の欄は、クリックして ↑↓キー（Shiftで5倍）かマウスホイールで増減できます。",
                  foreground=ui_color("muted")).grid(row=r, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 8))

        # --- 3・4. 保存先とエンコード（一度決めたらあまり触らないので、たためるようにする）
        enc_box = ttk.Frame(left)
        enc_box.pack(fill="x", padx=10, pady=(5, 0))
        ehead = ttk.Frame(enc_box)
        ehead.pack(fill="x")
        self.b_enc_toggle = ttk.Button(ehead, width=3, command=self.toggle_enc)
        self.b_enc_toggle.pack(side="left")
        ttk.Label(ehead, text="③ 保存先・④ エンコード（画質・ffmpeg の場所）",
                  font=self.font_bold).pack(side="left", padx=(6, 0))
        self.enc_summary = ttk.Label(ehead, text="", foreground=ui_color("muted"))
        self.enc_summary.pack(side="left", padx=(12, 0))
        self.enc_body = ttk.Frame(enc_box)
        epad = {"padx": 0, "pady": 5}

        f3 = ttk.LabelFrame(self.enc_body, text="③ avsとmp4の保存先")
        f3.pack(fill="x", **epad)
        ttk.Radiobutton(f3, text="動画と同じフォルダに保存", value="same",
                        variable=v["out_mode"]).grid(row=0, column=0, sticky="w", padx=8, pady=3)
        ttk.Radiobutton(f3, text="このフォルダに保存：", value="folder",
                        variable=v["out_mode"]).grid(row=1, column=0, sticky="w", padx=8, pady=3)
        self.e_out = ttk.Entry(f3, textvariable=v["out_dir"])
        self.e_out.grid(row=1, column=1, sticky="ew", padx=4)
        self.b_out = ttk.Button(f3, text="選ぶ…", command=self.choose_outdir)
        self.b_out.grid(row=1, column=2, padx=8, pady=3)
        f3.columnconfigure(1, weight=1)
        crow = ttk.Frame(f3); crow.grid(row=2, column=0, columnspan=3, sticky="ew", padx=8, pady=(3, 5))
        ttk.Label(crow, text="mp4 のサムネ（ジャケットなどの画像）：").pack(side="left")
        self.cover_label = ttk.Label(crow, text="なし", foreground=ui_color("muted"))
        self.cover_label.pack(side="left", padx=(2, 8))
        self.b_cover_file = ttk.Button(crow, text="できている mp4 に付ける…", command=self.cover_existing)
        self.b_cover_file.pack(side="right")
        self.b_cover_clear = ttk.Button(crow, text="外す", command=lambda: self.set_cover(""))
        self.b_cover_clear.pack(side="right", padx=4)
        self.b_cover = ttk.Button(crow, text="選ぶ…", command=self.choose_cover)
        self.b_cover.pack(side="right")
        for w, tip in ((self.b_cover, "一覧で選んでいる動画の mp4 に付ける画像を選びます。エンコードが終わったあとで、mp4 に付けます"
                                      "（エクスプローラーや再生ソフトのサムネになります）。映像と音声は変えません。"),
                       (self.b_cover_clear, "選んでいる動画のサムネの指定を外します（もう出来ている mp4 は変えません）。"),
                       (self.b_cover_file, "もうエンコードが終わっている mp4 に、あとから画像を付けます。映像と音声は変えずに写します"
                                           "（エンコードのやり直しは要りません）。")):
            ToolTip(w, tip)

        # --- 4. エンコード設定
        f_enc = ttk.LabelFrame(self.enc_body, text="④ エンコード（ffmpeg → mp4）")
        f_enc.pack(fill="x", **epad)
        row = ttk.Frame(f_enc); row.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Label(row, text="画質 CQ").pack(side="left")
        self.e_cq = make_spin(row, v["cq"], 1, 0, 51, 0, width=5)
        self.e_cq.pack(side="left", padx=(4, 0))
        ttk.Label(row, text="（小さいほど高画質・ファイルが大きい）", foreground=ui_color("muted")).pack(side="left", padx=6)
        row = ttk.Frame(f_enc); row.pack(fill="x", padx=8, pady=(2, 2))
        ttk.Label(row, text="エンコーダー").pack(side="left")
        self.c_encoder = ttk.Combobox(row, textvariable=v["encoder"], state="readonly", width=26,
                                      values=[lab for _, lab in ENCODERS])
        self.c_encoder.pack(side="left", padx=(4, 0))
        if encoder_key(v["encoder"].get()) == "auto" and v["encoder"].get() != ENCODER_LABEL["auto"]:
            v["encoder"].set(ENCODER_LABEL["auto"])
        self.enc_note = ttk.Label(row, text="", foreground=ui_color("muted"))
        self.enc_note.pack(side="left", padx=8)
        ToolTip(self.c_encoder,
                "映像の圧縮に使うものを選びます。\n"
                "「自動」は、NVIDIA → Intel → AMD → CPU の順に、このパソコンで使えるものを選びます。\n"
                "NVIDIA が使えるパソコンでは、今までと同じ設定でエンコードします。\n\n"
                "NVIDIA 以外では、「画質 CQ」の数字を目安としてそのまま使うので、\n"
                "同じ数字でも、画質やファイルの大きさは NVIDIA のときと同じにはなりません。\n"
                "インターレース解除は、「QTGMC」を選べば NVIDIA が無くても動きます（② の設定）。")
        row = ttk.Frame(f_enc); row.pack(fill="x", padx=8, pady=(2, 2))
        self.c_del_avs = ttk.Checkbutton(row, text="エンコードがうまく終わったら、avs を消す", variable=v["del_avs"])
        self.c_del_avs.pack(side="left")
        ToolTip(self.c_del_avs, "チェックすると、mp4 がうまく出来た動画の avs を消します。\n"
                                "失敗・中止した動画の avs は、原因を調べられるように残します。\n"
                                "「avsだけ作成」で作った avs は消しません。\n"
                                "設定は記録ファイルに残っているので、avs はいつでも作り直せます。")
        ttk.Label(f_enc, text="HEVC / Main10 / BT.709 / 音声はFLAC（圧縮レベル8）。avsを直接ffmpegに渡します。NVIDIA のときは NVENC p7。",
                  foreground=ui_color("muted")).pack(anchor="w", padx=8, pady=(0, 2))
        for label, key in (("通常用ffmpeg（Neo）", "ffmpeg"), ("24p用ffmpeg（3.7.5）", "ffmpeg24")):
            r_ = ttk.Frame(f_enc); r_.pack(fill="x", padx=8, pady=1)
            ttk.Label(r_, text=label, width=20).pack(side="left")
            ttk.Entry(r_, textvariable=v[key]).pack(side="left", fill="x", expand=True, padx=4)
            ttk.Button(r_, text="選ぶ…", command=lambda k=key: self.choose_ffmpeg(k)).pack(side="left")
        ttk.Label(f_enc, text="24p用は、AviSynth+ 3.7.5 の avisynth.dll と同じフォルダにある ffmpeg.exe を選びます。\n"
                              "24p化する部分を含む動画は、通常の部分もQTGMCで処理して、1本のavsでエンコードします。",
                  foreground=ui_color("muted"), justify="left").pack(anchor="w", padx=8, pady=(2, 6))

        if not all(v[k].get() and os.path.isfile(v[k].get()) for k in ("ffmpeg", "ffmpeg24")):
            v["show_enc"].set(True)          # ffmpeg の場所が決まっていないうちは、開いておく
        self.apply_enc_visible()

        # --- 5. avsの中身
        f4 = ttk.LabelFrame(left, text="作られるavsの中身（一覧で選んだファイルの分）")
        f4.pack(fill="both", expand=True, **pad)
        self.preview = tk.Text(f4, height=6, wrap="none", font=("Consolas", 10),
                               background="#f6f6f6", state="disabled")
        self.preview.pack(fill="both", expand=True, padx=6, pady=6)

        self.build_bottom(bottom)
        self.build_image_preview()
        self.tabs = ttk.Notebook(self.right)
        self.tabs.pack(fill="both", expand=True, pady=(8, 0))
        self.build_marks_panel()
        self.build_cut_panel()
        self.build_flick_panel()
        self.build_scope_panel()

    def build_bottom(self, bottom):
        """進捗バーと実行ボタン（画面が狭くても隠れないよう、一番下に固定）"""
        self.pbar = ttk.Progressbar(bottom, mode="determinate", maximum=100)
        self.pbar.pack(fill="x")
        self.status = ttk.Label(bottom, text="", wraplength=760, justify="left")
        self.status.pack(anchor="w", pady=2)
        brow = ttk.Frame(bottom)
        brow.pack(fill="x", pady=(2, 0))
        self.b_cancel = ttk.Button(brow, text="エンコードを中止", command=self.cancel_encode,
                                   state="disabled")
        self.b_cancel.pack(side="left")
        self.b_dshow = ttk.Button(brow, text="録画…", command=self.open_recorder)      # 録画はタブになったので、置かない（参照だけ残す）
        self.b_enc = ttk.Button(brow, text="avsを作成してエンコード",
                                command=lambda: self.make_all(True))
        self.b_enc.pack(side="right", ipadx=10, ipady=4)
        self.b_avs = ttk.Button(brow, text="avsだけ作成", command=lambda: self.make_all(False))
        self.b_avs.pack(side="right", padx=8, ipadx=6, ipady=4)

    def build_image_preview(self):
        f5 = ttk.LabelFrame(self.right_top, text="画像プレビュー（補正のかかり具合）")
        f5.pack(fill="both", expand=True)
        self.pv_box = f5

        self.pv_w, self.pv_h = PREVIEW_MAX_W, PREVIEW_MAX_H    # 画面の大きさに合わせて、あとで広げる
        self._pv_job = None
        holder = tk.Frame(f5, width=self.pv_w, height=self.pv_h, bg="#222")
        holder.pack_propagate(False)
        holder.pack(padx=8, pady=(8, 4))
        self.pv_holder = holder
        self.img_label = tk.Label(holder, bg="#222", fg="#ccc", wraplength=self.pv_w - 40,
                                  justify="center", cursor="hand2", takefocus=True)
        self.img_label.pack(expand=True)
        self.img_label.bind("<ButtonPress-1>", self._on_img_press)
        self.img_label.bind("<ButtonRelease-1>", lambda e: self.show_after())
        self.img_label.bind("<Leave>", lambda e: self.show_after())
        self.img_label.bind("<Left>", lambda e: self.step(-1))
        self.img_label.bind("<Right>", lambda e: self.step(+1))
        self.img_label.bind("<Shift-Left>", lambda e: self.step(-1, True))
        self.img_label.bind("<Shift-Right>", lambda e: self.step(+1, True))
        self.img_label.bind("<Home>", lambda e: self.goto_edge(False))
        self.img_label.bind("<End>", lambda e: self.goto_edge(True))

        self.state_label = ttk.Label(f5, text="", font=self.font_bold)
        self.state_label.pack(pady=(0, 2))

        # 残す区間の帯（下のつまみと同じ横の位置。区間ごとに色を変える。見るだけ）
        self.seg_bar = tk.Canvas(f5, height=SEG_BAR_H, bg=SEG_BAR_BG, highlightthickness=0, cursor="hand2")
        self.seg_bar.pack(fill="x", padx=8, pady=(2, 0))
        self.seg_bar.bind("<Configure>", lambda e: self.draw_seg_bar())
        self.seg_bar.bind("<Button-1>", self.on_seg_bar_click)
        ToolTip(self.seg_bar, "残す区間を、色で表しています（色と番号は「カット編集」の一覧と同じ）。\n"
                              "暗い所は、カットされる所です。区間が無いときは、全部が残ります。\n"
                              "黄色の印は、選んでいる途中の開始点・終了点、白い線は、今の位置です。\n"
                              "押すと、その位置へ移動します。")

        trow = ttk.Frame(f5)
        trow.pack(fill="x", padx=8, pady=2)
        self.scale = ttk.Scale(trow, from_=0, to=1, variable=self.pos,
                               orient="horizontal", command=self.on_slide)
        self.scale.pack(side="left", fill="x", expand=True)
        self.scale.bind("<ButtonRelease-1>", lambda e: self.load_frame())
        self.scale.bind("<KeyRelease>", lambda e: self.load_frame())

        self.time_label = ttk.Label(f5, text="", font=("Consolas", 10))
        self.time_label.pack(pady=(2, 0))

        jrow = ttk.Frame(f5)
        jrow.pack(pady=(2, 0))
        ttk.Label(jrow, text="移動先").pack(side="left")
        self.jump_var = tk.StringVar()
        self.e_jump = ttk.Entry(jrow, textvariable=self.jump_var, width=12)
        self.e_jump.pack(side="left", padx=4)
        self.e_jump.bind("<Return>", lambda e: self.jump_to())
        self.e_jump.bind("<KP_Enter>", lambda e: self.jump_to())
        ttk.Button(jrow, text="移動", width=6, command=self.jump_to).pack(side="left")
        ttk.Label(jrow, text="例：18743 / 10:25.4", foreground=ui_color("muted")).pack(side="left", padx=(6, 0))

        srow = ttk.Frame(f5)
        srow.pack(pady=4)
        b = ttk.Button(srow, text="|◀ 最初", width=7, command=lambda: self.goto_edge(False))
        b.pack(side="left", padx=2)
        ToolTip(b, "動画の最初のコマへ移動します（Home キーでも同じ）。")
        ttk.Button(srow, text="◀◀ 1秒", width=8, command=lambda: self.step(-1, True)).pack(side="left", padx=2)
        ttk.Button(srow, text="◀ 1コマ", width=8, command=lambda: self.step(-1)).pack(side="left", padx=2)
        ttk.Button(srow, text="1コマ ▶", width=8, command=lambda: self.step(+1)).pack(side="left", padx=2)
        ttk.Button(srow, text="1秒 ▶▶", width=8, command=lambda: self.step(+1, True)).pack(side="left", padx=2)
        b = ttk.Button(srow, text="最後 ▶|", width=7, command=lambda: self.goto_edge(True))
        b.pack(side="left", padx=2)
        ToolTip(b, "動画の最後のコマへ移動します（End キーでも同じ）。")
        ttk.Button(srow, text="この場面を取り直す", command=lambda: self.load_frame(force=True)
                   ).pack(side="left", padx=(10, 0))

        self.note = ttk.Label(f5, text="", foreground=ui_color("bad"), wraplength=self.pv_w)
        self.note.pack(fill="x", padx=8, pady=(0, 6))
        self.root.bind("<Configure>", lambda e: self.schedule_fit_preview(), add="+")

        if not HAS_PREVIEW:
            self.set_message("プレビュー・カット編集を使うには、コマンドプロンプトで\n"
                             "pip install pillow numpy\nを実行して、再起動してください")
        else:
            self.set_message("動画を追加すると、ここに1コマ表示されます")

    def build_marks_panel(self):
        f = ttk.Frame(self.tabs)
        self.tabs.add(f, text="チェックする場面")
        row = ttk.Frame(f); row.pack(fill="x", padx=8, pady=(6, 2))
        self.b_mark = ttk.Button(row, text="この場面を覚える", command=self.add_mark)
        self.b_mark.pack(side="left")
        ttk.Button(row, text="選んだ場面を忘れる", command=self.delete_mark).pack(side="left", padx=4)
        lrow = ttk.Frame(f); lrow.pack(fill="x", padx=8, pady=2)
        self.marklist = tk.Listbox(lrow, height=4, exportselection=False, activestyle="none")
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.marklist.yview)
        self.marklist.configure(yscrollcommand=sb.set)
        self.marklist.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.marklist.bind("<<ListboxSelect>>", lambda e: self.goto_mark())
        self.marklist.bind("<Delete>", lambda e: self.delete_mark())
        nrow = ttk.Frame(f); nrow.pack(fill="x", padx=8, pady=(4, 0))
        ttk.Label(nrow, text="今の場面の比較画像：", width=20).pack(side="left")
        self.b_cmp_copy = ttk.Button(nrow, text="コピー", command=self.copy_compare)
        self.b_cmp_copy.pack(side="left", padx=4)
        self.b_cmp_save = ttk.Button(nrow, text="保存…", command=self.save_compare)
        self.b_cmp_save.pack(side="left")
        if not HAS_PREVIEW:
            self.b_cmp_copy.config(state="disabled")
            self.b_cmp_save.config(state="disabled")
        elif os.name != "nt":
            self.b_cmp_copy.config(state="disabled")
        crow = ttk.Frame(f); crow.pack(fill="x", padx=8, pady=(4, 8))
        ttk.Label(crow, text="覚えた場面の比較画像：", width=20).pack(side="left")
        self.b_mcopy = ttk.Button(crow, text="まとめてコピー", command=lambda: self.batch_compare("copy"))
        self.b_mcopy.pack(side="left", padx=4)
        self.b_msave = ttk.Button(crow, text="まとめて保存…", command=lambda: self.batch_compare("save"))
        self.b_msave.pack(side="left")
        self.cmp_real = tk.BooleanVar(value=False)      # まとめた比較画像に、実際の AviSynth の結果も並べるか（保存しない。毎回オフから）
        rrow = ttk.Frame(f); rrow.pack(fill="x", padx=8, pady=(0, 8))
        self.c_cmp_real = ttk.Checkbutton(rrow, text="実際の AviSynth の結果も並べる（時間がかかります）", variable=self.cmp_real)
        self.c_cmp_real.pack(side="left", padx=(4, 0))
        ToolTip(self.c_cmp_real, "「まとめてコピー」「まとめて保存…」の比較画像に、3列目として、今の設定の avs を実際に AviSynth で\n"
                                 "動かした結果を並べます（補正前｜補正後の見本｜実際）。見本との差（明るさ・色の濃さ・色相）も書き込みます。\n"
                                 "1場面につき数秒〜数十秒かかります。設定・avs・エンコードには影響しません。")
        if not HAS_PREVIEW:
            self.c_cmp_real.config(state="disabled")
        if not HAS_PREVIEW:
            for b in (self.b_mark, self.b_mcopy, self.b_msave):
                b.config(state="disabled")
        elif os.name != "nt":
            self.b_mcopy.config(state="disabled")

    # ---------- スコープ（v1.27.0 から。見るだけ。設定・avs・エンコードには関係しない）
    def build_scope_panel(self):
        f = ttk.Frame(self.tabs)
        self.scope_tab = f
        self.tabs.add(f, text="スコープ")
        self.scope_cache = {}          # (動画, コマ, ffmpeg) → (Y, U, V)
        self.scope_img = None
        ttk.Label(f, text="左：補正前（ファイルに入っている値）　　右：補正後（今の設定の見本）", foreground="#444").pack(
            anchor="w", padx=8, pady=(6, 2))
        self.scope_blank = (ImageTk.PhotoImage(Image.new("RGB", (SCOPE_PW * 2 + 10, SCOPE_WH + 8 + SCOPE_VS), "#181818"))
                            if HAS_PREVIEW else "")
        self.scope_label = tk.Label(f, bg="#181818", image=self.scope_blank, bd=0)
        self.scope_label.pack(padx=8, anchor="w")
        self.scope_text = ttk.Label(f, text="", justify="left", font=("Consolas", 10) if os.name == "nt" else None)
        self.scope_text.pack(anchor="w", padx=8, pady=(4, 0))
        ttk.Label(f, foreground=ui_color("muted"), justify="left", wraplength=SCOPE_PW * 2 + 10, text=(
            "上：波形（縦が明るさ。点線は基準の黒 16 と白 235）。下：ベクトルスコープ（まん中が無彩色。"
            "外へ行くほど色が濃い。茶色の線は、肌色のおおよその向き）。\n"
            "今出している 1コマだけの様子です（目安）。暗い場面・明るい場面をいくつか見てから決めてください。"
        )).pack(anchor="w", padx=8, pady=(2, 6))
        ToolTip(self.scope_label, "補正前は、動画のファイルに入っている値をそのまま測っています（16 より下・235 より上も見えます）。\n"
                                  "補正後は、今の「明るさ補正」「色相・彩度」「色かぶり補正」を掛けた見本です。\n"
                                  "波形が点線の 16〜235 の間に、すき間なく・はみ出さずに収まるのが、明るさ補正の目安です。")
        self.tabs.bind("<<NotebookTabChanged>>", lambda e: self.update_scope(), add="+")

    def scope_visible(self):
        try:
            return self.tabs.select() == str(self.scope_tab)
        except (tk.TclError, AttributeError):
            return False

    def update_scope(self):
        """スコープのタブが表に出ているときだけ、今のコマのスコープを描く"""
        if not HAS_PREVIEW or not self.scope_visible():
            return
        path, key = self.cur_path, self.frame_key
        if not path or key is None or self.raw is None:
            self.scope_label.config(image=self.scope_blank)
            self.scope_img = None
            self.scope_text.config(text="動画を選ぶと、ここにスコープが出ます。")
            return
        ffmpeg, n = key[4], key[1]
        ck = (path, n, ffmpeg)
        try:
            if ck not in self.scope_cache:
                info = self.cur_info()
                t = max(0.0, (n - 0.3) / info["fps"]) if info else 0.0
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                try:
                    yuv = grab_yuv(ffmpeg, path, t)
                finally:
                    self.root.config(cursor="")
                self.scope_cache[ck] = yuv
                while len(self.scope_cache) > 24:
                    self.scope_cache.pop(next(iter(self.scope_cache)))
            before = self.scope_cache[ck]
        except Exception as e:
            self.scope_label.config(image=self.scope_blank)
            self.scope_img = None
            self.scope_text.config(text=f"スコープ用の 1コマを取り出せませんでした。\n{e}")
            return
        try:
            c = parse_color(self.options())
        except ValueError:
            c = {}
        after = scope_after(*before, c) if c else before
        self.scope_img = ImageTk.PhotoImage(scope_image(before, after))
        self.scope_label.config(image=self.scope_img)
        a, b = scope_stats(*before), scope_stats(*after)

        def line(name, s_):
            return (f"{name}  黒 {s_['lo']:5.1f} ／ 白 {s_['hi']:5.1f} ／ 16 未満 {s_['under']:4.1f}% ／ "
                    f"235 超え {s_['over']:4.1f}% ／ 色の濃さ {s_['sat']:4.1f}")
        self.scope_text.config(text=line("補正前", a) + "\n" + line("補正後", b))

    def build_cut_panel(self):
        f = ttk.Frame(self.tabs)
        self.tabs.add(f, text="カット編集（残す区間）")

        self.pend_label = ttk.Label(f, text="", font=("Consolas", 10))
        self.pend_label.pack(anchor="w", padx=8, pady=(6, 2))

        row = ttk.Frame(f); row.pack(fill="x", padx=8, pady=2)
        self.b_s = ttk.Button(row, text="ここを開始点に", command=self.set_start)
        self.b_s.pack(side="left", padx=(0, 4))
        self.b_e = ttk.Button(row, text="ここを終了点に", command=self.set_end)
        self.b_e.pack(side="left", padx=4)
        self.b_add = ttk.Button(row, text="この区間を残す ＋", command=self.add_segment)
        self.b_add.pack(side="right")
        # 明るさの揺れのボタン（ならす・探す・場面の頭・まとめてやり直す）は、「明るさの揺れ」のタブへ移した（v1.64.0）

        # 削除ボタンは、画面が低くても隠れないよう、リストの上に置く
        row2 = ttk.Frame(f); row2.pack(fill="x", padx=8, pady=(2, 0))
        ttk.Button(row2, text="選んだ区間を削除", command=self.delete_segment).pack(side="left")
        ttk.Button(row2, text="全部削除（カットなし）", command=self.clear_segments).pack(side="left", padx=6)
        self.cut_total = ttk.Label(row2, text="")
        self.cut_total.pack(side="right")

        drow = ttk.Frame(f); drow.pack(fill="x", padx=8, pady=(4, 0))
        ttk.Label(drow, text="区間の表示：").pack(side="left")
        for val, label in (("time", "時間"), ("frame", "フレーム番号"), ("both", "両方")):
            ttk.Radiobutton(drow, text=label, value=val, variable=self.vars["cut_disp"],
                            command=self.on_cut_disp).pack(side="left", padx=(0, 8))

        lrow = ttk.Frame(f); lrow.pack(fill="x", padx=8, pady=4)
        self.seglist = ttk.Treeview(lrow, columns=("seg",), height=4, selectmode="extended")
        self.seglist.heading("#0", text="24p化")
        self.seglist.heading("seg", text="残す区間", anchor="w")
        self.seglist.column("#0", width=76, minwidth=76, stretch=False, anchor="center")
        self.seglist.column("seg", width=380, anchor="w")
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.seglist.yview)
        self.seglist.configure(yscrollcommand=sb.set)
        self.seglist.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.seglist.bind("<Button-1>", self.on_seg_click, add="+")
        self.seglist.bind("<Double-Button-1>", self.on_seg_double)
        self.seglist.bind("<Delete>", lambda e: self.delete_segment())
        self.seglist.bind("<BackSpace>", lambda e: self.delete_segment())
        self.seglist.bind("<Button-3>", self.on_seg_rightclick)

        ttk.Label(f, text="左端の □ でその区間だけ 24p化 ☑／□。区間名をダブルクリックで移動、右クリックで直す・分ける。\n"
                          "明るさの揺れをならす機能は、となりの「明るさの揺れ」のタブにまとめました。\n"
                          "（くわしい説明は、リストにマウスを置くと出ます）",
                  foreground=ui_color("muted"), justify="left").pack(anchor="w", padx=8, pady=(2, 8))

        if not HAS_PREVIEW:
            for b in (self.b_s, self.b_e, self.b_add):
                b.config(state="disabled")
        self.update_pos_labels()

    def build_flick_panel(self):
        """右の列の「明るさの揺れ」のタブ（v1.64.0）。揺れを探す・ならす・場面の頭・ならした範囲の一覧を、ここに集めた。
        v1.63.4 までは、「② 設定」の下と「カット編集」の中に分かれていた（機能は同じ。置き場所だけを変えた）"""
        f = ttk.Frame(self.tabs)
        self.flick_tab = f
        self.tabs.add(f, text="明るさの揺れ")
        # 上から、使う順に 1行ずつ（高さを取らないように、枠は付けない）
        def step(num, text, tip):
            r = ttk.Frame(f); r.pack(fill="x", padx=8, pady=(4 if num == "1" else 1, 1))
            lb = ttk.Label(r, text=f"{num}  {text}", font=self.font_bold, width=13)
            lb.pack(side="left")
            ToolTip(lb, tip)
            return r
        r1 = step("1", "探す", "画面全体が一瞬暗く・明るくなる「揺れ」を、エンコードの前にならす機能です。上から順に使います。\n"
                               "どれも、元の動画は変えません（直したコマを、動画の横の別のファイルに作って、エンコードのときに差しかえます）。")
        self.b_flick_scan = ttk.Button(r1, text="動画全体から探す…", command=self.open_flick_scan)
        self.b_flick_scan.pack(side="left")
        self.fl_scan_note = ttk.Label(r1, text="", foreground=ui_color("muted"))
        self.fl_scan_note.pack(side="left", padx=8)
        ToolTip(self.b_flick_scan, "動画を最初から最後まで読んで、明るさの揺れの候補を一覧にします（数分かかります。見るだけ）。\n"
                                   "候補を選んで「この候補をならす…」を押すと、そのままならせます。\n"
                                   "揺れている場所がもう分かっているなら、ここは飛ばして、2 へ進めます。")
        r2 = step("2", "範囲をならす", "揺れている所の前後を、開始点・終了点で囲んで、ならします。\n"
                                        "開始点・終了点は、「カット編集」のものと同じです（残す区間は変わりません）。")
        b1 = ttk.Button(r2, text="ここを開始点に", command=self.set_start)
        b1.pack(side="left")
        b2 = ttk.Button(r2, text="ここを終了点に", command=self.set_end)
        b2.pack(side="left", padx=4)
        self.b_flick_pend = ttk.Button(r2, text="この範囲をならす…", command=self.flick_from_pend)
        self.b_flick_pend.pack(side="left")
        self.pend_label2 = ttk.Label(r2, text="", foreground=ui_color("muted"))
        self.pend_label2.pack(side="left", padx=8)
        ToolTip(b1, "プレビューで今出しているコマを、ならす範囲の始まりにします（「カット編集」の開始点と同じものです）。\n"
                    "揺れが始まる少し前の、落ちついた所にします。")
        ToolTip(b2, "プレビューで今出しているコマを、ならす範囲の終わりにします（「カット編集」の終了点と同じものです）。\n"
                    "揺れが終わった少しあとの、落ちついた所にします。")
        ToolTip(self.b_flick_pend, "開始点〜終了点の範囲で、ならす窓を開きます（1回に 60 秒まで）。\n"
                                   "窓で、前と後を見比べて、「この直しを使う」を押したときだけ、使われます。\n"
                                   "残す区間（カット）は変わりません。もうある範囲と重なるときは、1つにまとめるかを聞きます。")
        r3 = step("3", "場面の頭", "場面が変わった直後の 1〜2 コマだけ、明るすぎる・暗すぎる所を直します（1・2 の「揺れ」とは別の直しです）。")
        self.b_head = ttk.Button(r3, text="場面の頭の明るさを直す…", command=self.open_head)
        self.b_head.pack(side="left")
        self.fl_head_note = ttk.Label(r3, text="", foreground=ui_color("muted"))
        self.fl_head_note.pack(side="left", padx=8)
        ToolTip(self.b_head, "場面が切りかわった最初の 1〜2 コマだけ明るい・暗い、という所を、動画全体から探してまとめて直します。\n"
                             "1・2 の「揺れ」とは別の直しです（両方使えます。重なる所は、ならした範囲のほうが使われます）。\n"
                             "窓で確かめて、「この直しを使う」を押したときだけ、使われます。")

        g4 = ttk.LabelFrame(f, text="ならした範囲（この動画）")
        g4.pack(fill="x", padx=8, pady=(4, 6))
        r4 = ttk.Frame(g4); r4.pack(fill="x", padx=8, pady=(4, 2))      # ボタンは、画面が低くても隠れないよう、一覧の上に置く
        self.b_flick = ttk.Button(r4, text="開く・作り直す…", command=self.open_flick, state="disabled")
        self.b_flick.pack(side="left")
        self.b_flick_goto = ttk.Button(r4, text="その場所へ移動", command=self.flick_goto, state="disabled")
        self.b_flick_goto.pack(side="left", padx=6)
        self.b_flick_drop = ttk.Button(r4, text="やめる", command=self.flick_drop_selected, state="disabled")
        self.b_flick_drop.pack(side="left")
        self.b_flick_sheet = ttk.Button(r4, text="確認シート…", command=self.open_flick_sheet, state="disabled")
        self.b_flick_sheet.pack(side="left", padx=6)
        ToolTip(self.b_flick_sheet, "選んだ範囲の、ならす前と後を全部のコマで比べた結果を、1枚の絵で出します（見るだけ）。\n"
                                    "8 コマまで：要確認のコマ（点数の悪い順）→ 場面の頭 → 前後の差が大きい順。1コマにつき、ならす前・ならした後・差を強調した絵・縁の拡大。\n"
                                    "「検査」の欄が「要確認」の範囲は、ここで確かめてから、使うか・作り直すか・やめるかを決めます。")
        self.tabs.bind("<<NotebookTabChanged>>", lambda e: self.flick_check_kick(), add="+")
        self.b_flick_redo = ttk.Button(r4, text="まとめてやり直す…", command=self.open_flick_redo)
        self.b_flick_redo.pack(side="right")
        self.b_flick_clean = ttk.Button(r4, text="片づける…", command=self.open_flick_clean)
        self.b_flick_clean.pack(side="right", padx=6)
        ToolTip(self.b_flick_clean, "直しの動画（ならした動画・前の直し）を整理する窓を開きます。\n"
                                    "・録画の横にたまったものを、「明るさ直し」フォルダへ移す\n"
                                    "・使っていない直し（前の直し・一覧から外した直し）を、ごみ箱へ入れる\n"
                                    "・エンコードが済んだ作品の直しを、まとめて片づける（範囲と直し方の記録は残ります）\n"
                                    "録画の動画には触りません。")
        lrow = ttk.Frame(g4); lrow.pack(fill="x", padx=8, pady=(2, 6))
        self.flicklist = ttk.Treeview(lrow, columns=("st", "chk", "at", "len", "how", "made"), show="headings", height=3, selectmode="browse")
        for col, text, wid, anc in (("st", "様子", 110, "w"), ("chk", "検査", 120, "w"), ("at", "場所", 200, "w"), ("len", "長さ", 64, "w"), ("how", "直し方・計算の版", 230, "w"), ("made", "作った日時", 120, "w")):
            self.flicklist.heading(col, text=text, anchor=anc)
            self.flicklist.column(col, width=wid, minwidth=60, anchor=anc, stretch=(col == "how"))
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.flicklist.yview)
        self.flicklist.configure(yscrollcommand=sb.set)
        self.flicklist.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.flicklist.bind("<Double-Button-1>", lambda e: self.flick_goto())
        self.flicklist.bind("<<TreeviewSelect>>", lambda e: self.update_flick_button(), add="+")
        ToolTip(self.flicklist, "この動画で、揺れをならすことにした範囲です。ダブルクリックで、その場所へ移ります。\n"
                                "「☑ 使う」＝ ならした動画が出来ていて、エンコードで使われます。\n"
                                "「まだ作っていない」＝ 範囲の印だけがあります（「開く・作り直す…」で作れます）。\n"
                                "「検査」＝ ならす前と後を全部のコマで比べて、直しが作ってしまったもの（黒い縁の変化・横の帯・後だけの段差）を\n"
                                "　探した結果です（このタブを出している間に、裏で調べます。目安）。「要確認」は「確認シート…」で見られます。\n"
                                "「直し方・計算の版」に「古い計算のまま」とあるものは、ソフトの更新で計算が変わる前に作ったものです。\n"
                                "　「まとめてやり直す…」で、今の版の計算に作り直せます（今の仕上がりで良ければ、そのままで大丈夫です）。\n"
                                "「作った日時」＝ ならした動画を作った日時です（v1.66.2 までに作ったものは、ファイルの更新日時）。")
        ToolTip(self.b_flick, "選んだ範囲の、ならす窓を開きます。直し方を変える・範囲を動かす・作り直す、ができます。\n"
                              "「この直しを使う」を押すまでは、今のものがそのまま残ります。")
        ToolTip(self.b_flick_goto, "選んだ範囲の頭へ、プレビューを移します。")
        ToolTip(self.b_flick_drop, "選んだ範囲の、揺れをならすのをやめます（エンコードで、元の絵がそのまま使われます）。\n"
                                   "ならした動画が残っていれば、消すかを聞きます。")
        ToolTip(self.b_flick_redo, "ソフトを更新して直し方の計算が変わったときに、一覧（①）の全部の動画のならした所を、\n"
                                   "同じ範囲・同じ直し方で作り直す窓を開きます。前のものと見比べて、戻すこともできます。")
        if not HAS_PREVIEW:
            for b in (b1, b2, self.b_flick_pend, self.b_flick_scan, self.b_head, self.b_flick_redo):
                b.config(state="disabled")
        self.update_pos_labels()
        self.refresh_flick_list()

    def flick_how(self, path):
        """ならした動画の記録（直し方・計算の版・作った日時。同じ動画は 1回だけ読む）"""
        key = (path, file_mtime(path))
        memo = self.__dict__.setdefault("_flick_how", {})
        if key not in memo:
            memo[key] = flick_info(path)
        return memo[key]

    def refresh_flick_list(self):
        """「明るさの揺れ」のタブの、ならした範囲の一覧を描き直す"""
        lst = getattr(self, "flicklist", None)
        if lst is None:
            return
        sel = lst.selection()
        lst.delete(*lst.get_children())
        info = self.cur_info()
        if info and self.cur_path:
            fps = info["fps"]
            for s, e in sorted(tuple(x) for x in self.flicks.get(self.cur_path, [])):
                ready = flick_ready(self.cur_path, s, e)
                rec = self.flick_how(flick_path(self.cur_path, s, e)) if ready else None
                if not ready:                         # 片づけた直し：記録にある直し方を出す（作り直せるように。v1.72.0）
                    nt = flick_note_read(self.cur_path).get(f"{s}-{e}")
                    if nt:
                        rec = {"how": "片づけ済み（前は：" + FLICK_MODE_NAMES.get(nt.get("mode"), "?") + "）", "at": nt.get("at") or "―"}
                lst.insert("", "end", iid=f"{s}-{e}",
                           values=("☑ 使う" if ready else "まだ作っていない", self.flick_check_text(self.cur_path, s, e) if ready else "―",
                                   f"{fmt_tc(s, fps)} 〜 {fmt_tc(e, fps)}",
                                   fmt_dur((e - s + 1) / fps), rec["how"] if rec else "―", rec["at"] if rec else "―"))
        keep = [i for i in sel if lst.exists(i)]
        if keep:
            lst.selection_set(keep)
        self.update_flick_button()
        self.flick_check_kick()

    def flick_selected(self):
        """「明るさの揺れ」のタブの一覧で選んでいる範囲 (開始, 終了)。選んでいなければ None"""
        lst = getattr(self, "flicklist", None)
        for iid in (lst.selection() if lst is not None else ()):
            a, _, b = iid.partition("-")
            if a.isdigit() and b.isdigit():
                return int(a), int(b)
        return None

    def flick_goto(self):
        t = self.flick_selected()
        if t:
            self.goto_frame(t[0])

    def flick_drop_selected(self):
        t = self.flick_selected()
        if t:
            self.flick_drop(*t)

    # ---------- ファイル操作
    def update_hint(self):
        if HAS_DND:
            self.hint.config(text=f"{len(self.files)} 個のファイル　／　フォルダをドロップすると中の動画をまとめて追加します")
        else:
            self.hint.config(text="※ドラッグ＆ドロップするには、コマンドプロンプトで  pip install tkinterdnd2  を実行して再起動してください")

    def offer_prev_list(self):
        """起動したとき：更新で開き直したのなら、前の一覧を自動で戻す。ふつうの起動なら、戻すボタンを出すだけ"""
        if self.prev_auto:
            self.prev_auto = False
            if self.prev_list and not self.files:
                self.restore_prev_list()
            self.schedule_save()            # 自動で戻すのは 1回だけ
        self.show_prev_button()

    def show_prev_button(self):
        if self.prev_list and not self.files:
            self.b_prev.config(text=f"前の一覧を戻す（{len(self.prev_list)} 本）")
            if not self.b_prev.winfo_manager():
                self.b_prev.pack(anchor="w", padx=8, pady=(0, 6))
        elif self.b_prev.winfo_manager():
            self.b_prev.pack_forget()

    def restore_prev_list(self):
        """前の一覧の動画を入れ直す（見つからないものは飛ばして知らせる）"""
        paths, self.prev_list = list(self.prev_list), []
        have = [p for p in paths if os.path.isfile(p)]
        gone = [p for p in paths if p not in have]
        if have:
            self.add_files(have)
        text = f"前の一覧から、{len(have)} 本を戻しました" if have else "前の一覧の動画は、1本も見つかりませんでした"
        if gone:
            text += (f"（見つからなかった {len(gone)} 本は飛ばしました：" + "、".join(os.path.basename(p) for p in gone[:3])
                     + (" ほか" if len(gone) > 3 else "") + "）")
            if not have:
                self.prev_list = paths      # 1本も無いとき（ドライブを外している など）は、あとでもう一度押せるように残す
        self.status.config(text=text)
        self.show_prev_button()
        self.schedule_save()

    def add_files(self, paths):
        added = 0
        self._restored = 0
        self._end_cuts = []
        first_new = len(self.files)          # 追加したうち最初のファイルの位置
        base = self.current_file_settings()  # 新しい動画は、今選んでいる動画の設定を引き継ぐ
        for p in paths:
            p = os.path.normpath(p)
            if os.path.isdir(p):
                for name in sorted(os.listdir(p)):
                    fp = os.path.join(p, name)
                    if os.path.isfile(fp) and os.path.splitext(fp)[1].lower() in VIDEO_EXTS:
                        added += self._add_one(fp, base)
            elif os.path.isfile(p):
                added += self._add_one(p, base)
        self.update_hint()
        if added == 0 and paths:
            self.status.config(text="追加できるファイルがありませんでした（すでに追加済み？）")
        else:
            msg = f"{added} 個追加しました"
            if self._restored:
                msg += f"（うち {self._restored} 個は、前回の設定を復元しました）"
            if self._end_cuts:
                msg += ("。テープの終わりの候補（" + "、".join(fmt_clock(t) for _n, t in self._end_cuts[:3])
                        + "）から後ろを外す区間を入れました（「カット編集」で直せます）")
            self.status.config(text=msg)
        if added:                            # 追加したファイルを選んで、プレビューに出す
            self.prev_list = []              # 新しく入れたら、前の一覧はもう出さない
            self.show_prev_button()
            self.select_index(first_new)
        elif self.files and not self.listbox.selection():
            self.select_index(0)
        self.schedule_save()

    def select_index(self, i):
        """一覧の i 番目を選んだ状態にして、見える位置までスクロールする"""
        if not self.files:
            self.on_select()
            return
        i = min(max(i, 0), len(self.files) - 1)
        iid = self.files[i]
        self.listbox.selection_set(iid)
        self.listbox.focus(iid)
        self.listbox.see(iid)
        self.on_select()

    def _add_one(self, path, base):
        if path in self.files:
            return 0
        self.forget_file(path)      # 以前同じ名前のファイルを読んでいても、調べ直す
        settings, cuts, marks, mflags, skins = self.recall(path)
        if settings is not None:
            self._restored += 1
            s = dict(base)
            s.update({k: v for k, v in settings.items() if k in FILE_KEYS})
            for k in CAST_KEYS:             # 古い記録には色かぶり補正がない → 引き継がずに「なし」にする
                if k not in settings:
                    s[k] = DEFAULTS[k]
            if settings.get(INHERIT_KEY) and (tweak_active(s) or cast_active(s)):
                s[INHERIT_KEY] = True
            self.fsets[path] = s
            self.cuts[path] = cuts
            self.marks[path] = marks
            self.mflags[path] = mflags
            self.skins[path] = skins
            self.whites[path] = self.recall_whites(path)
            if self.recall_cover(path):
                self.covers[path] = self.recall_cover(path)
            if self.recall_flicks(path):                # 残す区間が無くても戻す（v1.54.2。開始点〜終了点で決めた範囲は、区間なしでも付く）
                self.flicks[path] = self.recall_flicks(path)
            if not cuts and self.recall_other(path):    # 同じ名前で録り直した動画（v1.51.1）：前の区間は使わないので、
                ec = end_cut_from_record(path)          # はじめて読む録画と同じに、記録の「終わりの候補」から区間を入れる
                if ec:
                    self.cuts[path] = [ec[0]]
                    self._end_cuts.append((os.path.basename(path), ec[1]))
        else:
            s = dict(base)
            if tweak_active(s) or cast_active(s):   # 色の補正は引き継いだだけ、という印（自分で変えると消える）
                s[INHERIT_KEY] = True
            self.fsets[path] = s
            ec = end_cut_from_record(path)          # はじめて読む録画：記録に「終わりの候補」があれば、そこまでを残す区間を入れておく
            if ec:
                self.cuts[path] = [ec[0]]
                self._end_cuts.append((os.path.basename(path), ec[1]))
        self.files.append(path)
        self.listbox.insert("", "end", iid=path, values=(os.path.basename(path),) + self.row_of(path))
        return 1

    # ---------- 動画ごとの設定
    def current_file_settings(self):
        """今の設定欄の値（動画ごとに持つ分）"""
        return {k: self.vars[k].get() for k in FILE_KEYS}

    def sel_paths(self):
        """一覧で選んでいる動画（一覧の順）"""
        sel = set(self.listbox.selection())
        return [p for p in self.files if p in sel]

    def row_of(self, path):
        return settings_row(self.fsets.get(path, {}), self.cuts.get(path))

    def update_row(self, path):
        if path in self.files and self.listbox.exists(path):
            self.listbox.item(path, values=(os.path.basename(path),) + self.row_of(path))

    def on_select(self):
        """一覧で選んだ動画の設定を、設定欄に出す"""
        sel = self.sel_paths()
        if sel:
            s = self.fsets.get(sel[0], {})
            self._loading = True
            try:
                for k in FILE_KEYS:
                    if k in s and self.vars[k].get() != s[k]:
                        self.vars[k].set(s[k])
            finally:
                self._loading = False
        self.update_edit_label()
        self.update_cover_label()
        self.on_change()

    def update_edit_label(self):
        sel = self.sel_paths()
        if not self.files:
            self.edit_label.config(text="② の設定は、これから追加する動画に使われます")
            self.mixed_label.config(text="")
        elif len(sel) <= 1:
            p = sel[0] if sel else self.files[0]
            self.edit_label.config(text=f"編集中：{os.path.basename(p)}")
            self.mixed_label.config(text="")
        else:
            self.edit_label.config(text=f"編集中：{len(sel)} 本を選択中（変えた項目だけ、選んだ全部に反映されます）")
            diff = [name for name, keys in KEY_GROUPS
                    if any(len({str(self.fsets.get(p, {}).get(k)) for p in sel}) > 1 for k in keys)]
            self.mixed_label.config(
                text=("※選んだ動画で値が違う項目：" + "、".join(diff) +
                      "（表示は1本目の値。触らなければ、それぞれの値のまま）") if diff else "")
        try:
            self.b_paste.config(state="normal" if (self.clip and sel) else "disabled")
        except AttributeError:
            pass
        self.update_inherit_note()

    def update_inherit_note(self):
        """色相・彩度の横に、「前の動画から引き継いだ値」の注意を出す"""
        try:
            sel = self.sel_paths() or self.files[:1]
            flagged = [self.fsets.get(p, {}) for p in sel if self.fsets.get(p, {}).get(INHERIT_KEY)]
            note = "← 前の動画から引き継いだ値です（補正アシスタントで確認できます）"
            self.inherit_note.config(text=note if any(tweak_active(fs) for fs in flagged) else "")
            self.cast_note.config(text=note if any(cast_active(fs) for fs in flagged) else "")
        except AttributeError:
            pass

    def on_var(self, key):
        """設定欄が変わったとき：動画ごとの項目なら、選んでいる動画（全部）に書き込む"""
        if self._loading:
            return
        if key in FILE_KEYS and self.files:
            targets = self.sel_paths() or [self.files[0]]
            val = self.vars[key].get()
            for p in targets:
                fs = self.fsets.setdefault(p, {})
                if key in TWEAK_KEYS + CAST_KEYS and str(fs.get(key)) != str(val):
                    fs.pop(INHERIT_KEY, None)       # 色の補正を自分で変えたら、「引き継いだ値」ではなくなる
                fs[key] = val
                self.update_row(p)
            if len(targets) > 1:
                self.update_edit_label()
            self.update_inherit_note()
        self.schedule_save()          # ffmpegの場所などの共通の設定も、変えたらすぐ覚える
        self.on_change()

    def copy_settings(self):
        self.clip = self.current_file_settings()
        self.status.config(text="今の設定をコピーしました。ほかの動画を選んで「選んだ動画に貼り付け」を押してください。")
        self.update_edit_label()

    def _apply_settings(self, targets, s):
        for p in targets:
            fs = self.fsets.setdefault(p, {})
            fs.update({k: v for k, v in s.items() if k in FILE_KEYS})
            fs.pop(INHERIT_KEY, None)               # 貼り付け・プリセットは、自分で選んだ値
            self.update_row(p)
        self.on_select()            # 設定欄を選んでいる動画の値に戻す
        self.schedule_save()

    def paste_settings(self):
        sel = self.sel_paths()
        if not (self.clip and sel):
            return
        self._apply_settings(sel, self.clip)
        self.status.config(text=f"{len(sel)} 本に設定を貼り付けました（カット区間はそのままです）")

    def apply_to_all(self):
        if not self.files:
            return
        if not messagebox.askyesno(APP_TITLE, f"今の設定を、一覧の全部の動画（{len(self.files)} 本）に適用しますか？\n"
                                              "（カット区間はそのままです）"):
            return
        self._apply_settings(self.files, self.current_file_settings())
        self.status.config(text=f"{len(self.files)} 本すべてに今の設定を適用しました")

    # ---------- プリセット
    def refresh_presets(self):
        names = sorted(self.record.get("presets", {}))
        self.cb_preset.config(values=names)
        if self.preset_var.get() not in names:
            self.preset_var.set(names[0] if names else "")

    def apply_preset(self):
        name = self.preset_var.get()
        s = self.record.get("presets", {}).get(name)
        if not s:
            messagebox.showinfo(APP_TITLE, "プリセットがありません。先に「今の設定を保存…」で作ってください。")
            return
        s = dict(s)
        for k in CAST_KEYS:                 # 古いプリセットには色かぶり補正がない → 「なし」として使う
            s.setdefault(k, DEFAULTS[k])
        targets = self.sel_paths()
        if not targets:
            for k, v in s.items():          # 動画がないときは、設定欄（これから追加する動画用）に入れる
                if k in FILE_KEYS:
                    self.vars[k].set(v)
            return
        self._apply_settings(targets, s)
        self.status.config(text=f"プリセット「{name}」を {len(targets)} 本に適用しました")

    def save_preset(self):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP_TITLE, "プリセットの名前（例：アニメA 2巻）",
                                      initialvalue=self.preset_var.get(), parent=self.root)
        if not name or not name.strip():
            return
        name = name.strip()
        presets = self.record.setdefault("presets", {})
        if name in presets and not messagebox.askyesno(APP_TITLE, f"「{name}」はすでにあります。上書きしますか？"):
            return
        presets[name] = self.current_file_settings()
        self.refresh_presets()
        self.preset_var.set(name)
        self.save_record()
        self.status.config(text=f"プリセット「{name}」を保存しました")

    def delete_preset(self):
        name = self.preset_var.get()
        presets = self.record.get("presets", {})
        if name not in presets:
            return
        if not messagebox.askyesno(APP_TITLE, f"プリセット「{name}」を削除しますか？"):
            return
        del presets[name]
        self.refresh_presets()
        self.save_record()

    # ---------- 設定の記録（動画ごとの設定とプリセットを1つのjsonに）
    def load_record(self):
        try:
            with open(RECORD_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError
        except (OSError, ValueError):
            data = {}
        data.setdefault("files", {})
        data.setdefault("presets", {})
        return data

    def recall_flicks(self, path):
        """記録から、明るさの揺れをならす区間を戻す（ファイルの大きさが同じ＝同じ中身のときだけ。古い記録には無い）"""
        ent = self.record.get("files", {}).get(os.path.basename(path).lower()) or {}
        sig = self._file_sig(path)
        if not (sig and ent.get("size") == sig[0]):
            return []
        try:
            return [(int(a), int(b)) for a, b in ent.get("flicks") or []]
        except (TypeError, ValueError):
            return []

    # ---------- 明るさの揺れをならす（v1.52.0）
    def flick_fixes(self, path):
        """avs で差しかえる範囲 [(開始, 終了, 直した動画)]。印があって、直した動画が出来ている区間だけ"""
        return [(s, e, flick_path(path, s, e)) for s, e in sorted(self.flicks.get(path, []))
                if flick_ready(path, s, e)]

    def flick_missing(self, path):
        """印はあるのに、直した動画がまだ無い区間"""
        return [(s, e) for s, e in sorted(self.flicks.get(path, [])) if not flick_ready(path, s, e)]

    def toggle_flick(self, i):
        """区間 i の「揺れをならす」の印を切り替える（印だけ。直した動画は、ボタンから作る）"""
        lst = self.cuts.get(self.cur_path, [])
        if not (self.cur_path and 0 <= i < len(lst)):
            return "break"
        s, e, _ = lst[i]
        fl = [tuple(x) for x in self.flicks.get(self.cur_path, [])]
        own = self.flick_of_segment(i)
        if own:
            n = self.flick_segments(*own)
            self.flick_drop(*own)
            if len(n) > 1:
                self.status.config(text=f"区間 {n[0] + 1}〜{n[-1] + 1} にまたがる、揺れをならす範囲（#{own[0]} 〜 #{own[1]}）をやめました")
        else:
            clash = self.flick_clash(s, e)
            if clash:
                messagebox.showinfo(APP_TITLE, "この区間は、もうある「揺れをならす範囲」"
                                               f"（#{clash[0]} 〜 #{clash[1]}）と重なっています。\n先に、そちらをやめてください。")
                return "break"
            fl.append((s, e))
            self.flicks[self.cur_path] = fl
            self.refresh_cut_list()
            self.refresh_preview()
            self.save_settings()
        if self.seglist.exists(str(i)):
            self.seglist.selection_set(str(i))
        return "break"

    def flick_loose(self):
        """残す区間と同じ範囲ではない「揺れをならす範囲」（開始点〜終了点で決めたもの・あとで区間を直したもの）"""
        if not self.cur_path:
            return []
        return sorted(tuple(x) for x in self.flicks.get(self.cur_path, []) if not self.flick_segments(*x))

    def flick_segments(self, a, b):
        """範囲 (a, b) が、すき間なく続く残す区間でちょうど埋まるとき、その区間の番号の一覧（そうでなければ []）。
        区間を分けた・つなげたあとも、印がその区間の行に残るように（v1.54.3）"""
        lst = self.cuts.get(self.cur_path, []) if self.cur_path else []
        ins = [i for i, (s, e, _) in enumerate(lst) if a <= s and e <= b]
        if not ins or lst[ins[0]][0] != a or lst[ins[-1]][1] != b:
            return []
        if any(lst[j][0] != lst[i][1] + 1 for i, j in zip(ins, ins[1:])):
            return []
        return ins

    def flick_of_segment(self, i):
        """区間 i にかかっている「揺れをならす範囲」（その区間だけ・またはその区間を含む続きの区間でちょうど埋まる範囲）"""
        for x in self.flicks.get(self.cur_path, []) if self.cur_path else []:
            if i in self.flick_segments(*x):
                return tuple(x)
        return None

    def flick_loose_selected(self):
        loose = self.flick_loose()
        for iid in self.seglist.selection():
            if iid.startswith("f") and int(iid[1:]) < len(loose):
                return loose[int(iid[1:])]
        return None

    def flick_clash(self, s, e):
        """(s, e) と重なる、ほかの「揺れをならす範囲」（無ければ None）"""
        for a, b in (tuple(x) for x in self.flicks.get(self.cur_path, [])):
            if (a, b) != (s, e) and a <= e and s <= b:
                return a, b
        return None

    def flick_union(self, s, e):
        """(s, e) と、それに重なる「揺れをならす範囲」を全部合わせた範囲と、合わせた相手の一覧"""
        fl = [tuple(x) for x in self.flicks.get(self.cur_path, [])]
        hit = []
        while True:
            more = [(a, b) for a, b in fl if (a, b) not in hit and a <= e and s <= b]
            if not more:
                return s, e, hit
            hit += more
            s, e = min([s] + [a for a, _ in more]), max([e] + [b for _, b in more])

    def flick_replaced(self, path, olds):
        """まとめた範囲の ならした動画が出来たので、前の範囲（印と、ならした動画）を片づける"""
        olds = [tuple(x) for x in olds]
        if not olds:
            return
        self.flicks[path] = [tuple(x) for x in self.flicks.get(path, []) if tuple(x) not in olds]
        for a, b in olds:
            try:
                os.remove(flick_path(path, a, b))
            except OSError:
                pass

    def flick_drop(self, s, e, ask=True):
        """範囲 (s, e) の揺れをならすのをやめる（ならした動画が残っていれば、消すかを聞く）"""
        path = self.cur_path
        fl = [tuple(x) for x in self.flicks.get(path, []) if tuple(x) != (s, e)]
        f = flick_path(path, s, e)
        if ask and os.path.exists(f) and messagebox.askyesno(
                APP_TITLE, "この範囲の、ならした動画が残っています。消しますか？\n\n"
                           f"{os.path.basename(f)}\n\n「いいえ」なら残します（同じ範囲をもう一度ならすときに、そのまま使えます）。"):
            try:
                os.remove(f)
            except OSError:
                pass
        self.flicks[path] = fl
        self.refresh_cut_list()
        self.refresh_preview()
        self.save_settings()

    def flick_from_pend(self):
        """「ここを開始点に」「ここを終了点に」で決めた範囲の、明るさの揺れをならす（残す区間は変えない。v1.52.1）"""
        info = self.cur_info()
        s, e = self.pend["s"], self.pend["e"]
        if not (self.cur_path and info):
            return
        if s is None or e is None:
            messagebox.showinfo(APP_TITLE, "先に、「ここを開始点に」と「ここを終了点に」で、揺れている所の前後を決めてください。\n\n"
                                           "（揺れていない所から始めて、揺れていない所で終えると、きれいにつながります。"
                                           "「この区間を残す ＋」は押さなくてかまいません。残す区間は変わりません）")
            return
        s, e = int(s), int(e)
        olds = []
        clash = self.flick_clash(s, e)
        if clash:                       # 重なるときは、1つの範囲にまとめて作り直せる（v1.56.3。前は断るだけだった）
            u0, u1, hit = self.flick_union(s, e)
            sec = (u1 - u0 + 1) / info["fps"]
            names = "、".join(f"#{a} 〜 #{b}" for a, b in sorted(hit))
            if sec > FLICK_MAX_SEC:
                messagebox.showinfo(APP_TITLE, f"もうある「揺れをならす範囲」（{names}）と重なっています。\n"
                                               f"まとめると {fmt_dur(sec)} になり、1回にならせる {FLICK_MAX_SEC:.0f} 秒を超えます。\n"
                                               "重ならない範囲にするか、先に、そちらをやめてください。")
                return
            if not messagebox.askyesno(
                    APP_TITLE, f"もうある「揺れをならす範囲」（{names}）と重なっています。\n\n"
                               f"1つの範囲（#{u0} 〜 #{u1}・{u1 - u0 + 1} コマ・{fmt_dur(sec)}）にまとめて、作り直しますか？\n\n"
                               "「はい」＝ まとめた範囲で作り直します。出来たものを見て「この直しを使う」を押したときに、"
                               "前の範囲の ならした動画は、新しいものに入れかわります（前のものは消します）。"
                               "「やめる」を押せば、今のまま残ります。\n"
                               "「いいえ」＝ 何も変えません。"):
                return
            olds = [x for x in hit if x != (u0, u1)]
            s, e = u0, u1
            self.pend = {"s": s, "e": e}
            self.update_pos_labels()
        new = (s, e) not in [tuple(x) for x in self.flicks.get(self.cur_path, [])]
        if not self.flick_open(s, e, drop_on_cancel=new, replaces=olds):
            return
        if new:
            self.flicks[self.cur_path] = [tuple(x) for x in self.flicks.get(self.cur_path, [])] + [(s, e)]
            self.refresh_cut_list()
            self.save_settings()

    def flick_target(self):
        """ボタンで開く範囲：一覧で選んでいる範囲。選んでいなければ、範囲が 1つだけのときその範囲"""
        fl = [tuple(x) for x in self.flicks.get(self.cur_path, [])] if self.cur_path else []
        t = self.flick_selected()              # v1.64.0：「明るさの揺れ」のタブの一覧で選んでいる範囲
        if t in fl:
            return t
        return fl[0] if len(fl) == 1 else None

    def open_head(self):
        """場面の頭の明るさを、動画全体から探して直す窓（v1.58.0）"""
        if not HAS_PREVIEW:
            messagebox.showinfo(APP_TITLE, "この機能には、Pillow と numpy が要ります。")
            return
        if self.head_win:
            if self.head_win.path == self.cur_path:
                self.head_win.win.lift()
                return
            if self.head_job and not messagebox.askyesno(
                    APP_TITLE, "別の動画の「場面の頭の明るさを直す」が、まだ途中です。中止して、この動画で開きますか？"):
                return
            self.head_win.close()
        if not (self.cur_path and self.cur_info()):
            messagebox.showinfo(APP_TITLE, "先に、動画を選んでください。")
            return
        self.head_win = HeadWindow(self, self.cur_path)

    def scan_marks(self):
        """「動画全体から探す」の窓が開いていたら、「直し」の列を今の様子に直す（v1.58.2）"""
        if self.flick_scan_win:
            self.flick_scan_win.refresh_fixes()

    def head_changed(self, path):
        self.scan_marks()
        if path == self.cur_path:
            self.update_flick_button()
            self.refresh_preview()

    def update_flick_button(self):
        """「明るさの揺れ」のタブの、ボタンと横の文を、今の様子に合わせる"""
        if getattr(self, "flicklist", None) is None:
            return
        path = self.cur_path
        used = bool(path and head_fix(path))
        self.b_head.config(text=("☑ " if used else "") + "場面の頭の明るさを直す…")
        self.fl_head_note.config(text="" if not path else ("☑ エンコードで使います" if used else "使っていません"),
                                 foreground=ui_color("good" if used else "muted"))
        self.fl_scan_note.config(text="" if not path else ("調べ済み（押すと、候補の一覧が出ます）" if path in self.flick_scans
                                                            else "まだ調べていません"))
        state = "normal" if self.flick_target() else "disabled"
        for b in (self.b_flick, self.b_flick_goto, self.b_flick_drop, self.b_flick_sheet):
            b.config(state=state if HAS_PREVIEW or b in (self.b_flick_goto, self.b_flick_drop) else "disabled")

    def open_flick(self):
        t = self.flick_target()
        if not t or not self.cur_info():
            if not self.flick_win:
                messagebox.showinfo(APP_TITLE, "「明るさの揺れ」のタブの一覧で、範囲を選んでから押してください。")
            return
        self.flick_open(*t)

    def flick_open(self, s, e, drop_on_cancel=False, replaces=()):
        """範囲 (s, e) の、確かめる窓を開く。開けたら True"""
        if not HAS_PREVIEW:
            messagebox.showinfo(APP_TITLE, "この機能には、Pillow と numpy が要ります。")
            return False
        if self.flick_win:
            self.flick_win.win.lift()
            return False
        if self.flick_redoing():
            messagebox.showinfo(APP_TITLE, "「ならした所を、まとめてやり直す」の途中です。終わってから押してください。")
            return False
        info = self.cur_info()
        if (e - s + 1) / info["fps"] > FLICK_MAX_SEC:
            messagebox.showinfo(
                APP_TITLE, f"この範囲は {fmt_dur((e - s + 1) / info['fps'])} あります。1回にならせるのは {FLICK_MAX_SEC:.0f} 秒までです。\n\n"
                           "揺れている所の前後だけの短い範囲にしてください。\n"
                           "「明るさの揺れ」のタブで「ここを開始点に」「ここを終了点に」を決めて、"
                           "「この範囲をならす…」を押すと、その範囲だけをならせます。")
            return False
        if flick_ready(self.cur_path, s, e) and not messagebox.askyesno(
                APP_TITLE, "この範囲は、もう ならした動画が出来ています。作り直しますか？\n\n"
                           "（作り直しても、「この直しを使う」を押すまでは、今のものが残ります）"):
            return False
        self.flick_win = FlickWindow(self, self.cur_path, s, e, drop_on_cancel=drop_on_cancel, replaces=replaces)
        return True

    def open_flick_clean(self):
        """直しの動画を片づける窓（v1.72.0）"""
        if self.flick_clean_win:
            self.flick_clean_win.win.lift()
        elif not self.files:
            messagebox.showinfo(APP_TITLE, "先に、「①」の一覧に動画を追加してください。")
        else:
            self.flick_clean_win = FlickCleanWindow(self)

    def flick_busy_text(self):
        """直しの動画を動かせない理由（動かせるなら空）"""
        if self.running:
            return "エンコード中です。終わってから押してください。"
        if self.flick_redoing():
            return "ならした所のやり直しの最中です。終わってから押してください。"
        if self.flick_redo_win:
            return "「まとめてやり直す」の窓を閉じてから押してください。"
        if self.flick_win:
            return "「明るさの揺れをならす」の窓を閉じてから押してください。"
        if self.mcp_acts.busy():
            return "AI連携の仕事が動いています。終わってから押してください。"
        return ""

    def open_flick_redo(self):
        """一覧の動画の、ならした所を、今の版の計算でまとめて作り直す窓（v1.62.0）"""
        if not HAS_PREVIEW:
            messagebox.showinfo(APP_TITLE, "この機能には、Pillow と numpy が要ります。")
        elif self.flick_redo_win:
            self.flick_redo_win.win.lift()
        elif not any(self.flicks.get(p) for p in self.files):
            messagebox.showinfo(APP_TITLE, "一覧の動画に、「揺れをならす」の範囲がありません。\n\n"
                                           "やり直したい動画を、先に「①」の一覧に追加してください。")
        else:
            self.flick_redo_win = FlickRedoWindow(self)

    def flick_redoing(self):
        return bool(self.flick_redo_win and self.flick_redo_win.job) or self.mcp_acts.redoing()

    def open_flick_scan(self):
        """動画全体を読んで、明るさの揺れの候補を探す窓（見るだけ。v1.53.0）"""
        if not HAS_PREVIEW:
            messagebox.showinfo(APP_TITLE, "この機能には、Pillow と numpy が要ります。")
            return
        if self.flick_scan_win:
            if self.flick_scan_win.path == self.cur_path:
                self.flick_scan_win.win.lift()
                return
            self.flick_scan_win.close()
        if not (self.cur_path and self.cur_info()):
            messagebox.showinfo(APP_TITLE, "先に、動画を選んでください。")
            return
        self.flick_scan_win = FlickScanWindow(self, self.cur_path)

    def flick_changed(self, text=""):
        self.refresh_cut_list()
        self.refresh_preview()
        if text:
            self.status.config(text=text)

    def recall_cover(self, path):
        """記録から、サムネの画像を戻す（画像がまだあるときだけ。古い記録には無い）"""
        c = (self.record.get("files", {}).get(os.path.basename(path).lower()) or {}).get("cover")
        return c if isinstance(c, str) and os.path.isfile(c) else ""

    def recall_whites(self, path):
        """記録から、白・グレーの見本を戻す（ファイルの大きさが同じ＝同じ中身のときだけ。古い記録には無い）"""
        ent = self.record.get("files", {}).get(os.path.basename(path).lower()) or {}
        sig = self._file_sig(path)
        if not (sig and ent.get("size") == sig[0]):
            return []
        try:
            return [[int(a), float(b), float(c)] for a, b, c in ent.get("whites") or []]
        except (ValueError, TypeError):
            return []

    def recall_other(self, path):
        """記録にあるのは、同じ名前の別の中身（大きさが違う = 録り直した）の動画か"""
        ent = self.record.get("files", {}).get(os.path.basename(path).lower())
        sig = self._file_sig(path)
        return bool(ent and sig and ent.get("size") != sig[0])

    def recall(self, path):
        """記録から、この動画の設定とカット区間を探す。(設定 or None, 区間 or None)
        同じ場所の同じファイル → 同じ名前のファイル の順に探す。
        カット区間は、ファイルの大きさが同じとき（同じ中身のとき）だけ戻す"""
        files = self.record.get("files", {})
        ent = files.get(os.path.basename(path).lower())
        if not ent:
            return None, None, [], {}, []
        settings = ent.get("settings")
        sig = self._file_sig(path)
        if sig and ent.get("size") == sig[0]:
            try:
                cuts = normalize_cuts(ent.get("cuts") or [])
            except (ValueError, TypeError):
                cuts = []
            try:
                marks = sorted({int(x) for x in ent.get("marks") or []})
            except (ValueError, TypeError):
                marks = []
            try:
                mflags = {int(k): {"b": bool(v.get("b")), "w": bool(v.get("w"))}
                          for k, v in (ent.get("mflags") or {}).items()}
            except (ValueError, TypeError, AttributeError):
                mflags = {}
            try:
                skins = [[int(a), float(b), float(c)] for a, b, c in ent.get("skins") or []]
            except (ValueError, TypeError):
                skins = []
        else:      # 同じ名前でも中身が違う（取り込み直した）ので、前の区間・場面・見本は使わない
            cuts, marks, mflags, skins = [], [], {}, []
        return (settings if isinstance(settings, dict) else None), cuts, marks, mflags, skins

    def remember_files(self):
        """一覧にある動画の設定を、記録に書き込む（ファイル名ごとに1件）"""
        files = self.record.setdefault("files", {})
        now = time.time()
        for p in self.files:
            sig = self._file_sig(p)
            files[os.path.basename(p).lower()] = {
                "name": os.path.basename(p),
                "path": p,
                "size": sig[0] if sig else None,
                "updated": now,
                "settings": dict(self.fsets.get(p, {})),
                "cuts": [list(x) for x in self.cuts.get(p, [])],
                "marks": list(self.marks.get(p, [])),
                "mflags": {str(k): v for k, v in self.mflags.get(p, {}).items() if v.get("b") or v.get("w")},
                "skins": [list(x) for x in self.skins.get(p, [])],
                "whites": [list(x) for x in self.whites.get(p, [])],
                "cover": self.covers.get(p, ""),
            }
            if self.flicks.get(p):          # あるときだけ足す（無い動画の記録は、今までと同じ形）
                files[os.path.basename(p).lower()]["flicks"] = [list(x) for x in self.flicks[p]]
        if len(files) > RECORD_MAX_FILES:      # 古いものから忘れる
            for k in sorted(files, key=lambda k: files[k].get("updated", 0))[:len(files) - RECORD_MAX_FILES]:
                del files[k]

    def save_record(self):
        tmp = RECORD_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.record, f, ensure_ascii=False, indent=1)
            os.replace(tmp, RECORD_FILE)      # 書いている途中で落ちても、元の記録が壊れないように
        except OSError:
            pass

    def schedule_save(self):
        """設定を変えるたびに書くと重いので、少し待ってからまとめて保存する"""
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(1000, self.save_settings)

    def on_drop(self, event):
        self.add_files(self.root.tk.splitlist(event.data))

    def add_dialog(self):
        paths = filedialog.askopenfilenames(
            title="動画ファイルを選択",
            filetypes=[("動画ファイル", " ".join("*" + e for e in sorted(VIDEO_EXTS))),
                       ("すべてのファイル", "*.*")])
        if paths:
            self.add_files(paths)

    def remove_selected(self):
        sel = self.sel_paths()
        if not sel:
            return
        self.remember_files()                # 消す前に、設定を記録しておく（また追加すれば戻る）
        first = self.files.index(sel[0])
        for p in sel:
            self.listbox.delete(p)
            self.forget_file(p)
            self.files.remove(p)
            self.fsets.pop(p, None)
            self.marks.pop(p, None)
            self.mflags.pop(p, None)
            self.skins.pop(p, None)
            self.whites.pop(p, None)
            self.covers.pop(p, None)
            self.flicks.pop(p, None)
        self.select_index(first)             # 消したところの次（なければ前）のファイルを選び直す
        self.update_hint()
        if not self.files:
            self.prev_list = []              # 自分で全部消したときは、次に「前の一覧」として出さない
        self.save_settings()

    def clear_all(self):
        self.remember_files()
        for p in self.files:
            self.listbox.delete(p)
            self.forget_file(p)
            self.fsets.pop(p, None)
            self.marks.pop(p, None)
            self.mflags.pop(p, None)
            self.skins.pop(p, None)
            self.whites.pop(p, None)
        self.files.clear()
        self.prev_list = []                  # 自分で空にしたときは、次に「前の一覧」として出さない
        self.update_hint()
        self.on_select()
        self.save_settings()

    # ---------- mp4 のサムネ
    def cover_targets(self):
        return self.sel_paths() or ([self.cur_path] if self.cur_path else [])

    def update_cover_label(self):
        try:
            ps = self.cover_targets()
            cs = {self.covers.get(p, "") for p in ps}
            if not ps:
                text = "なし（動画を選ぶと、決められます）"
            elif len(cs) > 1:
                text = "選んだ動画で違います"
            else:
                c = cs.pop()
                text = os.path.basename(c) if c else "なし"
                if len(text) > 30:
                    text = text[:14] + "…" + text[-14:]
            self.cover_label.config(text=text)
        except (AttributeError, tk.TclError):
            pass

    def set_cover(self, image):
        for p in self.cover_targets():
            if image:
                self.covers[p] = image
            else:
                self.covers.pop(p, None)
        self.update_cover_label()
        self.save_settings()

    def choose_cover(self):
        if not self.cover_targets():
            messagebox.showinfo(APP_TITLE, "先に、一覧で動画を選んでください。")
            return
        f = filedialog.askopenfilename(title="mp4 のサムネにする画像を選択",
                                       filetypes=[("画像", " ".join("*" + e for e in COVER_EXTS)), ("すべて", "*.*")])
        if f:
            self.set_cover(os.path.normpath(f))

    def cover_existing(self):
        """もう出来ている mp4 に、あとから画像を付ける（映像と音声は写すだけ）"""
        ff = self.tool("ffmpeg")
        if not ff:
            messagebox.showwarning(APP_TITLE, "ffmpeg が見つかりません。「④ エンコード」で ffmpeg の場所を指定してください。")
            return
        mp4 = filedialog.askopenfilename(title="サムネを付ける mp4 を選択", filetypes=[("mp4", "*.mp4"), ("すべて", "*.*")])
        if not mp4:
            return
        img = filedialog.askopenfilename(title="サムネにする画像を選択",
                                         filetypes=[("画像", " ".join("*" + e for e in COVER_EXTS)), ("すべて", "*.*")])
        if not img:
            return
        self.status.config(text=f"サムネを付けています：{os.path.basename(mp4)} …")
        self.root.update_idletasks()

        res, name = [], os.path.basename(mp4)

        def work():
            res.append(attach_cover(ff, os.path.normpath(mp4), os.path.normpath(img)))

        def check():
            if not res:
                self.root.after(200, check)
                return
            ok, why = res[0]
            self._covering = False
            self.b_cover_file.config(state="normal")
            if ok:
                self.status.config(text=f"サムネを付けました：{name}")
            else:
                self.status.config(text=f"{name}：サムネは付けられませんでした")
                messagebox.showwarning(APP_TITLE, f"{name}\n\nサムネは付けられませんでした。mp4 は、そのまま残っています。\n\n{why}")
        self.b_cover_file.config(state="disabled")
        self._covering = True
        threading.Thread(target=work, daemon=True).start()
        self.root.after(200, check)

    def choose_outdir(self):
        d = filedialog.askdirectory(title="avsとmp4の保存先フォルダを選択")
        if d:
            self.vars["out_dir"].set(os.path.normpath(d))

    def tool(self, name):
        """プレビュー用に、ffmpeg / ffprobe を探す（通常用 → 24p用 → PATH の順）"""
        return (find_tool(name, self.vars["ffmpeg"].get())
                or find_tool(name, self.vars["ffmpeg24"].get()))

    def choose_ffmpeg(self, key="ffmpeg"):
        p = filedialog.askopenfilename(
            title="24p用の ffmpeg.exe を選択" if key == "ffmpeg24" else "ffmpeg.exe を選択",
            filetypes=[("ffmpeg", "ffmpeg.exe ffmpeg"), ("すべてのファイル", "*.*")])
        if p:
            self.vars[key].set(os.path.normpath(p))
            self.cur_path = None          # 動画の情報を調べ直す
            self.load_frame(force=True)

    # ---------- 設定
    def options(self):
        return {k: v.get() for k, v in self.vars.items()}

    def opts_for(self, path):
        """その動画で使う設定（共通の設定＋その動画の設定）"""
        o = self.options()
        o.update(self.fsets.get(path, {}))
        return o

    def on_change(self):
        self.update_enc_summary()
        self.update_states()
        self.refresh_preview()
        self.notify_assistant()

    def notify_assistant(self):
        if self.assistant is not None:
            try:
                self.assistant.on_app_change()
            except tk.TclError:
                self.assistant = None

    def open_assistant(self):
        if not HAS_PREVIEW:
            messagebox.showinfo(APP_TITLE, "補正アシスタントを使うには pillow と numpy が必要です。")
            return
        if not self.files:
            messagebox.showinfo(APP_TITLE, "先に動画を追加して、一覧で選んでください。")
            return
        if self.assistant is not None:
            try:
                self.assistant.win.deiconify()
                self.assistant.win.lift()
                self.assistant.win.focus_force()
                return
            except tk.TclError:
                self.assistant = None
        if not self.cur_path:
            self.load_frame(force=True)
        self.assistant = AssistWindow(self)

    def update_states(self):
        v = self.vars
        def st(on): return "normal" if on else "disabled"
        self.cb_field.config(state="readonly" if (v["deint"].get() or v["anime24"].get()
                                                  or self.any_cut_24()) else "disabled")
        self.e_plug.config(state="normal" if (v["anime24"].get() or self.any_cut_24() or cpu_deint(self.options()))
                           else "disabled")
        self.cb_deint_by.config(state="readonly" if v["deint"].get() else "disabled")
        for e in self.levels_entries:
            e.config(state=st(v["levels"].get()))
        self.e_hue.config(state=st(v["tweak"].get()))
        self.e_sat.config(state=st(v["tweak"].get()))
        for wdg in self.cast_widgets:
            wdg.config(state=st(v["cast"].get()))
        self.e_ccd.config(state=st(v["ccd"].get()))
        self.update_sync_note()
        self.update_flick_button()
        self.e_w.config(state=st(v["resize"].get()))
        self.e_h.config(state=st(v["resize"].get()))
        folder = v["out_mode"].get() == "folder"
        self.e_out.config(state=st(folder))
        self.b_out.config(state=st(folder))

    def update_sync_note(self):
        """「映像を音声に合わせる」の横に、選んでいる動画でどう調整するかを出す"""
        try:
            path = self.selected_path()
        except (tk.TclError, AttributeError):
            return
        if not path:
            self.sync_note.config(text="")
            return
        info = self.finfo.get(path)
        on = bool(self.vars["av_sync"].get())
        try:
            self.c_sync_mode.config(state="readonly" if on else "disabled")
        except (tk.TclError, AttributeError):
            pass
        if str(self.vars["av_sync_mode"].get()).startswith("速さ"):
            rate, resid, fps, why = load_sync_rate(path, info["nframes"] if info else 0)
            head = sync_rate_summary(rate, resid, fps)
        else:
            plan, fps, why = load_sync_plan(path, info["nframes"] if info else 0)
            head = sync_summary(plan, fps)
        if why:
            text = why + ("（チェックを入れても、何もしません）" if on else "")
        else:
            text = ("この動画では：" if on else "入れると：") + head
        self.sync_note.config(text=text, foreground=ui_color("note") if (on and why) else ui_color("muted"))

    def selected_path(self):
        sel = self.sel_paths()
        if sel:
            return sel[0]
        return self.files[0] if self.files else None

    def refresh_preview(self):
        """avsの中身を更新し、画像プレビューの更新を予約する"""
        path = self.selected_path() or r"C:\動画\sample.avi"
        info = self.finfo.get(path)
        try:
            parts = build_part_scripts(path, dict(self.options(), _flick=self.flick_fixes(path), _head=head_fix(path)), self.cuts.get(path),
                                       info["nframes"] if info else 0)
            text = parts[0][2]
        except ValueError as e:
            text = f"（設定にまちがいがあります）\n{e}"
        self.preview.config(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.config(state="disabled")
        self.schedule_image()

    # ---------- 画像プレビュー・位置の移動
    def schedule_image(self):
        if not HAS_PREVIEW:
            return
        if self.job:
            self.root.after_cancel(self.job)
        self.job = self.root.after(150, self.load_frame)

    def set_message(self, text):
        self.img_label.config(image="", text=text)
        self.img_label.image = None
        self.state_label.config(text="")

    def _on_img_press(self, event):
        self.img_label.focus_set()     # ←→キーで動かせるようにする
        self.show_before()

    def cur_frame(self):
        return int(round(self.pos.get()))

    def cur_info(self):
        return self.finfo.get(self.cur_path) if self.cur_path else None

    @staticmethod
    def _file_sig(path):
        """ファイルの大きさと更新日時（同じ名前で上書きされたかを見分ける用）"""
        try:
            st = os.stat(path)
            return (st.st_size, st.st_mtime_ns)
        except OSError:
            return None

    def info_for(self, path):
        """動画のフレームレート・フレーム数を調べる（調べた結果は覚えておく）。
        同じ名前でも、中身が変わっていれば（大きさ・更新日時が違えば）調べ直す"""
        sig = self._file_sig(path)
        old = self.finfo.get(path)
        if old is None or old.get("sig") != sig:
            info = probe_video(self.tool("ffprobe"), path)
            if info:
                info["sig"] = sig
                self.finfo[path] = info
            else:
                self.finfo.pop(path, None)
            return info
        return old

    def get_scan(self, path):
        """動画全体を調べた結果（メモリ → avs_maker_scan フォルダ の順に探す）。無ければ None。
        動画が変わっていれば（大きさ・更新日時が違えば）使わない"""
        if not path or not HAS_PREVIEW:
            return None
        sig = self._file_sig(path)
        if not sig:
            return None
        sc = self.scans.get(path, 0)
        if sc == 0 or (sc is not None and (sc["size"], sc["mtime"]) != sig):
            sc = load_scan(path, sig)
            self.scans[path] = sc
        return sc

    def add_scan_marks(self, path, frames):
        """自動で選んだ場面を、覚えた場面に足す（設定は変えない）"""
        lst = self.marks.setdefault(path, [])
        for n in frames:
            if n not in lst and len(lst) < MARK_MAX:
                lst.append(int(n))
        lst.sort()
        if path == self.cur_path:
            self.refresh_marks()
        self.schedule_save()
        self.notify_assistant()

    def forget_file(self, path):
        """一覧から消した・入れ直したファイルの、覚えていた長さや表示中の情報を捨てる"""
        self.scans.pop(path, None)
        self.finfo.pop(path, None)
        if path == self.cur_path:
            self.cur_path = None
            self.raw = None
            self.frame_key = None

    def update_pos_labels(self):
        info = self.cur_info()
        if info:
            n, last = self.cur_frame(), info["nframes"] - 1
            self.time_label.config(
                text=f"{fmt_tc(n, info['fps'])}  （フレーム {n}）  /  全体 {fmt_tc(last, info['fps'])}")
            s, e = self.pend["s"], self.pend["e"]
            self.pend_label.config(
                text="開始点: " + (f"{fmt_tc(s, info['fps'])} (#{s})" if s is not None else "先頭") +
                     "   終了点: " + (f"{fmt_tc(e, info['fps'])} (#{e})" if e is not None else "最後"))
        else:
            self.time_label.config(text="")
            self.pend_label.config(text="（動画を選ぶと、ここに開始点・終了点が出ます）")
        if getattr(self, "pend_label2", None) is not None:
            self.pend_label2.config(text=self.pend_label.cget("text"))
        self.draw_seg_bar()

    def goto_edge(self, last):
        """動画の最初（last が False）か、最後のコマへ移動する"""
        info = self.cur_info()
        if not info:
            return "break"
        self.goto_frame(info["nframes"] - 1 if last else 0)
        return "break"

    def seg_bar_x(self, n):
        """コマ n が、帯の上で横のどこに来るか（下のつまみと同じ位置）"""
        try:
            return float(self.scale.coords(n)[0])
        except (tk.TclError, TypeError, IndexError, ValueError):
            return 0.0

    def seg_chip(self, i):
        """一覧の行の頭に付ける、区間の色の小さい四角"""
        chips = self.__dict__.setdefault("_seg_chips", {})
        c = SEG_COLORS[i % len(SEG_COLORS)]
        if c not in chips:
            img = tk.PhotoImage(width=12, height=12)
            img.put(c, to=(0, 0, 12, 12))
            chips[c] = img
        return chips[c]

    def draw_seg_bar(self):
        """残す区間・選んでいる途中の範囲・今の位置を、帯に描く（見るだけ。設定は変えない）"""
        bar = getattr(self, "seg_bar", None)
        if bar is None:
            return
        bar.delete("all")
        info = self.cur_info()
        if not info or info["nframes"] < 2:
            return
        last = info["nframes"] - 1
        h = SEG_BAR_H
        x0, x1 = self.seg_bar_x(0), self.seg_bar_x(last)
        if x1 - x0 < 4:
            return
        lst = self.cuts.get(self.cur_path, []) if self.cur_path else []
        if not lst:        # 区間なし ＝ 全部が残る
            bar.create_rectangle(x0, 3, x1, h - 3, fill=SEG_BAR_ALL, width=0)
        else:
            bar.create_rectangle(x0, 6, x1, h - 6, fill=SEG_BAR_CUT, width=0)
            for i, (s, e, _f) in enumerate(lst):
                a, b = self.seg_bar_x(min(s, last)), self.seg_bar_x(min(e, last))
                b = max(b, a + 2)
                bar.create_rectangle(a, 3, b, h - 3, fill=SEG_COLORS[i % len(SEG_COLORS)], width=0)
                if b - a >= 16:
                    bar.create_text((a + b) / 2, h / 2, text=str(i + 1), fill="#111",
                                    font=("Consolas", 9, "bold"))
        for a_, b_ in self.flicks.get(self.cur_path, []):      # 揺れをならす範囲：帯の下に、白い線（v1.52.1）
            a, b = self.seg_bar_x(min(a_, last)), self.seg_bar_x(min(b_, last))
            bar.create_rectangle(a, h - 4, max(b, a + 3), h, fill="#ffffff", outline="#000000", width=1)
        s, e = self.pend["s"], self.pend["e"]
        if s is not None or e is not None:       # 選んでいる途中の範囲（まだ登録していない）
            a = self.seg_bar_x(s if s is not None else 0)
            b = self.seg_bar_x(e if e is not None else last)
            bar.create_rectangle(a, 1, max(b, a + 2), h - 1, outline=SEG_BAR_PEND, width=2,
                                 dash=() if (s is not None and e is not None) else (4, 3))
            for v, x in ((s, a), (e, b)):
                if v is not None:
                    bar.create_line(x, 0, x, h, fill=SEG_BAR_PEND, width=3)
        x = self.seg_bar_x(min(self.cur_frame(), last))
        bar.create_line(x, 0, x, h, fill="#000", width=3)
        bar.create_line(x, 0, x, h, fill="#fff", width=1)

    def on_seg_bar_click(self, event):
        info = self.cur_info()
        if not info or info["nframes"] < 2:
            return
        last = info["nframes"] - 1
        x0, x1 = self.seg_bar_x(0), self.seg_bar_x(last)
        if x1 - x0 < 4:
            return
        f = min(max((event.x - x0) / (x1 - x0), 0.0), 1.0)
        self.goto_frame(int(round(f * last)))

    def on_slide(self, _=None):
        self.update_pos_labels()

    def step(self, direction, big=False):
        info = self.cur_info()
        if not info:
            return "break"
        d = (max(1, int(round(info["fps"]))) if big else 1) * direction
        n = min(max(self.cur_frame() + d, 0), info["nframes"] - 1)
        self.pos.set(n)
        self.update_pos_labels()
        self.schedule_image()
        return "break"

    def load_frame(self, force=False):
        self.job = None
        if not HAS_PREVIEW:
            return
        path = self.selected_path()
        if not path:
            self.raw = None
            self.cur_path = None
            self.set_message("動画を追加すると、ここに1コマ表示されます")
            self.update_pos_labels()
            self.refresh_cut_list()
            return
        ffmpeg = self.tool("ffmpeg")
        if not ffmpeg:
            self.raw = None
            self.set_message("ffmpegが見つかりません。\n左の「④ エンコード」の「通常用ffmpeg」で\nffmpeg.exe を選んでください")
            return

        # 別のファイルを選んだ（または「取り直す」で、まだ長さを調べられていない）→ 長さを調べて、初期の場面を決める
        cached = self.finfo.get(path)
        changed = cached is not None and cached.get("sig") != self._file_sig(path)   # 同じ名前で上書きされた
        if path != self.cur_path or changed or (force and cached is None):
            self.cur_path = path
            self.pend = {"s": None, "e": None}
            info = self.info_for(path)
            if info:
                self.scale.config(to=max(info["nframes"] - 1, 1))
                self.pos.set(min(int(info["nframes"] * 0.1), int(120 * info["fps"])))
            else:
                self.scale.config(to=1)
                self.pos.set(0)
            self.update_pos_labels()
            self.refresh_cut_list()

        info = self.cur_info()
        o = self.options()
        n = self.cur_frame()
        key = (path, n, o["deint"], o["field"], ffmpeg)
        if force or key != self.frame_key or self.raw is None:
            t = max(0.0, (n - 0.3) / info["fps"]) if info else 0.0   # そのコマが確実に出る位置
            self.root.config(cursor="watch")
            self.root.update_idletasks()
            try:
                if not force and key in self.frame_cache:
                    self.raw = self.frame_cache[key]
                else:
                    self.raw = grab_frame(ffmpeg, path, t, o["deint"], o["field"])
                    self.cache_frame(key, self.raw)
                self.frame_key = key
            except Exception as e:
                self.raw = None
                self.frame_key = None
                self.set_message(f"1コマを取り出せませんでした。\n{e}")
                return
            finally:
                self.root.config(cursor="")
        self.render_preview()

    def render_preview(self):
        if self.raw is None:
            return
        o = self.options()
        aspect = display_aspect(self.raw.width, self.raw.height, o)
        pw, ph = self.pv_w, self.pv_h
        if aspect >= pw / ph:
            w, h = pw, int(pw / aspect)
        else:
            w, h = int(ph * aspect), ph
        base = self.raw.resize((max(w, 1), max(h, 1)), Image.BILINEAR)
        self.before_img = ImageTk.PhotoImage(base)
        msg, color = "", ui_color("muted")
        try:
            after = Image.fromarray(simulate(np.asarray(base), o))
            self.after_img = ImageTk.PhotoImage(after)
            if o["ccd"]:
                msg = "※CCD の効果はプレビューには出ません"
        except ValueError as e:
            self.after_img = self.before_img
            msg, color = f"設定にまちがいがあります：{e}", ui_color("bad")
        if not self.cur_info():
            msg, color = ("※動画の長さを調べられなかったため、先頭のコマを表示しています。\n"
                          "（ffprobe が見つからないか、読めない動画です。真っ黒なら「この場面を取り直す」を）",
                          ui_color("bad"))
        self.note.config(text=msg, foreground=color)
        self.show_after()
        self.update_scope()

    def _show(self, img, label):
        if img is None:
            return
        self.img_label.config(image=img, text="")
        self.img_label.image = img
        self.state_label.config(text=label)

    def show_after(self):
        self._show(self.after_img, "▼ 補正後（avsで出る見た目の目安）")

    def show_before(self):
        self._show(self.before_img, "▼ 補正前")

    # ---------- 移動先の入力・チェックする場面
    def cache_frame(self, key, img):
        self.frame_cache[key] = img
        while len(self.frame_cache) > 24:          # 古いものから捨てる
            self.frame_cache.pop(next(iter(self.frame_cache)))

    def jump_to(self):
        info = self.cur_info()
        if not self.cur_path:
            return "break"
        try:
            n = parse_position(self.jump_var.get(), info["fps"] if info else 0,
                               info["nframes"] if info else 0)
        except ValueError as e:
            messagebox.showwarning(APP_TITLE, str(e))
            return "break"
        self.goto_frame(n)
        return "break"

    def goto_frame(self, n):
        self.pos.set(n)
        self.update_pos_labels()
        self.schedule_image()

    def refresh_marks(self):
        self.marklist.delete(0, "end")
        info = self.cur_info()
        for i, n in enumerate(self.marks.get(self.cur_path, []) if self.cur_path else [], 1):
            t = fmt_tc(n, info["fps"]) if info else "?"
            self.marklist.insert("end", f"{i}.  {t}   （フレーム {n}）")

    def add_mark(self):
        if not self.cur_path or not self.cur_info():
            messagebox.showinfo(APP_TITLE, "先に動画を選んで、画像プレビューに場面を表示してください。")
            return
        n = self.cur_frame()
        lst = self.marks.setdefault(self.cur_path, [])
        if n in lst:
            self.status.config(text=f"フレーム {n} はもう覚えています")
            return
        if len(lst) >= MARK_MAX:
            messagebox.showinfo(APP_TITLE, f"覚えておける場面は {MARK_MAX} までです。いらない場面を「選んだ場面を忘れる」で消してください。")
            return
        lst.append(n)
        lst.sort()
        self.refresh_marks()
        self.marklist.selection_set(lst.index(n))
        self.status.config(text=f"フレーム {n} を覚えました（{len(lst)} 場面）")
        self.schedule_save()
        self.notify_assistant()

    def delete_mark(self):
        sel = self.marklist.curselection()
        lst = self.marks.get(self.cur_path, [])
        if not sel or not lst:
            return
        for i in reversed(sel):
            if i < len(lst):
                self.forget_mark(lst[i], refresh=False)
        self.refresh_marks()
        self.schedule_save()
        self.notify_assistant()

    def forget_mark(self, n, refresh=True):
        """覚えた場面を1つ忘れる（その場面の演出チェック・肌の見本も消す）"""
        p = self.cur_path
        if p in self.marks and n in self.marks[p]:
            self.marks[p].remove(n)
        sc = self.get_scan(p)                # 自動で選んだ場面を外したら、選び直すときに同じ所を選ばないように覚えておく
        if sc and str(n) in sc["picked"]:
            del sc["picked"][str(n)]
            sc["skip"].append(int(n))
            save_scan_meta(sc)
        self.mflags.get(p, {}).pop(n, None)
        if p in self.skins:
            self.skins[p] = [x for x in self.skins[p] if x[0] != n]
        if p in self.whites:
            self.whites[p] = [x for x in self.whites[p] if x[0] != n]
        if refresh:
            self.refresh_marks()
            self.schedule_save()

    def goto_mark(self):
        sel = self.marklist.curselection()
        lst = self.marks.get(self.cur_path, [])
        if sel and sel[0] < len(lst):
            self.goto_frame(lst[sel[0]])

    def batch_compare(self, mode):
        """覚えた場面の比較画像（補正前｜補正後）を、縦に並べた1枚にする"""
        if self._batch_running:
            return
        path, info = self.cur_path, self.cur_info()
        frames = list(self.marks.get(path, [])) if path else []
        if not frames:
            messagebox.showinfo(APP_TITLE, "覚えた場面がありません。\n"
                                           "見比べたい場面で「この場面を覚える」を押してください。")
            return
        ffmpeg = self.tool("ffmpeg")
        if not ffmpeg:
            messagebox.showwarning(APP_TITLE, "ffmpegが見つかりません。")
            return
        o = self.options()
        try:
            parse_color(o)
        except ValueError as e:
            messagebox.showwarning(APP_TITLE, str(e))
            return
        save_to = None
        if mode == "save":
            base = os.path.splitext(os.path.basename(path))[0]
            save_to = filedialog.asksaveasfilename(
                title="比較画像の保存先", defaultextension=".png",
                initialdir=os.path.dirname(path), initialfile=f"{base}_比較_{len(frames)}場面.png",
                filetypes=[("PNG画像", "*.png"), ("JPEG画像", "*.jpg")])
            if not save_to:
                return
        with_real = bool(self.cmp_real.get()) and bool(info)
        if with_real and self.running and not messagebox.askyesno(
                APP_TITLE, "エンコード中です。実際の AviSynth の結果も並べると、遅くなったり、メモリが足りなくなったりすることがあります。続けますか？"):
            return
        cuts = self.cuts.get(path)
        known = {}                               # 補正アシスタントで、もう確かめてある結果は使い回す
        if with_real and self.assistant is not None and self.assistant.path() == path:
            known = dict(self.assistant.real)
        self._batch_running = True
        for b in (self.b_mcopy, self.b_msave):
            b.config(state="disabled")
        name = os.path.basename(path)
        prog = {"i": 0, "result": None}          # 作業スレッドとのやりとり（画面の操作は表のスレッドだけで行う）

        def work():
            try:
                imgs = []
                for i, n in enumerate(frames, 1):
                    prog["i"] = i
                    key = (path, n, o["deint"], o["field"], ffmpeg)
                    raw = self.frame_cache.get(key)
                    if raw is None:
                        t = max(0.0, (n - 0.3) / info["fps"]) if info else 0.0
                        raw = grab_frame(ffmpeg, path, t, o["deint"], o["field"])
                    title = f"{name}   フレーム {n}" + (f"（{fmt_tc(n, info['fps'])}）" if info else "")
                    kind = cut_kind(cuts, n)             # 24p化の区間が混ざる動画では、場面ごとに、どちらの区間かを書く
                    if kind == "24" and cut_kind(cuts) == "mixed":
                        title += "［24p化の区間］"
                    elif kind == "plain":
                        title += ("［ふつうの区間：「実際」は KFMDeint、エンコードは QTGMC］"
                                  if (with_real and o.get("deint") and not cpu_deint(o)) else "［ふつうの区間］")
                    real = None
                    if with_real:
                        plan = plan_real(path, dict(o, _flick=self.flick_fixes(path), _head=head_fix(path)), cuts, info["nframes"], n)
                        if isinstance(plan, str):
                            real = plan
                        else:
                            ff, text, s, e, _ = plan
                            res = known.get(n)
                            try:
                                real = res["img"] if (res and res["key"] == text) else real_frame(ff, text, o, n, s, e, {})[0]
                                title += "　" + real_summary(compare_real(raw, real, o)) + "　" + real_clip_summary(real_clip(real))
                            except Exception as ex:
                                real = str(ex)
                        if isinstance(real, str):
                            prog["fail"] = prog.get("fail", 0) + 1
                            prog.setdefault("why", real)
                    imgs.append(make_compare_image(raw, o, title, show_settings=False, real=real))
                prog["result"] = ("ok", stack_compare_images(imgs, o, cuts))
            except Exception as e:
                prog["result"] = ("err", e)

        def poll():
            if prog["result"] is None:
                self.status.config(text=f"比較画像を作っています…（{prog['i']}/{len(frames)} 場面）"
                                        + ("　実際の AviSynth で動かしています" if with_real else ""))
                self.root.after(150, poll)
                return
            kind, val = prog["result"]
            if kind == "ok":
                self._batch_done(val, mode, save_to, len(frames))
                if prog.get("fail"):       # 画像はできているが、実際の結果を取れなかった場面がある
                    messagebox.showwarning(APP_TITLE, f"{prog['fail']} 場面で、実際の AviSynth の結果を取り出せませんでした"
                                                      f"（比較画像のその欄に、理由を書いてあります）。\n\n{prog['why']}")
            else:
                self._batch_done(None, mode, save_to, 0, val)

        threading.Thread(target=work, daemon=True).start()
        self.root.after(150, poll)

    def _batch_done(self, img, mode, save_to, count, err=None):
        self._batch_running = False
        self.b_msave.config(state="normal")
        if os.name == "nt":
            self.b_mcopy.config(state="normal")
        if img is None:
            self.status.config(text="")
            messagebox.showwarning(APP_TITLE, f"比較画像を作れませんでした。\n{err}")
            return
        if mode == "copy":
            try:
                ok = copy_image_to_clipboard(img)
            except Exception:
                ok = False
            if ok:
                self.status.config(text=f"{count} 場面の比較画像をコピーしました。チャットなどに Ctrl+V で貼り付けられます。")
            else:
                messagebox.showwarning(APP_TITLE, "クリップボードにコピーできませんでした。「まとめて保存…」を使ってください。")
        else:
            try:
                if save_to.lower().endswith((".jpg", ".jpeg")):
                    img.save(save_to, quality=95)
                else:
                    img.save(save_to)
                self.status.config(text=f"{count} 場面の比較画像を保存しました：{save_to}")
            except OSError as e:
                messagebox.showwarning(APP_TITLE, f"保存できませんでした。\n{e}")

    # ---------- 比較画像（補正前｜補正後）
    def _compare_image(self):
        """今表示している場面の比較画像を作る。作れなければメッセージを出して None"""
        if self.raw is None or not self.cur_path:
            messagebox.showinfo(APP_TITLE, "先に動画を選んで、画像プレビューに場面を表示してください。")
            return None
        info = self.cur_info()
        n = self.cur_frame()
        title = os.path.basename(self.cur_path) + f"   フレーム {n}"
        if info:
            title += f"（{fmt_tc(n, info['fps'])}）"
        try:
            return make_compare_image(self.raw, self.options(), title, cuts=self.cuts.get(self.cur_path), n=n)
        except ValueError as e:
            messagebox.showwarning(APP_TITLE, str(e))
        except Exception as e:
            messagebox.showwarning(APP_TITLE, f"比較画像を作れませんでした。\n{e}")
        return None

    def copy_compare(self):
        img = self._compare_image()
        if img is None:
            return
        try:
            ok = copy_image_to_clipboard(img)
        except Exception:
            ok = False
        if ok:
            self.status.config(text="比較画像をコピーしました。チャットなどに Ctrl+V で貼り付けられます。")
        else:
            messagebox.showwarning(APP_TITLE, "クリップボードにコピーできませんでした。「保存…」を使ってください。")

    def save_compare(self):
        img = self._compare_image()
        if img is None:
            return
        base = os.path.splitext(os.path.basename(self.cur_path))[0]
        path = filedialog.asksaveasfilename(
            title="比較画像の保存先", defaultextension=".png",
            initialdir=os.path.dirname(self.cur_path),
            initialfile=f"{base}_f{self.cur_frame()}_比較.png",
            filetypes=[("PNG画像", "*.png"), ("JPEG画像", "*.jpg")])
        if not path:
            return
        try:
            if path.lower().endswith((".jpg", ".jpeg")):
                img.save(path, quality=95)
            else:
                img.save(path)
            self.status.config(text=f"比較画像を保存しました：{path}")
        except OSError as e:
            messagebox.showwarning(APP_TITLE, f"保存できませんでした。\n{e}")

    # ---------- カット編集
    def set_start(self):
        if not self.cur_info():
            return
        n = self.cur_frame()
        self.pend["s"] = n
        if self.pend["e"] is not None and self.pend["e"] < n:
            self.pend["e"] = None
        self.update_pos_labels()

    def set_end(self):
        if not self.cur_info():
            return
        n = self.cur_frame()
        self.pend["e"] = n
        if self.pend["s"] is not None and self.pend["s"] > n:
            self.pend["s"] = None
        self.update_pos_labels()

    def add_segment(self):
        info = self.cur_info()
        if not info:
            return
        s = self.pend["s"] if self.pend["s"] is not None else 0
        e = self.pend["e"] if self.pend["e"] is not None else info["nframes"] - 1
        if e < s:
            messagebox.showwarning(APP_TITLE, "終了点が開始点より前になっています。")
            return
        lst = list(self.cuts.get(self.cur_path, []))
        fps = info["fps"]
        inside = next((i for i, (a, b, _) in enumerate(lst) if a <= s and e <= b), None)
        if inside is not None:
            a, b, f = lst[inside]
            if (a, b) == (s, e):
                messagebox.showinfo(APP_TITLE, "同じ区間がすでに登録されています。")
                return
            # すでに登録した区間の中を選んだ → 黙って吸収せず、範囲を狭めるか確認する
            if not messagebox.askyesno(
                    APP_TITLE,
                    f"選んだ範囲は、登録済みの区間 {inside + 1}"
                    f"（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）の中にあります。\n\n"
                    f"区間 {inside + 1} を、この範囲\n（{fmt_tc(s, fps)} 〜 {fmt_tc(e, fps)}）に置き換えますか？\n\n"
                    "「はい」＝置き換える（範囲が狭くなります）\n「いいえ」＝何もしない"):
                return
            lst[inside] = (s, e, f)
        else:
            lst.append((s, e, bool(self.vars["anime24"].get())))
        self.cuts[self.cur_path] = normalize_cuts(lst)
        self.pend = {"s": None, "e": None}
        self.update_pos_labels()
        self.refresh_cut_list()
        self.refresh_preview()
        self.save_settings()

    def delete_segment(self):
        if not self.cur_path or not self.cuts.get(self.cur_path):
            return
        sel = self.seg_selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, "削除したい区間を、リストの中から押して選んでください。\n"
                                           "（右クリックでも削除できます）")
            return
        lst = list(self.cuts.get(self.cur_path, []))
        for i in reversed(sel):
            if i < len(lst):
                del lst[i]
        self.cuts[self.cur_path] = lst
        self.refresh_cut_list()
        self.refresh_preview()
        self.save_settings()

    def clear_segments(self):
        if self.cur_path and self.cuts.get(self.cur_path):
            self.cuts[self.cur_path] = []
            self.refresh_cut_list()
            self.refresh_preview()
            self.save_settings()

    def seg_selection(self):
        return sorted(int(i) for i in self.seglist.selection() if i.isdigit())

    def any_cut_24(self):
        return any(c[2] for c in self.cuts.get(self.cur_path, []) or [])

    def on_seg_click(self, event):
        """左端のチェック欄を押したら、その区間の24p化を切り替える"""
        iid = self.seglist.identify_row(event.y)
        if self.seglist.identify_region(event.x, event.y) not in ("tree", "cell"):
            return
        if not iid or self.seglist.identify_column(event.x) != "#0":
            return
        lst = list(self.cuts.get(self.cur_path, []))
        i = int(iid)
        if i >= len(lst):
            return
        s, e, f = lst[i]
        lst[i] = (s, e, not f)
        self.cuts[self.cur_path] = lst          # 並べ直しや結合はしない（切り替えたあとで区間が減らないように）
        self.refresh_cut_list()
        self.seglist.selection_set(str(i))
        self.update_states()
        self.refresh_preview()
        self.save_settings()
        return "break"

    def edit_segment(self, i, start=None, end=None):
        """登録してある区間 i の、開始点か終了点を直す（v1.46.0）。ほかの区間と重なる直し方は、受け付けない
        （黙ってほかの区間を削ったり、つなげたりしない）。24p化の印はそのまま。区間の形・avs の作り方は変えていない"""
        info = self.cur_info()
        lst = list(self.cuts.get(self.cur_path, []))
        if not info or not (0 <= i < len(lst)):
            return False
        s, e, f = lst[i]
        ns = s if start is None else int(start)
        ne = e if end is None else int(end)
        ns, ne = min(max(ns, 0), info["nframes"] - 1), min(max(ne, 0), info["nframes"] - 1)
        fps = info["fps"]
        if ne < ns:
            messagebox.showwarning(APP_TITLE, f"終了点（{fmt_tc(ne, fps)}）が、開始点（{fmt_tc(ns, fps)}）より前になります。\n"
                                              "先に、もう片方の点を直してください。")
            return False
        for j, (a, b, _) in enumerate(lst):
            if j != i and ns <= b and a <= ne:
                messagebox.showwarning(
                    APP_TITLE, f"この直し方だと、区間 {j + 1}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）と重なります。\n"
                               "重ならない位置にするか、先に区間 " f"{j + 1} を直してください。")
                return False
        if (ns, ne) == (s, e):
            return True
        lst[i] = (ns, ne, f)
        lst.sort(key=lambda x: x[0])
        self.cuts[self.cur_path] = lst
        self.refresh_cut_list()
        try:
            self.seglist.selection_set(str(lst.index((ns, ne, f))))
        except (ValueError, tk.TclError):
            pass
        self.update_pos_labels()
        self.refresh_preview()
        self.save_settings()
        self.status.config(text=f"区間を直しました：{fmt_tc(ns, fps)} 〜 {fmt_tc(ne, fps)}")
        return True

    def split_segment(self, i, at):
        """区間 i を、フレーム at の手前で 2つに分ける（v1.51.0）。前半は at の 1つ前まで、後半は at から。
        残すコマは 1つも変わらない。24p化の印は両方に引きつぐ（分けたあと、片方だけ切り替えられる）"""
        info = self.cur_info()
        lst = list(self.cuts.get(self.cur_path, []))
        if not info or not (0 <= i < len(lst)):
            return False
        s, e, f = lst[i]
        at = int(at)
        if not (s < at <= e):
            messagebox.showinfo(APP_TITLE, f"今の位置が、区間 {i + 1} の中（開始点より後ろ）にあるときだけ分けられます。")
            return False
        lst[i:i + 1] = [(s, at - 1, f), (at, e, f)]
        self.cuts[self.cur_path] = lst
        self.refresh_cut_list()
        try:
            self.seglist.selection_set(str(i + 1))
        except tk.TclError:
            pass
        self.update_pos_labels()
        self.refresh_preview()
        self.save_settings()
        fps = info["fps"]
        self.status.config(text=f"区間 {i + 1} を {fmt_tc(at, fps)} で 2つに分けました（左端の □ で、片方だけ 24p化を切り替えられます）")
        return True

    def join_segment(self, i):
        """区間 i と、すぐ後ろにつながっている区間 i+1 を、1つに戻す（v1.51.0）。間にコマが空いているときは、つなげない
        （カットした所が黙って戻らないように）。24p化の印は、前の区間のもの"""
        lst = list(self.cuts.get(self.cur_path, []))
        if not (0 <= i < len(lst) - 1):
            return False
        gap = lst[i + 1][0] - lst[i][1] - 1
        if gap < 0:
            return False
        if gap > 0 or bool(lst[i][2]) != bool(lst[i + 1][2]):
            # v1.54.1：間が空いている・24p化の印が違うときは、黙ってつなげず、何が変わるかを見せて聞く
            info = self.cur_info()
            notes = []
            if gap > 0:
                notes.append(f"・間の {gap:,} コマ" + (f"（{fmt_dur(gap / info['fps'])}）" if info else "") + "は、今はカットされる所です。つなげると、そこも残ります。")
            if bool(lst[i][2]) != bool(lst[i + 1][2]):
                notes.append(f"・24p化の印が違います。つなげると、前の区間に合わせて、全体が「24p化{'する' if lst[i][2] else 'しない'}」になります。")
            if not messagebox.askyesno(APP_TITLE, f"区間 {i + 1} と {i + 2} を 1つにつなげます。\n\n" + "\n".join(notes) + "\n\nつなげますか？",
                                       default="no", parent=self.root):
                return False
        lst[i:i + 2] = [(lst[i][0], lst[i + 1][1], lst[i][2])]
        self.cuts[self.cur_path] = lst
        self.refresh_cut_list()
        try:
            self.seglist.selection_set(str(i))
        except tk.TclError:
            pass
        self.update_pos_labels()
        self.refresh_preview()
        self.save_settings()
        self.status.config(text=f"区間 {i + 1} と {i + 2} を 1つにつなげました")
        return True

    def edit_segment_dialog(self, i):
        """区間の開始点・終了点を、数字（フレーム番号か時間）で直す小さな窓"""
        info = self.cur_info()
        lst = self.cuts.get(self.cur_path, [])
        if not info or not (0 <= i < len(lst)):
            return
        s, e, _ = lst[i]
        fps, n = info["fps"], info["nframes"]
        win = tk.Toplevel(self.root)
        win.title(f"区間 {i + 1} を直す")
        win.transient(self.root)
        win.resizable(False, False)
        body = ttk.Frame(win, padding=12); body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"区間 {i + 1}：フレーム番号（例：18743）か、時間（例：10:25.4）で入れてください。").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        vs, ve = tk.StringVar(value=str(s)), tk.StringVar(value=str(e))
        for r, (label, var, val) in enumerate((("開始点", vs, s), ("終了点", ve, e)), start=1):
            ttk.Label(body, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ent = ttk.Entry(body, textvariable=var, width=16); ent.grid(row=r, column=1, sticky="w", padx=6)
            ttk.Label(body, text=f"今：{fmt_tc(val, fps)}（#{val}）", foreground=ui_color("muted")).grid(row=r, column=2, sticky="w")
            if r == 1:
                ent.focus_set(); ent.select_range(0, "end")

        def ok(*_):
            try:
                a, b = parse_position(vs.get(), fps, n), parse_position(ve.get(), fps, n)
            except ValueError as err:
                messagebox.showwarning(APP_TITLE, str(err), parent=win)
                return
            if self.edit_segment(i, start=a, end=b):
                win.destroy()

        brow = ttk.Frame(body); brow.grid(row=3, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(brow, text="直す", command=ok).pack(side="left", padx=4)
        ttk.Button(brow, text="やめる", command=win.destroy).pack(side="left")
        win.bind("<Return>", ok)
        win.bind("<Escape>", lambda e: win.destroy())

    def goto_segment_end(self, i):
        lst = self.cuts.get(self.cur_path, [])
        if 0 <= i < len(lst):
            self.pos.set(lst[i][1])
            self.update_pos_labels()
            self.load_frame()

    def on_seg_rightclick(self, event):
        """右クリックで、その区間を選んで、直す・移動する・削除するメニューを出す"""
        iid = self.seglist.identify_row(event.y)
        if not iid:
            return
        if iid not in self.seglist.selection():
            self.seglist.selection_set(iid)
        menu = tk.Menu(self.root, tearoff=0)
        if iid.startswith("f"):          # 区間と合わない「揺れをならす範囲」の行
            t = self.flick_loose_selected()
            if not t:
                return
            menu.add_command(label="この範囲の頭へ移動", command=lambda: self.goto_frame(t[0]))
            menu.add_command(label="この範囲の終わりへ移動", command=lambda: self.goto_frame(t[1]))
            menu.add_command(label="ならした動画を作る・作り直す…", command=self.open_flick)
            menu.add_separator()
            menu.add_command(label="この範囲をやめる（揺れをならさない）", command=lambda: self.flick_drop(*t))
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
            return
        i, info = int(iid), self.cur_info()
        if info and len(self.seglist.selection()) == 1:
            cur, fps = self.cur_frame(), info["fps"]
            menu.add_command(label=f"開始点を、今の位置（{fmt_tc(cur, fps)}）にする", command=lambda: self.edit_segment(i, start=cur))
            menu.add_command(label=f"終了点を、今の位置（{fmt_tc(cur, fps)}）にする", command=lambda: self.edit_segment(i, end=cur))
            menu.add_command(label="数字で直す…", command=lambda: self.edit_segment_dialog(i))
            menu.add_separator()
            lst = self.cuts.get(self.cur_path, [])
            if i < len(lst):
                inside = lst[i][0] < cur <= lst[i][1]
                menu.add_command(label=f"今の位置（{fmt_tc(cur, fps)}）で 2つに分ける", command=lambda: self.split_segment(i, cur),
                                 state="normal" if inside else "disabled")
                # v1.54.1：つなげる項目は、前・次の区間があれば、いつも出す（出たり出なかったりしないように）。
                # 間が空いているときは、項目にそう書き、押したときに確かめる
                def gap_note(a, b):
                    g = lst[b][0] - lst[a][1] - 1
                    return f"（間の {g:,} コマも残ります）" if g > 0 else ""
                if i > 0:
                    menu.add_command(label=f"前の区間（{i}）と 1つにつなげる{gap_note(i - 1, i)}", command=lambda: self.join_segment(i - 1))
                if i + 1 < len(lst):
                    menu.add_command(label=f"次の区間（{i + 2}）と 1つにつなげる{gap_note(i, i + 1)}", command=lambda: self.join_segment(i))
                menu.add_separator()
            menu.add_command(label="開始点へ移動", command=self.goto_segment)
            menu.add_command(label="終了点へ移動", command=lambda: self.goto_segment_end(i))
            menu.add_separator()
        menu.add_command(label="選んだ区間を削除", command=self.delete_segment)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def on_seg_double(self, event):
        if self.seglist.identify_column(event.x) == "#0":
            return "break"
        t = self.flick_loose_selected()
        if t:
            return self.goto_frame(t[0])
        self.goto_segment()

    def goto_segment(self):
        sel = self.seg_selection()
        lst = self.cuts.get(self.cur_path, [])
        if sel and sel[0] < len(lst):
            self.pos.set(lst[sel[0]][0])
            self.update_pos_labels()
            self.load_frame()

    def on_cut_disp(self):
        """区間の表示（時間／フレーム番号／両方）を切り替えた"""
        sel = self.seglist.selection()
        self.refresh_cut_list()
        try:
            self.seglist.selection_set([i for i in sel if self.seglist.exists(i)])
        except tk.TclError:
            pass
        self.schedule_save()

    def refresh_cut_list(self):
        self.refresh_marks()
        if self.cur_path:
            self.update_row(self.cur_path)          # 一覧の「処理」列（区間の数・24p）を更新
        self.seglist.delete(*self.seglist.get_children())
        info = self.cur_info()
        lst = self.cuts.get(self.cur_path, []) if self.cur_path else []
        if not info:
            self.cut_total.config(text="")
            self.refresh_flick_list()
            return
        fps = info["fps"]
        mode = self.vars["cut_disp"].get()

        def pos_text(n):
            if mode == "time":
                return fmt_tc(n, fps)
            if mode == "frame":
                return f"#{n}"
            return f"{fmt_tc(n, fps)} (#{n})"

        # 明るさの揺れをならす範囲：区間と同じ範囲のものは、その区間の行の印として出す。
        # 区間と合わないもの（開始点〜終了点で決めた範囲・あとで区間を直したもの）は、下に別の行として出す（v1.52.1）
        for i, (s, e, f) in enumerate(lst):
            length = f"{e - s + 1} コマ" if mode == "frame" else fmt_dur((e - s + 1) / fps)
            self.seglist.insert(
                "", "end", iid=str(i), text="☑" if f else "☐", image=self.seg_chip(i),
                values=(f"{i + 1}: {pos_text(s)} 〜 {pos_text(e)}   （{length}）",))
        # 揺れをならす範囲は、「明るさの揺れ」のタブの一覧に出す（v1.64.0。v1.63.4 までは、この一覧の列と、下の行に出していた）
        n = kept_frames(lst, info["nframes"])
        self.cut_total.config(
            text=f"残す合計 {fmt_dur(n / fps)} ／ 全体 {fmt_dur(info['nframes'] / fps)}" if lst
            else f"カットなし（全体 {fmt_dur(info['nframes'] / fps)}）")
        self.update_states()
        self.refresh_flick_list()
        self.scan_marks()

    # ---------- 設定の保存
    def load_settings(self):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        for k, var in self.vars.items():
            if k in data:
                var.set(data[k])
        # v1.56.0：前に開いていたときの、動画の一覧（戻すのは、更新で開き直したときか、ボタンを押したときだけ）
        try:
            self.prev_list = [str(p) for p in (data.get("last_list") or []) if isinstance(p, str)]
            self.prev_auto = bool(data.get("last_list_restore"))
            keep = data.get("flick_keep")
            self.flick_keep = {str(k): v for k, v in keep.items()} if isinstance(keep, dict) else {}
            if data.get("flick_old_keep") in dict(FLICK_OLD_KEEPS):
                self.flick_old_keep = data["flick_old_keep"]
        except (TypeError, AttributeError):
            self.prev_list, self.prev_auto = [], False
        try:   # 古い版で保存したカット区間（パスごと）も読み込んでおく
            self.cuts = {p: normalize_cuts(c) for p, c in data.get("_cuts", {}).items()}
        except (ValueError, TypeError, AttributeError):
            self.cuts = {}

    def save_settings(self):
        """共通の設定（ffmpegの場所など）と、一覧にある動画ごとの設定を保存する"""
        self._save_job = None
        data = self.options()        # 動画ごとの項目は「次に追加する動画の初期値」として残る
        data[UI_THEME_SETTING] = ui_theme_key()
        data["pane_right_w"], data["pane_top_h"] = int(self.pane_w or 0), int(self.pane_h or 0)   # 列の境目の位置（0 ＝ 自動）
        # 動画の一覧（v1.56.0）。一覧が空の間は、まだ戻していない「前の一覧」をそのまま残す
        data["last_list"] = list(self.files) or list(self.prev_list)
        data["last_list_restore"] = bool(self.prev_auto)
        data[MCP_SETTING] = self.mcp is not None          # AI とつなぐ（ベータ）のオン・オフ
        data[MCP_ACT_SETTING] = bool(self.mcp_act)        # AI に操作も許すか
        if self.flick_old_keep != "one":      # 前の直しを残す数（v1.72.0。初期値のときは書かない）
            data["flick_old_keep"] = self.flick_old_keep
        if self.flick_keep:                   # 「まとめてやり直す」で、前の直しに戻した所（v1.62.1）
            data["flick_keep"] = self.flick_keep
        try:      # 書いている途中で止まっても壊れないよう、別名で書いてから入れ替える
            tmp = SETTINGS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, SETTINGS_FILE)
        except OSError:
            pass
        self.remember_files()
        self.save_record()

    def watch_awake(self):
        """録画・エンコードなど、時間のかかる仕事の間だけ、自動のスリープを止める（1秒ごとに見て、変わったときだけ切り替える）"""
        rec, asst = self.recorder, self.assistant
        want = bool(self.running or self._covering
                    or (rec is not None and (rec.job or getattr(rec, "importing", False) or getattr(rec, "streak_job", None)))
                    or (asst is not None and asst.scan_job) or self.flick_scan_job or self.head_job or self.flick_redoing()
                    or self.mcp_acts.busy())
        if want != self._awake:
            self._awake = want
            keep_awake(want)
        self.root.after(1000, self.watch_awake)

    def on_close(self):
        rec = self.recorder
        if self._closing:
            # 録画のファイルを閉じている途中で、もう一度閉じようとした
            if messagebox.askyesno(APP_TITLE, "録画のファイルを閉じています。終わると、自動で終了します。\n\n"
                                              "待たずに、今すぐ終了しますか？（録画したファイルが開けなくなることがあります）",
                                   icon="warning", default="no"):
                self._close_now(force=True)
            return
        # 先に全部聞いてから止める（途中で「いいえ」のとき、エンコードだけ止まってしまわないように）
        if self.running and not messagebox.askyesno(APP_TITLE, "エンコード中です。中止して終了しますか？"):
            return
        if rec is not None and rec.job and not messagebox.askyesno(APP_TITLE, "録画中です。録画を止めて終了しますか？"):
            return
        if self.flick_redoing():
            if not messagebox.askyesno(APP_TITLE, "「ならした所を、まとめてやり直す」の途中です。中止して終了しますか？"):
                return
            self.flick_redo_win.halt()
        if self.running:
            self.cancel_encode()
            p, tmp = self.proc, getattr(self, "cur_tmp", None)
            if p is not None:
                try:
                    p.wait(timeout=5)
                except (subprocess.TimeoutExpired, OSError):
                    pass
            if tmp:
                self._remove(tmp)
        if self.assistant is not None:
            self.assistant.stop_scan()
            self.assistant.stop_real()
        if rec is not None and rec.job:
            # ふつうに止めるのと同じ流れで、ファイルを閉じて記録（.json）を書き終わるまで待つ（固まったときの見張りも同じ）
            self._closing = True
            job = rec.job
            self.pages.select(self.tab_rec)
            rec.stop()
            self.root.after(200, self._close_after_rec, job)
            return
        self._close_now()

    def _close_after_rec(self, job):
        rec = self.recorder
        if rec.job is not None:
            self.root.after(200, self._close_after_rec, job)
            return
        if not os.path.isfile(os.path.splitext(job["out"])[0] + SYNC_SUFFIX):
            messagebox.showwarning(APP_TITLE, "録画を終えるところで、うまくいきませんでした。\n\n" + str(rec.msg.cget("text")))
        self._close_now()

    def _close_now(self, force=False):
        rec = self.recorder
        if rec is not None:
            if force and rec.job:
                try:
                    rec.job["proc"].kill()
                except OSError:
                    pass
            rec.stop_idle()
            rec.stop_player()
            rec.save_settings()
        self.save_settings()
        self.mcp_acts.shutdown()
        if self.mcp is not None:
            self.mcp.close()
        self.root.destroy()

    # ---------- ならした結果の検査・確認シート（v1.65.0。見るだけ。ならした動画・範囲・設定は変えない）
    def flick_tab_shown(self):
        try:
            return (self.pages.index("current") == self.pages.index(self.tab_enc)
                    and self.tabs.select() == str(self.flick_tab))
        except (tk.TclError, AttributeError):
            return False

    def flick_check_text(self, path, s, e):
        """一覧の「検査」の欄の文"""
        fp = flick_path(path, s, e)
        r = self.flick_checks.get((fp, file_mtime(fp)))
        if r is None:
            return "―"
        if r == "busy":
            return "検査中…"
        if isinstance(r, str):
            return "検査できず"
        return f"要確認（{r['bad']} コマ）" if r["bad"] else "問題なし"

    def refresh_flick_marks(self):
        """一覧の「検査」の欄だけを、今の結果に合わせる"""
        lst, path = getattr(self, "flicklist", None), self.cur_path
        if lst is None or not path:
            return
        for iid in lst.get_children():
            a, _, b = iid.partition("-")
            if a.isdigit() and b.isdigit() and flick_ready(path, int(a), int(b)):
                lst.set(iid, "chk", self.flick_check_text(path, int(a), int(b)))

    def flick_check_kick(self):
        """「明るさの揺れ」のタブを出している間、まだ検査していない ならした範囲を、裏で順に検査する。
        録画中は検査しない（同じドライブを読むので）"""
        if self.flick_checking or not HAS_PREVIEW or not self.cur_path or not self.flick_tab_shown():
            return
        rec = self.recorder
        if rec is not None and rec.job:
            return
        path, ff = self.cur_path, self.tool("ffmpeg")
        todo = [(a, b, fp) for a, b, fp in self.flick_fixes(path) if (fp, file_mtime(fp)) not in self.flick_checks]
        if not todo or not ff:
            return
        self.flick_checking = True
        for a, b, fp in todo:
            self.flick_checks[(fp, file_mtime(fp))] = "busy"
        self.refresh_flick_marks()
        threading.Thread(target=self._flick_check_work, args=(path, todo, ff, self.tool("ffprobe")), daemon=True).start()

    def flick_check_one(self, path, s, e, fp, ff, probe, st=None):
        """範囲 1つを検査する（もう結果があれば、それを返す）。どのスレッドから呼んでもよい"""
        key = (fp, file_mtime(fp))
        r = self.flick_checks.get(key)
        if isinstance(r, dict):
            return r
        st = st or flick_stream(probe or "ffprobe", path)
        if isinstance(st, str):
            raise RuntimeError(st)
        r = flick_check(ff, path, s, e, fp, st[0], st[1], st[2])
        r["fps"] = st[2]
        self.flick_checks[key] = r
        return r

    def _flick_check_work(self, path, todo, ff, probe):
        st = flick_stream(probe or "ffprobe", path)
        for a, b, fp in todo:
            key = (fp, file_mtime(fp))
            try:
                self.flick_checks.pop(key, None)
                self.flick_check_one(path, a, b, fp, ff, probe, st)
            except Exception as ex:
                self.flick_checks[key] = f"検査できませんでした：{ex}"
            self.mcp_q.put((self.refresh_flick_marks, {}, threading.Event()))
        self.mcp_q.put((self._flick_check_done, {}, threading.Event()))

    def _flick_check_done(self):
        self.flick_checking = False
        self.refresh_flick_marks()
        self.flick_check_kick()          # 待っている間に、ほかの動画・新しい範囲が出ていれば、続けて検査する

    def _sheet_run(self, make, title, name, busy):
        """確認シートを裏で作って、出来たら窓に出す"""
        if self.sheet_busy:
            return
        self.sheet_busy = True
        self.status.config(text=busy)

        def show(img):
            self.sheet_busy = False
            if isinstance(img, Exception):
                self.status.config(text="")
                messagebox.showinfo(APP_TITLE, f"確認シートを作れませんでした：{img}")
            else:
                self.status.config(text="確認シートを出しました（見るだけです。ならした動画・設定は変わりません）。")
                SheetWindow(self, img, title, name)

        def work():
            try:
                img = make()
            except Exception as ex:
                img = ex
            self.mcp_q.put((lambda: show(img), {}, threading.Event()))
        threading.Thread(target=work, daemon=True).start()

    def open_flick_sheet(self):
        """選んだ ならした範囲の確認シート（8 コマまで：要確認 → 場面の頭 → 前後の差が大きい順。前・後・差・縁の拡大）"""
        path, t, info = self.cur_path, self.flick_target(), self.cur_info()
        if not (path and t and info):
            messagebox.showinfo(APP_TITLE, "「明るさの揺れ」のタブの一覧で、範囲を選んでから押してください。")
            return
        s, e = t
        fp = flick_path(path, s, e)
        if not flick_ready(path, s, e):
            messagebox.showinfo(APP_TITLE, "この範囲は、ならした動画がまだ出来ていません。「開く・作り直す…」で作ると、検査できます。")
            return
        ff, probe, fpsv, base = self.tool("ffmpeg"), self.tool("ffprobe"), info["fps"], os.path.basename(path)
        if not ff:
            messagebox.showinfo(APP_TITLE, "「通常用ffmpeg」が見つかりません。「④ エンコード」で選んでください。")
            return

        def make():
            st = flick_stream(probe or "ffprobe", path)
            if isinstance(st, str):
                raise RuntimeError(st)
            res = self.flick_check_one(path, s, e, fp, ff, probe, st)
            return flick_sheet(ff, path, s, e, fp, st[0], st[1], st[2], res, fpsv, base)
        self._sheet_run(make, f"確認シート：#{s} 〜 #{e}", f"{os.path.splitext(base)[0]}.確認シート_{s}-{e}", "確認シートを作っています…")

    def open_cand_sheet(self, n):
        """コマ n の前後の確認シート（直前・頭・+1・+3・+8・+15 コマと、明るさの折れ線）"""
        path, info = self.cur_path, self.cur_info()
        ff, probe = self.tool("ffmpeg"), self.tool("ffprobe")
        if not (path and info and ff):
            return
        fpsv, total, base = info["fps"], info["nframes"], os.path.basename(path)

        def make():
            st = flick_stream(probe or "ffprobe", path)
            if isinstance(st, str):
                raise RuntimeError(st)
            return flick_cand_sheet(ff, path, n, total, st[0], st[1], st[2], fpsv, base)
        self._sheet_run(make, f"候補の確認シート：#{n}", f"{os.path.splitext(base)[0]}.候補の確認シート_{n}", "候補の確認シートを作っています…")

    # ---------- AI とつなぐ（ベータ。v1.64.0 から。読むだけ）
    def open_mcp(self):
        if self.mcp_win is not None:
            try:
                self.mcp_win.win.lift()
                return
            except tk.TclError:
                self.mcp_win = None
        self.mcp_win = McpWindow(self)

    def set_mcp(self, on, save=True):
        """窓口を開ける・閉める。設定ファイルには、オン・オフだけを残す"""
        self.mcp_error = ""
        if on and self.mcp is None:
            try:
                self.mcp = McpServer(self)
            except Exception as e:
                self.mcp, self.mcp_error = None, f"窓口を開けませんでした（{e}）"
        elif not on and self.mcp is not None:
            self.mcp.close()
            self.mcp = None
        self.b_mcp.config(text="AI連携 ●" if self.mcp is not None else "AI連携…")
        if save:
            self.schedule_save()

    def mcp_pump(self):
        """AI からの頼みのうち、画面の側で読むものを、ここ（画面のスレッド）で片づける"""
        try:
            while True:
                fn, box, ev = self.mcp_q.get_nowait()
                try:
                    box["r"] = fn()
                except Exception as e:
                    box["e"] = e
                ev.set()
        except queue.Empty:
            pass
        self.root.after(100, self.mcp_pump)

    def mcp_main(self, fn):
        box, ev = {}, threading.Event()
        self.mcp_q.put((fn, box, ev))
        if not ev.wait(15):
            raise TimeoutError("busy")
        if "e" in box:
            raise box["e"]
        return box["r"]

    def mcp_snapshot(self, name, video, direct=None):
        """画面の側で、今の状態を写し取る（このあとの重い仕事は、別のスレッドで行う）"""
        self.mcp_count += 1
        self.mcp_last = f"{name}（{time.strftime('%H:%M:%S')}）"
        rec = self.recorder
        s = {"files": list(self.files), "sel": self.selected_path(), "cur": self.cur_path,
             "frame": self.cur_frame() if self.cur_path else None,
             "finfo": {p: dict(i) for p, i in self.finfo.items()},
             "cuts": {p: list(c) for p, c in self.cuts.items()}, "flicks": {p: list(c) for p, c in self.flicks.items()},
             "running": bool(self.running), "recording": bool(rec is not None and rec.job),
             "ffmpeg": self.tool("ffmpeg"), "ffprobe": self.tool("ffprobe"),
             "tab": "録画" if self.pages.index("current") == self.pages.index(self.tab_rec) else "エンコード"}
        p, err = None, ""
        v = "" if video is None else str(video).strip()
        if direct is not None:               # 試しの番号から決まった動画
            p = direct if direct in self.files else None
            err = "" if p else "その試しの動画は、もう一覧にありません。"
        elif not self.files:
            err = "エンコードの一覧に、動画が 1本もありません。"
        elif not v:
            p = s["sel"]
        elif re.fullmatch(r"\d+", v) and 1 <= int(v) <= len(self.files):
            p = self.files[int(v) - 1]
        else:
            hit = [f for f in self.files if v.lower() in os.path.basename(f).lower()]
            if len(hit) == 1:
                p = hit[0]
            else:
                err = (f"「{v}」に合う動画が{'ありません' if not hit else ' 2本以上あります'}。"
                       "get_status の番号で指定してください。")
        s["path"], s["err"] = p, err
        if p:
            s["o"] = self.opts_for(p)
            s["fixes"] = self.flick_fixes(p)
            s["scan"] = self.flick_scans.get(p)
        return s

    def mcp_call(self, name, args):
        """AI から届いた操作 1つ（窓口のスレッドで動く）。操作の道具（MCP_ACT_NAMES）のほかは、どれも読むだけ"""
        if name in MCP_ACT_NAMES:
            return self.mcp_acts.call(name, args)
        trial = None
        if str(args.get("trial") or "").strip():          # 採用前の試しを見る（v1.68.0）
            if name not in ("check_flicker_fix", "get_fix_sheet", "get_brightness"):
                return mcp_text("trial（試しの番号）は、check_flicker_fix・get_fix_sheet・get_brightness で使えます。", True)
            trial = self.mcp_acts.trial(args.get("trial"))
            if trial is None:
                return mcp_text(f"その試しはありません：{args.get('trial')}（採用したか、捨てたか、ソフトを開き直したあとです）", True)
        s = self.mcp_main(lambda: self.mcp_snapshot(name, args.get("video"), trial["path"] if trial else None))
        if trial and s.get("path"):
            s["fixes"] = [(trial["s"], trial["e"], trial["tmp"])]
            if not str(args.get("position") or "").strip():
                args = dict(args, position=str(trial["s"]))
        base = os.path.basename

        def info(p):
            i = s["finfo"].get(p) or probe_video(s["ffprobe"], p)
            return i

        if name == "get_status":
            lines = [f"テープ工房 v{APP_VERSION}", f"今のタブ：{s['tab']}",
                     "エンコード：" + ("実行中" if s["running"] else "していない"),
                     "録画：" + ("録画中" if s["recording"] else "していない"), f"一覧の動画：{len(s['files'])} 本"]
            for k, p in enumerate(s["files"], 1):
                i = s["finfo"].get(p)
                size = f"{i['nframes']} コマ・{fmt_tc(i['nframes'] - 1, i['fps'])}・{i['fps']:.3f}fps" if i else "長さは未確認"
                mark = "（今選んでいる）" if p == s["sel"] else ""
                lines.append(f"  {k}. {base(p)}{mark}：{size}・残す区間 {len(s['cuts'].get(p, []))}・"
                             f"揺れをならす範囲 {len(s['flicks'].get(p, []))}")
            if s["cur"] and s["frame"] is not None:
                i = s["finfo"].get(s["cur"])
                lines.append(f"今出している位置：{base(s['cur'])} の コマ {s['frame']}" + (f"（{fmt_tc(s['frame'], i['fps'])}）" if i else ""))
            # 道具の説明が古いまま残っている会話でも、新しい機能に気づけるように、ここにも出す（v1.69.1）
            lines += ["", "AIに操作も許す：" + ("入（探す・試しにならす・採用・外す、ができる）" if self.mcp_act else "切（読むだけ。操作の道具は断る）"),
                      "", "AI連携で今使える直し方と引数（道具の説明が古く見えるときは、こちらが正しい）："] + ["  " + t for t in MCP_NOW]
            lines += ["", "最近の更新で増えた AI連携の機能："] + [f"  v{v}：{t}" for v, t in MCP_NEWS]
            return mcp_text("\n".join(lines))
        if s["err"] or not s["path"]:
            return mcp_text(s["err"] or "動画を選べませんでした。", True)
        p, o = s["path"], s["o"]
        i = info(p)

        if name == "get_settings":
            cuts, fps = s["cuts"].get(p, []), (i["fps"] if i else 30000 / 1001)
            lines = [f"動画：{base(p)}" + (f"（{i['nframes']} コマ・{fps:.3f}fps）" if i else ""),
                     "設定の要約：" + settings_summary(o, cuts), "", "設定（欄の値）："]
            lines += [f"  {k} = {v}" for k, v in o.items() if not str(k).startswith("_")]
            lines.append("")
            lines.append("残す区間：" + ("なし（全部を残す）" if not cuts else ""))
            lines += [f"  {n}. #{c[0]} 〜 #{c[1]}（{fmt_tc(c[0], fps)} 〜 {fmt_tc(c[1], fps)}）" + ("・24p化" if len(c) > 2 and c[2] else "")
                      for n, c in enumerate(cuts, 1)]
            ready = {(a, b) for a, b, _ in s["fixes"]}
            lines.append("揺れをならす範囲：" + ("なし" if not s["flicks"].get(p) else ""))
            lines += [f"  #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）" + ("・ならした動画あり・" + flick_info_text(flick_path(p, a, b)) if (a, b) in ready else "・まだ作っていない")
                      for a, b in sorted(s["flicks"].get(p, []))]
            try:
                parts = build_part_scripts(p, dict(o, _flick=s["fixes"], _head=head_fix(p)), cuts, i["nframes"] if i else 0)
                lines += ["", "作られる avs" + (f"（{len(parts)} 本のうち 1本目）" if len(parts) > 1 else "") + "：", parts[0][2]]
            except ValueError as e:
                lines += ["", f"avs は作れません（設定にまちがいがあります）：{e}"]
            return mcp_text("\n".join(lines))

        if name == "list_fix_files":
            ps = [p] if str(args.get("video") or "").strip() else list(s["files"])
            got = [(q, flick_files(q, s["flicks"].get(q, [])), flick_note_read(q)) for q in ps]
            got = [g for g in got if g[1] or g[2]]
            return mcp_text(flick_files_text(got) if got else "直しの動画は、ありません。")
        if name == "get_record_log":
            try:
                with open(os.path.splitext(p)[0] + SYNC_SUFFIX, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                return mcp_text(f"{base(p)} の横に、録画の記録（{SYNC_SUFFIX}）がありません。", True)
            if isinstance(d, dict):
                for k, v in list(d.items()):
                    if isinstance(v, list) and len(v) > 40:
                        d[k] = v[:40] + [f"…（全部で {len(v)} 件。頭の 40 件だけ）"]
            rows = d.items() if isinstance(d, dict) else [("記録", d)]
            return mcp_text(f"動画：{base(p)}\n" + "\n".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in rows))

        if not HAS_PREVIEW:
            return mcp_text("このパソコンの Python に Pillow・numpy が無いので、絵と数字は出せません。", True)
        if name == "list_flicker_candidates":
            if s["scan"] is None:
                return mcp_text(f"{base(p)} は、まだ調べていません。" + (
                    "scan_flicker で調べられます（時間がかかるので、仕事の番号が返ります）。" if self.mcp_act else
                    "テープ工房の「明るさの揺れ」のタブの「動画全体から探す…」を、人に押してもらってください"
                    "（ソフトを起動している間だけ、結果を覚えています）。"))
            cands = flick_candidates(s["scan"])
            kinds = flick_kinds(s["scan"], cands)
            fps = i["fps"] if i else 30000 / 1001
            word = {"flick": "揺れらしい", "head": "場面の頭だけ", "other": "切りかわり・動き・演出らしい"}
            ready = [(a, b) for a, b, _ in s["fixes"]]
            lines = [f"動画：{base(p)}・候補 {len(cands)} か所（目安。絵の側のものも混ざります）"]
            if scan_short_text(s["scan"], fps):
                lines.insert(0, scan_short_text(s["scan"], fps))
            for c, k in zip(cands, kinds):
                fixed = "・ならした範囲と重なる" if any(a <= c[1] and c[0] <= b for a, b in ready) else ""
                lines.append(f"  #{c[0]} 〜 #{c[1]}（{fmt_tc(c[0], fps)} 〜 {fmt_tc(c[1], fps)}）：飛び {c[2]} 回・最大 {c[3] * 100:.0f}%・"
                             f"{'地が 1色・' if c[4] else ''}見立て：{word.get(k[0], k[0])}（ずれ 最大 {k[1]:.0f}%）{fixed}")
            return mcp_text("\n".join(lines))

        if not s["ffmpeg"]:
            return mcp_text("ffmpeg が見つかりません（テープ工房の「④ エンコード」の「通常用ffmpeg」）。", True)
        if not i:
            return mcp_text(f"{base(p)} の長さを調べられませんでした。", True)
        fps, last = i["fps"], i["nframes"] - 1
        pos = args.get("position")
        try:
            if pos is None or not str(pos).strip():
                if name == "check_flicker_fix":
                    n = None
                elif name != "get_frame" or p != s["cur"] or s["frame"] is None:
                    return mcp_text("position（コマ番号か時間）を指定してください。", True)
                else:
                    n = s["frame"]
            else:
                n = parse_position(str(pos), fps, i["nframes"])
        except ValueError as e:
            return mcp_text(f"位置が読めません：{e}", True)
        n = None if n is None else max(0, min(last, int(n)))

        if name in ("check_flicker_fix", "get_fix_sheet"):
            fixes = [x for x in s["fixes"] if n is None or x[0] <= n <= x[1]]
            if not s["fixes"]:
                return mcp_text(f"{base(p)} には、ならした範囲（ならした動画が出来ているもの）がありません。", name != "check_flicker_fix")
            if not fixes:
                return mcp_text(f"コマ {n} は、ならした範囲の中ではありません。get_settings で範囲を確かめてください。", True)
            st = flick_stream(s["ffprobe"] or "ffprobe", p)
            if isinstance(st, str):
                return mcp_text(st, True)
            if name == "get_fix_sheet":
                a, b, fp = fixes[0]
                res = self.flick_check_one(p, a, b, fp, s["ffmpeg"], s["ffprobe"], st)
                img = flick_sheet(s["ffmpeg"], p, a, b, fp, st[0], st[1], st[2], res, fps, base(p))
                self.mcp_q.put((self.refresh_flick_marks, {}, threading.Event()))
                return {"content": [{"type": "text", "text": (f"試し {trial['id']}（まだ採用していません）：" if trial else "") + f"{base(p)} #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）［{flick_info_text(fp)}］\n" + flick_check_text(res, fps)
                                     + "\n絵は上から、要確認のコマ（点数の悪い順）→ 場面の頭 → 前後の差が大きい順。左から：ならす前・ならした後・差を強調した絵（灰 ＝ 同じ）・縁の拡大（上の端・左の端。前／後）。"},
                                    {"type": "image", "data": base64.b64encode(_sheet_jpeg(img)).decode("ascii"), "mimeType": "image/jpeg"}],
                        "isError": False}
            lines = [f"動画：{base(p)}・" + (f"試し {trial['id']}（まだ採用していません）" if trial else f"ならした範囲 {len(fixes)} つ")
                     + "（検査は目安。見るだけで、何も変えていません）"]
            for a, b, fp in fixes:
                try:
                    res = self.flick_check_one(p, a, b, fp, s["ffmpeg"], s["ffprobe"], st)
                    if n is not None:
                        lines.append(flick_check_frame(res, n, fps))
                    lines.append(f"#{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）［{flick_info_text(fp)}］：" + flick_check_text(res, fps, 12 if n is None else 400))
                except Exception as ex:
                    lines.append(f"#{a} 〜 #{b}：検査できませんでした（{type(ex).__name__}）")
            self.mcp_q.put((self.refresh_flick_marks, {}, threading.Event()))
            return mcp_text("\n".join(lines))

        if name == "get_candidate_sheet":
            st = flick_stream(s["ffprobe"] or "ffprobe", p)
            if isinstance(st, str):
                return mcp_text(st, True)
            img = flick_cand_sheet(s["ffmpeg"], p, n, i["nframes"], st[0], st[1], st[2], fps, base(p))
            return {"content": [{"type": "text", "text": f"{base(p)} の コマ {n}（{fmt_tc(n, fps)}）の前後。上：直前・頭・+1・+3・+8・+15 コマ。"
                                                         "下：フィールドごとの画面全体の明るさ（黄色の線が、上の絵の位置）。"},
                                {"type": "image", "data": base64.b64encode(_sheet_jpeg(img)).decode("ascii"), "mimeType": "image/jpeg"}],
                    "isError": False}

        if name == "get_frame":
            raw = grab_frame(s["ffmpeg"], p, max(0.0, (n - 0.3) / fps), o["deint"], o["field"])
            asp = display_aspect(raw.width, raw.height, o)
            size = (max(2, int(round(480 * asp))), 480)
            before = raw.resize(size, Image.BILINEAR)
            imgs, names, note = [before], ["補正前"], ""
            try:
                imgs.append(Image.fromarray(simulate(np.asarray(before), o)))
                names.append("補正後の見本")
            except ValueError as e:
                note = f"（補正後の見本は作れません：{e}）"
            for a, b, fp in s["fixes"]:
                if a <= n <= b:
                    try:
                        fix = grab_frame(s["ffmpeg"], fp, max(0.0, (n - a - 0.3) / fps), o["deint"], o["field"])
                        imgs.append(fix.resize(size, Image.BILINEAR))
                        names.append("ならした動画の同じコマ（補正前）")
                    except Exception:
                        note += "（ならした動画のコマは取り出せませんでした）"
            text = (f"{base(p)} の コマ {n}（{fmt_tc(n, fps)}）。左から：{'・'.join(names)}。{note}\n"
                    f"設定の要約：{settings_summary(o, s['cuts'].get(p, []), n)}\n"
                    "見本には、インターレース解除（簡易）だけが入り、リサイズ・色空間変換・CCD は入りません。")
            return {"content": [{"type": "text", "text": text},
                                {"type": "image", "data": mcp_jpeg(imgs), "mimeType": "image/jpeg"}], "isError": False}

        if name == "get_brightness":
            try:
                sec = float(args.get("seconds") or 4)
            except (TypeError, ValueError):
                sec = 4.0
            count = max(1, min(last - n + 1, int(round(min(max(sec, 0.2), MCP_BRIGHT_MAX) * fps))))
            tff = o["field"] != "BFF"
            crop, rect = None, mcp_rect(args)
            if isinstance(rect, str):
                return mcp_text(rect, True)
            if rect:                         # 測る場所（四角）を決めた：その中だけの明るさ（v1.69.0）
                st = flick_stream(s["ffprobe"] or "ffprobe", p)
                if isinstance(st, str):
                    return mcp_text(st, True)
                x0, y0 = min(rect[0], st[0] - 32) // 2 * 2, min(rect[1], st[1] - 32) // 2 * 2
                x1, y1 = min(rect[2], st[0] - 1), min(rect[3], st[1] - 1)
                crop = ((x1 - x0 + 1) // 2 * 2, (y1 - y0 + 1) // 2 * 2, x0, y0)
            m = mcp_field_means(s["ffmpeg"], p, n / fps, count, tff, crop)
            fixed = {}
            for a, b, fp in s["fixes"]:
                lo, hi = max(a, n), min(b, n + len(m) - 1)
                if lo <= hi:
                    try:
                        fm = mcp_field_means(s["ffmpeg"], fp, (lo - a) / fps, hi - lo + 1, tff, crop)
                        fixed.update({lo + k: fm[k] for k in range(len(fm))})
                    except Exception:
                        pass
            where = f"四角（左 {crop[2]}・上 {crop[3]}・幅 {crop[0]}・高さ {crop[1]}）の中の明るさ" if crop else "画面全体の明るさ"
            lines = [f"{base(p)} の コマ {n}（{fmt_tc(n, fps)}）から {len(m)} コマ。フィールドごとの{where}（Y の平均・値のまま）。",
                     "位置は 1コマほどずれることがあります（目安）。" + ("「後」＝ ならした動画の同じコマ。" if fixed else ""),
                     "コマ: 先のフィールド 後のフィールド" + (" | 後: 先 後" if fixed else "")]
            for k in range(len(m)):
                line = f"{n + k}: {m[k][0]:.1f} {m[k][1]:.1f}"
                if n + k in fixed:
                    line += f" | {fixed[n + k][0]:.1f} {fixed[n + k][1]:.1f}"
                lines.append(line)
            return mcp_text("\n".join(lines))
        return mcp_text(f"その操作はありません：{name}", True)

    # ---------- 使い方・更新
    def open_help(self):
        import webbrowser
        try:
            webbrowser.open(HELP_PAGE)
        except Exception:
            messagebox.showinfo(APP_TITLE, f"ブラウザを開けませんでした。次のページを開いてください。\n{HELP_PAGE}")

    def open_recorder(self):
        """録画タブを表に出す（中身がまだなら、ここで作る）"""
        self.pages.select(self.tab_rec)
        if self.recorder is None:
            self.recorder = RecordWindow(self, self.tab_rec)

    def tab_name(self):
        try:
            return "rec" if self.pages.select() == str(self.tab_rec) else "enc"
        except tk.TclError:
            return self._tab_saved or "enc"

    def on_tab(self):
        """タブを切り替えた：録画タブを初めて開いたら中身を作る。どちらのタブだったかを覚える"""
        name = self.tab_name()
        if name == "rec" and self.recorder is None:
            self.recorder = RecordWindow(self, self.tab_rec)
        if name == "enc":
            self.schedule_fit_preview()
        if name != self._tab_saved:
            self._tab_saved = name
            data = load_rec_settings()          # 録画用の設定ファイルに、タブの名前だけ足す（ほかの値はそのまま）
            data["last_tab"] = name
            try:
                with open(REC_SETTINGS_FILE, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            except OSError:
                pass

    def mark_recording(self, on):
        """録画中は、タブの名前に印を付ける（エンコードのタブにいても、録画中だと分かるように）"""
        if on != self._rec_mark:
            self._rec_mark = on
            try:
                self.pages.tab(self.tab_rec, text="録画 ●" if on else "録画")
            except tk.TclError:
                pass

    def check_capture_devices(self):
        """キャプチャー機器を ffmpeg が読めるか調べて、結果を別の窓に表示する（調べるだけ。録画はしない）"""
        if os.name != "nt":
            messagebox.showinfo(APP_TITLE, "キャプチャー機器を調べられるのは、Windows だけです。")
            return
        ff = self.tool("ffmpeg")
        if not ff:
            messagebox.showwarning(APP_TITLE, "ffmpeg が見つかりません。「④ エンコード」で ffmpeg.exe を選んでください。")
            return
        trial = messagebox.askyesno(
            APP_TITLE, "映像の機器を5秒ずつ実際に開いて、読めるかどうかも試しますか？\n\n"
                       "・ファイルには何も書きません（読むだけ）\n"
                       "・Web カメラがつながっていると、ランプが5秒ほど点くことがあります\n"
                       "・アマレコTV など、機器を使っているソフトは閉じておいてください\n\n"
                       "「いいえ」なら、一覧と対応形式だけを調べます。")
        self.b_dshow.config(state="disabled")
        self.status.config(text="キャプチャー機器を調べています…（機器が多いと、少し時間がかかります）")

        def done(result):
            self.b_dshow.config(state="normal")
            text, devices = result
            nv = sum(1 for _, k in devices if k == "video")
            na = sum(1 for _, k in devices if k == "audio")
            self.status.config(text=f"キャプチャー機器を調べました（映像 {nv}・音声 {na}）")
            self.show_text_window("キャプチャー機器の調査結果",
                                  f"映像の機器が {nv}、音声の機器が {na} 見つかりました。"
                                  "下の文字を「すべてコピー」して、そのまま貼り付けてください。", text)

        def failed(e):
            self.b_dshow.config(state="normal")
            self.status.config(text="")
            messagebox.showwarning(APP_TITLE, f"キャプチャー機器を調べられませんでした。\n\n{e}")
        self.run_in_background(lambda: dshow_report(ff, trial), done, failed)

    def show_text_window(self, title, head, text):
        """長い文字を、コピーできる形で別の窓に表示する"""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("860x600")
        ttk.Label(win, text=head, wraplength=820, justify="left").pack(anchor="w", padx=10, pady=(10, 6))
        brow = ttk.Frame(win)
        brow.pack(side="bottom", fill="x", padx=10, pady=10)
        box = ttk.Frame(win)
        box.pack(fill="both", expand=True, padx=10)
        sb = ttk.Scrollbar(box, orient="vertical")
        t = tk.Text(box, wrap="none", yscrollcommand=sb.set, font=("Consolas", 10))
        sb.config(command=t.yview)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.insert("1.0", text)
        t.config(state="disabled")
        note = ttk.Label(brow, text="", foreground=ui_color("muted"))

        def copy_all():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            note.config(text="コピーしました")
        ttk.Button(brow, text="すべてコピー", command=copy_all).pack(side="left")
        note.pack(side="left", padx=8)
        ttk.Button(brow, text="閉じる", command=win.destroy).pack(side="right")

    def run_in_background(self, work, on_ok, on_error):
        """時間のかかる work() を別スレッドで動かし、終わったら画面側のスレッドで on_ok(結果) か on_error(例外) を呼ぶ。
        別スレッドから tkinter を直接さわると不安定になるので、結果を箱に入れておき、画面側が定期的に見に行く"""
        box = []

        def runner():
            try:
                box.append((True, work()))
            except Exception as e:
                box.append((False, e))

        def poll():
            if not box:
                self.root.after(100, poll)
                return
            ok, value = box[0]
            (on_ok if ok else on_error)(value)

        threading.Thread(target=runner, daemon=True).start()
        self.root.after(100, poll)

    def style_main_tabs(self):
        """上の「録画」「エンコード」のタブを、大きめの太字にする（見た目を変えるたびに、付け直す）"""
        st = ttk.Style(self.root)
        st.configure("Main.TNotebook.Tab", padding=(22, 7), font=self.font_bold)
        st.map("Main.TNotebook.Tab", font=[("selected", self.font_bold), ("!selected", self.font_bold)],
               padding=[("selected", (22, 7)), ("!selected", (22, 7))])

    def set_ui_theme(self):
        """見た目（色）を切りかえる。その場で変わる"""
        key = next((k for k in UI_THEME_ORDER if UI_THEMES[k]["label"] == self.v_theme.get()), UI_THEME_DEFAULT)
        old = dict(UI_THEMES[ui_theme_key()])
        apply_ui_theme(self.root, key)
        _recolor_ttk_text(self.root, old, UI_THEMES[key])
        self.style_main_tabs()
        self.c_theme.selection_clear()
        self.schedule_save()

    def startup_update_check(self):
        """起動したときに 1回、新しい版があるかを裏で調べる（v1.38.0 から）。調べるだけで、更新はしない・窓も出さない。
        新しい版があれば、ボタンの横に知らせを出す。つながらないときは、何も出さない"""
        def found(info):
            latest = str(info.get("version", ""))
            try:
                if _version_tuple(latest) > _version_tuple(APP_VERSION):
                    self.new_version = latest
                    self.upd_note.config(text=f"新しい版があります（v{latest}）→")
                    self.b_update.config(text="更新する…")
            except (ValueError, TypeError, tk.TclError):
                pass
        self.run_in_background(fetch_latest_info, found, lambda e: None)

    def check_update(self):
        if self.running:
            messagebox.showinfo(APP_TITLE, "エンコード中は更新できません。終わってから押してください。")
            return
        if self.recorder is not None and self.recorder.job:      # 更新するとアプリを開き直すので、録画中はしない
            messagebox.showinfo(APP_TITLE, "録画中は更新できません。録画を止めてから押してください。")
            return
        if self.flick_redoing():
            messagebox.showinfo(APP_TITLE, "「ならした所を、まとめてやり直す」の途中は更新できません。終わってから押してください。")
            return
        self.b_update.config(state="disabled")
        self.upd_note.config(text="更新を確認しています…")
        self.status.config(text="更新を確認しています…")

        def work():
            info = fetch_latest_info()
            try:
                info["since"] = fetch_notes_since(APP_VERSION, info.get("_base"))   # 間の版の変更内容も見せる
            except Exception:
                info["since"] = None
            return info
        self.run_in_background(work, self._update_found, self._update_failed)

    def _update_failed(self, e):
        self.b_update.config(state="normal")
        self.upd_note.config(text=f"新しい版があります（v{self.new_version}）→" if self.new_version else "")
        self.status.config(text="")
        if isinstance(e, UpdateMismatch):     # 通信の問題ではないので、ネットの確認は案内しない
            messagebox.showwarning(APP_TITLE, "更新できませんでした（今の版のままです）。\n\n"
                                              "新しい版を公開した直後で、GitHub の配信がまだ追いついていないようです。\n"
                                              "数分おいてから、もう一度「更新を確認」を押してください。")
            return
        if isinstance(e, UpdateBroken):       # ファイルが壊れている可能性（今の版には何もしていない）
            messagebox.showwarning(APP_TITLE, f"更新できませんでした（今の版のままです）。\n\n{e}")
            return
        messagebox.showwarning(APP_TITLE, "更新を確認できませんでした。\n"
                                          "インターネットにつながっているか確認してください。\n\n"
                                          f"{e}")

    def _update_found(self, info):
        self.b_update.config(state="normal")
        latest = str(info.get("version", ""))
        if _version_tuple(latest) <= _version_tuple(APP_VERSION):
            self.new_version = None
            self.upd_note.config(text="")
            self.b_update.config(text="更新を確認")
            self.status.config(text=f"最新版です（v{APP_VERSION}）")
            messagebox.showinfo(APP_TITLE, f"最新版です（v{APP_VERSION}）。")
            return
        since = info.get("since")
        if since:
            lines = []
            for v, ns_ in since:
                lines.append(f"【v{v}】")
                lines += [f"・{n}" for n in ns_]
            if len(lines) > 24:
                lines = lines[:24] + ["…（続きは「使い方」ページの更新履歴へ）"]
            text = "\n".join(lines)
        else:
            notes = info.get("notes") or []
            if isinstance(notes, str):
                notes = [notes]
            text = "\n".join(f"・{n}" for n in notes[:15]) or "（変更内容の説明はありません）"
        if not messagebox.askyesno(
                APP_TITLE,
                f"新しい版があります。\n\nv{APP_VERSION} → v{latest}\n\n{text}\n\n"
                "更新しますか？\n（設定とプリセットはそのまま残ります。"
                "今の版は avs_maker_old.pyw として残すので、戻すこともできます）"):
            self.status.config(text="")
            self.new_version = latest
            self.upd_note.config(text=f"新しい版があります（v{latest}）→")
            self.b_update.config(text="更新する…")
            return
        self.b_update.config(state="disabled")
        self.upd_note.config(text=f"v{latest} をダウンロードしています…")
        self.status.config(text=f"v{latest} をダウンロードしています…")

        self.run_in_background(lambda: download_new_version(latest, info.get("_base") or UPDATE_RAW,
                                                            info.get("sha256")),
                               lambda data: self._update_install(data, latest), self._update_failed)

    def _update_install(self, data, latest):
        try:
            backup = install_new_version(data)
        except OSError as e:
            self.b_update.config(state="normal")
            messagebox.showwarning(APP_TITLE, f"入れ替えに失敗しました（今の版のままです）。\n{e}")
            return
        self.prev_auto = True                # 更新のあとの起動で、今の一覧を自動で戻す（v1.56.0）
        self.save_settings()
        self.status.config(text=f"v{latest} に更新しました")
        if messagebox.askyesno(APP_TITLE, f"v{latest} に更新しました。\n"
                                          f"（前の版は {os.path.basename(backup)} に残してあります）\n\n"
                                          "今すぐ再起動しますか？"):
            try:
                subprocess.Popen([sys.executable, os.path.abspath(__file__)],
                                 cwd=os.path.dirname(os.path.abspath(__file__)))
            except OSError:
                messagebox.showinfo(APP_TITLE, "自動で再起動できませんでした。手で起動し直してください。")
            self.root.destroy()
        else:
            self.b_update.config(state="normal", text="更新を確認")
            self.new_version = None
            self.upd_note.config(text=f"次に起動すると、v{latest} になります")

    # ---------- 出力・エンコード
    def usable_files(self, o):
        """avs で扱えない文字が、動画の場所や保存先に無いかを、始める前に調べる。
        戻り値は、作ってよい動画のリスト（やめるときは None）"""
        if o["out_mode"] == "folder" and bad_chars(o["out_dir"]):
            messagebox.showwarning(APP_TITLE, f"保存先フォルダの名前に、AviSynth で扱えない文字（{' '.join(bad_chars(o['out_dir']))}）があります。\n"
                                              f"別のフォルダを選ぶか、名前を変えてください。\n\n{o['out_dir']}")
            return None
        ng = [p for p in self.files if bad_chars(p)]
        if not ng:
            return list(self.files)
        text = ("次の動画は、ファイルかフォルダの名前に AviSynth で扱えない文字があるので、avs を作れません。\n\n"
                + "\n".join(f"・{p}\n　　扱えない文字：{' '.join(bad_chars(p))}" for p in ng[:6])
                + (f"\n…ほか {len(ng) - 6} 本" if len(ng) > 6 else "")
                + "\n\nその文字を使わない名前に変えてから、もう一度追加してください。\n"
                  "（録画の記録「.録画の記録.json」が横にあるときは、それも動画と同じ名前に変えてください）")
        ok = [p for p in self.files if p not in ng]
        if not ok:
            messagebox.showwarning(APP_TITLE, text)
            return None
        return ok if messagebox.askyesno(APP_TITLE, text + f"\n\nこの動画を飛ばして、残りの {len(ok)} 本だけで続けますか？",
                                         icon="warning") else None

    def make_all(self, encode=False):
        if self.running or self._closing:
            return
        if not self.files:
            messagebox.showinfo(APP_TITLE, "先に動画ファイルを追加してください。")
            return
        if encode and self.flick_redoing():      # ならした動画が、途中で入れかわるので
            messagebox.showinfo(APP_TITLE, "「ならした所を、まとめてやり直す」の途中です。終わってから、エンコードを始めてください。")
            return
        if encode and self.recorder is not None and self.recorder.job and not messagebox.askyesno(
                APP_TITLE, "録画中です。\n\nエンコードを同時に動かすと、録画の書き込みが遅れるおそれがあります。\n"
                           "エンコードを始めますか？", icon="warning", default="no"):
            return
        o = self.options()
        if o["out_mode"] == "folder":
            if not o["out_dir"] or not os.path.isdir(o["out_dir"]):
                messagebox.showwarning(APP_TITLE, "保存先フォルダを選んでください。")
                return
        srcs = self.usable_files(o)
        if srcs is None:
            return
        # 「揺れをならす」に ☑ があるのに、ならした動画がまだ無い区間（v1.52.0）：そのまま進めるかを聞く
        miss = [(src, s_, e_) for src in srcs for s_, e_ in self.flick_missing(src)]
        if miss and not messagebox.askyesno(
                APP_TITLE, "揺れをならす範囲なのに、ならした動画がまだ出来ていない所があります。\n\n"
                + "\n".join(f"・{os.path.basename(src)}  #{s_} 〜 #{e_}" for src, s_, e_ in miss[:8])
                + "\n\nこのまま進めると、この区間は、ならさずに（今までどおり）作ります。進めますか？\n"
                  "（ならすには、「いいえ」で戻って、「明るさの揺れ」のタブの一覧で選んで「開く・作り直す…」を押してください）"):
            return

        # 「場面の頭の明るさを直す」の一覧はあるのに、使えない（動画が録り直された・直したコマの動画が無い など）
        lost = [src for src in srcs if os.path.exists(head_paths(src)[1]) and head_load(src) is None]
        if lost and not messagebox.askyesno(
                APP_TITLE, "「場面の頭の明るさを直す」で作ったファイルが、今の動画と合いません（録り直した・ファイルを消した など）。\n\n"
                + "\n".join(f"・{os.path.basename(src)}" for src in lost[:8])
                + "\n\nこのまま進めると、場面の頭は直さずに（元のまま）作ります。進めますか？"):
            return

        # 動画ごとに、24pと通常のパートに分ける
        splits = {src: split_parts(self.cuts.get(src), self.opts_for(src)["anime24"], cpu_deint(self.opts_for(src)))
                  for src in srcs}
        need = {f for parts in splits.values() for f, _ in parts}      # 必要な処理：False=通常 / True=24p

        ffs, no_uhq = {}, set()
        if encode:
            for f in sorted(need):
                key, label = ("ffmpeg24", "24p用ffmpeg") if f else ("ffmpeg", "通常用ffmpeg")
                if f and not (o["ffmpeg24"] and os.path.isfile(o["ffmpeg24"])):
                    messagebox.showwarning(
                        APP_TITLE,
                        "24p化する部分（か、QTGMC でインターレース解除する動画）があるのに、「24p用ffmpeg」が選ばれていません。\n\n"
                        "「④ エンコード」の「24p用ffmpeg（3.7.5）」で、AviSynth+ 3.7.5 の avisynth.dll と\n"
                        "同じフォルダにある ffmpeg.exe を選んでください。")
                    return
                ff = find_tool("ffmpeg", o[key])
                if not ff:
                    messagebox.showwarning(APP_TITLE, f"{label}が見つかりません。「④ エンコード」の欄から選んでください。")
                    return
                ffs[f] = ff
            if True in ffs and not os.path.isfile(os.path.join(os.path.dirname(ffs[True]), "avisynth.dll")):
                if not messagebox.askyesno(
                        APP_TITLE,
                        "24p用ffmpegと同じフォルダに avisynth.dll が見つかりません。\n\n"
                        f"{ffs[True]}\n\n"
                        "このままだと、パソコンに入っている AviSynth（Neo）が使われ、\n"
                        "SRestore のエラーになる可能性があります。続けますか？"):
                    return
            # KFMDeint を使う動画があるとき：通常用の ffmpeg が AviSynth Neo を読めているかを、先に確かめる
            if False in ffs and any(self.opts_for(src)["deint"] for src, parts in splits.items() if any(not f for f, _ in parts)):
                self.status.config(text="AviSynth を調べています…")
                self.root.update_idletasks()
                why = neo_check(ffs[False])
                if why and not messagebox.askyesno(
                        APP_TITLE,
                        avs_error_hint(why) + f"\n\n{ffs[False]}\n出ていた文：{why}\n\n"
                        "このまま始めますか？（たぶん、すぐエラーで止まります）", icon="warning", default="no"):
                    self.status.config(text="")
                    return
            try:                      # 設定のまちがいを、始める前に見つける
                build_ffmpeg_cmd(next(iter(ffs.values())), "x.avs", "x.mp4", o)
            except ValueError as e:
                messagebox.showwarning(APP_TITLE, str(e))
                return
            # 映像の圧縮に使うものを決める（自動なら、使えるものを上から探す。少し時間がかかることがある）
            self.status.config(text="エンコーダーを調べています…")
            self.root.update_idletasks()
            choice = encoder_key(o.get("encoder", ""))
            enc_name, enc_ok = pick_encoder(next(iter(ffs.values())), choice)
            if not enc_ok and not messagebox.askyesno(
                    APP_TITLE,
                    (f"「{ENCODER_LABEL[enc_name]}」は、このパソコン（か、この ffmpeg）では使えないようです。\n\n"
                     if choice != "auto" else
                     "使えるエンコーダーが見つかりませんでした（NVIDIA・Intel・AMD・CPU のどれも、試しに動かせませんでした）。\n\n")
                    + f"{next(iter(ffs.values()))}\n\n"
                    f"このまま「{ENCODER_LABEL[enc_name]}」で始めますか？（たぶん、すぐエラーで止まります）"):
                return
            self.enc_name = enc_name
            self.enc_note.config(text=f"今回使うもの：{ENCODER_LABEL[enc_name]}")
            for ff in (ffs.values() if enc_name == "nvenc" else ()):
                if encoder_supports(ff, "hevc_nvenc", "uhq") is False:
                    if not messagebox.askyesno(
                            APP_TITLE,
                            "このffmpegは「-tune uhq」に対応していません（古いバージョンです）。\n\n"
                            f"{ff}\n\n"
                            "［はい］ uhqの代わりに hq でエンコードを続ける（画質の差はごくわずかです）\n"
                            "［いいえ］ やめる（uhqに対応した新しいffmpegを選んでください）"):
                        return
                    no_uhq.add(ff)

        # 出力パスを決める（同名がぶつかったら _2, _3 …。元の動画を上書きしない）
        jobs, used_avs, used_mp4 = [], set(), set()
        for src in srcs:
            base = os.path.splitext(os.path.basename(src))[0]
            folder = o["out_dir"] if o["out_mode"] == "folder" else os.path.dirname(src)
            avs = os.path.join(folder, base + ".avs")
            n = 2
            while avs.lower() in used_avs:
                avs = os.path.join(folder, f"{base}_{n}.avs")
                n += 1
            used_avs.add(avs.lower())
            mp4 = os.path.join(folder, base + ".mp4")
            n = 2
            while mp4.lower() in used_mp4 or os.path.normcase(mp4) == os.path.normcase(src):
                mp4 = os.path.join(folder, f"{base}_{n}.mp4")
                n += 1
            used_mp4.add(mp4.lower())
            files = [(avs, mp4)]
            jobs.append((src, mp4, files))

        # 上書き確認
        exists = []
        for _, mp4, files in jobs:
            for a_, m_ in files:
                exists += [a_] + ([m_] if encode else [])
        exists = [p_ for p_ in exists if os.path.exists(p_)]
        if exists:
            names = "\n".join(os.path.basename(p_) for p_ in exists[:8])
            more = f"\n…ほか{len(exists) - 8}個" if len(exists) > 8 else ""
            if not messagebox.askyesno(APP_TITLE, f"次のファイルはすでにあります。上書きしますか？\n\n{names}{more}"):
                return

        ok, errors, plan = 0, [], []
        for src, mp4, files in jobs:
            try:
                info = self.info_for(src)
                nframes = info["nframes"] if info else 0
                o_src = self.opts_for(src)          # その動画の設定
                scripts = build_part_scripts(src, dict(o_src, _flick=self.flick_fixes(src), _head=head_fix(src)), self.cuts.get(src), nframes)
                parts = []
                for (flag, cuts_, text), (avs, pmp4) in zip(scripts, files):
                    write_avs(avs, text)
                    total = (kept_frames(cuts_, nframes) / info["fps"]) if info else 0
                    parts.append({"flag": flag, "avs": avs, "mp4": pmp4, "total": total})
                ok += 1
                plan.append({"src": src, "mp4": mp4, "parts": parts, "o": o_src})
            except ValueError as e:      # 数字の入力ミス・avs で扱えない文字
                messagebox.showwarning(APP_TITLE, f"{os.path.basename(src)} の設定：\n{e}")
                return
            except OSError as e:
                errors.append(f"{os.path.basename(files[0][0])}: {e}")

        self.save_settings()
        if not encode:
            nfiles = ok
            msg = f"{nfiles} 個のavsを作成しました。"
            if errors:
                msg += "\n\n【失敗】\n" + "\n".join(errors)
            self.status.config(text=f"{nfiles} 個作成しました")
            messagebox.showinfo(APP_TITLE, msg)
            return

        if errors:
            messagebox.showwarning(APP_TITLE, "avsを作れなかったファイルがあります。\n\n" + "\n".join(errors))
            if not plan:
                return
        self.start_encode(plan, ffs, o, no_uhq)

    def start_encode(self, plan, ffs, o, no_uhq):
        self.running = True
        self.cancel_flag = False
        self.b_enc.config(state="disabled")
        self.b_avs.config(state="disabled")
        self.b_cancel.config(state="normal")
        self.pbar.config(value=0)
        self.status.config(text="エンコードを始めています…（AviSynthの準備に少しかかります）")
        threading.Thread(target=self._encode_worker, args=(plan, dict(ffs), dict(o), set(no_uhq)),
                         daemon=True).start()
        self.root.after(200, self.poll_queue)

    def _encode_worker(self, plan, ffs, o, no_uhq):
        results = []
        self.cover_notes = []       # サムネを付けられなかった mp4（エンコードは完了。終わったときに知らせる）
        for i, item in enumerate(plan):
            src, mp4, part = item["src"], item["mp4"], item["parts"][0]
            name = os.path.basename(src)
            if self.cancel_flag:
                results.append((name, "中止", ""))
                continue
            t0 = time.time()

            def on_prog(frac, sec, i=i, name=name, t0=t0):
                self.q.put(("progress", i, len(plan), frac, sec, time.time() - t0, name))

            ff = ffs[part["flag"]]
            cmd = []
            # 途中のファイル名でエンコードし、成功したときだけ本来の名前にする
            # （失敗や中止のときに、前からあった同じ名前の mp4 を壊さない・消さないため）
            tmp = os.path.splitext(mp4)[0] + ".part.mp4"
            self.cur_tmp = tmp
            try:
                cmd = build_ffmpeg_cmd(ff, part["avs"], tmp,
                                       dict(item.get("o", o), uhq=(ff not in no_uhq), _encoder=getattr(self, "enc_name", "nvenc"),
                                            _full_rows=load_full_rows(item["src"]), _deck=read_deck(item["src"])))
                code, lines = run_ffmpeg(cmd, part["total"], on_prog, self._set_proc)
            except Exception as e:
                code, lines = -1, [str(e)]
            cover_note = ""
            if code == 0 and not self.cancel_flag and self.covers.get(src):
                # サムネを付ける（映像と音声は写すだけ）。うまくいかなくても、エンコードは「完了」のまま
                ok, why = attach_cover(ff, tmp, self.covers[src])
                cover_note = "" if ok else f"サムネは付けられませんでした（{why}）"
            if code == 0 and not self.cancel_flag:
                try:
                    os.replace(tmp, mp4)
                except OSError as e:      # 前の mp4 を再生ソフトで開いたまま、など
                    code, lines = -1, [f"エンコードは終わりましたが、{os.path.basename(mp4)} に名前を変えられませんでした（{e}）。",
                                       f"できあがったファイルは {os.path.basename(tmp)} として残してあります。"]
                    tmp = None            # 消さずに残す
            if self.cancel_flag:
                results.append((name, "中止", ""))
                code = None
            elif code == 0:
                results.append((name, "完了", mp4))
                if o.get("del_avs"):        # うまく終わった動画の avs だけ消す（失敗・中止のときは残す）
                    self._remove(part["avs"])
                if cover_note:
                    self.cover_notes.append(f"{os.path.basename(mp4)}: {cover_note}")
            else:
                log = os.path.splitext(mp4)[0] + "_ffmpeg.log"
                try:      # あとで原因を調べられるよう、実行したコマンドと出力をそのまま保存する
                    with open(log, "w", encoding="utf-8") as f:
                        f.write("【実行したコマンド】\n" + subprocess.list2cmdline(cmd) + "\n\n")
                        f.write(f"【結果】{exit_code_text(code)}\n\n【ffmpegの出力】\n" + "\n".join(lines) + "\n")
                    note = f"\n（詳しい内容は {os.path.basename(log)} に保存しました）"
                except OSError:
                    note = ""
                detail = "\n".join(lines[-6:]) if lines else "ffmpegがエラーメッセージを出さずに終了しました"
                hint = avs_error_hint("\n".join(lines))
                results.append((name, "失敗", f"{exit_code_text(code)}\n{detail}" + (f"\n→ {hint}" if hint else "") + note))
            if code != 0 and tmp:       # 途中までのファイルは残さない
                self._remove(tmp)
            self.cur_tmp = None
        self.q.put(("done", results))

    @staticmethod
    def _remove(path):
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass

    def _set_proc(self, p):
        self.proc = p
        if self.cancel_flag:         # 起動の直前に「中止」が押されていた場合
            try:
                p.terminate()
            except OSError:
                pass

    def poll_queue(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "progress":
                    _, i, n, frac, sec, elapsed, name = msg
                    if frac is None:
                        self.pbar.config(value=0)
                        text = f"{i + 1}/{n} 本目  {name}  （{fmt_dur(sec)} ぶん処理済み）"
                    else:
                        self.pbar.config(value=frac * 100)
                        eta = elapsed * (1 - frac) / frac if frac > 0.005 else 0
                        text = (f"{i + 1}/{n} 本目  {name}  {frac * 100:.0f}%   "
                                f"経過 {fmt_dur(elapsed)}" + (f"  残り約 {fmt_dur(eta)}" if eta else ""))
                    self.status.config(text=text)
                elif msg[0] == "done":
                    self.finish_encode(msg[1])
                    return
        except queue.Empty:
            pass
        if self.running:
            self.root.after(200, self.poll_queue)

    def finish_encode(self, results):
        self.running = False
        self.proc = None
        self.cur_tmp = None
        self.b_enc.config(state="normal")
        self.b_avs.config(state="normal")
        self.b_cancel.config(state="disabled")
        done = [r for r in results if r[1] == "完了"]
        failed = [r for r in results if r[1] == "失敗"]
        canceled = [r for r in results if r[1] == "中止"]
        self.pbar.config(value=100 if not failed and not canceled else 0)
        self.status.config(text=f"エンコード終了：完了 {len(done)} 本／失敗 {len(failed)} 本／中止 {len(canceled)} 本")
        msg = f"完了 {len(done)} 本"
        if failed:
            msg += "\n\n【失敗】\n" + "\n".join(f"{n}: {d}" for n, _, d in failed)
        if canceled:
            msg += f"\n\n中止 {len(canceled)} 本"
        notes = getattr(self, "cover_notes", [])
        if notes:
            msg += "\n\n【サムネ】mp4 はできていますが、画像は付けられませんでした：\n" + "\n".join(notes)
        (messagebox.showwarning if failed or notes else messagebox.showinfo)(APP_TITLE, msg)

    def cancel_encode(self):
        self.cancel_flag = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
        self.status.config(text="中止しています…")


APP_ID = "tatata17.avs_maker"
APP_ID_STATUS = []        # タスクバー用IDの設定結果（版番号にマウスを置くと見られる）


def set_app_id():
    """タスクバーで、ほかの Python のツールと1つのアイコンにまとめられないよう、このアプリ専用のIDを付ける（プロセス全体）"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        f = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        f.argtypes = [ctypes.c_wchar_p]
        f.restype = ctypes.c_long
        hr = f(APP_ID)
        APP_ID_STATUS.append("プロセス：OK" if hr == 0 else f"プロセス：失敗（0x{hr & 0xFFFFFFFF:08X}）")
    except Exception as e:
        APP_ID_STATUS.append(f"プロセス：失敗（{e}）")


def set_window_app_id(root):
    """ウインドウそのものにも同じIDを付ける（プロセス全体の設定が効かない環境向けの、念のための二重の設定）"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):      # 文字列（VT_LPWSTR）だけを入れる形
            _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                        ("r3", ctypes.c_ushort), ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]

        def make_guid(text):
            u = uuid.UUID(text)
            return GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))

        user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(GUID),
                                                        ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long

        root.update_idletasks()
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()   # Tk の外側の枠のウインドウ
        store = ctypes.c_void_p()
        iid = make_guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")       # IPropertyStore
        hr = shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store))
        if hr != 0 or not store:
            APP_ID_STATUS.append(f"ウインドウ：失敗（0x{hr & 0xFFFFFFFF:08X}）")
            return
        vtbl = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
                           ctypes.POINTER(ctypes.c_void_p))
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                       ctypes.POINTER(PROPVARIANT))(vtbl[6])
        commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
        try:
            key = PROPERTYKEY(make_guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5)   # AppUserModel.ID
            pv = PROPVARIANT()
            pv.vt = 31                                                # VT_LPWSTR
            pv.pwszVal = APP_ID
            hr = set_value(store, ctypes.byref(key), ctypes.byref(pv))
            if hr == 0:
                hr = commit(store)
        finally:
            release(store)
        APP_ID_STATUS.append("ウインドウ：OK" if hr == 0 else f"ウインドウ：失敗（0x{hr & 0xFFFFFFFF:08X}）")
    except Exception as e:
        APP_ID_STATUS.append(f"ウインドウ：失敗（{e}）")


def make_app_icon(size):
    """このツール専用のアイコン（オレンジの角丸に、白いビデオテープ。左右のリールの色が補正前/補正後）"""
    from PIL import Image, ImageDraw
    S = 512
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, S - 8, S - 8), radius=110, fill=(232, 112, 40, 255))
    d.rounded_rectangle((44, 112, S - 44, S - 112), radius=40, fill=(255, 255, 255, 255))   # テープ本体
    d.rounded_rectangle((92, 158, S - 92, 296), radius=30, fill=(52, 40, 60, 255))          # 窓
    for cx, col in ((172, (160, 160, 168, 255)), (S - 172, (80, 196, 255, 255))):           # リール：灰（前）/水色（後）
        d.ellipse((cx - 54, 227 - 54, cx + 54, 227 + 54), fill=col)
        d.ellipse((cx - 20, 227 - 20, cx + 20, 227 + 20), fill=(52, 40, 60, 255))
    d.rounded_rectangle((132, 330, S - 132, 366), radius=14, fill=(232, 112, 40, 255))      # ラベル
    return im.resize((size, size), Image.LANCZOS)


def set_app_icon(root):
    """ウインドウの左上とタスクバーのアイコンを、このツール専用の絵にする（別ウインドウにも同じものが付く）"""
    if not HAS_PREVIEW:
        return          # Pillow がないときは、いつもの羽根のまま
    try:
        root._app_icons = [ImageTk.PhotoImage(make_app_icon(n)) for n in (16, 24, 32, 48, 64, 256)]
        root.iconphoto(True, *root._app_icons)
    except Exception:
        pass


# ---- AI とつなぐ（ベータ。v1.64.0 から）
# Claude などの AI のアプリから、このソフトの状態を「読む」ための窓口（MCP ＝ AI に外の道具を使わせる共通の決まり）。
# ・このソフトの中に AI は入っていない。AI のアプリが「python avs_maker.pyw --mcp」（橋渡し）を動かし、
#   橋渡しが、起動中のこのソフト（このパソコンの中だけの通信 127.0.0.1）に聞きに来る。
# ・できるのは、下の MCP_TOOLS にある操作だけ。どれも読むだけで、設定・動画・avs・録画には触らない。
# ・初期はオフ。オンにしている間だけ窓口を開ける（場所と合言葉は MCP_FILE に書き、終わるときに消す）。
MCP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avs_maker_mcp.json")
MCP_SETTING = "mcp"
MCP_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")    # 答えられる MCP の版（新しい順）
MCP_BODY_MAX = 65536
MCP_BRIGHT_MAX = 20.0              # get_brightness で 1回に読む長さ（秒）の上限
_MCP_VIDEO = {"type": "string", "description": "動画。一覧の番号（1 から）か、ファイル名の一部。省くと、今選んでいる動画"}
_MCP_POS = {"type": "string", "description": "位置。コマ番号（例 70029）か時間（例 38:56.6、1:02:03）"}

_MCP_RECT = {"type": "string", "description": "測る場所の四角。動画の絵の画素で「左,上,右,下」（例 100,100,400,240。720x484 なら 右は 719・下は 483 まで）"}


def mcp_rect(args):
    """rect（左,上,右,下）を読む。無ければ None。読めなければ、知らせる文（str）"""
    v = args.get("rect")
    if v in (None, ""):
        return None
    try:
        t = [int(float(x)) for x in (re.split(r"[,\s]+", v.strip()) if isinstance(v, str) else list(v))]
    except (TypeError, ValueError):
        t = []
    if len(t) != 4 or min(t) < 0 or t[2] - t[0] < 31 or t[3] - t[1] < 31:
        return "rect（測る場所の四角）は「左,上,右,下」の 4つの数字で、幅・高さとも 32 画素以上にしてください（例 100,100,400,240）。"
    return tuple(t)


_MCP_TRIAL = {"type": "string", "description": "試しの番号（make_fix の結果に出る。例 T1）。付けると、採用前の試しの ならした動画を見る（video は要らない）"}


def _mcp_tool(name, text, props=None, need=()):
    return {"name": name, "description": text,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(need)},
            "annotations": {"readOnlyHint": True, "openWorldHint": False}}


MCP_TOOLS = [
    _mcp_tool("get_status", "テープ工房の今の状態を読む：版、エンコードの一覧にある動画（番号・名前・長さ・残す区間の数・"
                            "揺れをならす範囲の数）、今選んでいる動画と位置、エンコード中か、録画中か。まずこれを呼ぶ。"),
    _mcp_tool("get_settings", "動画 1本の設定を読む：補正の設定、残す区間、揺れをならす範囲、設定の要約、作られる avs の中身。",
              {"video": _MCP_VIDEO}),
    _mcp_tool("get_frame", "動画の 1コマを絵で受け取る。左が補正前、右が補正後の見本（Levels・Tweak・色かぶり補正だけ。"
                           "インターレース解除・リサイズ・色空間変換・CCD は入らない）。その位置が「揺れをならす範囲」の中なら、"
                           "3枚目に ならした動画の同じコマ（補正前）が付く。薄い線や 2〜3% の明るさの差は、絵だけで決めず、"
                           "get_brightness の数字も見ること。",
              {"video": _MCP_VIDEO, "position": dict(_MCP_POS, description=_MCP_POS["description"] + "。省くと、今出している位置")}),
    _mcp_tool("get_brightness", "動画のある位置から数秒ぶんの、フィールドごとの画面全体の明るさ（Y の平均。動画に入っている値のまま）を"
                                "数字で受け取る。明るさの揺れを調べる用。範囲が「揺れをならす範囲」と重なるときは、ならした後の値も並ぶ。"
                                "位置は 1コマほどずれることがある（目安）。",
              {"video": _MCP_VIDEO, "position": _MCP_POS,
               "seconds": {"type": "number", "description": f"読む長さ（秒）。省くと 4。上限 {MCP_BRIGHT_MAX:g}"},
               "rect": dict(_MCP_RECT, description=_MCP_RECT["description"] + "。付けると、画面全体ではなく、その中だけの明るさを返す"),
               "trial": _MCP_TRIAL}),
    _mcp_tool("list_flicker_candidates", "「動画全体から、明るさの揺れを探す」の結果（候補の位置・飛びの数・大きさ・見立て）を読む。"
                                         "まだ調べていない動画では、その旨が返る（調べるのは、人がソフトの画面で行うか、scan_flicker）。",
              {"video": _MCP_VIDEO}),
    _mcp_tool("list_fix_files", "直しの動画（ならした動画・前の直し）の、片づける候補の一覧を読む：作品ごとに、使用中・前の直し（.前）・一覧から外した直し、の数と大きさ、"
                                "ファイルの名前、まだ録画の横にあるか。片づけたあとの記録（範囲と直し方）もあれば出す。見るだけで、何も動かさない・消さない"
                                "（片づけるのは、人がテープ工房の「明るさの揺れ」のタブの「片づける…」で行う）。video を省くと、一覧の全部の動画。",
              {"video": _MCP_VIDEO}),
    _mcp_tool("get_record_log", "動画の横にある録画の記録（.録画の記録.json）を読む：コマ数、足したコマ・落としたコマ、"
                                "音声とのずれ、書き込みの遅れ、テープの終わりの候補など。長い一覧は頭だけ。",
              {"video": _MCP_VIDEO}),
    _mcp_tool("check_flicker_fix", "「揺れをならす範囲」の、ならす前と後を全部のコマで比べた検査の結果を読む：直しが作ってしまったもの"
                                   "（黒い縁の明るさの変化・横の帯・元は平らなのに後だけの段差・画面のほとんどは変わらないのに小さい所だけが変わっている・元は平らな色の面の中に、後だけ縦の明るさの差ができている）を、点数の悪い順にコマ番号と理由で返す。帯と段を調べなかったコマ（元の絵が大きく動く所）の数と番号も返す。"
                                   "position を省くと、その動画の ならした範囲の全部（範囲ごとに悪い順で 12 コマまで）。position を付けると、そのコマの判定と数字（要確認でなくても）を"
                                   "先頭に出し、その範囲の要確認のコマを全部出す。目安で、絵が大きく動く所・切りかわりの近くは調べていない。"
                                   "見るだけで、ならし直したり範囲を変えたりはしない。",
              {"video": _MCP_VIDEO, "position": dict(_MCP_POS, description="ならした範囲の中の位置（コマ番号か時間）。省くと、全部の範囲"),
               "trial": _MCP_TRIAL}),
    _mcp_tool("get_fix_sheet", "ならした範囲 1つの確認シートを絵で受け取る：8 コマまで（要確認のコマ → 場面の頭 → 前後の差が大きい順）、1コマにつき"
                               "「ならす前／ならした後／差を強調した絵／縁の拡大（上の端・左の端）」。コマ番号と明るさの数字つき。",
              {"video": _MCP_VIDEO, "position": dict(_MCP_POS, description="ならした範囲の中の位置（コマ番号か時間）。trial を付けたときは省ける"),
               "trial": _MCP_TRIAL}),
    _mcp_tool("get_candidate_sheet", "ある位置の前後の確認シートを絵で受け取る：直前・頭・+1・+3・+8・+15 コマの絵と、フィールドごとの明るさの折れ線。"
                                     "揺れの候補が、フェード・重ね合わせ・点滅なのか、本当の揺れなのかを見分ける用（list_flicker_candidates の候補の頭を渡す）。",
              {"video": _MCP_VIDEO, "position": _MCP_POS}, ("position",)),
]
# get_status に出す、今使える直し方と引数・最近増えた機能（v1.69.1。AI連携の道具を足した・変えたら、ここも直す）
MCP_NOW = (
    "make_fix の mode ＝ flat（地が 1色の場面）／ picture（絵のある場面）／ lift（動く場面の頭の浮き。v1.69.0 から）",
    "make_fix の rect ＝ 左,上,右,下（lift のときだけ。明るさを測る平らな所と、場面の切りかわりを、この四角の中で見る）",
    "make_fix の fade_end ＝ コマ数 0〜30（lift のときだけ。範囲の終わりで、引く量を少しずつ 0 に近づける。v1.69.1 から）",
    "make_fix の replace ＝ true で、重なる範囲を置きかえる",
    "redo_fixes ＝ 作品 1本の ならした所を、今の版の計算でまとめて作り直す（which ＝ old[古い計算の所だけ。省くとこれ]／ all。dry_run ＝ true で一覧と時間の見当だけ。v1.71.0 から）",
    "stop_job ＝ 動いている仕事を止める（v1.71.0 から）",
    "list_fix_files ＝ 直しの動画の、片づける候補の一覧（見るだけ。v1.72.0 から）",
    "get_brightness の rect ＝ 左,上,右,下（その四角の中だけの明るさ。v1.69.0 から）",
    "check_flicker_fix・get_fix_sheet・get_brightness の trial ＝ 試しの番号（採用前の試しを見る）",
    "check_flicker_fix の position ＝ そのコマの判定と数字を先頭に出す",
)
MCP_NEWS = (
    ("1.72.0", "list_fix_files（直しの動画の、片づける候補の一覧。見るだけ）／直しの動画は、録画の横の「明るさ直し」フォルダへ／flat は、範囲の前後の場面の切りかわりより先を計算に入れない"),
    ("1.71.0", "redo_fixes（作品 1本の ならした所を、まとめてやり直す）・stop_job（仕事を止める）"),
    ("1.69.0", "直し方 lift（動く場面の頭の浮き）／make_fix と get_brightness に rect"),
)
MCP_GUIDE = ("テープ工房（VHS の録画・補正・エンコードのソフト）の道具です。get_・list_・check_ で始まる道具は読むだけで、設定や動画は変えません。"
             "scan_flicker・make_fix・apply_fix・discard_fix・remove_fix・redo_fixes・stop_job・get_job は、明るさの揺れを探す・ならす操作で、"
             "人が「AI連携」の窓で「AIに操作も許す」に印を入れている間だけ使えます（元の録画ファイルは変えません）。"
             "補正の設定を変えたいときは、値を提案して、人にソフトの画面で入れてもらってください。"
             "ソフトが起動していて、右上の「AI連携…」がオンの間だけ使えます。")


def read_mcp_act_setting():
    """設定ファイルに入っている「AI に操作も許す」のオン・オフ（無ければ切）"""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return bool(json.load(f).get(MCP_ACT_SETTING))
    except (OSError, ValueError, AttributeError):
        return False


def read_mcp_setting():
    """設定ファイルに入っている「AI とつなぐ」のオン・オフ（無ければオフ）"""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return bool(json.load(f).get(MCP_SETTING))
    except (OSError, ValueError, AttributeError):
        return False


def mcp_text(text, error=False):
    return {"content": [{"type": "text", "text": str(text)}], "isError": bool(error)}


def mcp_config_text():
    """AI のアプリ（Claude のデスクトップ版など）の設定に足す文"""
    cmd = {"command": direct_python(), "args": ["-X", "utf8", os.path.abspath(__file__), "--mcp"]}
    return json.dumps({"mcpServers": {"tape-kobo": cmd}}, ensure_ascii=False, indent=2)


def mcp_forward(name, args):
    """橋渡し：起動中のソフトに、操作を 1つ頼む"""
    import urllib.request
    try:
        with open(MCP_FILE, encoding="utf-8") as f:
            d = json.load(f)
        port, token = int(d["port"]), str(d["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return mcp_text("テープ工房が起動していないか、「AI連携」がオフです。テープ工房を起動して、右上の「AI連携…」でオンにしてから、"
                        "もう一度頼んでください。", True)
    req = urllib.request.Request(f"http://127.0.0.1:{port}/call",
                                 data=json.dumps({"name": name, "args": args}).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # プロキシは通さない（このパソコンの中だけ）
        with opener.open(req, timeout=180) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return mcp_text(f"テープ工房につながりませんでした（起動しているか、「AI連携」がオンかを確かめてください）。{type(e).__name__}", True)


def mcp_answer(msg):
    """橋渡し：AI のアプリから届いた 1つの頼み（JSON-RPC）への返事。返事が要らないものは None"""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params")
    params = params if isinstance(params, dict) else {}
    if "id" not in msg or not isinstance(method, str):
        return None                                   # 知らせ（notifications/…）と、こちらへの返事には答えない
    if method == "initialize":
        ver = params.get("protocolVersion")
        res = {"protocolVersion": ver if ver in MCP_PROTOCOLS else MCP_PROTOCOLS[0],
               "capabilities": {"tools": {}},
               "serverInfo": {"name": "tape-kobo", "title": APP_TITLE, "version": APP_VERSION},
               "instructions": MCP_GUIDE}
    elif method == "ping":
        res = {}
    elif method == "tools/list":
        res = {"tools": MCP_TOOLS + MCP_ACT_TOOLS}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments")
        if name not in [t["name"] for t in MCP_TOOLS + MCP_ACT_TOOLS]:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        res = mcp_forward(name, args if isinstance(args, dict) else {})
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def mcp_bridge():
    """「--mcp」で起動したとき：窓は開かず、AI のアプリと標準入出力（1行に 1つの JSON）で話す"""
    fin, fout = sys.stdin.buffer, sys.stdout.buffer
    while True:
        line = fin.readline()
        if not line:
            return 0
        line = line.strip()
        if not line:
            continue
        try:
            ans = mcp_answer(json.loads(line.decode("utf-8")))
        except ValueError:
            ans = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if ans is not None:
            fout.write(json.dumps(ans, ensure_ascii=False).encode("utf-8") + b"\n")
            fout.flush()


def mcp_field_means(ffmpeg, path, t, nframes, tff=True, crop=None):
    """t 秒から nframes コマぶんの、フィールドごとの明るさ（Y の平均。値のまま）。[[先のフィールド, 後のフィールド], …]
    crop ＝ (幅, 高さ, 左, 上)：その四角の中だけを測る（v1.69.0）"""
    vf = f"extractplanes=y,setfield={'tff' if tff else 'bff'},separatefields,scale=16:12:flags=area"
    if crop:
        vf = "crop={}:{}:{}:{},".format(*crop) + vf
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", str(2 * nframes),
           "-vf", vf, "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=150, creationflags=NOCONSOLE)
    a = np.frombuffer(r.stdout, np.uint8)
    n = len(a) // (192 * 2)
    if r.returncode != 0 and n == 0:
        msg = r.stderr.decode(errors="replace").strip().splitlines()
        raise RuntimeError(msg[-1] if msg else "ffmpeg が絵を返しませんでした")
    return a[:n * 384].reshape(n, 2, 192).mean(2)


def mcp_jpeg(imgs, h=480):
    """絵を横に並べて、JPEG（base64）にする"""
    w = sum(i.width for i in imgs) + 8 * (len(imgs) - 1)
    out = Image.new("RGB", (w, h), (40, 40, 40))
    x = 0
    for i in imgs:
        out.paste(i, (x, 0))
        x += i.width + 8
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=92)
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ---------- AI連携：操作の道具（v1.68.0。揺れを探す・試しにならす・採用する・捨てる・範囲を外す）
# 読むだけの道具とは分けてある。外すときは、この節と、MCP_ACT_ の付いた行・McpActs を使っている行を消す。
# ・「AI連携」の窓の「AIに操作も許す」に印がある間だけ動く（はじめは切）
# ・計算は、画面のボタンと同じ関数（flick_scan・flick_make）を呼ぶだけ。元の録画ファイルは変えない・消さない
# ・画面で選んでいる動画・位置は変えない。AI が変えたことは、日時つきで MCP_ACT_LOG に残す
MCP_ACT_SETTING = "mcp_act"
MCP_ACT_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "avs_maker_AIの操作の記録.txt")
MCP_TRIAL_MAX = 8                  # 採用前の試しを、同時に持てる数


def _mcp_act(name, text, props=None, need=(), destructive=False):
    return {"name": name, "description": text,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(need)},
            "annotations": {"readOnlyHint": False, "destructiveHint": bool(destructive), "openWorldHint": False}}


_MCP_TID = {"type": "string", "description": "試しの番号（make_fix の結果に出る。例 T1）"}
MCP_ACT_TOOLS = [
    _mcp_act("scan_flicker", "動画全体から、明るさの揺れの候補を探す（画面の「動画全体から探す…」と同じ処理）。時間がかかるので、すぐ仕事の番号を返す。"
                             "進み具合と結果は get_job、候補の一覧は list_flicker_candidates で読む。動画・設定は変えない。",
             {"video": _MCP_VIDEO, "again": {"type": "boolean", "description": "もう調べてある動画を、調べ直すとき true"}}),
    _mcp_act("make_fix", "範囲を、試しにならす（画面の「この範囲をならす…」と同じ計算）。まだ採用しない：エンコードにも一覧にも影響しない。"
                         "すぐ仕事の番号を返す。出来たら get_job に、試しの番号・細かい動きの前→後・倍率・注意文・つなぎ目の段差（%）が出る。"
                         f"1回に {FLICK_MAX_SEC:.0f} 秒まで。揺れていない所から始めて、揺れていない所で終える。"
                         "もうある範囲と重なるときは、どれと重なるかを返して止まる（置きかえるなら replace=true）。"
                         "試しは get_fix_sheet・check_flicker_fix・get_brightness に trial を付けて見てから、apply_fix か discard_fix。",
             {"video": _MCP_VIDEO, "start": dict(_MCP_POS, description="範囲の頭。コマ番号か時間"),
              "end": dict(_MCP_POS, description="範囲の終わり（このコマまで）。コマ番号か時間"),
              "mode": {"type": "string", "enum": [k for k, _ in FLICK_MODES],
                       "description": "直し方。flat ＝ 地が 1色の場面（白い地に字が流れる など）／ picture ＝ 絵のある場面／"
                                      "lift ＝ 動く場面の頭の浮き（場面が変わった直後に全体が浮いて・沈んで、すぐ落ちつく所。"
                                      "範囲は、切りかわりのコマから、落ちついたあとまで。平らな所が無ければ、直さずにそう返す）"},
              "rect": dict(_MCP_RECT, description=_MCP_RECT["description"] + "。lift のときだけ使う：明るさを測る平らな所を、この中から選ぶ（省くと、画面全体から自動で選ぶ）。"
                                                                        "付けると、場面の切りかわりも、この四角の中だけで見る（背景は同じで、人物の絵だけが急に変わる所をまたげる）"),
              "fade_end": {"type": "integer", "description": "lift のときだけ使う：範囲の終わりの このコマ数で、引く量を少しずつ 0 に近づける（0〜30。省くと 0 ＝ 近づけない）。"
                                                           "落ちつく前で範囲を終えるしかなく、つなぎ目の段差が大きいとき用。その間は、浮きが少し残る"},
              "replace": {"type": "boolean", "description": "重なる範囲を、この試しで置きかえるとき true（採用したときに、重なる範囲は一覧から外れ、その ならした動画は消える）"}},
             ("start", "end", "mode")),
    _mcp_act("apply_fix", "試しを採用する（画面の「この直しを使う」と同じ）。範囲が一覧に入り、エンコードのとき、その範囲だけ ならした動画に差しかわる。"
                          "同じ範囲の前の ならした動画と、replace=true で作った試しの「重なる範囲」の ならした動画は、入れかわって消える。",
             {"trial": _MCP_TID}, ("trial",), True),
    _mcp_act("discard_fix", "試しを捨てる（試しの ならした動画を消す。一覧・エンコードは、もとから変わっていない）。", {"trial": _MCP_TID}, ("trial",)),
    _mcp_act("remove_fix", "範囲を、揺れをならす一覧から外す（エンコードで、元の絵がそのまま使われる）。ならした動画は残す"
                           "（delete_file=true のときだけ消す）。元の録画ファイルは変えない。",
             {"video": _MCP_VIDEO, "position": dict(_MCP_POS, description="外す範囲の中の位置（コマ番号か時間）"),
              "delete_file": {"type": "boolean", "description": "ならした動画（.明るさ直し_….avi）も消すとき true"}}, ("position",), True),
    _mcp_act("redo_fixes", "作品を 1本決めて、その ならした所を、同じ範囲・同じ直し方のまま、今の版の計算でまとめて作り直す"
                           "（画面の「まとめてやり直す…」と同じ処理）。出来た所から入れかわる。前の ならした動画は「….前」として横に残り、"
                           "人が画面の「まとめてやり直す…」の窓で見比べて、前の直しに戻せる。すぐ仕事の番号を返し、何か所・だいたい何分かを出す。"
                           "進み具合と結果は get_job、途中で止めるのは stop_job。元の録画ファイルは変えない。",
             {"video": _MCP_VIDEO,
              "which": {"type": "string", "enum": ["old", "all"],
                        "description": "old ＝ 古い計算で作った所だけ（省いたときはこれ。人が前の直しに戻した所は入れない）／ all ＝ その作品の ならした所を全部"},
              "dry_run": {"type": "boolean", "description": "true なら、何もやり直さずに、やり直す所の一覧と時間の見当だけを返す"}}, (), True),
    _mcp_act("stop_job", "動いている仕事（scan_flicker・make_fix・redo_fixes）を止める。redo_fixes は、もう入れかわった所はそのまま残る。",
             {"job": {"type": "string", "description": "仕事の番号（例 J1）。省くと、動いている仕事"}}),
    _mcp_act("get_job", "scan_flicker・make_fix・redo_fixes の仕事の、進み具合と結果を読む。", {"job": {"type": "string", "description": "仕事の番号（例 J1）。省くと、いちばん新しい仕事"}}),
]
MCP_ACT_NAMES = tuple(t["name"] for t in MCP_ACT_TOOLS)
MCP_ACT_OFF = ("「AIに操作も許す」が切なので、この操作はできません（読むだけの道具は使えます）。"
               "使うときは、人に、テープ工房の右上の「AI連携…」の窓で「AIに操作も許す」に印を入れてもらってください。")


class McpActs:
    """AI からの操作（v1.68.0）。窓口のスレッドから呼ばれる。画面の部品に触る所は、app.mcp_main で画面のスレッドに渡す"""
    def __init__(self, app):
        self.app, self.jobs, self.trials, self.nj, self.nt = app, {}, {}, 0, 0

    # ----- 共通
    def busy(self):
        return any(j["state"] == "running" for j in self.jobs.values())

    def redoing(self):
        return any(j["state"] == "running" and j["kind"] == "redo" for j in self.jobs.values())

    def trial(self, tid):
        return self.trials.get(str(tid or "").strip().upper())

    def log(self, text):
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}"
        self.app.mcp_act_last = line
        try:
            with open(MCP_ACT_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def stop_jobs(self):
        for j in self.jobs.values():
            j["stop"] = True

    def shutdown(self):
        """ソフトを閉じるとき：仕事を止め、採用していない試しを消す"""
        self.stop_jobs()
        for t in list(self.trials.values()):
            try:
                os.remove(t["tmp"])
            except OSError:
                pass
        self.trials.clear()

    def later(self, fn):
        self.app.mcp_q.put((fn, {}, threading.Event()))

    def state(self, p):
        """画面の側の、今の様子（画面のスレッドで読む）"""
        app = self.app
        w = app.flick_win
        return {"scan": bool(app.flick_scan_job), "redo": bool(app.flick_redo_win and app.flick_redo_win.job), "enc": bool(app.running),
                "win": bool(w and w.path == p), "has_scan": p in app.flick_scans,
                "flicks": [tuple(x) for x in app.flicks.get(p, [])]}

    def in_use(self, st, what):
        """同じ処理が画面の側で動いているときの文（無ければ空）"""
        if self.busy():
            j = [k for k, v in self.jobs.items() if v["state"] == "running"][0]
            return f"使用中：AI連携の別の仕事（{j}）が動いています。get_job で終わりを待ってください。"
        if st["redo"]:
            return "使用中：画面で「ならした所を、まとめてやり直す」が動いています。終わってから頼んでください。"
        if "win" in what and st["win"]:
            return "使用中：画面で、この動画の「明るさの揺れをならす」の窓が開いています。閉じてから頼んでください。"
        if "scan" in what and st["scan"]:
            return "使用中：画面で「動画全体から探す」（か、見本の書き出し）が動いています。終わってから頼んでください。"
        if "enc" in what and st["enc"]:
            return "使用中：エンコード中です（使っている ならした動画を、途中で入れかえないため）。終わってから頼んでください。"
        return ""

    def new_job(self, kind, path, label):
        self.nj += 1
        jid = f"J{self.nj}"
        self.jobs[jid] = {"id": jid, "kind": kind, "path": path, "label": label, "state": "running", "frac": 0.0,
                          "note": "", "result": "", "stop": False, "t0": time.time(), "t1": None}
        for k in sorted(self.jobs, key=lambda x: int(x[1:]))[:-20]:          # 古い仕事の記録は 20 個まで
            if self.jobs[k]["state"] != "running":
                del self.jobs[k]
        return self.jobs[jid]

    def end_job(self, job, state, result):
        job["state"], job["result"], job["t1"] = state, result, time.time()

    def call(self, name, args):
        app = self.app
        s = app.mcp_main(lambda: app.mcp_snapshot(name, args.get("video")))
        if not app.mcp_act:
            return mcp_text(MCP_ACT_OFF, True)
        if not HAS_PREVIEW:
            return mcp_text("このパソコンの Python に Pillow・numpy が無いので、この操作はできません。", True)
        return getattr(self, "do_" + name)(args, s)

    def video(self, s):
        """(動画, 長さなど) か、できない理由の文"""
        if s["err"] or not s["path"]:
            return s["err"] or "動画を選べませんでした。"
        if not s["ffmpeg"]:
            return "ffmpeg が見つかりません（テープ工房の「④ エンコード」の「通常用ffmpeg」）。"
        p = s["path"]
        i = s["finfo"].get(p) or probe_video(s["ffprobe"], p)
        if not i:
            return f"{os.path.basename(p)} の長さを調べられませんでした。"
        return p, i

    # ----- 探す
    def do_scan_flicker(self, args, s):
        v = self.video(s)
        if isinstance(v, str):
            return mcp_text(v, True)
        p, i = v
        app, base = self.app, os.path.basename(p)
        st = app.mcp_main(lambda: self.state(p))
        use = self.in_use(st, ("scan",))
        if use:
            return mcp_text(use, True)
        if st["has_scan"] and not args.get("again"):
            return mcp_text(f"{base} は、もう調べてあります。list_flicker_candidates で候補を読めます（調べ直すなら again=true）。")
        job = self.new_job("scan", p, f"動画全体から、明るさの揺れを探す：{base}")
        threading.Thread(target=self.scan_work, args=(job, s["ffmpeg"], p, i["nframes"]), daemon=True).start()
        return mcp_text(f"仕事 {job['id']} を始めました：{job['label']}（{i['nframes']} コマ）。get_job で進み具合と結果を読めます。")

    def scan_work(self, job, ff, p, nframes):
        app = self.app
        try:
            res = flick_scan(ff, p, nframes, progress=lambda f: job.update(frac=float(f)), stop=lambda: job["stop"])
            cands = flick_candidates(res)
            kinds = [k[0] for k in flick_kinds(res, cands)]

            def done():
                app.flick_scans[p] = res
                app.update_flick_button()
                w = app.flick_scan_win
                if w and w.path == p and not w.job:
                    try:
                        w.show_result()
                    except Exception:
                        pass
            self.later(done)
            short = scan_short_text(res)
            self.end_job(job, "done", (short + "\n" if short else "") + f"候補 {len(cands)} か所（揺れらしい {kinds.count('flick')}・場面の頭だけ {kinds.count('head')}・"
                                      f"切りかわり・動き・演出らしい {kinds.count('other')}。目安）。list_flicker_candidates で一覧を読めます。")
            self.log(f"探した  {os.path.basename(p)}  候補 {len(cands)} か所")
        except InterruptedError:
            self.end_job(job, "stopped", "途中で止めました。")
        except Exception as ex:
            self.end_job(job, "error", str(ex) if isinstance(ex, RuntimeError) else type(ex).__name__)

    # ----- 試しにならす
    def do_make_fix(self, args, s):
        v = self.video(s)
        if isinstance(v, str):
            return mcp_text(v, True)
        p, i = v
        app, base, fps = self.app, os.path.basename(p), i["fps"]
        mode = str(args.get("mode") or "")
        if mode not in [k for k, _ in FLICK_MODES]:
            return mcp_text("mode（直し方）は、flat（地が 1色の場面）・picture（絵のある場面）・lift（動く場面の頭の浮き）のどれかです。", True)
        rect = mcp_rect(args)
        if isinstance(rect, str):
            return mcp_text(rect, True)
        if rect and mode != "lift":
            return mcp_text("rect（測る場所の四角）は、mode が lift のときだけ使えます。", True)
        try:
            fade = int(args.get("fade_end") or 0)
        except (TypeError, ValueError):
            fade = -1
        if not 0 <= fade <= 30:
            return mcp_text("fade_end（範囲の終わりで、引く量を 0 に近づけるコマ数）は、0〜30 の数字にしてください。", True)
        if fade and mode != "lift":
            return mcp_text("fade_end は、mode が lift のときだけ使えます。", True)
        try:
            a = int(parse_position(str(args.get("start", "")), fps, i["nframes"]))
            b = int(parse_position(str(args.get("end", "")), fps, i["nframes"]))
        except ValueError as e:
            return mcp_text(f"start・end が読めません：{e}", True)
        a, b = max(0, a), min(i["nframes"] - 1, b)
        if b < a:
            return mcp_text("end が、start より前になっています。", True)
        sec = (b - a + 1) / fps
        if sec > FLICK_MAX_SEC:
            return mcp_text(f"この範囲は {fmt_dur(sec)} あります。1回にならせるのは {FLICK_MAX_SEC:.0f} 秒までです。揺れている所の前後だけの、短い範囲にしてください。", True)
        st = app.mcp_main(lambda: self.state(p))
        use = self.in_use(st, ("win",))
        if use:
            return mcp_text(use, True)
        over = sorted(x for x in st["flicks"] if x != (a, b) and x[0] <= b and a <= x[1])
        if over and not args.get("replace"):
            u0, u1 = min([a] + [x[0] for x in over]), max([b] + [x[1] for x in over])
            return mcp_text("もうある「揺れをならす範囲」と重なっています：" + "、".join(f"#{x} 〜 #{y}（{fmt_tc(x, fps)} 〜 {fmt_tc(y, fps)}）" for x, y in over)
                            + f"。\n何も作っていません。重ならない範囲にするか、置きかえるなら replace=true を付けてください"
                              f"（採用したときに、重なる範囲は一覧から外れ、その ならした動画は消えます。全部を合わせた範囲は #{u0} 〜 #{u1}）。", True)
        if len(self.trials) >= MCP_TRIAL_MAX:
            return mcp_text(f"採用していない試しが {len(self.trials)} つあります（{'・'.join(sorted(self.trials))}）。apply_fix か discard_fix で片づけてから頼んでください。", True)
        self.nt += 1
        tid = f"T{self.nt}"
        tmp = f"{flick_path(p, a, b)}.{os.getpid()}-ai{self.nt}.part"
        name = dict(FLICK_MODES)[mode].split("（")[0]
        job = self.new_job("make", p, f"試しにならす：{base} #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}・{b - a + 1} コマ）・直し方 {name}"
                           + (f"・測る場所 {','.join(str(x) for x in rect)}" if rect else "") + (f"・終わりの {fade} コマで 0 に近づける" if fade else ""))
        t = {"id": tid, "path": p, "s": a, "e": b, "mode": mode, "rect": rect, "fade": fade, "tmp": tmp, "replaces": over, "fps": fps,
             "again": (a, b) in st["flicks"] and flick_ready(p, a, b)}
        threading.Thread(target=self.make_work, args=(job, t, s["ffmpeg"], s["ffprobe"], i["nframes"]), daemon=True).start()
        return mcp_text(f"仕事 {job['id']} を始めました：{job['label']}。出来ると、試しの番号 {tid} で見られます。get_job で進み具合と結果を読めます。")

    def make_work(self, job, t, ff, probe, nframes):
        p, a, b = t["path"], t["s"], t["e"]
        try:
            st = flick_stream(probe or "ffprobe", p)
            if isinstance(st, str):
                raise RuntimeError(st)
            res = flick_make(ff, p, a, b, nframes, st[0], st[1], st[2], t["tmp"], mode=t["mode"], want_shots=False, rect=t.get("rect"), fade=t.get("fade", 0),
                             progress=lambda f, note: job.update(frac=float(f), note=str(note)), stop=lambda: job["stop"])
            text, _ = flick_result_text(res)
            self.trials[t["id"]] = t
            fps = t["fps"]
            extra = ""
            if t["again"]:
                extra += "この範囲には、もう ならした動画があります。採用すると、今のものと入れかわります。\n"
            if t["replaces"]:
                extra += ("採用すると、重なる範囲（" + "、".join(f"#{x} 〜 #{y}" for x, y in t["replaces"])
                          + "）は一覧から外れ、その ならした動画は消えます。\n")
            self.end_job(job, "done", f"試し {t['id']}：{os.path.basename(p)} #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）\n{text.rstrip()}\n"
                                      f"つなぎ目の段差（範囲の端で、明るさを変えた量）：{res['edge'] * 100:.1f}%\n{extra}"
                                      f"まだ採用していません。get_fix_sheet・check_flicker_fix・get_brightness に trial={t['id']} を付けると見られます。"
                                      f"よければ apply_fix、やめるなら discard_fix。")
            self.log(f"試しを作った  {t['id']}  {os.path.basename(p)}  #{a}〜#{b}  {t['mode']}")
        except InterruptedError:
            self.end_job(job, "stopped", "途中で止めました（何も変えていません）。")
        except Exception as ex:
            try:
                os.remove(t["tmp"])
            except OSError:
                pass
            self.end_job(job, "error", "できませんでした：" + (str(ex) if isinstance(ex, RuntimeError) else type(ex).__name__))

    # ----- 採用する・捨てる・外す
    def do_apply_fix(self, args, s):
        t = self.trial(args.get("trial"))
        if t is None:
            return mcp_text(f"その試しはありません：{args.get('trial')}（採用したか、捨てたか、ソフトを開き直したあとです）", True)
        app, p, a, b, fps = self.app, t["path"], t["s"], t["e"], t["fps"]

        def go():
            if p not in app.files:
                return "この動画は、もう一覧にありません。"
            use = self.in_use(self.state(p), ("win", "enc"))
            if use:
                return use
            fl = [tuple(x) for x in app.flicks.get(p, [])]
            over = [x for x in fl if x != (a, b) and x[0] <= b and a <= x[1]]
            more = [x for x in over if x not in t["replaces"]]
            if more:
                return ("試しを作ったあとで、重なる範囲が増えています（" + "、".join(f"#{x} 〜 #{y}" for x, y in more)
                        + "）。採用していません。discard_fix で捨てて、作り直してください。")
            if not os.path.exists(t["tmp"]):
                return "試しの ならした動画が見つかりません。作り直してください。"
            try:
                os.replace(t["tmp"], flick_path(p, a, b))
            except OSError:
                return "使用中：ならした動画を置けませんでした（同じ範囲の前の動画を、ほかで開いているようです）。少し待って、もう一度頼んでください。"
            if (a, b) not in fl:
                app.flicks[p] = fl + [(a, b)]
            app.flick_replaced(p, over)
            app.flick_changed(f"AI連携：明るさの揺れをならす範囲を採用しました（{os.path.basename(p)} #{a} 〜 #{b}）。")
            app.scan_marks()
            app.save_settings()
            return over
        r = app.mcp_main(go)
        if isinstance(r, str):
            return mcp_text(r, True)
        self.trials.pop(t["id"], None)
        gone = ("・置きかえた範囲 " + "、".join(f"#{x}〜#{y}" for x, y in r)) if r else ""
        self.log(f"採用した  {t['id']}  {os.path.basename(p)}  #{a}〜#{b}  {t['mode']}{gone}")
        return mcp_text(f"採用しました：{os.path.basename(p)} #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）。エンコードのとき、この範囲に ならした動画を使います。"
                        + (f"\n重なっていた範囲（{'、'.join(f'#{x} 〜 #{y}' for x, y in r)}）は一覧から外し、その ならした動画は消しました。" if r else "")
                        + "\ncheck_flicker_fix・get_fix_sheet で、出来上がりを確かめられます。やめるときは remove_fix。")

    def do_discard_fix(self, args, s):
        t = self.trial(args.get("trial"))
        if t is None:
            return mcp_text(f"その試しはありません：{args.get('trial')}", True)
        try:
            os.remove(t["tmp"])
        except OSError:
            pass
        self.trials.pop(t["id"], None)
        self.log(f"試しを捨てた  {t['id']}  {os.path.basename(t['path'])}  #{t['s']}〜#{t['e']}")
        return mcp_text(f"試し {t['id']} を捨てました（一覧・エンコードは、もとから変わっていません）。")

    def do_remove_fix(self, args, s):
        v = self.video(s)
        if isinstance(v, str):
            return mcp_text(v, True)
        p, i = v
        app, fps = self.app, i["fps"]
        try:
            n = int(parse_position(str(args.get("position", "")), fps, i["nframes"]))
        except ValueError as e:
            return mcp_text(f"位置が読めません：{e}", True)
        wipe = bool(args.get("delete_file"))

        def go():
            use = self.in_use(self.state(p), ("win", "enc"))
            if use:
                return use
            fl = [tuple(x) for x in app.flicks.get(p, [])]
            hit = [x for x in fl if x[0] <= n <= x[1]]
            if not hit:
                return (f"コマ {n} を含む「揺れをならす範囲」はありません。今の範囲："
                        + ("、".join(f"#{x} 〜 #{y}" for x, y in sorted(fl)) or "なし"))
            a, b = hit[0]
            app.flicks[p] = [x for x in fl if x != (a, b)]
            left = os.path.exists(flick_path(p, a, b))
            if wipe and left:
                try:
                    os.remove(flick_path(p, a, b))
                    left = False
                except OSError:
                    pass
            app.flick_changed(f"AI連携：明るさの揺れをならす範囲を外しました（{os.path.basename(p)} #{a} 〜 #{b}）。")
            app.scan_marks()
            app.save_settings()
            return a, b, left
        r = app.mcp_main(go)
        if isinstance(r, str):
            return mcp_text(r, True)
        a, b, left = r
        self.log(f"範囲を外した  {os.path.basename(p)}  #{a}〜#{b}" + ("" if left else "  ならした動画も消した"))
        return mcp_text(f"外しました：{os.path.basename(p)} #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）。エンコードでは、元の絵がそのまま使われます。"
                        + ("ならした動画（ファイル）は残してあります（同じ範囲をもう一度ならして採用すると、入れかわります）。" if left and not wipe else
                           "ならした動画は消せませんでした（残っています）。" if left else "ならした動画は、ありません（消しました・もともと無い）。"))

    # ----- まとめてやり直す（v1.71.0）
    def do_redo_fixes(self, args, s):
        v = self.video(s)
        if isinstance(v, str):
            return mcp_text(v, True)
        p, i = v
        app, base, fps = self.app, os.path.basename(p), i["fps"]
        which = str(args.get("which") or "old")
        if which not in ("old", "all"):
            return mcp_text("which は、old（古い計算で作った所だけ）か all（全部）です。", True)
        st = app.mcp_main(lambda: dict(self.state(p), keep=dict(app.flick_keep), oldkeep=app.flick_old_keep))
        rows, skip = [], 0
        for a, b in sorted(st["flicks"]):
            ready, mode, old, kept = flick_redo_kind(st["keep"], p, a, b)
            if not ready or (which == "old" and not old):
                skip += 1
            else:
                rows.append((a, b, mode))
        if not rows:
            return mcp_text(f"{base}：やり直す所はありません（ならした範囲 {len(st['flicks'])} か所"
                            + ("。古い計算で作った所はありません。全部をやり直すなら which=all" if which == "old" and st["flicks"] else "") + "）。")
        sec = flick_redo_seconds(rows)
        head = (f"1 作品（{base}）・{len(rows)} か所・だいたい {fmt_dur(sec)}（見当です。パソコンとディスクの速さで変わります）"
                + (f"。やり直さない所 {skip} か所" if skip else ""))
        if args.get("dry_run"):
            return mcp_text(head + "\n何もやり直していません（dry_run）。やり直す所：\n" + "\n".join(
                f"  #{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）・{FLICK_MODE_NAMES.get(m, '直し方は調べて決めます')}" for a, b, m in rows))
        use = self.in_use(st, ("win", "enc"))
        if use:
            return mcp_text(use, True)
        job = self.new_job("redo", p, f"ならした所を、まとめてやり直す：{base}（{'古い計算の所だけ' if which == 'old' else '全部'}・{len(rows)} か所）")
        threading.Thread(target=self.redo_work, args=(job, s["ffmpeg"], s["ffprobe"], p, i["nframes"], fps, rows, st["oldkeep"]), daemon=True).start()
        return mcp_text(f"仕事 {job['id']} を始めました：{head}。\nget_job で進み具合と結果を読めます。途中で止めるなら stop_job。"
                        "前の ならした動画は「….前」として残るので、人が画面の「まとめてやり直す…」の窓で見比べて、前の直しに戻せます。")

    def redo_work(self, job, ff, probe, p, nframes, fps, rows, keep="one"):
        app, base = self.app, os.path.basename(p)
        total = sum(b - a + 1 + 2 * FLICK_MARGIN for a, b, _m in rows)
        past, good, bad, out, stopped = 0, 0, 0, [], False

        def touched():
            app.scan_marks()
            if p == app.cur_path:
                app.flick_changed()
        for k, (a, b, mode) in enumerate(rows):
            size = b - a + 1 + 2 * FLICK_MARGIN
            at = f"#{a} 〜 #{b}（{fmt_tc(a, fps)} 〜 {fmt_tc(b, fps)}）"
            try:
                r = flick_redo_one(ff, probe, p, a, b, nframes, mode,
                                   marked=lambda: app.mcp_main(lambda: (a, b) in [tuple(x) for x in app.flicks.get(p, [])]),
                                   say=lambda d: None, halt=lambda: job["stop"], keep=keep,
                                   prog=lambda f, t: job.update(frac=(past + size * f) / total, note=f"{k + 1} / {len(rows)} か所目 {at}　{t}"))
                good += 1
                out.append(f"  {at}：{r['how']}")
                self.later(touched)
                self.log(f"やり直した  {base}  #{a} 〜 #{b}  {r['how']}")
            except InterruptedError:
                stopped = True
                break
            except Exception as ex:          # 1か所の失敗で、残りを止めない（失敗した所は、前のものがそのまま残る）
                bad += 1
                out.append(f"  {at}：できませんでした（前のまま）：" + (" ".join(str(ex).split())[:120] if isinstance(ex, (RuntimeError, OSError)) else type(ex).__name__))
            past += size
        text = (("途中で止めました。" if stopped else "終わりました。") + f"やり直した所 {good} か所"
                + (f"・できなかった所 {bad} か所（前のまま使います）" if bad else "")
                + (f"・まだの所 {len(rows) - good - bad} か所（前のまま）" if stopped else "") + "\n" + "\n".join(out)
                + ("\n「※前より大きめ」は、揺れの残りが前より大きい、という目安です。check_flicker_fix・get_fix_sheet で確かめてください。"
                   "前の ならした動画は「….前」として残っています（人が画面の「まとめてやり直す…」の窓で、前の直しに戻せます）。" if good else ""))
        self.end_job(job, "stopped" if stopped else "done", text)

    def do_stop_job(self, args, s):
        jid = str(args.get("job") or "").strip().upper()
        run = [k for k, v in self.jobs.items() if v["state"] == "running"]
        if not jid:
            if not run:
                return mcp_text("動いている仕事は、ありません。")
            jid = run[0]
        j = self.jobs.get(jid)
        if j is None:
            return mcp_text(f"その仕事はありません：{jid}", True)
        if j["state"] != "running":
            return mcp_text(f"仕事 {jid} は、もう動いていません。get_job で結果を読めます。")
        j["stop"] = True
        self.log(f"止めた  仕事 {jid}  {j['label']}")
        return mcp_text(f"仕事 {jid} に、止める合図を出しました。止まるまで少しかかります。get_job で確かめてください。")

    def do_get_job(self, args, s):
        jid = str(args.get("job") or "").strip().upper()
        if not self.jobs:
            return mcp_text("まだ、仕事はありません。", True)
        if not jid:
            jid = max(self.jobs, key=lambda k: int(k[1:]))
        j = self.jobs.get(jid)
        if j is None:
            return mcp_text(f"その仕事はありません：{jid}（今ある仕事：{'・'.join(sorted(self.jobs, key=lambda k: int(k[1:])))}）", True)
        el = (j["t1"] or time.time()) - j["t0"]
        word = {"running": "動いています", "done": "終わりました", "error": "失敗しました", "stopped": "止めました"}[j["state"]]
        lines = [f"仕事 {jid}：{j['label']}", f"状態：{word}（{el:.0f} 秒）"]
        if j["state"] == "running":
            lines.append(f"進み具合：{j['frac'] * 100:.0f}%" + (f"・{j['note']}" if j["note"] else ""))
            lines.append("少し待ってから、もう一度 get_job で読んでください。")
        else:
            lines.append(j["result"])
        return mcp_text("\n".join(lines), j["state"] == "error")


class McpServer:
    """起動中のソフトの側の窓口（このパソコンの中からだけ・合言葉つき）。頼みは app.mcp_call に渡す"""
    def __init__(self, app):
        import http.server
        import secrets
        self.app, self.token = app, secrets.token_hex(24)
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, obj):
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                try:
                    port = self.server.server_address[1]
                    ok = (self.path == "/call" and self.client_address[0] == "127.0.0.1"
                          and self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")
                          and self.headers.get("Origin") is None                    # ブラウザのページからの頼みは受けない
                          and self.headers.get("Authorization", "") == "Bearer " + server.token)
                    size = int(self.headers.get("Content-Length") or 0)
                    if not ok or not 0 < size <= MCP_BODY_MAX:
                        return self.reply(403, {"error": "forbidden"})
                    d = json.loads(self.rfile.read(size).decode("utf-8"))
                    args = d.get("args")
                    res = server.app.mcp_call(str(d.get("name")), args if isinstance(args, dict) else {})
                except Exception as e:      # 中の様子（フォルダの場所など）は返さない
                    res = mcp_text(f"テープ工房の中で失敗しました（{type(e).__name__}）。", True)
                try:
                    self.reply(200, res)
                except OSError:
                    pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        tmp = MCP_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"port": self.port, "token": self.token, "pid": os.getpid(), "version": APP_VERSION}, f)
        os.replace(tmp, MCP_FILE)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        try:
            with open(MCP_FILE, encoding="utf-8") as f:
                mine = json.load(f).get("pid") == os.getpid()
            if mine:
                os.remove(MCP_FILE)
        except (OSError, ValueError, AttributeError):
            pass
        threading.Thread(target=self._shut, daemon=True).start()

    def _shut(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


class McpWindow:
    """「AI連携（ベータ）」の窓：オン・オフ、AI のアプリに足す設定、届いた操作の数"""
    def __init__(self, app):
        self.app = app
        self.win = w = tk.Toplevel(app.root)
        w.title("AI連携（ベータ）")
        w.transient(app.root)
        w.resizable(False, False)
        f = ttk.Frame(w, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=560, justify="left", text=(
            "ClaudeなどのAIのアプリから、このソフトの状態を読めるようにします（ベータ版）。\n"
            "AIに「今の設定を見て」「この位置の絵と明るさを見て」と頼めるようになります。")).pack(anchor="w")
        self.v_on = tk.BooleanVar(value=app.mcp is not None)
        ttk.Checkbutton(f, text="AIから、このソフトの状態を読めるようにする", variable=self.v_on,
                        command=self.toggle).pack(anchor="w", pady=(10, 2))
        self.state = ttk.Label(f, text="", wraplength=560, justify="left")
        self.state.pack(anchor="w")
        self.v_act = tk.BooleanVar(value=bool(app.mcp_act))
        ttk.Checkbutton(f, text="AIに操作も許す（明るさの揺れを探す・ならす・範囲を外す）", variable=self.v_act,
                        command=self.toggle_act).pack(anchor="w", pady=(6, 0))
        self.act_state = ttk.Label(f, text="", wraplength=560, justify="left", foreground=ui_color("muted"))
        self.act_state.pack(anchor="w")
        ttk.Label(f, wraplength=560, justify="left", foreground=ui_color("muted"), text=(
            "・ふだん、AIができるのは読むことだけです（状態・設定・1コマの絵・明るさの数字・揺れの候補・ならした結果の検査と確認シート・録画の記録）。\n"
            "・「AIに操作も許す」に印がある間だけ、AIが、明るさの揺れを探す・試しにならす・採用する・範囲を外す、もできます。\n"
            "　元の録画ファイルと、補正の設定・エンコード・録画を、AIが変えることはできません。AIが変えたことは、日時つきで記録に残ります。\n"
            "・AIに渡した内容（動画の名前・絵・設定）は、そのAIのサービスに送られます。\n"
            "・使えるのは、このソフトを起動していて、上がオンの間だけです。ほかのパソコンからは、つながりません。"
            )).pack(anchor="w", pady=(8, 8))
        ttk.Label(f, wraplength=560, justify="left", text=(
            "つなぎ方（Claudeのデスクトップ版）：設定ファイル claude_desktop_config.json に、下の内容を入れて保存し、"
            "Claudeをいったん完全に終了して（通知領域のアイコンを右クリック→終了）、開き直します。\n"
            "ファイルの場所は、使い方ページの「AI連携」に書いてあります。\n"
            "（もうmcpServersがある場合は、その中に\"tape-kobo\"の所だけを足します）")).pack(anchor="w")
        self.text = tk.Text(f, height=9, width=78, wrap="none")
        self.text.insert("1.0", mcp_config_text())
        self.text.config(state="disabled")
        self.text.pack(anchor="w", pady=(6, 6))
        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Button(row, text="この内容をコピー", command=self.copy).pack(side="left")
        ttk.Button(row, text="閉じる", command=self.close).pack(side="right")
        w.protocol("WM_DELETE_WINDOW", self.close)
        add_tips(w, {
            "AIから、このソフトの状態を読めるようにする":
                "☑ の間だけ、このパソコンの中の AI のアプリから、このソフトの状態を読めます。\n外すと、すぐに読めなくなります。はじめは外れています。",
            "AIに操作も許す（明るさの揺れを探す・ならす・範囲を外す）":
                "☑ の間だけ、AI が、画面のボタンと同じ処理を呼べます：動画全体から揺れを探す・範囲を試しにならす・\n"
                "その試しを採用する（「この直しを使う」と同じ）・試しを捨てる・範囲を一覧から外す。\n"
                "元の録画ファイルは変えません。画面で選んでいる動画や位置も変えません。\n"
                "AI が変えたことは、ソフトと同じフォルダの「avs_maker_AIの操作の記録.txt」に、日時つきで残ります。\n"
                "外すと、動いている AI の仕事は止まります。はじめは外れています。",
            "この内容をコピー": "下の枠の内容を、クリップボードに入れます。AI のアプリの設定ファイルに貼ります。",
            "閉じる": "この窓を閉じます（オン・オフは、そのままです）。"})
        self.tick()

    def toggle(self):
        self.app.set_mcp(self.v_on.get())
        self.v_on.set(self.app.mcp is not None)
        self.show()

    def toggle_act(self):
        app = self.app
        app.mcp_act = bool(self.v_act.get())
        if not app.mcp_act:
            app.mcp_acts.stop_jobs()
        app.schedule_save()
        self.show()

    def show(self):
        app = self.app
        acts = app.mcp_acts
        if not app.mcp_act:
            self.act_state.config(text="　切です（AIは、読むだけです）。")
        else:
            run = [j["id"] for j in acts.jobs.values() if j["state"] == "running"]
            self.act_state.config(text="　入です。" + (f"動いている仕事：{'・'.join(run)}。" if run else "")
                                  + (f"採用前の試し：{len(acts.trials)} つ。" if acts.trials else "")
                                  + (f"\n　いちばん新しい記録：{app.mcp_act_last}" if app.mcp_act_last else ""))
        if app.mcp is not None:
            last = f"・いちばん新しい操作：{app.mcp_last}" if app.mcp_last else ""
            self.state.config(text=f"オンです。AIから届いた操作：{app.mcp_count} 回{last}", foreground=ui_color("good"))
        else:
            self.state.config(text="オフです。" + (app.mcp_error or ""), foreground=ui_color("bad" if app.mcp_error else "muted"))

    def tick(self):
        try:
            self.show()
            self.win.after(1000, self.tick)
        except tk.TclError:
            pass

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(mcp_config_text())

    def close(self):
        self.app.mcp_win = None
        self.win.destroy()


def main():
    if "--mcp" in sys.argv[1:]:      # AI のアプリから呼ばれる橋渡し（窓は開かない）
        return mcp_bridge()
    set_app_id()          # ウインドウを作る前に設定する
    root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
    set_app_icon(root)
    app = App(root)
    set_window_app_id(root)
    app.mcp_pump()
    if read_mcp_setting():
        app.set_mcp(True, save=False)
    root.after(3000, app.startup_update_check)      # 起動して少ししたら、新しい版があるかを裏で調べる（知らせるだけ）
    if APP_ID_STATUS:
        ToolTip(app.ver_label, "タスクバー用のID（" + APP_ID + "）\n" + "\n".join(APP_ID_STATUS))
    root.mainloop()


if __name__ == "__main__":
    main()
