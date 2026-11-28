# 使い方ページ(docs/index.html)のルール

m2ts-encoder / avs-maker / syncdub の3つの使い方ページは、同じデザイン・同じ書き方でそろえています。
どれか1つを更新するときは、他の2つと食い違わないようにしてください。

- デザイン(`<style>` の「共通デザイン」部分)と共通スクリプトは、3ページで同一の内容。変えるときは3つとも変える。
- 章の名前は共通: 「必要なもの(と〜)」「更新のしかた」「困ったとき」「ファイルの場所」「更新履歴」。章番号は2桁(01, 02…)で、目次は見出しと同じ番号・名前にする。
- 注意書きは `.note`(ヒント・補足)と `.warn`(注意)。見出しは `<b class="lb">` 。表は `.table-wrap` で包む。
- 更新履歴は日付ごとにまとめ、最新の日だけ開いて、古い日は折りたたむ。ユーザーの役に立つ項目だけ載せる。
- ffmpeg は「full」版。入れかた(PATH の説明を含む)は3ページで同じ文章にし、ツールごとの違いだけ書き分ける。
- 公開ページ・README・更新履歴に、録画した番組名や放送局・サービス名を書かない。例は架空のものを使う。
- 文末は「です・ます」。括弧は半角 ( )、「ドラッグ&ドロップ」の表記をそろえる。

# 公開のしかた

- `avs_maker.pyw` の `APP_VERSION` を上げてから `python tools/release.py "更新内容" ["2つめ" …]` を実行する。`version.json` と `changelog.json` は手で書かない(同じ notes が2か所に入るので、必ずスクリプトで書く)。
- `version.json` の `sha256` は、改行を LF にそろえた本体の SHA-256。アプリは更新のときに同じ計算で照合する。本体を変えたら、必ず `release.py` を実行し直す(同じ版のまま中身だけ変えると止まる)。
- 更新のしくみ(最新コミットを調べ、同じコミットから `version.json` と本体を取る)は変えない。

# 色の処理の順番と ffmpeg のコマンド(変えるときは必ず確認)

映像の色は、次の順番で処理している。この順番と、どこで変換するかは変えない。

1. avs の中: 読み込み → インターレース解除(KFMDeint か QTGMC) → `Levels` → `Tweak` → `Spline36Resize` → 色空間変換 → CCD
2. 色空間変換(「色空間変換」がオンのとき)は avs の中だけで行う。`ConvertBits(16)` → RGB(matrix="Rec601") → YUV 4:2:0(matrix="Rec709") → `ConvertBits(8)`。Neo は `ConvertToRGB48` / `ConvertToYV12`、3.7.5 は `ConvertToPlanarRGB` / `ConvertToYUV420`
   - 色かぶり補正(v1.6.0 から)は、この 16bit の RGB の所に `RGBAdjust(r=, g=, b=)` を1行足す(倍率だけ。足し算の `rb` などは 16bit だと単位が変わるので使わない)。「色空間変換」がオフのときは、色かぶり補正があるときだけ同じ往復を足し、matrix="Rec601" のまま戻す(インターレースのままなら `interlaced=true` を付ける)
   - 倍率は `cast_gains()` で作り、小数4桁に丸めた同じ値を avs とプレビューの両方で使う。灰色の明るさ(BT.601 の輝度)が変わらないようにそろえてある
   - 色かぶり補正が「なし」(チェックなし、または両方 0)のときは、avs は v1.5.2 と1文字も変わらない
3. CCD は 8bit の RGB32 を往復する(オンなら matrix="Rec709"、オフなら "Rec601")
4. ffmpeg は色を変換しない。BT.709 の印(タグ)を付けるだけ

ffmpeg のコマンド(`build_ffmpeg_cmd`):

```
ffmpeg -hide_banner -y -nostdin -loglevel error -progress pipe:1 -nostats -i x.avs
  -vf setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv     ← 「色空間変換」がオンのときだけ
  -c:v hevc_nvenc -preset p7 -tune uhq -rc vbr -cq 20 -b:v 0 -spatial-aq 1 -temporal-aq 1
  -pix_fmt p010le -profile:v main10 -tag:v hvc1 -aspect 15:11
  -colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv
  -c:a flac -compression_level 8 out.mp4
```

- `-vf setparams=…` を外さないこと。avs から来る映像には色空間の印がなく、新しい ffmpeg(2026-11 のビルドで確認。6.1.1 では起きない)は、印のない入力を BT.601 とみなして、出力の `-colorspace bt709` に合わせて自分で変換する。avs でも変換しているので、色が2回変換される(v1.5.1 までの不具合。v1.5.2 で修正)。
- `setparams` は中身を変えず、印だけを付ける。古い ffmpeg では、付けても出力は1バイトも変わらない(6.1.1 で確認)。
- 「色空間変換」がオフのときは、v1.5.1 までと同じコマンドのままにしてある(動きを変えないという方針)。このときは ffmpeg の版によって結果が違う: 古い ffmpeg は BT.601 の中身に BT.709 の印を付けるだけ、新しい ffmpeg は自分で BT.709 に変換する(8bit のまま)。
- プレビューの計算(`simulate` / `simulate_stages` / `apply_yuv`)は Levels・Tweak・色かぶり補正を再現する。色かぶり補正は、RGB を 0〜255 に切り捨ててから倍率を掛ける(avs と同じ順番)。Levels は色(U・V)も (出力幅 ÷ 入力幅) 倍にする。AviSynth+ 3.7.5 を実際に動かして照合済み。

# まだ実機(Windows・Neo・NVENC)で確かめていないこと

実機で確かめたら、この一覧から消す。

- 色かぶり補正 × 「色空間変換」オフ(RGB を往復して BT.601 に戻す形)。計算は Linux の AviSynth+ 3.7.5 で照合済み。Neo では未実行
- 色かぶり補正 × 24p 化(AviSynth+ 3.7.5 側の `ConvertToPlanarRGB` / `ConvertToYUV420`)。計算は同じ 3.7.5 で照合済み。実際のエンコードでは未確認
- 色かぶり補正 × インターレース解除なし(`interlaced=true` を付けた往復)
- 実機で確認済み(2026-11-28): 色かぶり補正 × 「色空間変換」オン × KFMDeint(Neo)× NVENC。指定した値・RGB の倍率・プレビューとの一致を mp4 で確認

# 初期値について

- `DEFAULTS` は「設定ファイルがないときの値」。変えても、保存済みの設定(`avs_maker_settings.json`)・動画ごとの記録・プリセットは書きかえない。
- v1.6.1 で、色相の初期値を -16 → 0、「入力 白」の初期値を 220 → 235 に直した(どちらも「何も変えない」値)。v1.6.0 までの初期値のまま保存した人の設定欄には、-16 と 220 が残る(意図どおり。勝手に直さない)。
