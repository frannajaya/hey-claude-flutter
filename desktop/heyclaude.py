#!/usr/bin/env python3
"""hey-claude: a tiny always-on wake phrase listener that hands off to Claude's own voice input.

Say "Hey Claude": it plays a chime, then starts Claude Desktop dictation (by pressing its
shortcut) or Claude Code voice mode (by holding Space while you speak).
Runs on Linux (X11), macOS and Windows. Audio below the energy threshold is never decoded.
"""
import argparse
import json
import operator
import os
import shlex
import subprocess
import sys
import threading
import time
import tomllib
from array import array
from collections import deque
from pathlib import Path

RATE = 16000
CHUNK_SECONDS = 0.1
FRAMES = int(RATE * CHUNK_SECONDS)
CHUNK_BYTES = FRAMES * 2  # s16le mono

PLATFORM = {"linux": "linux", "darwin": "mac", "win32": "windows"}.get(sys.platform, "linux")


def app_dir():
    home = Path.home()
    if PLATFORM == "mac":
        return home / "Library" / "Application Support" / "hey-claude"
    if PLATFORM == "windows":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "hey-claude"
    return Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "hey-claude"


DATA = app_dir()
CONFIG = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "hey-claude" / "config.toml"
    if PLATFORM == "linux"
    else DATA / "config.toml"
)

# Targets: `check` exits 0 if the app is already running (and may focus it); otherwise `launch`
# starts it and we wait `launch_wait` seconds. Then `keys` are pressed ("press") or held while you
# speak ("hold"). `end_keys` are pressed after you stop talking (e.g. "enter" to send).
TARGETS = {
    "linux": {
        "desktop": {
            "check": "pgrep -x claude-desktop",
            "launch": "claude-desktop",
        },
        "code": {
            "check": "xdotool search --name '^hey-claude-code$' windowactivate --sync",
            "launch": "x-terminal-emulator -T hey-claude-code -e 'env CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 claude'",
        },
    },
    "mac": {
        "desktop": {
            "check": "pgrep -x Claude",
            "launch": "open -a Claude",
        },
        "code": {
            # Keep the Claude Code window as Terminal's front window. "cod[e]" stops pgrep matching itself.
            "check": "pgrep -qf 'hey-claude-cod[e]' && osascript -e 'tell application \"Terminal\" to activate'",
            "launch": "osascript -e 'tell application \"Terminal\" to do script \"bash -c \\\"claude; exit\\\" hey-claude-code\"' "
                      "-e 'tell application \"Terminal\" to activate'",
        },
    },
    "windows": {
        "desktop": {
            "check": 'tasklist /FI "IMAGENAME eq claude.exe" | find /I "claude.exe"',
            "launch": 'start "" "claude://"',
        },
        "code": {
            "check": "powershell -NoProfile -Command \"if(-not (New-Object -ComObject WScript.Shell).AppActivate('hey-claude-code')){exit 1}\"",
            "launch": 'start "hey-claude-code" cmd /k "set CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1&& claude"',
        },
    },
}
for _t in TARGETS.values():
    _t["desktop"].update(mode="press", keys="ctrl+alt+space", end_keys="", launch_wait=6)
    _t["code"].update(mode="hold", keys="space", end_keys="", launch_wait=5)

CHIMES = {
    "linux": "paplay /usr/share/sounds/freedesktop/stereo/message.oga",
    "mac": "afplay /System/Library/Sounds/Glass.aiff",
    "windows": "beep",  # winsound, no extra process
}

DEFAULTS = {
    "target": "desktop",
    "phrases": ["hey claude"],
    "model": str(DATA / "model"),
    # Linux uses arecord (no PortAudio needed); macOS/Windows use the sounddevice package.
    "record_cmd": f"arecord -q -t raw -f S16_LE -c 1 -r {RATE}" if PLATFORM == "linux" else "",
    "threshold": 400,     # RMS level that counts as sound (run with --levels to tune)
    "silence": 1.2,       # seconds of quiet that mean you stopped talking
    "start_timeout": 6.0, # seconds to wait for you to start talking after the chime
    "max_seconds": 60.0,  # longest dictation
    "cooldown": 2.0,      # ignore the wake phrase for this long after a handoff
    "repeat_hz": 30,      # key repeat while holding (macOS/Windows don't auto-repeat synthetic keys)
    "chime": CHIMES[PLATFORM],
    "targets": TARGETS[PLATFORM],
}


