# GV-USB2 同時取得 GUI v8
# v2からの修正:
# - 「純正に戻す」は現在のドライバがlibusbKのときだけ実行する。
#   (v2は現在のINFを無条件に削除するため、純正のときに押すと
#    純正ドライバ自体を消してしまう)
# - libusbK用INFは、VID_04BB&PID_0532を含むものだけを選ぶ。
# - 状態表示にサービス名・提供元・版を出す(どちら側か分かるように)。
# - 録画は python -u で起動し、経過がすぐログに出るようにする。
# - 出力ファイルが既にあるときは上書き前に確認する。
# - 録画中はドライバ切り替えボタンを無効にする。
import glob
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
HWID = "VID_04BB&PID_0532"


def is_libusbk(service, provider):
    text = ((service or "") + " " + (provider or "")).lower()
    return "libusb" in text


def find_libusbk_inf(root):
    """root以下でGV-USB2用(hardware IDを含む)INFだけを返す。"""
    for path in sorted(glob.glob(os.path.join(root, "**", "*.inf"),
                                 recursive=True)):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        for enc in ("utf-16", "utf-8", "cp932"):
            try:
                if HWID in data.decode(enc, errors="ignore").upper():
                    return path
            except Exception:
                pass
    return None


def driver_info_ps():
    # 1行目: FriendlyName|Status|Service|Provider|Version|InfPath
    return (
        "$d = Get-PnpDevice -PresentOnly | Where-Object "
        "{$_.InstanceId -like 'USB\\VID_04BB&PID_0532*'} | "
        "Select-Object -First 1; "
        "if (-not $d) { 'NOTFOUND'; exit }; "
        "function P($k) { (Get-PnpDeviceProperty -InstanceId $d.InstanceId "
        "-KeyName $k -ErrorAction SilentlyContinue).Data }; "
        "@($d.FriendlyName, $d.Status, (P 'DEVPKEY_Device_Service'), "
        "(P 'DEVPKEY_Device_DriverProvider'), "
        "(P 'DEVPKEY_Device_DriverVersion'), "
        "(P 'DEVPKEY_Device_DriverInfPath')) -join '|' "
    )


