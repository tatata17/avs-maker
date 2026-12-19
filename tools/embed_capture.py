#!/usr/bin/env python3
"""取得プログラム(gvusb2 フォルダ)を、本体(avs_maker.pyw)の中に入れ直す。

  python tools/embed_capture.py

gvusb2 フォルダの gvusb2_capture.py・gvusb2_serve.py・gvusb2_gui.pyw を読み、本体の
  CAPTURE_FILES  名前: (版の番号, 改行を LF にそろえた中身の SHA-256)
  CAPTURE_BLOB   名前: 中身を zlib で縮めて base64 にした文字
の 2つを書きかえる。中身には手を加えない(改行を LF にそろえるだけ)。
gvusb2 フォルダのファイルを入れ替えたら、公開(tools/release.py)の前に、これを実行する。
"""
import base64
import hashlib
import re
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMES = ("gvusb2_capture.py", "gvusb2_serve.py", "gvusb2_gui.pyw")


def load(name):
    body = (ROOT / "gvusb2" / name).read_bytes().replace(b"\r\n", b"\n")
    m = re.search(rb"\bv(\d+)\b", body[:400])
    if not m:
        sys.exit(f"gvusb2/{name}: 頭の説明に、版の番号(v23 のような形)が見つかりません(何も変えていません)")
    return int(m.group(1)), body


def blocks():
    files, blob = "CAPTURE_FILES = {\n", "CAPTURE_BLOB = {\n"
    for name in NAMES:
        ver, body = load(name)
        files += f'    "{name}": ({ver}, "{hashlib.sha256(body).hexdigest()}"),\n'
        text = base64.b64encode(zlib.compress(body, 9)).decode("ascii")
        blob += f'    "{name}": (\n' + "".join(f'        "{text[i:i + 100]}"\n' for i in range(0, len(text), 100)) + "    ),\n"
    return files + "}\n", blob + "}\n"


def main():
    path = ROOT / "avs_maker.pyw"
    src = path.read_text(encoding="utf-8")
    files, blob = blocks()
    out, n1 = re.subn(r"^CAPTURE_FILES = \{\n.*?^\}\n", lambda m: files, src, count=1, flags=re.M | re.S)
    out, n2 = re.subn(r"^CAPTURE_BLOB = \{\n.*?^\}\n", lambda m: blob, out, count=1, flags=re.M | re.S)
    if n1 != 1 or n2 != 1:
        sys.exit("avs_maker.pyw: CAPTURE_FILES か CAPTURE_BLOB が見つかりません(何も変えていません)")
    if out != src:
        path.write_text(out, encoding="utf-8", newline="\n")
        print("avs_maker.pyw の中の取得プログラムを、入れ直しました")
    else:
        print("avs_maker.pyw の中の取得プログラムは、もう gvusb2 フォルダと同じです")


if __name__ == "__main__":
    main()
