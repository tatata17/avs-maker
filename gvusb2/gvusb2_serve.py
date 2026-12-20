#!/usr/bin/env python3
"""GV-USB2 取得サーバ v4 (avs-maker連携)
使い方: python gvusb2_capture.py --serve --video-port V --audio-port A [--input 0x14]
        [--status-log]
映像: 頭32バイト(GVF1, 通し番号u32, 時刻f64, バイト数u32, エラー数u32,
      USBフレーム番号u32, 予備u32) + 691200バイト
--status-log を付けたときだけ、TW9910 の状態(0x01番)を 0.2 秒おきに読み、
いちばん新しい値を映像の頭の「予備」に入れる。付けなければ予備は 0 のまま。
  予備 = 0            状態を読んでいない（--status-log なし、またはまだ読めていない）
  予備 = 0x100 | 値   読めた（下位8ビットが TW9910 の 0x01番の値）
  予備 = 0x200        読もうとしたが読めなかった
--vstart 3 を付けて 1 行下で取り込んでいる間は、上のどの値にも 0x1000 を足す
（--status-log が無くても足す。受け取る側が、本当に 1 行下で録れているかを確かめるため）。
音声: 頭28バイト(GVA1, 時刻f64, 前サンプル数u64, バイト数u32,
      USBフレーム番号u32) + PCM
"""
import ctypes
import queue
import socket
import struct
import sys
import threading
import time

import gvusb2_capture as cap

lib = cap.lib
W, H = cap.W, cap.H


def open_device():
    lst = ctypes.c_void_p()
    cap.check(lib.LstK_Init(ctypes.byref(lst), 0), "LstK_Init")
    dev_info = ctypes.c_void_p()
    if not lib.LstK_FindByVidPid(lst, cap.VID, cap.PID,
                                 ctypes.byref(dev_info)):
        raise RuntimeError("GV-USB2 が見つかりません")
    handle = ctypes.c_void_p()
    cap.check(lib.UsbK_Init(ctypes.byref(handle), dev_info), "UsbK_Init")
    for iface, alt, ep in ((0, 5, 0x82), (2, 1, 0x84)):
        lib.UsbK_SelectInterface(handle, iface, True)
        lib.UsbK_SetAltInterface(handle, iface, False, alt)
        lib.UsbK_ResetPipe(handle, ep)
        b = ctypes.c_ubyte(1)
        lib.UsbK_SetPipePolicy(handle, ep, 0x21, 1, ctypes.byref(b))
    cap.init_video(handle)
    cap.init_audio(handle)
    handle2 = ctypes.c_void_p()
    cap.check(lib.UsbK_Init(ctypes.byref(handle2), dev_info), "UsbK_Init2")
    lib.UsbK_SelectInterface(handle2, 2, True)
    lib.UsbK_SetAltInterface(handle2, 2, False, 1)
    lib.UsbK_ResetPipe(handle2, 0x84)
    b = ctypes.c_ubyte(1)
    lib.UsbK_SetPipePolicy(handle2, 0x84, 0x21, 1, ctypes.byref(b))
    lib.UsbK_SelectInterface(handle, 0, True)
    return handle, handle2


STATUS_INTERVAL = 0.2     # 状態を読む間隔(秒)


def tw_read(handle, reg):
    """TW9910 のレジスタを1つ読む。失敗は None。"""
    cap.write_reg(handle, 0x0203, (0x44 << 1) | 1)
    cap.write_reg(handle, 0x0208, reg)
    cap.write_reg(handle, 0x0200, 0x60)
    for _ in range(100):
        if cap.read_reg(handle, 0x0201) & 0x01:
            return cap.read_reg(handle, 0x0209)
    return None


def open_status_handle():
    """状態を読むための、映像・音声とは別の取っ手。開けなければ None。"""
    lst = ctypes.c_void_p()
    if not lib.LstK_Init(ctypes.byref(lst), 0):
        return None
    dev_info = ctypes.c_void_p()
    if not lib.LstK_FindByVidPid(lst, cap.VID, cap.PID,
                                 ctypes.byref(dev_info)):
        return None
    h = ctypes.c_void_p()
    if not lib.UsbK_Init(ctypes.byref(h), dev_info):
        return None
    return h


