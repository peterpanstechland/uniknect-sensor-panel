"""One-time USB installation/configuration. The assistant itself runs on the board."""

import argparse
import getpass
import hashlib
import json
import os
import time
from pathlib import Path

from mpremote.transport_serial import SerialTransport

HERE = Path(__file__).resolve().parent
LAUNCH = b"from desk_assistant import main\nmain()\n"
MAIN = "/flash/main.py"
BACKUP = "/flash/main_before_desk_voice.py"


def exists(board, path):
    return board.eval("%r in __import__('os').listdir('/flash')" % path.split("/")[-1])


def matches(board, path, data):
    board.exec("""
import hashlib, ubinascii
def desk_digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as src:
        while True:
            block = src.read(512)
            if not block:
                break
            digest.update(block)
    return ubinascii.hexlify(digest.digest()).decode()
""")
    return board.eval("desk_digest(%r) == %r" % (path, hashlib.sha256(data).hexdigest()))


def put(board, path, data):
    if exists(board,path) and matches(board, path, data):
        return
    temp, previous = path + ".desknew", path + ".deskold"
    board.fs_writefile(temp, data)
    if not matches(board, temp, data):
        raise OSError("USB verification failed for " + path)
    board.exec("import os")
    if exists(board, previous):
        if not exists(board,path):
            board.exec("os.rename(%r,%r)" % (previous,path))
        else:
            board.exec("os.remove(%r)" % previous)
    if exists(board,path):
        board.exec("os.rename(%r,%r)" % (path,previous))
    try:
        board.exec("os.rename(%r,%r)" % (temp,path))
    except Exception:
        if exists(board,previous) and not exists(board,path):
            board.exec("os.rename(%r,%r)" % (previous,path))
        raise
    if exists(board,previous):
        board.exec("os.remove(%r)" % previous)


def load_modules(board):
    for name in ("desk_cloud.py","desk_audio.py","desk_assistant.py","desk_uart.py","desk_socket.py","sectigo-r46.der"):
        put(board, "/flash/"+name, (HERE/name).read_bytes())
    board.enter_raw_repl(soft_reset=True)  # Discard any previously imported module versions.
    board.exec("import desk_assistant, desk_audio, desk_cloud, desk_socket, desk_uart")


def install(board):
    load_modules(board)
    if exists(board, MAIN) and not matches(board, MAIN, LAUNCH):
        original = board.fs_readfile(MAIN)
        if exists(board,BACKUP) and not matches(board, BACKUP, original):
            raise RuntimeError("A different backup exists. Preserve both before switching startup.")
        put(board,BACKUP,original)
    put(board,MAIN,LAUNCH)


def update_board(port, action, key=""):
    if action == "configure" and (not key or not key.isascii() or any(c.isspace() for c in key)):
        raise ValueError("Enter a valid Realtime key")
    board = SerialTransport(port)
    try:
        board.enter_raw_repl(soft_reset=False)
        if action == "install":
            install(board)
        elif action == "run":
            load_modules(board)
            board.exit_raw_repl()
            board.serial.write(b"import desk_assistant; desk_assistant.main()\r")
            board.serial.flush()
            board.serial.timeout = 0.5
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                line = board.serial.readline().strip()
                if line in (b"Voice: Ready", b"Voice: Mic test only"):
                    print(line.decode())
                    return
            raise RuntimeError("No voice ready message received on " + port)
        elif action == "configure":
            put(board,"/flash/desk_config.json",json.dumps({"provider":"zhipu-realtime","key":key}).encode())
        else:
            if not exists(board,BACKUP):
                raise SystemExit("Original startup backup missing")
            put(board,MAIN,board.fs_readfile(BACKUP))
        board.exit_raw_repl()
        board.serial.write(b"\x04")  # Friendly REPL soft reboot runs boot.py and main.py.
    finally:
        board.close()


def configure_window(port):
    import tkinter as tk
    from tkinter import messagebox, simpledialog

    root = tk.Tk()
    root.withdraw()
    try:
        while True:
            key = simpledialog.askstring("UniKnect · 智谱实时语音", "输入有 GLM-Realtime 权限的智谱 API Key。\n密钥通过 " + port + " 写入开发板，仅首次需要。", show="*", parent=root)
            if key is None:
                return
            try:
                update_board(port, "configure", key.strip())
            except ValueError:
                messagebox.showerror("密钥格式", "请输入完整的智谱 API Key。", parent=root)
                continue
            except Exception:
                messagebox.showerror("写入失败", "请确认板子已连接，关闭占用 " + port + " 的串口工具，再重试。", parent=root)
                continue
            messagebox.showinfo("UniKnect", "配置已写入并回读校验。板子已重启，看到 Ready 后按五向键说话。", parent=root)
            return
    finally:
        root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "install", "configure", "restore"))
    parser.add_argument("--port", default="COM4")
    parser.add_argument("--window", action="store_true", help="Enter the key in a local masked dialog")
    args = parser.parse_args()
    if args.window:
        if args.action != "configure":
            parser.error("--window is available for configure only")
        configure_window(args.port)
        return
    key = ""
    if args.action == "configure":
        key = (os.environ.get("ZHIPUAI_API_KEY") or getpass.getpass("Zhipu Realtime API Key (hidden): ")).strip()
    update_board(args.port, args.action, key)
    if args.action == "run":
        print("Voice assistant launched for this boot.")
    else:
        print("Saved and verified. Board restarting.")


if __name__ == "__main__":
    main()
