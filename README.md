# テープ工房(avs-maker)

VHS などのアナログ取り込み動画から AviSynth のスクリプト(.avs)を作り、そのまま ffmpeg(HEVC / NVENC)で mp4 にエンコードする Windows 用の GUI ツールです。ファイルは `avs_maker.pyw` 1つだけです。

**👉 [使い方・更新履歴のページ](https://tatata17.github.io/avs-maker/)**(ツールの「使い方」ボタンからも開けます)

- インターレース解除(KFMDeint)と、ブレンドされたアニメの 24p 化(QTGMC+SRestore)を、区間ごとに使い分けられる
- 明るさ(Levels)・色相/彩度(Tweak)・色ノイズ除去(CCD)・リサイズ・色空間変換(BT.601→BT.709)
- 補正前/補正後を並べた比較画像を、ワンクリックでコピー(チャットに貼って相談するとき用)
- 動画ごとに別々の設定を持てる。設定はファイル名ごとに自動で記録され、次に同じ動画を追加すると戻る
- プリセット、設定のコピー/貼り付け
- キャプチャー機器からの録画(音声は加工しません。録れた動画は、そのまま一覧に追加できます)
- 「更新を確認」ボタンで、最新版に自動で入れ替え

## 入れ方

### インストーラーで入れる(おすすめ)

**👉 [avs-maker-setup.exe をダウンロード](https://github.com/tatata17/avs-maker/releases/download/setup/avs-maker-setup.exe)**

1. `avs-maker-setup.exe` を実行して、画面に沿って進めます(管理者の権限は要りません。Python を別に入れる必要もありません)。「Windows によって PC が保護されました」と出たときは、「詳細情報」→「実行」を押します。
2. スタートメニューの「テープ工房」から起動します。

入る場所は `%LOCALAPPDATA%\Programs\avs-maker` で、設定ファイルもここにできます。入れたあとの更新は、アプリの中の「更新を確認」でできます。アンインストールは、Windows の「設定」→「アプリ」からできます(設定ファイルは残ります)。AviSynth と ffmpeg は、下の表のとおり自分で用意します。

インストーラーを使わずに、`avs_maker.pyw` 1つだけを置いて使うこともできます(下の「必要なもの」の Python などを自分で入れます)。

## 必要なもの

Python・Pillow・numpy・tkinterdnd2 は、インストーラーで入れたときは用意不要です。

| もの | 用途 | 入手先・備考 |
|---|---|---|
| Python 3(Windows 版) | ツールを動かす | [python.org](https://www.python.org/downloads/windows/)。インストーラーで **「Add python.exe to PATH」** と **「py launcher」** にチェック |
| Pillow・numpy | プレビュー・比較画像・カット編集 | `pip install pillow numpy` |
| tkinterdnd2(任意) | ドラッグ&ドロップ | `pip install tkinterdnd2`(なくても「ファイルを追加...」で使える) |
| AviSynth Neo | 通常の処理(KFMDeint・CUDA) | [nekopanda/AviSynthPlus](https://github.com/nekopanda/AviSynthPlus/releases) をインストール。KFMDeint は [AviSynthCUDAFilters](https://github.com/nekopanda/AviSynthCUDAFilters/releases) |
| AviSynth+ 3.7.5 の `avisynth.dll` | 24p 化(QTGMC+SRestore) | [AviSynth+ v3.7.5](https://github.com/AviSynth/AviSynthPlus/releases/tag/v3.7.5) の filesonly 版から取り出す。**インストールせず**、24p 用 ffmpeg と同じフォルダに置く |
| ffmpeg(2つ) | プレビュー・エンコード | **「full」版**を使います(avisynth に対応)。ダウンロードは1つで、同じものを通常用と 24p 用の2つのフォルダにコピーして使います |
| NVIDIA の GPU とドライバ | HEVC(NVENC)エンコードと、KFMDeint でのインターレース解除。無くても使えます(エンコードは「エンコーダー」で Intel・AMD・CPU を、インターレース解除は「QTGMC」を選ぶ) | [NVIDIA のドライバ](https://www.nvidia.com/ja-jp/drivers/)。新しい ffmpeg は 610 以降が必要 |

Pillow などが入っていなくてもツールは起動しますが、その機能だけ使えなくなります。

**ffmpeg の入れかた:** avs-maker は PATH を使いません。[gyan.dev の ffmpeg ビルド](https://www.gyan.dev/ffmpeg/builds/)から「release builds」の `ffmpeg-release-full.7z` をダウンロードして、7-Zip などで展開します。中の `bin` にある `ffmpeg.exe` と `ffprobe.exe` を、通常用と 24p 用の別々のフォルダへコピーし(例: `C:\ffmpeg\neo` と `C:\ffmpeg\avs375`)、ツールの画面で `ffmpeg.exe` の場所を選びます。24p 用のフォルダには `avisynth.dll` も置きます。くわしくは、[使い方のページ](https://tatata17.github.io/avs-maker/)の「はじめての準備」を見てください。

## 起動のしかた

1. スタートメニューの「テープ工房」から起動します(`avs_maker.pyw` だけを使うときは、好きなフォルダに置いて、ダブルクリックします。設定ファイルは同じフォルダに自動で作られます)
2. はじめてのときは、「エンコード」のタブを開きます
3. ④ の ffmpeg の欄が正しいか確認し、違えば「選ぶ...」で選び直します
4. ① に動画(またはフォルダ)をドラッグ&ドロップして、② で設定し、「avsを作成してエンコード」を押します

画面の説明、カット編集と 24p 化、補正の決め方は、[使い方のページ](https://tatata17.github.io/avs-maker/)にあります。

## 更新のしかた

窓の右上(タブの並びの右)の「**更新を確認**」を押します(横に今の版番号が表示されています)。起動したときにも新しい版があるかを自動で調べ、あればボタンの横に知らせます(押すまで更新はしません)。新しい版があれば、変更内容が表示され、「はい」でダウンロードして入れ替えます。前の版は `avs_maker_old.pyw` として残るので、不具合が出たらそれを起動すれば戻せます。設定と、動画ごとの設定・プリセットは消えません。GitHub への反映直後は、数分ほど古い版が案内されることがあります。

同じ並びの一覧から、見た目(色)を選べます(ライト(青)・ライト(緑)・ダーク・色覚にやさしい・これまでの見た目)。録画やエンコードの中身には関係しません。

## 困ったとき

| 症状・メッセージ | 原因と対処 |
|---|---|
| `This Avisynth does not support memory type 2 (CUDA)` | Neo 用の avs を 3.7.5 で開いている。通常用 ffmpeg のフォルダに 3.7.5 の `avisynth.dll` を置かない |
| `Driver does not support the required nvenc API version` | NVIDIA ドライバが古い。610 以降(Studio ドライバ推奨)に更新 |
| 「このffmpegは -tune uhq に対応していません」 | 古い ffmpeg。「はい」で `-tune hq` で続けられる(差はごくわずか)。新しい ffmpeg を選べば出なくなる |
| 日本語のパスで avs が開けない | avs は日本語環境の文字コード(cp932)で保存します。「♡」「é」やハングルなど、扱えない文字がファイルやフォルダの名前にあると、作る前にお知らせが出ます。その文字を使わない名前に変えてください |

ffmpeg のエラーで失敗したときは、mp4 と同じ場所に `〇〇_ffmpeg.log` が保存されます。ほかの症状は、[使い方のページ](https://tatata17.github.io/avs-maker/)の「困ったとき」を見てください。

## 更新履歴

[使い方のページ](https://tatata17.github.io/avs-maker/)の「更新履歴」を見てください(内容は [changelog.json](changelog.json) です)。

## 開発者向け

[docs/DEVELOPING.md](docs/DEVELOPING.md) を参照してください。