def parse_driver_info(out):
    out = (out or "").strip()
    if not out or out == "NOTFOUND":
        return None
    parts = out.splitlines()[0].split("|")
    parts += [""] * (6 - len(parts))
    keys = ("name", "status", "service", "provider", "version", "inf")
    return dict(zip(keys, [p.strip() for p in parts[:6]]))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("GV-USB2 取得 (GUI v8)")
        self.geometry("560x420")
        self.proc = None
        self.driver = None  # parse_driver_info の結果

        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="録画秒数").grid(row=0, column=0, sticky="w")
        self.seconds = tk.StringVar(value="600")
        ttk.Entry(frm, textvariable=self.seconds, width=10).grid(
            row=0, column=1)
        ttk.Label(frm, text="出力名").grid(row=0, column=2, sticky="w")
        self.base = tk.StringVar(value="cap")
        ttk.Entry(frm, textvariable=self.base, width=14).grid(
            row=0, column=3)

        self.btn = ttk.Button(frm, text="録画開始", command=self.start)
        self.btn.grid(row=1, column=0, pady=8, sticky="ew")
        ttk.Button(frm, text="停止", command=self.stop).grid(
            row=1, column=1, pady=8, sticky="ew")
        ttk.Button(frm, text="フォルダを開く",
                   command=lambda: os.startfile(HERE)).grid(
                       row=1, column=2, columnspan=2, pady=8, sticky="ew")

        ttk.Separator(frm).grid(row=2, column=0, columnspan=4,
                                sticky="ew", pady=6)
        ttk.Label(frm, text="ドライバ").grid(row=3, column=0, sticky="w")
        self.driver_label = ttk.Label(frm, text="確認中…")
        self.driver_label.grid(row=3, column=1, columnspan=3, sticky="w")
        ttk.Button(frm, text="状態を確認", command=self.check_driver).grid(
            row=4, column=0, pady=4, sticky="ew")
        self.btn_libusbk = ttk.Button(frm, text="libusbKに切り替え",
                                      command=self.to_libusbk)
        self.btn_libusbk.grid(row=4, column=1, columnspan=2, pady=4,
                              sticky="ew")
        self.btn_vendor = ttk.Button(frm, text="純正に戻す",
                                     command=self.to_vendor)
        self.btn_vendor.grid(row=4, column=3, pady=4, sticky="ew")

        self.preview = tk.Label(frm, text="プレビュー")
        self.preview.grid(row=5, column=0, columnspan=4, pady=4)
        self.log = tk.Text(frm, height=8)
        self.log.grid(row=6, column=0, columnspan=4, sticky="nsew", pady=8)
        frm.rowconfigure(6, weight=1)
        self.after(500, self.update_preview)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.check_driver()

    def write(self, text):
        self.log.insert("end", text)
        self.log.see("end")

    # ---------- 録画 ----------
    def start(self):
        if self.proc and self.proc.poll() is None:
            messagebox.showinfo("録画中", "すでに録画中です")
            return
        try:
            seconds = float(self.seconds.get())
            if seconds <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("録画秒数", "秒数は正の数で入れてください")
            return
        base = self.base.get().strip()
        if not base or any(c in base for c in '\\/:*?"<>|'):
            messagebox.showerror("出力名", "出力名に使えない文字があります")
            return
        existing = [base + ext for ext in (".avi", ".wav", ".json")
                    if os.path.exists(os.path.join(HERE, base + ext))]
        if existing and not messagebox.askyesno(
                "上書き確認",
                "既にあるファイルを上書きします:\n" + "\n".join(existing)
                + "\n\n続けますか？"):
            return
        if self.driver and not is_libusbk(self.driver["service"],
                                          self.driver["provider"]):
            if not messagebox.askyesno(
                    "ドライバ確認",
                    "今はlibusbKではないようです"
                    f"({self.driver['provider']} / {self.driver['service']})。"
                    "\nこのままでは取得できない可能性が高いです。"
                    "\n続けますか？"):
                return
        cmd = [sys.executable, "-X", "utf8", "-u",
               os.path.join(HERE, "gvusb2_capture.py"),
               self.seconds.get().strip(), base]
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=HERE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace")
        except OSError as e:
            messagebox.showerror("起動失敗", str(e))
            return
        self.btn.config(state="disabled")
        self.btn_libusbk.config(state="disabled")
        self.btn_vendor.config(state="disabled")
        threading.Thread(target=self.pump, daemon=True).start()

    def update_preview(self):
        path = os.path.join(HERE, self.base.get().strip() + ".preview.ppm")
        if os.path.exists(path):
            try:
                img = tk.PhotoImage(file=path)
                self.preview.config(image=img, text="")
                self.preview.image = img
            except Exception:
                pass
        self.after(500, self.update_preview)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            open(os.path.join(HERE, self.base.get().strip() + ".stop"),
                 "w").close()
            self.write("停止の合図を送りました\n")

    def pump(self):
        for line in self.proc.stdout:
            self.after(0, self.write, line)
        self.after(0, self._recording_done)

    def _recording_done(self):
        self.btn.config(state="normal")
        self.btn_libusbk.config(state="normal")
        self.btn_vendor.config(state="normal")
        self.write("終了しました\n")

    def on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askokcancel(
                    "録画中",
                    "録画中です。GUIを閉じても録画自体は止まらず、"
                    "指定秒数まで続いてファイルは完成しますが、"
                    "経過表示は見えなくなります。\n閉じますか？"):
                return
        self.destroy()

    # ---------- ドライバ ----------
    def check_driver(self):
        def run():
            try:
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     driver_info_ps()],
                    capture_output=True, text=True, timeout=30).stdout
            except Exception as e:
                out = ""
                self.after(0, self.write, f"状態確認に失敗: {e}\n")
            info = parse_driver_info(out)
            self.after(0, self._show_driver, info)
        threading.Thread(target=run, daemon=True).start()

    def _show_driver(self, info):
        self.driver = info
        if info is None:
            self.driver_label.config(text="GV-USB2が見つかりません")
            return
        side = ("libusbK(取得用)" if is_libusbk(info["service"],
                                                info["provider"])
                else "libusbKではない")
        self.driver_label.config(
            text=f"{side} / {info['provider']} {info['version']} "
                 f"({info['service']}, {info['inf']}, {info['status']})")

    def elevate_script(self, script):
        """管理者権限のPowerShellでスクリプトを実行する(引用符回避のため
        一時ファイル経由)。"""
        import ctypes
        fd, path = tempfile.mkstemp(suffix=".ps1", prefix="gvusb2_")
        with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
            f.write(script + "\npause\n")
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "powershell",
            f'-NoProfile -ExecutionPolicy Bypass -File "{path}"',
            None, 1)
        # 切り替え完了の頃に状態を再確認する
        for delay in (10000, 20000, 35000):
            self.after(delay, self.check_driver)

    def to_libusbk(self):
        if self.driver and is_libusbk(self.driver["service"],
                                      self.driver["provider"]):
            self.write("既にlibusbKです。切り替えは不要です\n")
            return
        root = os.path.expandvars(r"%USERPROFILE%\usb_driver")
        inf = find_libusbk_inf(root)
        if not inf:
            self.write("GV-USB2用のlibusbKドライバ一式が"
                       f"{root} に見つかりません。"
                       "先にZadigで一度切り替えてください\n")
            self.open_zadig()
            return
        self.write("libusbKに切り替えます: " + inf + "\n")
        self.elevate_script(
            f"pnputil /add-driver '{inf}' /install\n"
            "pnputil /scan-devices\n"
            "Start-Sleep -Seconds 3\n"
            "$d2 = Get-PnpDevice -PresentOnly | Where-Object "
            "{$_.InstanceId -like 'USB\\VID_04BB&PID_0532*'} | "
            "Select-Object -First 1\n"
            "$svc2 = if ($d2) { (Get-PnpDeviceProperty "
            "-InstanceId $d2.InstanceId "
            "-KeyName 'DEVPKEY_Device_Service').Data } else { '' }\n"
            "Write-Host '切り替え後:' $d2.FriendlyName $d2.Status $svc2\n"
            "if ($svc2 -like '*libusb*') { "
            "Write-Host 'libusbKに切り替わりました' } "
            "else { Write-Host 'libusbKになっていません。"
            "Zadigで切り替えてください' }\n")

    def to_vendor(self):
        # 現在のドライバを必ず確認してから。libusbKでなければ何もしない。
        def run():
            try:
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     driver_info_ps()],
                    capture_output=True, text=True, timeout=30).stdout
            except Exception as e:
                self.after(0, self.write, f"状態確認に失敗: {e}\n")
                return
            info = parse_driver_info(out)
            self.after(0, self._show_driver, info)
            self.after(0, self._to_vendor_checked, info)
        threading.Thread(target=run, daemon=True).start()

    def _to_vendor_checked(self, info):
        if info is None:
            self.write("GV-USB2が見つからないので、何もしません\n")
            return
        if not is_libusbk(info["service"], info["provider"]):
            self.write(
                f"今はlibusbKではありません({info['provider']} / "
                f"{info['service']})。純正ドライバを消さないよう、"
                "何もしません\n")
            return
        if not info["inf"]:
            self.write("libusbKのINF名が取れないので、何もしません\n")
            return
        self.write(f"libusbK({info['inf']})を削除して純正に戻します\n")
        # 管理者側でも、削除直前にサービス名を再確認する
        script = (
            "$d = Get-PnpDevice -PresentOnly | Where-Object "
            "{$_.InstanceId -like 'USB\\VID_04BB&PID_0532*'} | "
            "Select-Object -First 1\n"
            "$svc = (Get-PnpDeviceProperty -InstanceId $d.InstanceId "
            "-KeyName 'DEVPKEY_Device_Service').Data\n"
            "if ($svc -notlike '*libusb*') { "
            "Write-Host \"libusbKではない($svc)ので中止します\"; exit }\n"
            f"pnputil /delete-driver '{info['inf']}' /uninstall /force\n"
            "pnputil /remove-device $d.InstanceId\n"
            "pnputil /scan-devices\n"
            "Start-Sleep -Seconds 3\n"
            "$d2 = Get-PnpDevice -PresentOnly | Where-Object "
            "{$_.InstanceId -like 'USB\\VID_04BB&PID_0532*'} | "
            "Select-Object -First 1\n"
            "$svc2 = if ($d2) { (Get-PnpDeviceProperty "
            "-InstanceId $d2.InstanceId "
            "-KeyName 'DEVPKEY_Device_Service').Data } else { '' }\n"
            "$prov2 = if ($d2) { (Get-PnpDeviceProperty "
            "-InstanceId $d2.InstanceId "
            "-KeyName 'DEVPKEY_Device_DriverProvider').Data } "
            "else { '' }\n"
            "Write-Host '切り替え後:' $d2.FriendlyName $d2.Status "
            "$svc2 $prov2\n"
            "if ((-not $d2) -or ($d2.Status -ne 'OK') -or "
            "($svc2 -like '*libusb*')) {\n"
            # INF単体では入れられない。SYSが同居する配布物フォルダだけ使う。
            # X64配下を優先する(X86側を先に拾わない)。
            f"  $inf = Get-ChildItem -Path '{HERE}' -Recurse "
            "-Filter 'GVUSB2.INF' -ErrorAction SilentlyContinue | "
            "Where-Object { Test-Path (Join-Path $_.DirectoryName "
            "'GVUSB2.X64.SYS') } | "
            "Sort-Object @{Expression={ $_.FullName -notmatch 'X64' }} | "
            "Select-Object -First 1\n"
            "  if ($inf) { Write-Host '純正ドライバを入れます:' "
            "$inf.FullName; "
            "pnputil /add-driver $inf.FullName /install; "
            "pnputil /scan-devices; Start-Sleep -Seconds 3; "
            "$d3 = Get-PnpDevice -PresentOnly | Where-Object "
            "{$_.InstanceId -like 'USB\\VID_04BB&PID_0532*'} | "
            "Select-Object -First 1; "
            "$svc3 = if ($d3) { (Get-PnpDeviceProperty "
            "-InstanceId $d3.InstanceId "
            "-KeyName 'DEVPKEY_Device_Service').Data } else { '' }; "
            "Write-Host '入れ直し後:' $d3.FriendlyName $d3.Status $svc3 }\n"
            "  else { Write-Host '純正ドライバ一式(GVUSB2.INFと"
            "GVUSB2.X64.SYSが同じフォルダにある配布物)が"
            "見つかりません。配布物から入れ直してください' }\n"
            "} else { Write-Host '純正ドライバに戻りました' }\n")
        self.elevate_script(script)

    def open_zadig(self):
        for name in os.listdir(HERE):
            if name.lower().startswith("zadig") and name.endswith(".exe"):
                os.startfile(os.path.join(HERE, name))
                self.write("Zadigを開きました。GV-USB2を選んでlibusbKに"
                           "Replaceしてください\n")
                return
        messagebox.showinfo("Zadig", "同じフォルダにzadig*.exeがありません")


if __name__ == "__main__":
    App().mainloop()