def load_config(path=CONFIG):
    cfg = json.loads(json.dumps(DEFAULTS))  # deep copy
    if path.exists():
        user = tomllib.loads(path.read_text(encoding="utf-8"))
        targets = user.pop("targets", {})
        cfg.update(user)
        for name, t in targets.items():
            cfg["targets"].setdefault(name, {}).update(t)
    return cfg


def rms(chunk):
    a = array("h", chunk)
    return (sum(map(operator.mul, a, a)) / max(len(a), 1)) ** 0.5


class Listener:
    """Energy-gated wake phrase detection. `recognizer` is a vosk.KaldiRecognizer (or a fake)."""

    def __init__(self, cfg, recognizer, handoff, log=print):
        self.cfg, self.rec, self.handoff, self.log = cfg, recognizer, handoff, log
        self.phrases = [p.lower() for p in cfg["phrases"]]
        self.preroll = deque(maxlen=5)  # 0.5 s, so the start of "hey" isn't cut off
        self.active = False
        self.quiet = 0.0
        self.mute_until = 0.0

    def heard(self, text):
        return any(p in text for p in self.phrases)

    def feed(self, chunk, now):
        loud = rms(chunk) >= self.cfg["threshold"]
        if not self.active:
            self.preroll.append(chunk)
            if not loud or now < self.mute_until:
                return False
            self.active, self.quiet = True, 0.0
            pending = list(self.preroll)
            self.preroll.clear()
        else:
            pending = [chunk]
            self.quiet = 0.0 if loud else self.quiet + CHUNK_SECONDS

        text = ""
        for c in pending:
            if self.rec.AcceptWaveform(c):
                text += " " + json.loads(self.rec.Result()).get("text", "")
        text += " " + json.loads(self.rec.PartialResult()).get("partial", "")

        if self.heard(text):
            self.rec.Reset()
            self.active = False
            self.log("wake phrase detected")
            self.handoff()
            self.mute_until = time.monotonic() + self.cfg["cooldown"]
            return True
        if self.quiet >= 0.8:  # end of an utterance that wasn't the wake phrase
            self.rec.Reset()
            self.active = False
        return False


# --- keyboard -----------------------------------------------------------------------------------

ALIASES = {"control": "ctrl", "option": "alt", "command": "cmd", "super": "cmd", "win": "cmd",
           "meta": "cmd", "return": "enter", "esc": "escape"}


XDO_NAMES = {"enter": "Return", "cmd": "super", "escape": "Escape", "tab": "Tab", "backspace": "BackSpace"}


def xdo_spec(spec):
    return "+".join(XDO_NAMES.get(ALIASES.get(k, k), k) for k in spec.lower().split("+"))


class XdoKeys:
    """Linux/X11: xdotool. The X server auto-repeats held keys by itself."""

    def press(self, spec):
        subprocess.run(["xdotool", "key", "--clearmodifiers", xdo_spec(spec)], check=False)

    def down(self, spec):
        subprocess.run(["xdotool", "keydown", xdo_spec(spec)], check=False)

    def up(self, spec):
        subprocess.run(["xdotool", "keyup", xdo_spec(spec)], check=False)


class PynputKeys:
    """macOS/Windows: pynput. Synthetic keys don't auto-repeat there, so `down` repeats them."""

    def __init__(self, repeat_hz):
        from pynput.keyboard import Controller, Key, KeyCode
        self.kb, self.Key, self.KeyCode = Controller(), Key, KeyCode
        self.repeat_hz, self._stop = repeat_hz, None

    def parse(self, spec):
        keys = []
        for name in spec.lower().split("+"):
            name = ALIASES.get(name, name)
            keys.append(getattr(self.Key, name) if hasattr(self.Key, name) else self.KeyCode.from_char(name))
        return keys

    def press(self, spec):
        keys = self.parse(spec)
        for k in keys:
            self.kb.press(k)
        for k in reversed(keys):
            self.kb.release(k)

    def down(self, spec):
        keys = self.parse(spec)
        for k in keys:
            self.kb.press(k)
        self._stop = threading.Event()

        def repeat():
            while not self._stop.wait(1 / self.repeat_hz):
                self.kb.press(keys[-1])

        threading.Thread(target=repeat, daemon=True).start()

    def up(self, spec):
        if self._stop:
            self._stop.set()
        for k in reversed(self.parse(spec)):
            self.kb.release(k)


