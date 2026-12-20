import json
import threading
import tomllib
import unittest
import urllib.error
import urllib.request
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import heyclaude as hc
import heyclaude_settings as st

EXAMPLE = (Path(__file__).parent / "config.example.toml").read_text(encoding="utf-8")


class SetValueTest(unittest.TestCase):
    def test_keeps_comments_and_other_lines(self):
        out = st.set_value(EXAMPLE, "targets.code", "end_keys", "enter")
        before, after = EXAMPLE.splitlines(), out.splitlines()
        self.assertEqual(len(before), len(after))
        diff = [b for a, b in zip(before, after) if a != b]
        self.assertEqual(diff, ['end_keys = "enter"  # e.g. "enter" to submit automatically'])

    def test_hash_in_string_and_multiline_array(self):
        text = 'chime = "a#b" # note\nphrases = [\n  "one", # x\n  "two",\n]\nsilence = 1.2\n'
        out = st.set_value(st.set_value(text, "", "chime", ""), "", "phrases", ["hey"])
        self.assertEqual(out, 'chime = ""  # note\nphrases = ["hey"]\nsilence = 1.2\n')

    def test_adds_missing_keys_and_sections(self):
        out = st.set_value("[targets.code]\nkeys = 'x'\n", "", "target", "code")
        out = st.set_value(out, "targets.desktop", "keys", "f9")
        self.assertEqual(tomllib.loads(out), {
            "target": "code", "targets": {"code": {"keys": "x"}, "desktop": {"keys": "f9"}}})


class SaveTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "config.toml"
        self.path.write_text(EXAMPLE, encoding="utf-8")
        self.new = st.current(hc.load_config(self.path))

    def test_unchanged_settings_leave_the_file_alone(self):
        st.save(self.new, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), EXAMPLE)

    def test_round_trip(self):
        self.new.update(target="code", phrases=[" Hey  Claude", "hey cloud", ""], threshold=650, silence=2, chime=False)
        self.new["targets"]["desktop"]["keys"] = "Ctrl + Shift + D"
        st.save(self.new, self.path)
        cfg = hc.load_config(self.path)
        self.assertEqual((cfg["target"], cfg["phrases"], cfg["threshold"], cfg["silence"], cfg["chime"]),
                         ("code", ["hey claude", "hey cloud"], 650, 2, ""))
        self.assertEqual(cfg["targets"]["desktop"]["keys"], "ctrl+shift+d")
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["config.toml"])

    def test_creates_a_missing_config(self):
        self.path.unlink()
        st.save({**self.new, "threshold": 500}, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "threshold = 500\n")

    def test_rejects_bad_values_without_writing(self):
        for bad in ({"target": "nope"}, {"phrases": [" "]}, {"phrases": ["hey 5"]}, {"threshold": 0},
                    {"threshold": "400"}, {"silence": 60}, {"targets": {"desktop": {"keys": "a; rm"}}}):
            with self.subTest(bad), self.assertRaises(ValueError):
                st.save({**self.new, **bad}, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), EXAMPLE)

    def test_refuses_layouts_it_cannot_edit(self):
        text = 'targets.code.keys = "space"\n'
        self.path.write_text(text, encoding="utf-8")
        self.new["targets"]["code"]["keys"] = "f9"
        with self.assertRaises(ValueError):
            st.save(self.new, self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        loud = array("h", [1000, -1000] * 800).tobytes()
        for name, value in {"CONFIG": Path(tmp.name) / "config.toml", "is_running": lambda: True,
                            "restart": mock.Mock(return_value=0), "service": mock.Mock(return_value=0),
                            "audio_chunks": lambda cfg: (c for c in [loud] * 2)}.items():
            patch = mock.patch.object(hc, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.server = st.make_server()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None, url=None):
        data = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen((url or self.server.url) + path, data, timeout=5) as r:
            return r.read().decode()

    def test_needs_the_secret_path(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("settings", url=f"http://127.0.0.1:{self.server.server_port}/")
        self.assertEqual(e.exception.code, 404)
        e.exception.close()

    def test_load_save_and_restart(self):
        self.assertIn("<title>Hey Claude settings", self.call(""))
        settings = json.loads(self.call("settings"))
        self.assertTrue(settings["running"])
        self.assertEqual(json.loads(self.call("settings", {**settings, "threshold": 700})), {"restarted": True})
        self.assertEqual(hc.load_config(hc.CONFIG)["threshold"], 700)
        hc.restart.assert_called_once()

    def test_power(self):
        self.call("power", {"on": False})
        hc.service.assert_called_once_with("off")

    def test_levels(self):
        self.assertEqual(self.call("levels"), "data: 1000\n\n" * 2 + "event: failed\ndata: -\n\n")


if __name__ == "__main__":
    unittest.main()
