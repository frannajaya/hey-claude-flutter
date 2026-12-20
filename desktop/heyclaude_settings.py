"""Settings page for hey-claude: `hey-claude settings`.

A one-page web UI served only on 127.0.0.1, under a random path so other sites and pages can't
reach it. Standard library only. It edits config.toml in place, keeping your comments, and stops by
itself once the page is closed. Shell commands in the config (check, launch, ...) can't be set here.
"""
import json
import os
import re
import secrets
import sys
import threading
import time
import tomllib
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import heyclaude as hc

IDLE_SECONDS = 180  # the page polls every 5 s, but browsers slow background tabs to once a minute
KEYS = re.compile(r"[a-z0-9_]+(\+[a-z0-9_]+)*")
HEADER = re.compile(r"\s*\[")


# --- config.toml --------------------------------------------------------------------------------

def _entry_end(lines, i):
    """Return (index after the `key = value` entry starting at line i, its trailing comment)."""
    for end in range(i + 1, len(lines) + 1):
        entry = "\n".join(lines[i:end])
        for cut in [m.start() for m in re.finditer("#", lines[end - 1])] + [None]:
            head = entry if cut is None else entry[:len(entry) - len(lines[end - 1]) + cut]
            try:
                tomllib.loads(head)
            except tomllib.TOMLDecodeError:
                continue
            return end, "" if cut is None else lines[end - 1][cut:]
    raise ValueError(f"can't parse line {i + 1} of the config")


def set_value(text, section, key, value):
    """Set `key` in `[section]` ("" = top level), leaving every other line alone."""
    entry = f"{key} = {json.dumps(value, ensure_ascii=False)}"  # JSON scalars and lists are valid TOML
    lines = text.splitlines()
    i = 0
    if section:
        header = re.compile(r"\s*\[\s*" + re.escape(section) + r"\s*\]\s*(#.*)?")
        i = next((n + 1 for n, line in enumerate(lines) if header.fullmatch(line)), None)
        if i is None:
            return "\n".join([*lines, "", f"[{section}]", entry]) + "\n"
    insert_at = i
    while i < len(lines) and not HEADER.match(lines[i]):
        if not lines[i].strip() or lines[i].lstrip().startswith("#"):
            i += 1
            continue
        end, comment = _entry_end(lines, i)
        if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
            lines[i:end] = [f"{entry}  {comment}" if comment else entry]
            return "\n".join(lines) + "\n"
        i = insert_at = end
    lines.insert(insert_at, entry)
    return "\n".join(lines) + "\n"


def current(cfg):
    return {
        "target": cfg["target"],
        "phrases": cfg["phrases"],
        "threshold": cfg["threshold"],
        "silence": cfg["silence"],
        "chime": bool(cfg.get("chime")),
        "targets": {name: {"keys": t.get("keys", ""), "end_keys": t.get("end_keys", "")}
                    for name, t in cfg["targets"].items()},
    }


def validate(new, cfg):
    """Return cleaned settings, or raise ValueError with a message for the user."""
    def number(name, low, high, kind):
        value = new.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{name.capitalize()} must be between {low} and {high}.")
        return kind(value)

    if new.get("target") not in cfg["targets"]:
        raise ValueError("Pick what Hey Claude should open.")
    phrases = new.get("phrases")
    if not isinstance(phrases, list) or not all(isinstance(p, str) for p in phrases):
        raise ValueError("Wake phrases must be text.")
    phrases = list(dict.fromkeys(" ".join(p.lower().split()) for p in phrases if p.strip()))
    if not phrases:
        raise ValueError("Add at least one wake phrase.")
    if not all(re.fullmatch(r"[^\W\d_]+(?:['\- ][^\W\d_]+)*", p) for p in phrases):
        raise ValueError("Wake phrases can only contain words, without digits or punctuation.")
    targets = {}
    if not isinstance(new.get("targets"), dict):
        raise ValueError("Shortcuts are missing.")
    for name, t in new["targets"].items():
        if name not in cfg["targets"] or not isinstance(t, dict):
            raise ValueError(f"Unknown target: {name}")
        targets[name] = {}
        for field in ("keys", "end_keys"):
            spec = re.sub(r"\s+", "", str(t.get(field, "")).lower())
            # An empty shortcut is only kept where the config already has one.
            if spec and not KEYS.fullmatch(spec) or (
                    not spec and field == "keys" and cfg["targets"][name].get("keys")):
                raise ValueError("Write shortcuts like ctrl+alt+space.")
            targets[name][field] = spec
    return {"target": new["target"], "phrases": phrases, "threshold": number("threshold", 1, 32767, int),
            "silence": number("silence", 0.3, 10, float), "chime": bool(new.get("chime")), "targets": targets}


