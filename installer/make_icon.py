# -*- coding: utf-8 -*-
"""アプリ本体がアイコンを描く関数(make_app_icon)を使って、インストーラーとショートカット用の .ico を作る(Pillow が要ります)"""
import importlib.machinery
import importlib.util
import sys


def main(source, target):
    loader = importlib.machinery.SourceFileLoader("avs_maker_app", source)
    spec = importlib.util.spec_from_loader("avs_maker_app", loader)
    app = importlib.util.module_from_spec(spec)
    loader.exec_module(app)                      # 窓は開かない(main() は呼ばれない)
    image = app.make_app_icon(256).convert("RGBA")
    sizes = [(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    image.save(target, format="ICO", sizes=sizes, bitmap_format="bmp")
    print(f"{target}: {image.size} から作りました")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