def keyboard(cfg):
    return XdoKeys() if PLATFORM == "linux" else PynputKeys(cfg["repeat_hz"])


# --- handoff ------------------------------------------------------------------------------------

NO_WINDOW = 0x08000000 if PLATFORM == "windows" else 0  # CREATE_NO_WINDOW


def sh(cmd, wait=True):
    if not cmd:
        return 0
    if not wait:
        subprocess.Popen(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=PLATFORM != "windows", creationflags=NO_WINDOW)
        return 0
    return subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          check=False, creationflags=NO_WINDOW).returncode


def chime(cmd):
    if cmd == "beep" and PLATFORM == "windows":
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    elif cmd != "beep":
        sh(cmd)


def ensure(target):
    if target.get("check") and sh(target["check"]) != 0 and target.get("launch"):
        sh(target["launch"], wait=False)
        time.sleep(target.get("launch_wait", 5))


def wait_for_speech_end(chunks, cfg):
    """Block until the user starts and then stops talking (or a timeout)."""
    start, spoke, quiet = time.monotonic(), False, 0.0
    for chunk in chunks:
        elapsed = time.monotonic() - start
        if rms(chunk) >= cfg["threshold"]:
            spoke, quiet = True, 0.0
        else:
            quiet += CHUNK_SECONDS
        if (spoke and quiet >= cfg["silence"]) or elapsed >= cfg["max_seconds"]:
            return
        if not spoke and elapsed >= cfg["start_timeout"]:
            return


def make_handoff(cfg, chunks, keys, dry_run=False, log=print):
    target = cfg["targets"][cfg["target"]]

    def handoff():
        if dry_run:
            log(f"[dry-run] would hand off to '{cfg['target']}': {target}")
            return
        ensure(target)        # may start the app first
        chime(cfg.get("chime"))  # chime = "speak now"
        spec = target.get("keys", "")
        if target.get("mode") == "hold" and spec:
            keys.down(spec)
            try:
                wait_for_speech_end(chunks, cfg)
            finally:
                keys.up(spec)
        else:
            if spec:
                keys.press(spec)
            wait_for_speech_end(chunks, cfg)  # don't listen for the wake phrase while you dictate
        if target.get("end_keys"):
            keys.press(target["end_keys"])

    return handoff


# --- audio --------------------------------------------------------------------------------------

def audio_chunks(cfg):
    if cfg.get("record_cmd"):
        proc = subprocess.Popen(shlex.split(cfg["record_cmd"]), stdout=subprocess.PIPE)
        try:
            while chunk := proc.stdout.read(CHUNK_BYTES):
                if len(chunk) == CHUNK_BYTES:
                    yield chunk
        finally:
            proc.kill()
    else:
        import sounddevice as sd
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAMES) as stream:
            while True:
                data, _overflowed = stream.read(FRAMES)
                yield bytes(data)


# --- on / off / status (autostart) --------------------------------------------------------------

MAC_PLIST = Path.home() / "Library" / "LaunchAgents" / "dev.heyclaude.listener.plist"
WIN_STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "hey-claude.vbs"
PID_FILE = DATA / "hey-claude.pid"


def background_python():
    exe = Path(sys.executable)
    if PLATFORM == "windows" and (exe.parent / "pythonw.exe").exists():
        return exe.parent / "pythonw.exe"  # no console window
    return exe


def service(action):
    script = Path(__file__).resolve()
    if PLATFORM == "linux":
        unit = "hey-claude.service"
        if action == "on":
            return subprocess.call(["systemctl", "--user", "enable", "--now", unit])
        if action == "off":
            return subprocess.call(["systemctl", "--user", "disable", "--now", unit])
        return subprocess.call(["systemctl", "--user", "status", unit])

    if PLATFORM == "mac":
        if action == "on":
            MAC_PLIST.parent.mkdir(parents=True, exist_ok=True)
            MAC_PLIST.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>dev.heyclaude.listener</string>
  <key>ProgramArguments</key><array><string>{background_python()}</string><string>{script}</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Background</string>
  <key>StandardErrorPath</key><string>{DATA / "hey-claude.log"}</string>
