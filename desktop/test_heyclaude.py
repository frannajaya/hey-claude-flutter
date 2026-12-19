import json
import sys
import time
import types
import unittest
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory

import heyclaude as hc

SILENT = array("h", [0] * 1600).tobytes()
LOUD = array("h", [3000, -3000] * 800).tobytes()


class FakeRecognizer:
    """Pretends to recognize `text` once it has seen `after` chunks."""

    def __init__(self, text, after=3):
        self.text, self.after, self.seen, self.resets = text, after, 0, 0

    def AcceptWaveform(self, _):
        self.seen += 1
        return False

    def Result(self):
        return json.dumps({"text": ""})

    def PartialResult(self):
        return json.dumps({"partial": self.text if self.seen >= self.after else ""})

    def Reset(self):
        self.seen, self.resets = 0, self.resets + 1


def run(listener, chunks):
    return [listener.feed(c, 1e12) for c in chunks]


class ListenerTest(unittest.TestCase):
    def setUp(self):
        self.cfg = hc.load_config(Path("/nonexistent"))
        self.calls = []

    def make(self, text):
        self.rec = FakeRecognizer(text)
        return hc.Listener(self.cfg, self.rec, lambda: self.calls.append(1), log=lambda *_: None)

    def test_silence_is_never_decoded(self):
        run(self.make("hey claude"), [SILENT] * 100)
        self.assertEqual(self.rec.seen, 0)
        self.assertEqual(self.calls, [])

    def test_wake_phrase_triggers_handoff_once(self):
        results = run(self.make("hey claude"), [LOUD] * 3)
        self.assertEqual(results, [False, False, True])
        self.assertEqual(len(self.calls), 1)

    def test_other_speech_does_not_trigger(self):
        run(self.make("[unk]"), [LOUD] * 10 + [SILENT] * 10)
        self.assertEqual(self.calls, [])
        self.assertGreaterEqual(self.rec.resets, 1)  # reset after the utterance ended

    def test_cooldown_mutes_detection(self):
        listener = self.make("hey claude")
        listener.feed(LOUD, 1e12)
        listener.mute_until = 2e12
        self.assertFalse(listener.feed(LOUD, 1.5e12))


class ConfigTest(unittest.TestCase):
    def test_user_config_merges_into_defaults(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "c.toml"
            p.write_text('target = "code"\n[targets.code]\nkeys = "meta+k"\n')
            cfg = hc.load_config(p)
        self.assertEqual(cfg["target"], "code")
        self.assertEqual(cfg["targets"]["code"]["keys"], "meta+k")
        self.assertEqual(cfg["targets"]["code"]["mode"], "hold")  # default kept
        self.assertIn("desktop", cfg["targets"])

    def test_every_platform_has_both_targets(self):
        for platform, targets in hc.TARGETS.items():
            for name in ("desktop", "code"):
                t = targets[name]
                self.assertTrue(t["check"] and t["launch"] and t["keys"], (platform, name))
                self.assertIn(t["mode"], ("press", "hold"))

    def test_xdotool_key_names(self):
        self.assertEqual(hc.xdo_spec("ctrl+alt+space"), "ctrl+alt+space")
        self.assertEqual(hc.xdo_spec("Return"), "Return")
        self.assertEqual(hc.xdo_spec("enter"), "Return")
        self.assertEqual(hc.xdo_spec("command+k"), "super+k")

    def test_rms(self):
        self.assertEqual(hc.rms(SILENT), 0)
        self.assertAlmostEqual(hc.rms(LOUD), 3000)


class FakePynput:
    """Installs a fake pynput.keyboard so the macOS/Windows key path can be tested anywhere."""

    def __enter__(self):
        events = self.events = []

        class Key:
            ctrl, alt, cmd, space, enter, shift = "ctrl", "alt", "cmd", "space", "enter", "shift"

        class KeyCode:
            @staticmethod
            def from_char(c):
                return f"char:{c}"

        class Controller:
            def press(self, k):
                events.append(("down", k))

            def release(self, k):
                events.append(("up", k))

        kb = types.ModuleType("pynput.keyboard")
        kb.Key, kb.KeyCode, kb.Controller = Key, KeyCode, Controller
        sys.modules["pynput"] = types.ModuleType("pynput")
        sys.modules["pynput.keyboard"] = kb
        return self

    def __exit__(self, *_):
        sys.modules.pop("pynput", None)
        sys.modules.pop("pynput.keyboard", None)


class PynputKeysTest(unittest.TestCase):
    def test_press_combo(self):
        with FakePynput() as fake:
            hc.PynputKeys(30).press("Control+Option+k")
        self.assertEqual(fake.events, [("down", "ctrl"), ("down", "alt"), ("down", "char:k"),
                                       ("up", "char:k"), ("up", "alt"), ("up", "ctrl")])

    def test_hold_repeats_until_released(self):
        with FakePynput() as fake:
            keys = hc.PynputKeys(100)
            keys.down("space")
            deadline = time.monotonic() + 2  # wait for repeats; slow CI runners need more than 0.1 s
            while fake.events.count(("down", "space")) < 4 and time.monotonic() < deadline:
                time.sleep(0.01)
            keys.up("space")
        self.assertGreaterEqual(fake.events.count(("down", "space")), 4)  # first press + repeats
        self.assertEqual(fake.events[-1], ("up", "space"))


if __name__ == "__main__":
    unittest.main()
