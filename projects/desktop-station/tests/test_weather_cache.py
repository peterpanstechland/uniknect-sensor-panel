import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]/"tools"
sys.path.insert(0, str(TOOLS))
import weather_bridge


class FakeFiles:
    def __init__(self, files, free=10000):
        self.files = dict(files)
        self.free = free
        self.deleted = []

    def listed(self, name):
        return [("+QFLST: \"UFS:%s\",%d" % (name, len(self.files[name]))).encode()] if name in self.files else []

    def command(self, command, prefix=None):
        if command == 'AT+QFLDS="UFS"':
            return ("+QFLDS: %d,1546508" % self.free).encode()
        if command == "AT+QAUDPLAY?":
            return b"+QAUDPLAY: 0"
        if command.startswith('AT+QFDEL="UFS:'):
            name = command.split("UFS:")[1][:-1]
            self.free += len(self.files.pop(name))
            self.deleted.append(name)
            return None
        raise AssertionError(command)

    def copy(self, name, data, exists):
        if exists:
            assert self.files[name] == data
        else:
            self.files[name] = data
            self.free -= len(data)
        return hashlib.sha256(data).hexdigest()


class TestWeatherCache(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root/"local/weather-audio").mkdir(parents=True)
        self.old = b"a"*10000
        self.current = b"b"*10000
        self.new = b"c"*6000
        def entry(data, char):
            sha = hashlib.sha256(data).hexdigest()
            cache = char*16 + ".mp3"
            (self.root/"local/weather-audio"/cache).write_bytes(data)
            return dict(file="dw_"+sha[:12]+".mp3", cache=cache, sha256=sha)
        self.older = entry(self.old, "a")
        self.active = entry(self.current, "b")
        self.new_name = "dw_"+hashlib.sha256(self.new).hexdigest()[:12]+".mp3"
        self.owner_file = self.root/"local/weather-owned.json"
        self.owner_file.write_text(json.dumps([self.older, self.active]))

    def tearDown(self):
        self.directory.cleanup()

    def test_reclaims_only_verified_owned_old_file(self):
        files = FakeFiles({self.older["file"]: self.old, self.active["file"]: self.current, "my.key": b"private"})
        with patch.object(weather_bridge, "ROOT", self.root):
            weather_bridge.upload_weather(files, self.new_name, self.new, "c"*16+".mp3", self.active["file"])
        self.assertEqual(files.deleted, [self.older["file"]])
        self.assertEqual(files.files["my.key"], b"private")
        self.assertEqual(files.files[self.active["file"]], self.current)

    def test_changed_cache_is_not_deleted(self):
        (self.root/"local/weather-audio"/self.older["cache"]).write_bytes(b"tampered")
        files = FakeFiles({self.older["file"]: self.old, self.active["file"]: self.current})
        with patch.object(weather_bridge, "ROOT", self.root), self.assertRaises(RuntimeError):
            weather_bridge.upload_weather(files, self.new_name, self.new, "c"*16+".mp3", self.active["file"])
        self.assertEqual(files.deleted, [])

    def test_does_not_discover_and_delete_unowned_files(self):
        self.owner_file.write_text("[]")
        files = FakeFiles({"my.key": b"private", self.older["file"]: self.old})
        with patch.object(weather_bridge, "ROOT", self.root), self.assertRaises(RuntimeError):
            weather_bridge.upload_weather(files, self.new_name, self.new, "c"*16+".mp3", "none")
        self.assertEqual(files.deleted, [])


if __name__ == "__main__":
    unittest.main()
