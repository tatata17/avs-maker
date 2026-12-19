# できたインストーラーを、実際に入れて確かめる(GitHub Actions の Windows で動かします)
#   入る / 同梱の Python で tkinter と部品が動く / アプリが起動する / 取得プログラムを書き出せる /
#   新しい版が入っていれば上書きしない / アンインストールで消える(設定は残る)
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"          # Python の表示を UTF-8 に(日本語の表示で止まらないように)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$setup = Join-Path $here "build\out\avs-maker-setup.exe"
$dir = Join-Path $env:RUNNER_TEMP "avs-install"
$name = "テープ工房"

function Install($extra) {
    $log = Join-Path $env:RUNNER_TEMP "setup.log"
    $arguments = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=desktopicon", "/DIR=`"$dir`"", "/LOG=`"$log`"")
    if ($extra) { $arguments += $extra }
    $process = Start-Process -FilePath $setup -ArgumentList $arguments -Wait -PassThru
    Get-Content $log | Select-String "Python" | ForEach-Object { Write-Host "  $($_.Line)" }
    if ($process.ExitCode -ne 0) { throw "インストーラーが、失敗しました($($process.ExitCode))" }
}
function Check($condition, $what) {
    if (-not $condition) { throw "確かめに失敗: $what" }
    Write-Host "OK: $what"
}
function Launch($exe) {
    $process = Start-Process -FilePath $exe -ArgumentList "`"$app`"" -WorkingDirectory $dir -PassThru
    Start-Sleep -Seconds 15
    $alive = -not $process.HasExited
    if ($alive) { Stop-Process -Id $process.Id -Force }
    Start-Sleep -Seconds 2
    return $alive
}

Install
$python = Join-Path $dir "python\python.exe"
$pythonw = Join-Path $dir "python\pythonw.exe"
$app = Join-Path $dir "avs_maker.pyw"
Check (Test-Path $pythonw) "pythonw.exe が入った"
Check (Test-Path $app) "avs_maker.pyw が入った"
Check (Test-Path (Join-Path $dir "avs_maker.ico")) "アイコンが入った"
$startMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "$name.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "$name.lnk"
Check (Test-Path -LiteralPath $startMenu) "スタートメニューにショートカットができた"
Check (Test-Path -LiteralPath $desktop) "デスクトップにショートカットができた"
# ショートカットの中身を読む(WScript.Shell は、日本語の名前の .lnk をうまく開けないので、英字の名前に写してから読む)
$copy = Join-Path $env:RUNNER_TEMP "check.lnk"
Copy-Item -LiteralPath $startMenu -Destination $copy -Force
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($copy)
Write-Host "ショートカット: $($link.TargetPath) $($link.Arguments) / 作業フォルダ $($link.WorkingDirectory) / アイコン $($link.IconLocation)"
Check ((Resolve-Path $link.TargetPath).Path -eq (Resolve-Path $pythonw).Path) "ショートカットが、同梱の pythonw.exe を指している"
Check ($link.Arguments -like "*avs_maker.pyw*") "ショートカットが、アプリ本体を渡している"

& $python -c "import tkinter, tkinterdnd2, PIL, numpy; root = tkinter.Tk(); root.update(); root.destroy(); print('tkinter ok / Pillow', PIL.__version__, '/ numpy', numpy.__version__)"
Check ($LASTEXITCODE -eq 0) "同梱の Python で、tkinter の窓を作れて、部品(tkinterdnd2・Pillow・numpy)を読みこめる"
# アプリ本体を読みこめること(窓は開かない)と、本体に入っている取得プログラムを書き出せること
$probe = Join-Path $env:RUNNER_TEMP "probe.py"
Set-Content -Encoding utf8 -Path $probe -Value @'
import importlib.machinery, importlib.util, os, sys
loader = importlib.machinery.SourceFileLoader("app", sys.argv[1])
app = importlib.util.module_from_spec(importlib.util.spec_from_loader("app", loader))
loader.exec_module(app)
assert app.HAS_IMG and app.HAS_PREVIEW, "Pillow か numpy を読みこめていません"
script = app.capture_install(sys.argv[2])
names = sorted(os.listdir(sys.argv[2]))
assert names == ["gvusb2_capture.py", "gvusb2_gui.pyw", "gvusb2_serve.py"], names
print("app", app.APP_VERSION, "/ DnD", app.HAS_DND, "/", os.path.basename(script), names)
'@
& $python $probe $app (Join-Path $env:RUNNER_TEMP "capture-check")
Check ($LASTEXITCODE -eq 0) "同梱の Python で、アプリ本体を読みこめて、取得プログラムを書き出せる"

