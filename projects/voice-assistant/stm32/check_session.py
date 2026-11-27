"""Hardware regression: load SRAM, verify two voice turns, idle keepalive and optional link loss."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import time

import serial
from watch_board import BoardLog, LOG_PATH


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--console", required=True, help="ST-LINK virtual serial port")
    parser.add_argument("--drop-port", help="EC200U AT port; close only this firmware's TLS socket")
    parser.add_argument("--restore-idle", action="store_true", help="reload SRAM after PASS and leave LTE ready for the first physical button press")
    args = parser.parse_args()
    history = []
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with serial.Serial(args.console, 115200, timeout=0.3) as console, LOG_PATH.open("a", encoding="utf-8") as stream:
        log = BoardLog(stream)
        def read_line():
            line = log.read(console)
            if line:
                history.append(line)
            return line

        def wait_for(expected, timeout):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                line = read_line()
                if line in ("TURN FAILED", "AI CONNECT FAILED", "STACK OVERFLOW"):
                    raise RuntimeError(line)
                if line == expected:
                    return
            raise TimeoutError(expected)

        def test_turn(first):
            index = len(history)
            log.write("PC", "通过 COM4 触发固定样音：三加四等于几")
            console.write(b"TEST\r")
            wait_for("READY", 240)
            turn = history[index:]
            assert turn.count("AI CONNECT") == int(first), turn
            assert "TURN ON SESSION 1" in turn and "TURN FAILED" not in turn, turn
            assert turn.count("SERVER SESSION ID MATCH") >= 2, turn
            assert any(line.startswith("CLOUD PCM ") for line in turn), turn
            assert any(line.startswith("PLAY_END ") for line in turn), turn
            assert "FIXTURE ANSWER SEVEN" in turn, "云端回复文本未核验出七"

        def reload():
            log.write("PC", "ST-LINK 加载 SRAM 版助手")
            subprocess.run([sys.executable, Path(__file__).with_name("run_ram.py")], check=True)
        console.reset_input_buffer()
        reload()
        wait_for("LTE PDP ACTIVE cid=1", 120)
        wait_for("PRESS TO TALK", 10)
        wait_for("LTE ONLINE / AI WAITING FOR KEY", 25)
        assert "AI CONNECT" not in history, history
        if args.drop_port:
            with serial.Serial(args.drop_port, 115200, timeout=2) as modem:
                modem.reset_input_buffer()
                modem.write(b"AT+QIACT?\r")
                assert b"+QIACT: 1,1," in modem.read_until(b"OK\r\n")
                modem.write(b"AT+QSSLSTATE=10\r")
                state = modem.read_until(b"OK\r\n")
                assert b"OK" in state and b"SSLClient" not in state, "待机 socket 10 状态异常"
            log.write("PC", "COM7 独立核验通过：PDP 已激活，对话 socket 尚未建立")
        test_turn(True)
        index = len(history)
        log.write("PC", "静置 65 秒，检查同一会话的心跳")
        end = time.monotonic() + 65
        while time.monotonic() < end:
            read_line()
        idle = history[index:]
        assert any(line in ("GLM HEARTBEAT", "WS PONG") for line in idle), idle
        assert "RECONNECTING" not in idle, idle
        assert "LISTENING" not in idle and "SENDING" not in idle, idle
        test_turn(False)
        if args.drop_port:
            with serial.Serial(args.drop_port, 115200, timeout=2) as modem:
                modem.reset_input_buffer()
                modem.write(b"AT+QSSLSTATE=10\r")
                state = modem.read_until(b"OK\r\n")
                if not re.search(rb'\+QSSLSTATE: 10,"SSLClient",[^\r\n]+,443,\d+,2,1,\d+,0,"[^"]+",4\s', state):
                    raise RuntimeError("Test socket 10 / TLS context 4 is not connected")
                log.write("PC", "开始断线恢复测试：通过 COM7 主动关闭助手使用的 socket 10")
                modem.write(b"AT+QSSLCLOSE=10,0\r")
                if b"OK" not in modem.read_until(b"OK\r\n"):
                    raise RuntimeError("Modem did not close the test socket")
            wait_for("SESSION 2 ONLINE", 120)
            wait_for("READY", 10)
            wait_for("GLM HEARTBEAT", 65)
        log.write("PC", "PASS")
        if args.restore_idle:
            reload()
            wait_for("PRESS TO TALK", 120)


if __name__ == "__main__":
    main()
