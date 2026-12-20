# Hey Claude

Say **"Hey Claude"** and Claude's own voice input starts, like "Hey Siri" or "OK Google". Works on **Linux, macOS, Windows and Android**.

A tiny background listener hears the wake phrase on your device, plays a chime, then hands off to Claude:

| Platform | Opens |
|---|---|
| Linux / macOS / Windows | **Claude Desktop** dictation (presses its Quick Entry dictation shortcut), or **Claude Code** voice mode (holds <kbd>Space</kbd> while you speak) |
| Android | Your **default digital assistant** (set it to Claude), or **the Claude app** |

It runs offline and needs no API keys. Audio below a noise threshold is never decoded, so it uses almost no CPU while idle. Wake-phrase audio never leaves your device.

## Desktop

**Linux (X11)**
```bash
sudo apt install alsa-utils xdotool unzip curl python3-venv
```
```bash
./desktop/install.sh
```

**macOS** (needs Python 3.11+, e.g. `brew install python`)
```bash
./desktop/install.sh
```
On first run, allow **Microphone** and **Accessibility** for the hey-claude Python in System Settings → Privacy & Security.

**Windows** (needs Python 3.11+ from python.org)
```powershell
powershell -ExecutionPolicy Bypass -File desktop\install.ps1
```

Then, on any desktop:

1. **Claude Desktop:** Settings → set the **Quick Entry dictation shortcut** to <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd>, or put your own combo in `config.toml`.
2. **Claude Code (optional):** run `/voice` once, or set `"voiceEnabled": true` in `~/.claude/settings.json`, and set `target = "code"` in `config.toml`.
3. Try it in the foreground first: `hey-claude --dry-run` (it only logs what it hears).
4. Turn it on, including at login: `hey-claude on`. Turn it off with `hey-claude off`; check it with `hey-claude status`.

### Settings

```bash
hey-claude settings
```
This opens a settings page in your browser: what to open, the shortcut, wake phrases, mic threshold (with a live level meter), pause length, chime, and on/off. On Linux it's also in your app menu as **Hey Claude Settings**. The page is served only on your own computer and stops after you close it. Saving restarts the listener if it's on.

You can also edit `config.toml` by hand; the page keeps your comments. It lives in `~/.config/hey-claude/` (Linux), `~/Library/Application Support/hey-claude/` (macOS) or `%LOCALAPPDATA%\hey-claude\` (Windows). See [config.example.toml](desktop/config.example.toml).

### Tuning
- `hey-claude settings` → **Test mic**, or `hey-claude --levels`, shows live mic levels. Set `threshold` between your room noise and your voice.
- If "Hey Claude" is missed, add near-miss phrases, e.g. `phrases = ["hey claude", "hey cloud"]`.
- Start speaking after the chime. Words spoken before the chime aren't passed on.

## Android

Get the APK from CI (the `hey-claude-debug-apk` artifact), or build it yourself:
```bash
android/fetch-model.sh
```
```bash
cd android && gradle assembleDebug
```
You can also open `android/` in Android Studio, which sets up Gradle for you.

In the app:
1. Allow microphone and notifications.
2. Allow **Display over other apps**, so it can open Claude while you're in another app. Without it you get a "Tap to talk" notification instead.
3. Set **Claude as the default digital assistant** (or pick "The Claude app").
4. Turn off battery optimisation for Hey Claude. Some brands kill background apps anyway; see [dontkillmyapp.com](https://dontkillmyapp.com).
5. Flip the switch. Add the **Hey Claude** Quick Settings tile for one-tap on/off.

Android 14+ doesn't allow microphone services to start at boot, so turn it on once after each reboot.

## Resource use

- **Desktop:** one Python process (about 165 MB RAM with the small Vosk model, which is mostly the model itself; around 2% CPU of one core while listening). On Linux, the systemd unit caps it at 300 MB and 50% of one CPU.
- **Android:** one foreground service. It decodes audio only while there's sound.

## Limitations

- On Linux, key injection needs X11 or XWayland apps. Native Wayland support is planned.
- The bundled Vosk model is English. Point `model` (desktop) at another Vosk model for other languages.
- iOS doesn't allow third-party always-on wake words. Use "Hey Siri, ask Claude" with a Shortcut instead.

## Project layout

```
desktop/   heyclaude.py, heyclaude_settings.py (settings page), installers (install.sh, install.ps1), systemd unit, tests
android/   Kotlin app: WakeService, WakeDetector, Handoff, MainActivity, tile
plan.md    roadmap (Flutter chat app is an optional later track)
```

## Working on this with Claude Code

Keep prompts small: one task, and the file if you know it, e.g. "add a volume setting to `heyclaude_settings.py`". [CLAUDE.md](CLAUDE.md) already gives Claude the project context, so you don't need to repeat it, and short prompts use fewer tokens.

## License

MIT. Vosk is Apache-2.0.