Check (Launch $pythonw) "アプリが起動して、15秒たっても動いている"

# アプリの中で新しい版に更新したあとで、古いインストーラーを使っても、古い版に戻らないこと
$text = [IO.File]::ReadAllText($app, [Text.UTF8Encoding]::new($false))
$text = [regex]::Replace($text, '(?m)^APP_VERSION = "[^"]+"', 'APP_VERSION = "99.0.0"')
[IO.File]::WriteAllText($app, $text, [Text.UTF8Encoding]::new($false))
Install
Check ((Select-String -Path $app -Pattern '^APP_VERSION = "99\.0\.0"' -Quiet)) "新しい版が入っていれば、上書きしない"
# 逆に、古い版が入っていれば、上書きすること
$text = [regex]::Replace($text, '(?m)^APP_VERSION = "[^"]+"', 'APP_VERSION = "0.0.1"')
[IO.File]::WriteAllText($app, $text, [Text.UTF8Encoding]::new($false))
Install
Check (-not (Select-String -Path $app -Pattern '^APP_VERSION = "0\.0\.1"' -Quiet)) "古い版が入っていれば、上書きする"

# 「この PC の Python を使う」で入れなおす: 同梱の Python は入らず、ショートカットが、その Python を指すこと
$own = (& python -c "import sys; print(sys.base_prefix)").Trim()
Install "/PYTHONEXE=`"$own\python.exe`""
Check (-not (Test-Path (Join-Path $dir "python"))) "この PC の Python を使うときは、同梱の Python を入れない(前のものも片づける)"
Copy-Item -LiteralPath $startMenu -Destination $copy -Force
$link = $shell.CreateShortcut($copy)
Write-Host "ショートカット: $($link.TargetPath) $($link.Arguments)"
Check ((Resolve-Path $link.TargetPath).Path -eq (Resolve-Path (Join-Path $own "pythonw.exe")).Path) "ショートカットが、この PC の pythonw.exe を指している"
& (Join-Path $own "python.exe") -c "import tkinterdnd2, PIL, numpy; print('parts ok')"
Check ($LASTEXITCODE -eq 0) "この PC の Python に、アプリに要る部品が入った"
Check (Launch (Join-Path $own "pythonw.exe")) "この PC の Python で、アプリが起動して、15秒たっても動いている"
# 何も指定しないで入れなおすと、前の選択(この PC の Python)のまま
Install
Check (-not (Test-Path (Join-Path $dir "python"))) "入れなおしても、前に選んだ Python のまま"
# 同梱に戻せる
Install "/PYTHONEXE=bundled"
Check (Test-Path $pythonw) "同梱の Python に戻せる"
Copy-Item -LiteralPath $startMenu -Destination $copy -Force
$link = $shell.CreateShortcut($copy)
Check ((Resolve-Path $link.TargetPath).Path -eq (Resolve-Path $pythonw).Path) "同梱に戻すと、ショートカットも同梱の pythonw.exe を指す"

# アンインストール(設定は残す)
Set-Content -Path (Join-Path $dir "avs_maker_old.pyw") -Value "old"
Set-Content -Path (Join-Path $dir "avs_maker_settings.json") -Value "{}"
$uninstaller = Join-Path $dir "unins000.exe"
Check (Test-Path $uninstaller) "アンインストーラーがある"
Start-Process -FilePath $uninstaller -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait
Start-Sleep -Seconds 5
Check (-not (Test-Path (Join-Path $dir "python"))) "アンインストールで、Python が消えた"
Check (-not (Test-Path $app)) "アンインストールで、アプリ本体が消えた"
Check (-not (Test-Path (Join-Path $dir "avs_maker_old.pyw"))) "アンインストールで、前の版の控えが消えた"
Check (-not (Test-Path -LiteralPath $startMenu)) "アンインストールで、スタートメニューのショートカットが消えた"
Check (-not (Test-Path -LiteralPath $desktop)) "アンインストールで、デスクトップのショートカットが消えた"
Check (Test-Path (Join-Path $dir "avs_maker_settings.json")) "アンインストールしても、設定ファイルは残る"
Write-Host "すべて確かめました"
