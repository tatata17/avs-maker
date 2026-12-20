#!/usr/bin/env python3
"""GV-USB2 映像+音声 同時取得（libusbK 本来API）v25

前提: Zadig で libusbK に差し替え済み。
使い方: python gvusb2_capture.py [秒数] [出力の頭] [INFORM値(10進)] [--vstart 2|3]
  --vstart 3 … 取り込みの位置を 1 行下へ（上の黒い行のかわりに、下の絵を 1 行多く取る）。
               付けなければ 2（今までどおり）。2 と 3 のほかは使えない（4 から先は絵が崩れる）。
出力: <頭>.avi（720x480 YUYV を Ut Video で書いた映像のみ）
      <頭>.wav（48kHz 16bit 2ch、無加工）
      <頭>.json（フレーム/音声の時刻記録）
      <頭>.ffmpeg.log（ffmpeg の知らせ）
      出力の頭が null のときは映像を書かずに測るだけ。
転送は提出順にだけ処理する（順番の入れかわり防止）。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import subprocess
import sys
import threading
import time
import wave

lib = ctypes.WinDLL("libusbK", use_last_error=True)
VID, PID = 0x04BB, 0x0532
ERROR_IO_PENDING = 997
FULL = "--full" in sys.argv
W, H = (720, 484) if FULL else (720, 480)


def log(*args):
    # --serve では標準出力は READY/ERROR 専用なので、知らせは標準エラーへ
    print(*args, file=sys.stderr if "--serve" in sys.argv else sys.stdout)


def inform_value(argv):
    if "--input" in argv:
        return int(argv[argv.index("--input") + 1], 0)
    if "--serve" in argv:
        return 0x14
    return int(argv[3]) if len(argv) > 3 and not argv[3].startswith("--") else 0x14


def vstart_value(argv):
    """STK1150 が切り出す最初の行（フィールドごと）。2 ＝ 今までどおり ／ 3 ＝ 1 行下。
    TW9910 は 244 行を出していて、そのうち 240 行を取る。実機で確かめたのは 2 と 3 だけ"""
    if "--vstart" in argv:
        i = argv.index("--vstart")
        if i + 1 < len(argv) and argv[i + 1] == "3":
            return 3
    return 2


def check(ok, what):
    if not ok:
        raise OSError(ctypes.get_last_error(), what)


class WINUSB_SETUP_PACKET(ctypes.Structure):
    _fields_ = [("RequestType", wt.BYTE), ("Request", wt.BYTE),
                ("Value", wt.WORD), ("Index", wt.WORD),
                ("Length", wt.WORD)]


def control(handle, request_type, request, value, index, data=None):
    pkt = WINUSB_SETUP_PACKET(request_type, request, value, index,
                              len(data) if data else 0)
    transferred = wt.UINT(0)
    buf = ((ctypes.c_ubyte * len(data)).from_buffer_copy(data)
           if data else None)
    check(lib.UsbK_ControlTransfer(
        handle, pkt, buf, len(data) if data else 0,
        ctypes.byref(transferred), None),
        f"ControlTransfer idx={index:#x}")
    return bytes(bytearray(buf[:transferred.value])) if data else b""


def read_reg(handle, reg):
    return control(handle, 0xC0, 0x00, 0, reg, b"\x00")[0]


def write_reg(handle, reg, value):
    control(handle, 0x40, 0x01, value, reg)


def set_reg_mask(handle, reg, mask, value):
    write_reg(handle, reg, (read_reg(handle, reg) & ~mask) | value)


class IsoStream:
    """等時転送の輪。完了は提出順にだけ取り出す。"""

    def __init__(self, handle, ep, packet, num_packets, num_transfers):
        self.handle = handle
        self.ep = ep
        self.packet = packet
        self.num_packets = num_packets
        self.pool = ctypes.c_void_p()
        check(lib.OvlK_Init(ctypes.byref(self.pool), handle,
                            num_transfers, 0), "OvlK_Init")
        self.xfers = []
        for _ in range(num_transfers):
            x = {}
            x["buf"] = (ctypes.c_ubyte * (packet * num_packets))()
            x["ctx"] = ctypes.c_void_p()
            check(lib.IsochK_Init(ctypes.byref(x["ctx"]), handle, ep,
                                  num_packets, x["buf"],
                                  packet * num_packets), "IsochK_Init")
            lib.IsochK_SetPacketOffsets(x["ctx"], packet)
            x["ov"] = ctypes.c_void_p()
            check(lib.OvlK_Acquire(ctypes.byref(x["ov"]), self.pool),
                  "OvlK_Acquire")
            self.xfers.append(x)
        self.head = 0
        self.errors = 0

    def submit(self, x):
        ok = lib.UsbK_IsochReadPipe(
            x["ctx"], self.packet * self.num_packets, None,
            self.num_packets, x["ov"])
        if not ok and ctypes.get_last_error() != ERROR_IO_PENDING:
            raise OSError(ctypes.get_last_error(), "UsbK_IsochReadPipe")

    def start(self):
        for x in self.xfers:
            self.submit(x)

    def poll_oldest(self):
        """いちばん古い転送が終わっていればパケット列を返す。"""
        x = self.xfers[self.head]
        transferred = wt.UINT(0)
        ok = lib.UsbK_GetOverlappedResult(
            self.handle, x["ov"], ctypes.byref(transferred), False)
        if not ok and ctypes.get_last_error() in (996, 997):
            return None
        packets = []
        if not ok:
            self.errors += 1
        else:
            for i in range(self.num_packets):
                off, ln, st = wt.UINT(0), wt.UINT(0), wt.UINT(0)
                if not lib.IsochK_GetPacket(
                        x["ctx"], i, ctypes.byref(off),
                        ctypes.byref(ln), ctypes.byref(st)):
                    break
                packets.append((ctypes.string_at(
                    ctypes.addressof(x["buf"]) + off.value,
                    ln.value), st.value))
        self.submit(x)
        self.head = (self.head + 1) % len(self.xfers)
        return packets


def init_video(handle):
    set_reg_mask(handle, 0x0002, 0x08, 0x08)
    set_reg_mask(handle, 0x0000, 0x08, 0x08)
    reg0 = read_reg(handle, 0x0000)
    write_reg(handle, 0x0000, reg0 & 0xF7)
    time.sleep(0.02)
    write_reg(handle, 0x0000, (reg0 & 0xF7) | 0x08)
    time.sleep(0.02)
    for reg, val in [(0x000D, 0x00), (0x000F, 0x00), (0x0018, 0x10),
                     (0x001B, 0x0E), (0x001C, 0x46), (0x001A, 0x14),
                     (0x0019, 0x00), (0x0300, 0x12), (0x0350, 0x41),
                     (0x0351, 0x00), (0x0352, 0x00), (0x0353, 0x00),
                     (0x0300, 0x80), (0x0018, 0x10), (0x0103, 0x00),
                     (0x0100, 0x33), (0x0202, 0x08)]:
        write_reg(handle, reg, val)

    def i2c_write(reg, val):
        write_reg(handle, 0x0203, 0x44 << 1)
        write_reg(handle, 0x0204, reg)
        write_reg(handle, 0x0205, val)
        write_reg(handle, 0x0200, 0x05)
        for _ in range(100):
            if read_reg(handle, 0x0201) & 0x04:
                return True
        return False

    def i2c_read(reg):
        write_reg(handle, 0x0203, (0x44 << 1) | 1)
        write_reg(handle, 0x0208, reg)
        write_reg(handle, 0x0200, 0x60)
        for _ in range(100):
            if read_reg(handle, 0x0201) & 0x01:
                return read_reg(handle, 0x0209)
        return None

    write_reg(handle, 0x0202, 0x08)
    write_reg(handle, 0x02FF, 0x00)
    for reg, val in [(0x06, 0x00), (0x03, 0xA2), (0x05, 0x01),
                     (0x19, 0xDE), (0x1A, 0x0F), (0x1B, 0x00),
                     (0x6E, 0x28), (0x06, 0x80)]:
        i2c_write(reg, val)
    i2c_write(0x1C, 0x00)          # NTSC(M) 固定
    time.sleep(0.5)
    reg02 = i2c_read(0x02) or 0
    inp = inform_value(sys.argv)
    i2c_write(0x02, (reg02 & 0xC3) | inp)
    log(f"入力 INFORM: {inp:#x}")
    reg07 = i2c_read(0x07) or 0
    i2c_write(0x07, reg07 & 0x0F)
    i2c_write(0x08, 0x13)
    i2c_write(0x09, 0xF4)
    i2c_write(0x0A, 0x12)
    i2c_write(0x0B, 0xD2)
    reg03 = i2c_read(0x03) or 0
    i2c_write(0x03, reg03 & ~0x07)           # 出力有効
    reg06 = i2c_read(0x06) or 0
    i2c_write(0x06, reg06 & ~0x0E)           # 電源投入
    reg1a = i2c_read(0x1A)
    if reg1a is not None:
        i2c_write(0x1A, reg1a & ~0x40)
    st = None
    for _ in range(20):
        st = i2c_read(0x01)
        if st is not None and st & 0x20:
            break
        time.sleep(0.25)
    log(f"TW9910 STATUS1: {st}")
    set_reg_mask(handle, 0x05F0, 0x08, 0x08)
    vstart = 1 if FULL else vstart_value(sys.argv)
    for reg, val in [(0x0110, 0x01 if FULL else 0x03), (0x0111, 0x00), (0x0112, vstart),
                     (0x0113, 0x00), (0x0114, 0xA1 if FULL else 0xA3), (0x0115, 0x05),
                     (0x0116, vstart + (242 if FULL else 240)), (0x0117, 0x00)]:
        write_reg(handle, reg, val)
    log(f"取り込みの位置: {vstart} 行目から 240 行"
        + ("（1 行下）" if vstart == 3 else ""))
    write_reg(handle, 0x0100, 0xB3)
    write_reg(handle, 0x0103, 0x00)
    log("映像初期化完了")


def init_audio(handle):
    set_reg_mask(handle, 0x0002, 0x30, 0x30)
    set_reg_mask(handle, 0x0000, 0x30, 0x10)
    write_reg(handle, 0x0500, 0x00)
    write_reg(handle, 0x050C, 0x01)
    log("音声初期化完了")


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 10
    base = sys.argv[2] if len(sys.argv) > 2 else "cap"

    lst = ctypes.c_void_p()
    check(lib.LstK_Init(ctypes.byref(lst), 0), "LstK_Init")
    dev_info = ctypes.c_void_p()
    if not lib.LstK_FindByVidPid(lst, VID, PID, ctypes.byref(dev_info)):
        print("GV-USB2 が見つかりません")
        return
    print("GV-USB2 発見 (capture v25)")
    handle = ctypes.c_void_p()
    check(lib.UsbK_Init(ctypes.byref(handle), dev_info), "UsbK_Init")

    for iface, alt, ep in ((0, 5, 0x82), (2, 1, 0x84)):
        lib.UsbK_SelectInterface(handle, iface, True)
        if not lib.UsbK_SetAltInterface(handle, iface, False, alt):
            print(f"SetAltInterface iface{iface} 失敗: "
                  f"{ctypes.get_last_error()}")
        lib.UsbK_ResetPipe(handle, ep)
        b = ctypes.c_ubyte(1)
        lib.UsbK_SetPipePolicy(handle, ep, 0x21, 1, ctypes.byref(b))
    print("インターフェース設定完了")

    init_video(handle)
    init_audio(handle)

    handle2 = ctypes.c_void_p()
    check(lib.UsbK_Init(ctypes.byref(handle2), dev_info), "UsbK_Init2")
    lib.UsbK_SelectInterface(handle2, 2, True)
    lib.UsbK_SetAltInterface(handle2, 2, False, 1)
    lib.UsbK_ResetPipe(handle2, 0x84)
    b = ctypes.c_ubyte(1)
    lib.UsbK_SetPipePolicy(handle2, 0x84, 0x21, 1, ctypes.byref(b))
    lib.UsbK_SelectInterface(handle, 0, True)
    video = IsoStream(handle, 0x82, 3072, 32, 64)
    audio = IsoStream(handle2, 0x84, 256, 8, 64)

    frame = bytearray(W * H * 2)
    buf_pos = 0
    line_pos = 0
    frames = 0
    field = 0
    fields_seen = 0
    frame_times = []
    frame_stats = []
    cur_bytes = 0
    cur_errors = 0
    audio_samples = 0
    audio_marks = []
    pkt_errors = 0

    def copy_video(data):
        nonlocal buf_pos, line_pos
        bpl = W * 2
        pos = 0
        while pos < len(data):
            take = min(bpl - line_pos, len(data) - pos)
            if buf_pos + take <= len(frame):
                frame[buf_pos:buf_pos + take] = data[pos:pos + take]
            pos += take
            buf_pos += take
            line_pos += take
            if line_pos == bpl:
                buf_pos += bpl
                line_pos = 0
            if buf_pos >= len(frame):
                break

    ff = None
    ff_log = None
    if base != "null":
        ff_log = open(base + ".ffmpeg.log", "wb")
        ff = subprocess.Popen(
            ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "yuyv422",
             "-s", f"{W}x{H}", "-r", "30000/1001", "-i", "-",
             "-c:v", "utvideo", "-field_order", "tt", base + ".avi"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=ff_log)
    write_q = queue.Queue(maxsize=120)
    queue_max = [0]
    write_error = [None]
    frames_dropped = [0]
    dropped_frames = []
    audio_q = queue.Queue(maxsize=2000)
    audio_queue_max = [0]

    def writer_loop():
        while True:
            data = write_q.get()
            if data is None:
                break
            if ff is not None and write_error[0] is None:
                try:
                    ff.stdin.write(data)
                except (OSError, ValueError) as e:
                    write_error[0] = str(e)

    wt_thread = threading.Thread(target=writer_loop, daemon=True)
    wt_thread.start()
    wav = wave.open(base + ".wav", "wb")
    wav.setnchannels(2)
    wav.setsampwidth(2)
    wav.setframerate(48000)

    def audio_writer_loop():
        while True:
            data = audio_q.get()
            if data is None:
                break
            wav.writeframesraw(data)

    awt_thread = threading.Thread(target=audio_writer_loop, daemon=True)
    awt_thread.start()

    init_audio(handle)
    start = time.monotonic()
    deadline = start + seconds

    def write_preview(data):
        # YUYV -> PPM (360x240に間引く)
        try:
            out = bytearray(b"P6\n360 240\n255\n")
            for y in range(0, 480, 2):
                row = data[y * 1440:(y + 1) * 1440]
                for x in range(0, 720, 2):
                    y0, u, y1, v = row[x*2:x*2+4]
                    for yy in (y0,):
                        r = int(yy + 1.402 * (v - 128))
                        g = int(yy - 0.344 * (u - 128) - 0.714 * (v - 128))
                        b = int(yy + 1.772 * (u - 128))
                        out += bytes((max(0, min(255, r)),
                                      max(0, min(255, g)),
                                      max(0, min(255, b))))
            with open(base + ".preview.ppm", "wb") as f:
                f.write(out)
        except Exception:
            pass

    def video_loop():
        nonlocal buf_pos, line_pos, frames, field, pkt_errors, fields_seen
        nonlocal cur_bytes, cur_errors

        def submit_frame(now):
            # 時刻と集計は、書き込み待ちで止まる前に確定させる。
            # 最初の不完全なコマを捨てるときも集計はリセットする。
            nonlocal frames, cur_bytes, cur_errors
            stats = [cur_bytes, cur_errors]
            cur_bytes = 0
            cur_errors = 0
            if fields_seen < 3:
                return
            data = bytes(frame)
            if frames % 15 == 0:
                write_preview(data)
            frames += 1
            frame_times.append(round(now, 6))
            frame_stats.append(stats)
            try:
                write_q.put_nowait(data)
            except queue.Full:
                frames_dropped[0] += 1
                dropped_frames.append(frames - 1)
            queue_max[0] = max(queue_max[0], write_q.qsize())

        video.start()
        while time.monotonic() < deadline and not stop_flag[0]:
            pkts = video.poll_oldest()
            if pkts is None:
                time.sleep(0.0002)
                continue
            now = time.monotonic() - start
            for pkt, st in pkts:
                if st:
                    pkt_errors += 1
                    cur_errors += 1
                if len(pkt) < 4:
                    continue
                if pkt[0] & 0x80:
                    fields_seen += 1
                    if pkt[0] & 0x40:
                        submit_frame(now)
                        buf_pos = 0
                        line_pos = 0
                        field = 0
                    else:
                        buf_pos = W * 2
                        line_pos = 0
                        if field == 1:
                            submit_frame(now)
                            buf_pos = 0
                            line_pos = 0
                            field = 0
                        else:
                            field = 1
                else:
                    cur_bytes += len(pkt) - 4
                    copy_video(pkt[4:])

    def audio_loop():
        nonlocal audio_samples, pkt_errors
        audio.start()
        while time.monotonic() < deadline and not stop_flag[0]:
            pkts = audio.poll_oldest()
            if pkts is None:
                time.sleep(0.0002)
                continue
            now = time.monotonic() - start
            chunk = b"".join(p for p, st in pkts)
            pkt_errors += sum(1 for p, st in pkts if st)
            if chunk:
                audio_q.put(chunk)
                audio_queue_max[0] = max(audio_queue_max[0],
                                         audio_q.qsize())
                audio_samples += len(chunk) // 4
                audio_marks.append([round(now, 6), audio_samples])

    stop_flag = [False]
    stop_file = base + ".stop"
    if os.path.exists(stop_file):
        os.remove(stop_file)

    def stop_watcher():
        while time.monotonic() < deadline:
            if os.path.exists(stop_file):
                stop_flag[0] = True
                return
            time.sleep(0.2)

    threading.Thread(target=stop_watcher, daemon=True).start()
    print(f"{seconds} 秒録ります…")
    vt = threading.Thread(target=video_loop)
    at = threading.Thread(target=audio_loop)
    vt.start()
    at.start()
    vt.join()
    at.join()
    # 録画の壁時計は、書き込みの後片づけを待つ前に確定させる。
    elapsed = time.monotonic() - start
    write_q.put(None)
    wt_thread.join()
    audio_q.put(None)
    awt_thread.join()
    if ff is not None:
        try:
            ff.stdin.close()
        except (OSError, ValueError) as e:
            # ffmpeg が途中で落ちていた場合。ここで止まると
            # .wav の後片づけと .json が書けなくなる。
            if write_error[0] is None:
                write_error[0] = str(e)
    wav.close()
    write_reg(handle, 0x0100, 0x33)
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump({"elapsed": elapsed, "frames": frames,
                   "frame_times": frame_times,
                   "frame_stats": frame_stats,
                   "write_queue_max": queue_max[0],
                   "write_error": write_error[0],
                   "frames_dropped": frames_dropped[0],
                   "dropped_frames": dropped_frames,
                   "audio_queue_max": audio_queue_max[0],
                   "audio_samples": audio_samples,
                   "audio_marks": audio_marks}, f)
    if ff is not None:
        ff.wait()
        ff_log.close()
    print(f"壁時計 {elapsed:.3f} 秒 / フレーム {frames} "
          f"({frames / elapsed:.3f} fps)")
    print(f"音声サンプル {audio_samples} "
          f"({audio_samples / elapsed:.2f} Hz)")
    print(f"転送エラー 映像{video.errors} 音声{audio.errors} "
          f"/ パケット状態エラー {pkt_errors}")
    if frame_times:
        print(f"最初/最後のフレーム時刻 {frame_times[0]} / "
              f"{frame_times[-1]}")
    lib.UsbK_Free(handle)


if __name__ == "__main__":
    if "--serve" in sys.argv:
        import gvusb2_serve
        sys.exit(gvusb2_serve.serve(sys.argv[1:]))
    main()
