# 開発メモ

## ファイルの役割
| ファイル | 内容 |
|---|---|
| `avs_maker.pyw` | ツール本体。`APP_VERSION` が版番号 |
| `version.json` | 最新の版番号・変更内容と、本体の SHA-256(更新ボタンが読みに来る。ダウンロードした本体が壊れていないかの照合にも使う) |
| `changelog.json` | 更新履歴(すべての版の変更内容。使い方のページの「更新履歴」に表示) |
| `README.md` | 説明 |
| `docs/index.html` | 使い方のページ(GitHub Pages で公開) |
| `docs/sitemap.xml` | 検索エンジン向けのサイトマップ |
| `tools/release.py` | 公開用。`version.json` と `changelog.json` をまとめて書く |

## 公開の手順
1. `avs_maker.pyw` を直し、`APP_VERSION` を上げる
2. 起動して確かめる
3. 次を実行する。`version.json` と `changelog.json` は手で書かない

```
python tools/release.py "更新内容のひとこと"
python tools/release.py "1つめの内容" "2つめの内容"
```

- `version.json`(版番号・日付・SHA-256・変更内容)と `changelog.json`(いちばん上にその版を追加)を、同じ内容で一度に書きます。
- 構文エラーがある・版番号が上がっていない・本体が小さすぎるときは、何も書かずに止まります。
- 本体を変えたら、必ず `release.py` を実行し直します(同じ版のまま中身だけ変えると、更新が止まります)。

4. commit して `main` に push する

## SHA-256 について
- `version.json` の `sha256` は、改行を LF にそろえた本体の SHA-256 です。アプリは更新のときに、同じ計算で照合します。
- 更新のしくみ(最新コミットを調べ、同じコミットから `version.json` と本体を取る)は変えないでください。

## 使い方ページ
m2ts-encoder / avs-maker / syncdub の3つの使い方ページは、同じデザイン・同じ書き方でそろえています。どれか1つを変えるときは、他の2つと食い違わないようにしてください。