</dict></plist>
""")
            return subprocess.call(["launchctl", "load", "-w", str(MAC_PLIST)])
        if action == "off":
            rc = subprocess.call(["launchctl", "unload", "-w", str(MAC_PLIST)])
            MAC_PLIST.unlink(missing_ok=True)
            return rc
        return subprocess.call("launchctl list | grep dev.heyclaude.listener", shell=True)

    # Windows: a hidden-launch script in the Startup folder + a PID file.
    if action == "on":
        WIN_STARTUP.write_text(
            f'CreateObject("WScript.Shell").Run """{background_python()}"" ""{script}""", 0, False\r\n'
        )
        subprocess.Popen([str(background_python()), str(script)], creationflags=NO_WINDOW)
        return 0
    if action == "off":
        WIN_STARTUP.unlink(missing_ok=True)
        if PID_FILE.exists():
            subprocess.call(["taskkill", "/PID", PID_FILE.read_text().strip(), "/F"], creationflags=NO_WINDOW)
            PID_FILE.unlink(missing_ok=True)
        return 0
    running = is_running()
    print(f"hey-claude is {'running' if running else 'stopped'}; autostart {'on' if WIN_STARTUP.exists() else 'off'}")
    return 0 if running else 3


def is_running():
    """Is the background listener running?"""
    if PLATFORM == "linux":
        cmd = ["systemctl", "--user", "is-active", "--quiet", "hey-claude.service"]
    elif PLATFORM == "mac":
        cmd = ["launchctl", "list", "dev.heyclaude.listener"]
    else:
        pid = PID_FILE.read_text().strip() if PID_FILE.exists() else ""
        return bool(pid) and pid in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True,
                                                   text=True, creationflags=NO_WINDOW).stdout
    return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0


def restart():
    if PLATFORM == "linux":
        return subprocess.call(["systemctl", "--user", "restart", "hey-claude.service"])
    service("off")
    return service("on")


# --- main ---------------------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?", default="run", choices=["run", "on", "off", "status", "settings"])
    ap.add_argument("--target", help="override the configured target (desktop, code, ...)")
    ap.add_argument("--dry-run", action="store_true", help="log detections, don't press any keys")
    ap.add_argument("--levels", action="store_true", help="print mic levels to tune 'threshold'")
    args = ap.parse_args()

    if args.command == "settings":
        import heyclaude_settings
        return heyclaude_settings.main()
    if args.command != "run":
        sys.exit(service(args.command))

    cfg = load_config()
    if args.target:
        cfg["target"] = args.target
    if cfg["target"] not in cfg["targets"]:
        sys.exit(f"unknown target {cfg['target']!r}; known: {', '.join(cfg['targets'])}")

    chunks = audio_chunks(cfg)
    if args.levels:
        for chunk in chunks:
            level = int(rms(chunk))
            print(f"{level:6d} {'#' * min(level // 50, 70)}", flush=True)

    DATA.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()))  # before the slow model load, so `off` works during it

    import vosk  # imported late so on/off/status/--levels work without it

    vosk.SetLogLevel(-1)
    model_path = Path(cfg["model"]).expanduser()
    if not model_path.exists():
        sys.exit(f"Vosk model not found at {model_path}; run the installer first")
    grammar = json.dumps([p.lower() for p in cfg["phrases"]] + ["[unk]"])
    rec = vosk.KaldiRecognizer(vosk.Model(str(model_path)), RATE, grammar)

    keys = None if args.dry_run else keyboard(cfg)
    listener = Listener(cfg, rec, make_handoff(cfg, chunks, keys, args.dry_run))
    print(f"hey-claude listening for {cfg['phrases']} → target '{cfg['target']}' ({PLATFORM})", flush=True)
    for chunk in chunks:
        listener.feed(chunk, time.monotonic())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