def serve(argv):
    status_log = "--status-log" in argv
    # 1 行下で取り込んでいるか（古い gvusb2_capture.py には vstart_value が無い。そのときは今までどおり）
    vflag = 0x1000 if (hasattr(cap, "vstart_value")
                       and cap.vstart_value(sys.argv) == 3) else 0
    args = {}
    i = 0
    while i < len(argv):
        if (argv[i].startswith("--") and i + 1 < len(argv)
                and not argv[i + 1].startswith("--")):
            args[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            i += 1
    try:
        vport = int(args["video-port"])
        aport = int(args["audio-port"])
        handle, handle2 = open_device()
        vsock = socket.create_connection(("127.0.0.1", vport))
        asock = socket.create_connection(("127.0.0.1", aport))
    except Exception as e:
        print(f"ERROR {e}", flush=True)
        return 1

    video = cap.IsoStream(handle, 0x82, 3072, 32, 64)
    audio = cap.IsoStream(handle2, 0x84, 256, 8, 64)
    start = time.monotonic()
    stop = [False]
    vq = queue.Queue(maxsize=120)
    aq = queue.Queue(maxsize=2000)

    def sender(sock, q, is_audio=False):
        while not stop[0]:
            try:
                data = q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                sock.sendall(data)
            except OSError:
                stop[0] = True
                return

    threading.Thread(target=sender, args=(vsock, vq), daemon=True).start()
    threading.Thread(target=sender, args=(asock, aq, True),
                     daemon=True).start()

    def stdin_watcher():
        try:
            for line in sys.stdin:
                if line.strip() == "quit":
                    break
        except Exception:
            pass
        stop[0] = True

    threading.Thread(target=stdin_watcher, daemon=True).start()
    print(f"READY {W}x{H}", flush=True)

    frame = bytearray(W * H * 2)
    state = {"buf_pos": 0, "line_pos": 0, "frames": 0, "field": 0,
             "fields_seen": 0, "cur_bytes": 0, "cur_errors": 0,
             "tw": 0}

    def copy_video(data):
        bpl = W * 2
        pos = 0
        while pos < len(data):
            take = min(bpl - state["line_pos"], len(data) - pos)
            if state["buf_pos"] + take <= len(frame):
                frame[state["buf_pos"]:state["buf_pos"] + take] = \
                    data[pos:pos + take]
            pos += take
            state["buf_pos"] += take
            state["line_pos"] += take
            if state["line_pos"] == bpl:
                state["buf_pos"] += bpl
                state["line_pos"] = 0
            if state["buf_pos"] >= len(frame):
                break

    def submit(now):
        stats = (state["cur_bytes"], state["cur_errors"])
        state["cur_bytes"] = 0
        state["cur_errors"] = 0
        if state["fields_seen"] < 3:
            return
        header = struct.pack("<4sIdIIII", b"GVF1", state["frames"],
                             now, stats[0], stats[1], 0,
                             state["tw"] | vflag)
        state["frames"] += 1
        try:
            vq.put_nowait(header + bytes(frame))
        except queue.Full:
            pass  # 通し番号の飛びで検出される

    def video_loop():
        video.start()
        while not stop[0]:
            pkts = video.poll_oldest()
            if pkts is None:
                time.sleep(0.0002)
                continue
            now = time.monotonic() - start
            for pkt, st in pkts:
                if st:
                    state["cur_errors"] += 1
                if len(pkt) < 4:
                    continue
                if pkt[0] & 0x80:
                    state["fields_seen"] += 1
                    if pkt[0] & 0x40:
                        submit(now)
                        state["buf_pos"] = 0
                        state["line_pos"] = 0
                        state["field"] = 0
                    else:
                        state["buf_pos"] = W * 2
                        state["line_pos"] = 0
                        if state["field"] == 1:
                            submit(now)
                            state["buf_pos"] = 0
                            state["line_pos"] = 0
                            state["field"] = 0
                        else:
                            state["field"] = 1
                else:
                    state["cur_bytes"] += len(pkt) - 4
                    copy_video(pkt[4:])

    audio_samples = [0]

    def audio_loop():
        audio.start()
        while not stop[0]:
            pkts = audio.poll_oldest()
            if pkts is None:
                time.sleep(0.0002)
                continue
            now = time.monotonic() - start
            chunk = b"".join(p for p, st in pkts)
            if chunk:
                header = struct.pack("<4sdQII", b"GVA1", now,
                                     audio_samples[0], len(chunk), 0)
                audio_samples[0] += len(chunk) // 4
                try:
                    aq.put(header + chunk, timeout=5)
                except queue.Full:
                    stop[0] = True
                    return

    def status_loop():
        h3 = open_status_handle()
        h = h3 if h3 is not None else handle
        try:
            while not stop[0]:
                t0 = time.monotonic()
                try:
                    st = tw_read(h, 0x01)
                except OSError:
                    st = None
                state["tw"] = 0x200 if st is None else (0x100 | st)
                rest = STATUS_INTERVAL - (time.monotonic() - t0)
                while rest > 0 and not stop[0]:
                    time.sleep(min(rest, 0.05))
                    rest -= 0.05
        finally:
            if h3 is not None:
                lib.UsbK_Free(h3)

    vt = threading.Thread(target=video_loop, daemon=True)
    at = threading.Thread(target=audio_loop, daemon=True)
    vt.start()
    at.start()
    st_thread = None
    if status_log:
        cap.log("状態記録あり（TW9910 の状態を映像の頭の予備に入れます）")
        st_thread = threading.Thread(target=status_loop, daemon=True)
        st_thread.start()
    while not stop[0]:
        time.sleep(0.2)
    if st_thread is not None:
        st_thread.join(timeout=2)
    cap.write_reg(handle, 0x0100, 0x33)
    return 0
