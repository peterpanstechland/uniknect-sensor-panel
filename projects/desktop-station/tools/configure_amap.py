"""Run in your terminal to save an AMap Web Service key privately."""
import getpass
import json
import os
from pathlib import Path

path = Path(__file__).resolve().parents[1]/"local/amap-config.json"
key = getpass.getpass("高德 Web 服务 Key（输入不回显）: ").strip()
if not 8 <= len(key) <= 128 or any(ch.isspace() for ch in key):
    raise SystemExit("Key 格式不正确，未保存")
path.parent.mkdir(parents=True, exist_ok=True)
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as stream:
    json.dump({"key": key}, stream)
os.chmod(path, 0o600)
print("已保存到本地受限配置，不写入 Git 或固件源码。")
