# テープ工房のインストーラーを作る(GitHub Actions の Windows で動かします)
#   1) いま動いている Python(tkinter 入りの、ふつうの CPython)を、まるごと build\python に写す(要らないものは除く)
#   2) 写した Python に、アプリに要る部品(tkinterdnd2・Pillow・numpy)を入れる
#   3) アイコンを作る
#   4) Inno Setup でまとめる → build\out\avs-maker-setup.exe
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"          # Python の表示を UTF-8 に(日本語の表示で止まらないように)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$build = Join-Path $here "build"
if (Test-Path $build) { Remove-Item -Recurse -Force $build }
New-Item -ItemType Directory -Force (Join-Path $build "out") | Out-Null

# ---- 1) Python を写す
$source = & python -c "import sys; print(sys.base_prefix)"
$target = Join-Path $build "python"
Write-Host "Python: $source -> $target"
$pythonVersion = & python -c "import sys; print('%d.%d.%d' % sys.version_info[:3])"
Write-Host "同梱する Python の版: $pythonVersion"
# 除くもの: 名前だけのもの(__pycache__ など)は、どの深さにあっても除く。場所つきのものは、いちばん上のフォルダだけを除く
#   (Lib の中の同じ名前のフォルダは、残す)。
$top = @("Doc", "include", "libs", "Scripts", "Tools", "share") | ForEach-Object { Join-Path $source $_ }
robocopy $source $target /E /NFL /NDL /NJH /NJS /NP `
    /XD "__pycache__" "test" "tests" "idlelib" "turtledemo" "demos" @top `
    /XF "*.pdb" "*.pyc" "*.chm" "NEWS.txt" | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Python を写せませんでした(robocopy $LASTEXITCODE)" }
$global:LASTEXITCODE = 0
$python = Join-Path $target "python.exe"
if (-not (Test-Path (Join-Path $target "pythonw.exe"))) { throw "pythonw.exe が、ありません" }

# ---- 2) 部品を入れる(写した Python が、場所を変えても動くことの確かめも兼ねる)
& $python -m pip install --no-warn-script-location --disable-pip-version-check tkinterdnd2 pillow numpy
if ($LASTEXITCODE -ne 0) { throw "部品(tkinterdnd2・Pillow・numpy)を入れられませんでした" }
& $python -c "import tkinter, tkinterdnd2, ssl, ctypes, PIL, numpy; print('tkinter', tkinter.TkVersion, '/ Pillow', PIL.__version__, '/ numpy', numpy.__version__)"
if ($LASTEXITCODE -ne 0) { throw "写した Python で、tkinter を読みこめません" }
Get-ChildItem -Path $target -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
if (Test-Path (Join-Path $target "Scripts")) { Remove-Item -Recurse -Force (Join-Path $target "Scripts") }

# ---- 3) アイコン
& python -m pip install --disable-pip-version-check --quiet pillow numpy
& python (Join-Path $here "make_icon.py") (Join-Path $root "avs_maker.pyw") (Join-Path $build "avs_maker.ico")
if ($LASTEXITCODE -ne 0) { throw "アイコンを作れませんでした" }

# ---- 4) Inno Setup
$line = Select-String -Path (Join-Path $root "avs_maker.pyw") -Pattern '^APP_VERSION = "([^"]+)"' | Select-Object -First 1
if (-not $line) { throw "APP_VERSION が、見つかりません" }
$env:APP_VERSION = $line.Matches[0].Groups[1].Value
Write-Host "APP_VERSION: $env:APP_VERSION"
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    foreach ($candidate in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $candidate) { $iscc = $candidate; break }
    }
}
if (-not $iscc) {
    choco install innosetup -y --no-progress
    $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
}
Push-Location $here
try {
    & $iscc "avs-maker.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup が、失敗しました" }
} finally {
    Pop-Location
}
$setup = Join-Path $build "out\avs-maker-setup.exe"
$size = [math]::Round((Get-Item $setup).Length / 1MB, 1)
$hash = (Get-FileHash -Algorithm SHA256 $setup).Hash.ToLower()
Write-Host "できました: $setup ($size MB)"
Write-Host "SHA-256: $hash"
# Releases の説明に載せるための覚え書き(アプリの版・同梱の Python の版・照合用の値)
Set-Content -Encoding utf8 -Path (Join-Path $build "out\build-info.txt") -Value @("app=$env:APP_VERSION", "python=$pythonVersion", "sha256=$hash", "size_mb=$size")