def save(new, path=None):
    path = path or hc.CONFIG
    cfg = hc.load_config(path)
    old, new = current(cfg), validate(new, cfg)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for key in ("target", "phrases", "threshold", "silence"):  # write only what changed
        if new[key] != old[key]:
            text = set_value(text, "", key, new[key])
    if new["chime"] != old["chime"]:
        text = set_value(text, "", "chime", hc.DEFAULTS["chime"] if new["chime"] else "")
    for name, t in new["targets"].items():
        for key, value in t.items():
            if value != old["targets"][name][key]:
                text = set_value(text, f"targets.{name}", key, value)

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        # Unusual layouts (inline tables, dotted keys) could defeat the line editor: check the result.
        try:
            ok = current(hc.load_config(tmp)) == {**old, **new, "targets": {**old["targets"], **new["targets"]}}
        except tomllib.TOMLDecodeError:
            ok = False
        if not ok:
            raise ValueError(f"Couldn't update {path} safely, so nothing was saved. Edit it by hand.")
        os.replace(tmp, path.resolve())  # resolve: keep a symlinked config a symlink
    finally:
        tmp.unlink(missing_ok=True)


# --- server -------------------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, body, status=200, kind="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        prefix = f"/{self.server.token}/"
        if not secrets.compare_digest(self.path[:len(prefix)].encode(), prefix.encode()):
            self.reply({"error": "Not found"}, 404)
            return None
        self.server.seen = time.monotonic()
        return self.path[len(prefix):]

    def do_GET(self):
        route = self.route()
        if route == "":
            self.reply(PAGE, kind="text/html")
        elif route == "settings":
            try:
                self.reply({**current(hc.load_config(hc.CONFIG)), "running": hc.is_running(), "path": str(hc.CONFIG)})
            except (OSError, ValueError) as e:
                self.reply({"error": f"Can't read {hc.CONFIG}: {e}"}, 500)
        elif route == "status":
            self.reply({"running": hc.is_running()})
        elif route == "levels":
            self.levels()
        elif route is not None:
            self.reply({"error": "Not found"}, 404)

    def do_POST(self):
        route = self.route()
        if route is None:
            return
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 65536)))
            if not isinstance(body, dict):
                raise ValueError("Bad request")
            with self.server.lock:
                if route == "settings":
                    save(body)
                    restarted = hc.is_running()
                    if restarted and hc.restart() != 0:
                        raise ValueError("Saved, but Hey Claude couldn't be restarted.")
                    self.reply({"restarted": restarted})
                elif route == "power":
                    if hc.service("on" if body.get("on") else "off") != 0:
                        raise ValueError("Couldn't change it. Have you run the installer?")
                    self.reply({})
                else:
                    self.reply({"error": "Not found"}, 404)
        except (OSError, ValueError) as e:
            self.reply({"error": str(e)}, 400)

    def levels(self):
        """Stream live mic levels (server-sent events) until the page disconnects."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            chunks = hc.audio_chunks(hc.load_config(hc.CONFIG))
            try:
                for chunk in chunks:
                    self.server.seen = time.monotonic()
                    self.wfile.write(f"data: {int(hc.rms(chunk))}\n\n".encode())
            finally:
                chunks.close()  # releases the mic
            self.wfile.write(b"event: failed\ndata: -\n\n")
        except ConnectionError:
            pass  # page closed or test stopped
        except Exception as e:  # PortAudio and missing-tool errors vary by platform
            print(f"mic test failed: {e}", file=sys.stderr)
            try:
                self.wfile.write(b"event: failed\ndata: -\n\n")
            except ConnectionError:
                pass


def make_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.token = secrets.token_urlsafe(24)
    server.lock = threading.Lock()
    server.seen = time.monotonic()
    server.url = f"http://127.0.0.1:{server.server_port}/{server.token}/"
    return server


def main(open_browser=True):
    server = make_server()

    def stop_when_idle():
        while time.monotonic() - server.seen < IDLE_SECONDS:
            time.sleep(5)
        server.shutdown()

    threading.Thread(target=stop_when_idle, daemon=True).start()
    print(f"Settings: {server.url}\nThis stops by itself after you close the page (or press Ctrl+C).", flush=True)
    if open_browser:
        webbrowser.open(server.url)
    server.serve_forever()


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hey Claude settings</title>
<link rel="icon" href="data:,">
<style>
  :root { color-scheme: light dark;
    --bg: light-dark(#f6f7f9, #17191c); --card: light-dark(#fff, #212428); --text: light-dark(#1c2024, #eceef0);
    --muted: light-dark(#5c656e, #a3abb3); --line: light-dark(#d5dade, #3a3f45);
    --accent: light-dark(#1f6f5c, #6cc5ac); --on-accent: light-dark(#fff, #10231e); --bad: light-dark(#b3261e, #ff9b92); }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 16px/1.5 system-ui, sans-serif; }
  main { max-width: 620px; margin: 0 auto; padding: 32px 16px 0; }
  h1 { font-size: 26px; margin: 0; }
  h2 { font-size: 17px; margin: 0 0 12px; }
  section, .power { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 20px; margin-top: 16px; }
  .power, .row { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
  label { display: block; }
  .field + .field, .row + .field, .field + .row { margin-top: 16px; }
  .field > label, .name { font-weight: 600; }
  .hint { color: var(--muted); font-size: 14px; margin: 4px 0 0; }
  input[type=text], input[type=number] { width: 100%; margin-top: 6px; padding: 9px 11px; font: inherit; color: inherit;
    background: var(--bg); border: 1px solid var(--line); border-radius: 7px; }
  input[type=number] { width: 100px; margin: 0; }
  input[type=radio], input[type=checkbox] { width: 18px; height: 18px; accent-color: var(--accent); flex: none; }
  .choice { display: flex; gap: 10px; align-items: center; padding: 6px 0; }
  input[type=range] { width: 100%; margin: 10px 0 0; accent-color: var(--accent); }
  .meter { height: 10px; background: var(--line); border-radius: 5px; overflow: hidden; margin-top: 12px; }
  .meter div { height: 100%; width: 0; background: var(--muted); }
  .meter div.loud { background: var(--accent); }
  button { font: inherit; font-weight: 600; padding: 9px 18px; border-radius: 7px; border: 1px solid var(--line);
    background: transparent; color: inherit; cursor: pointer; white-space: nowrap; }
  button.primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
  button:disabled { opacity: .5; cursor: default; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  footer { position: sticky; bottom: 0; display: flex; align-items: center; justify-content: space-between; gap: 16px;
    padding: 16px 0; margin-top: 16px; background: var(--bg); }
  #message { margin: 0; overflow-wrap: anywhere; }
  #message.bad { color: var(--bad); }
  #path { overflow-wrap: anywhere; }
</style>
</head>
<body>
<main>
  <h1>Hey Claude settings</h1>
  <div class="power">
    <div><div class="name" id="state">Checking…</div><p class="hint">When on, it also starts when you log in.</p></div>
    <button type="button" id="power" disabled>Turn on</button>
  </div>
  <form id="form">
    <section>
      <h2>When it hears you, open</h2>
      <div id="targets" role="radiogroup" aria-label="When it hears you, open"></div>
      <div class="field" style="margin-top:12px">
        <label for="keys">Shortcut to press</label>
        <input type="text" id="keys" autocomplete="off" spellcheck="false">
        <p class="hint" id="keys-hint"></p>
      </div>
      <label class="choice" style="margin-top:8px"><input type="checkbox" id="send"> Press Enter to send when I stop talking</label>
    </section>
    <section>
      <h2>Listening</h2>
      <div class="field">
        <label for="phrases">Wake phrases</label>
        <input type="text" id="phrases" autocomplete="off" spellcheck="false">
        <p class="hint">Separate with commas. If it misses you, add a phrase that sounds close, such as “hey cloud”.</p>
      </div>
      <div class="field">
        <div class="row"><label class="name" for="threshold">Sound threshold: <span id="threshold-value"></span></label>
          <button type="button" id="test">Test mic</button></div>
        <div class="meter" aria-hidden="true"><div id="level"></div></div>
        <input type="range" id="threshold" min="50" max="3000" step="10">
        <p class="hint" id="mic-hint">Quieter sound is ignored. Test the mic, then set this above your room noise and below your voice.</p>
      </div>
      <div class="row">
        <div><label class="name" for="silence">Pause that ends dictation</label><p class="hint">Seconds of quiet, from 0.3 to 10.</p></div>
        <input type="number" id="silence" min="0.3" max="10" step="0.1" required>
      </div>
      <label class="choice" style="margin-top:12px"><input type="checkbox" id="chime"> Play a chime when it’s ready for you to speak</label>
    </section>
    <footer>
      <p id="message" role="status"></p>
      <button class="primary" id="save" disabled>Save</button>
    </footer>
  </form>
  <p class="hint" style="padding-bottom:24px">Saved to <span id="path"></span></p>
</main>
<script>
const $ = id => document.getElementById(id);
const NAMES = {desktop: "Claude Desktop", code: "Claude Code (in a terminal)"};
let cfg, running, mic, busy = false;

async function api(path, body) {
  let r;
  try { r = await fetch(path, body && {method: "POST", body: JSON.stringify(body)}); }
  catch { throw new Error("This page has disconnected. Run “hey-claude settings” again."); }
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);
  return data;
}
function say(text, bad = false) { $("message").textContent = text; $("message").className = bad ? "bad" : ""; }
function showPower(on) {
  running = on;
  $("state").textContent = on ? "Hey Claude is on" : "Hey Claude is off";
  $("power").textContent = on ? "Turn off" : "Turn on";
  $("power").disabled = busy;
}
function showTarget() {
  const t = cfg.targets[cfg.target];
  $("keys").value = t.keys;
  $("send").checked = !!t.end_keys;
  $("keys-hint").textContent = cfg.target === "desktop"
    ? "Must match the Quick Entry dictation shortcut in Claude Desktop’s settings."
    : cfg.target === "code" ? "Held down while you speak. Run /voice once in Claude Code first." : "";
}
function showThreshold() { $("threshold-value").textContent = $("threshold").value; }
function changed() { $("save").disabled = busy; say("Not saved yet"); }

async function load() {
  cfg = await api("settings");
  for (const name of Object.keys(cfg.targets)) {
    const label = document.createElement("label"), input = document.createElement("input");
    label.className = "choice";
    Object.assign(input, {type: "radio", name: "target", value: name, checked: name === cfg.target});
    input.onchange = () => { cfg.target = name; showTarget(); };
    label.append(input, NAMES[name] || name);
    $("targets").append(label);
  }
  $("phrases").value = cfg.phrases.join(", ");
  $("threshold").max = Math.max(3000, cfg.threshold);
  $("threshold").min = Math.min(50, cfg.threshold);
  $("threshold").step = cfg.threshold % 10 ? 1 : 10;
  $("threshold").value = cfg.threshold;
  $("silence").value = cfg.silence;
  $("chime").checked = cfg.chime;
  $("path").textContent = cfg.path;
  showTarget(); showThreshold(); showPower(cfg.running);
  setInterval(async () => {
    if (busy) return;
    try { const s = await api("status"); if (!busy) showPower(s.running); } catch (e) { say(e.message, true); }
  }, 5000);
}
$("keys").oninput = () => { cfg.targets[cfg.target].keys = $("keys").value; };
$("send").onchange = () => {
  const t = cfg.targets[cfg.target];
  t.end_keys = $("send").checked ? "enter" : "";
};
$("threshold").oninput = showThreshold;
$("form").addEventListener("input", changed);
$("form").onsubmit = async e => {
  e.preventDefault();
  busy = true; $("save").disabled = $("power").disabled = true; say("Saving…");
  try {
    const r = await api("settings", {target: cfg.target, phrases: $("phrases").value.split(","),
      threshold: +$("threshold").value, silence: +$("silence").value, chime: $("chime").checked, targets: cfg.targets});
    say(r.restarted ? "Saved. Hey Claude restarted with the new settings." : "Saved");
  } catch (err) { say(err.message, true); $("save").disabled = false; }
  busy = false; $("power").disabled = false;
};
$("power").onclick = async () => {
  const on = !running;
  busy = true; $("power").disabled = true;
  try { await api("power", {on}); running = on; } catch (e) { say(e.message, true); }
  busy = false; showPower(running);
};
function stopMic() {
  mic?.close(); mic = null;
  $("test").textContent = "Test mic"; $("level").style.width = 0;
}
$("test").onclick = () => {
  if (mic) return stopMic();
  $("test").textContent = "Stop";
  mic = new EventSource("levels");
  mic.onmessage = e => {
    const t = $("threshold");
    $("level").style.width = Math.max(0, Math.min(100, 100 * (e.data - t.min) / (t.max - t.min))) + "%";
    $("level").className = +e.data >= +t.value ? "loud" : "";
  };
  const failed = () => { stopMic(); say("Couldn’t read the microphone.", true); };
  mic.addEventListener("failed", failed);
  mic.onerror = failed;
};
load().catch(e => say(e.message, true));
</script>
</body>
</html>
"""
