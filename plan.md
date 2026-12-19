# Hey Claude — Implementation Plan

A "Hey Claude" wake phrase for **Linux, macOS, Windows and Android** that hands off to Claude's own voice input (Tracks A and C). The sections from §1 on describe the optional Flutter chat app (Track B).

- **License:** MIT (public repository)
- **Languages:** Python 3.11+ (desktop listener), Kotlin (Android); Dart/Flutter only for the optional Track B
- **Targets:** Linux (X11), macOS, Windows, Android (API 26+)
- **Later:** iOS via a Siri Shortcut, conversation sync, optional hub for running Claude Code from the phone

---

## Status (2026-12-20)

| Track | Platforms | State |
|---|---|---|
| **A: desktop listener** (`desktop/`) | Linux (X11), macOS, Windows | ✅ Implemented. Unit tests pass, verified live on Linux; macOS/Windows covered by CI tests only |
| **C: Android app** (`android/`) | Android 8+ (API 26) | ✅ Implemented in Kotlin. Not built locally (no Android SDK here); CI builds the APK |
| B: Flutter chat app (Phases 0–9 below) | — | ⏸ Optional / later. A and C already deliver the main goal with far less overhead |

### What the original plan was missing
1. **Handoff to Claude's own voice input.** The plan only built its own STT + API client. The main use case is "say *Hey Claude* and Claude's own voice starts": Claude Desktop's Quick Entry dictation shortcut, Claude Code's hold-to-talk voice mode (`voiceEnabled`, hold <kbd>Space</kbd>), or the Claude Android app / default assistant.
2. **A resource budget for the always-on part.** A hidden Flutter window plus Porcupine uses about 150 MB of RAM on top of the UI. The listeners are now small: one Python process on desktop and one foreground service on Android, and they decode audio only when there's sound.
3. **A wake word without keys.** Porcupine needs an AccessKey plus a custom model. Both tracks use **Vosk with a grammar limited to the wake phrase**, offline and with no account.
4. **Platform details:** key injection (xdotool / pynput), autostart (systemd / LaunchAgent / Startup folder), Android background limits (overlay permission to open Claude, a tap-to-talk notification fallback, battery optimisation, Quick Settings tile).
5. **Turning it on and off:** `hey-claude on|off|status` on desktop; a switch, notification Stop action and Quick Settings tile on Android.

## Track A: desktop listener (Linux, macOS, Windows)

```
mic (16 kHz mono) ──► energy gate ──► Vosk (grammar: "hey claude") ──► chime ──► handoff
 arecord / sounddevice   drops silence   runs only while there's sound         │
                                                                               ├─ desktop: ensure Claude Desktop runs, press its
                                                                               │           Quick Entry dictation shortcut
                                                                               └─ code:    focus/open a terminal running `claude`,
                                                                                           hold Space while you speak, release on silence
```

| | Linux | macOS | Windows |
|---|---|---|---|
| Audio | `arecord` | `sounddevice` | `sounddevice` |
| Keys | `xdotool` (X server auto-repeat) | `pynput` + own repeat thread | `pynput` + own repeat thread |
| Autostart | systemd user unit | LaunchAgent plist | Startup-folder `.vbs` (hidden `pythonw`) |
| Install | `desktop/install.sh` | `desktop/install.sh` | `desktop/install.ps1` |
| Permissions | — | Microphone + Accessibility | — |

- One file, `desktop/heyclaude.py`: stdlib + `vosk` (+ `sounddevice`, `pynput` on macOS/Windows). Per-platform defaults are in `TARGETS`.
- Config: `config.toml` (see `desktop/config.example.toml`). Targets are shell commands plus key combos, so other voice front ends can be added without code changes.
- Next: Wayland key injection (`ydotool` / portal), a signed macOS `.app` / Windows `.exe` (PyInstaller), and an optional tray indicator.

## Track C: Android app (Kotlin, native)

- `WakeService`: foreground service (type `microphone`) running `AudioRecord` → `WakeDetector` (the same energy gate + Vosk grammar as desktop).
- On wake: chime → `Handoff` opens **the default digital assistant** (`ACTION_VOICE_COMMAND` / `ACTION_ASSIST`; set Claude as the default assistant) or **the Claude app** (`com.anthropic.claude`). The mic is released for `pauseSeconds` so Claude can use it.
- Opening an app from the background needs "Display over other apps". Without it, a heads-up "Tap to talk to Claude" notification is shown.
- UI: one settings screen (no AndroidX, no layout XML), a Quick Settings tile, and a Stop action in the notification.
- Limits: Android 14+ doesn't allow microphone services to start at boot, so turn it on once after a reboot (tile or app). The app restarts the service when opened if the system killed it.
- Next: a release signing config in CI, F-Droid metadata, and optional on-device tests on Pixel + Samsung/Xiaomi.

---

## 1. Goals and non-goals

### Goals
1. A wake word that is always listening on both platforms, detected on the device.
2. Speech to text on the device after the wake word, ending when the user stops talking.
3. Answers streamed from the Claude API (Messages API, streaming), shown on screen and optionally spoken.
4. **Linux only:** start Claude Code with the spoken prompt (interactive terminal, or headless `claude -p`).
5. Users bring their own Claude API key and wake word access key. **No secrets in the repository.**
6. Runs in the background: tray icon + autostart on Linux, foreground service on Android.

### Non-goals (v1)
- No backend, no accounts, no syncing between devices.
- No Claude Code on Android.
- No always-on wake word on iOS (Apple doesn't allow it; see Phase 9).

---

## 2. Architecture

```
┌──────────────────────────── Flutter app (one codebase) ────────────────────────────┐
│                                                                                     │
│  WakeEngine ──► SpeechCapture ──► IntentRouter ──┬─► ClaudeApiClient ──► Responder │
│  (interface)     (interface)      (chat | code)  │    (streaming)         (UI/TTS)  │
│                                                  └─► ClaudeCodeLauncher (Linux)    │
│                                                                                     │
│  Settings / SecretStore / History (local)                                           │
└─────────────────────────────────────────────────────────────────────────────────────┘
        │ Android: foreground service + mic          │ Linux: tray + autostart
```

Each part sits behind a Dart interface, so the engine on each platform (or a later replacement) can be swapped without touching the rest.

| Interface | Linux implementation | Android implementation |
|---|---|---|
| `WakeEngine` | Porcupine (`porcupine_flutter`) | Porcupine (`porcupine_flutter`) |
| `SpeechCapture` | Mic recording (`record`) + whisper.cpp via `dart:ffi` | Android `SpeechRecognizer` (`speech_to_text`); whisper.cpp later |
| `Speaker` (TTS) | Piper (started as a separate process), fallback `spd-say` | `flutter_tts` |
| `SecretStore` | `flutter_secure_storage` (libsecret) | `flutter_secure_storage` (Keystore) |
| `BackgroundHost` | `tray_manager` + `window_manager` + autostart `.desktop` | Foreground service (`flutter_foreground_task` or small Kotlin service) |
| `ClaudeCodeLauncher` | Starts `claude` in a terminal / `claude -p` | — (hidden) |

### Flow
1. `WakeEngine` fires → play a chime → `SpeechCapture.listen()` (stops after about 1.2 s of silence, 30 s at most).
2. `IntentRouter` decides between chat and code mode: the mode set in settings, or a spoken prefix ("code: …", "in project X …").
3. **Chat:** `ClaudeApiClient.stream(messages)` → `Responder` shows the text as it arrives and speaks it when done (if enabled).
4. **Code (Linux):** `ClaudeCodeLauncher` runs in a project folder from the allowlist, either:
   - `interactive`: `<terminal> -- claude "<prompt>"`, or
   - `headless`: `claude -p "<prompt>" --output-format stream-json`, with the output streamed into the UI.
5. The exchange is saved to local history (SQLite via `drift`, or plain JSON for v1).

---

## 3. Repository layout

```
hey-claude/
├── LICENSE                       # MIT
├── README.md                     # what it is, screenshots, install, setup keys
├── CONTRIBUTING.md
├── SECURITY.md                   # how to report issues; key handling notes
├── CODE_OF_CONDUCT.md
├── plan.md                       # this file
├── pubspec.yaml
├── analysis_options.yaml         # flutter_lints + stricter rules
├── .gitignore                    # build/, .env*, *.ppn (user-supplied), keystores
├── lib/
│   ├── main.dart
│   ├── app/                      # app shell, routing, theme
│   ├── core/
│   │   ├── wake/                 # WakeEngine + porcupine_wake_engine.dart
│   │   ├── speech/               # SpeechCapture + whisper_ffi/, android_stt.dart
│   │   ├── claude/               # ClaudeApiClient, SSE parser, models
│   │   ├── code/                 # ClaudeCodeLauncher (Linux)
│   │   ├── tts/                  # Speaker implementations
│   │   ├── router/               # IntentRouter
│   │   ├── storage/              # SecretStore, Settings, History
│   │   └── pipeline.dart         # ties the pieces together as a state machine
│   ├── platform/
│   │   ├── linux/                # tray, autostart, terminal detection
│   │   └── android/              # foreground service bridge
│   └── ui/                       # onboarding, settings, conversation, status
├── native/
│   └── whisper/                  # whisper.cpp as a git submodule + CMake glue
├── linux/                        # Flutter Linux runner (CMake links whisper)
├── android/                      # Flutter Android runner + Kotlin service if needed
├── assets/
│   ├── sounds/                   # chime / done / error
│   └── wakeword/README.md        # how to make & place your own .ppn files (none committed)
├── test/                         # unit tests (router, SSE parser, pipeline with fakes)
├── integration_test/             # flows on device/emulator
├── tool/                         # scripts: download whisper model, package AppImage
└── .github/
    ├── workflows/ci.yml          # analyze, test, build linux + apk
    ├── workflows/release.yml     # on tag: build & attach APK + Linux tarball/AppImage
    ├── dependabot.yml
    └── ISSUE_TEMPLATE/
```

---

## 4. Key dependencies

| Need | Package / tool | Notes |
|---|---|---|
| Wake word | `porcupine_flutter` (Picovoice) | Each user needs their own free AccessKey. Custom "Hey Claude" models are made in Picovoice Console, **one file per platform**. |
| Audio recording | `record` | Mono 16 kHz PCM for whisper |
| Speech to text (Linux) | whisper.cpp (`native/whisper`) via `dart:ffi` | Default model `ggml-base.en` / `ggml-small` (multilingual for Indonesian). The model is downloaded on first run, not committed. |
| Speech to text (Android) | `speech_to_text` | Uses the phone's built-in recognizer; works offline if the language pack is installed |
| HTTP + streaming | `http` (or `dio`) + small SSE parser written for this app | Messages API with `stream: true` |
| Secrets | `flutter_secure_storage` | Linux needs `libsecret-1-dev` to build |
| Settings | `shared_preferences` | |
| History | `drift` (SQLite) | Plain JSON is enough for v1 if quicker |
| Tray / window | `tray_manager`, `window_manager` | Linux |
| Background (Android) | `flutter_foreground_task` | Foreground service type `microphone` |
| TTS | `flutter_tts` (Android), Piper (Linux) | Piper voice model downloaded on first use |
| Notifications | `flutter_local_notifications` | Short answer previews |
| State management | `riverpod` | |
| Lint / test | `flutter_lints`, `mocktail` | |

> Before Phase 1, check the latest version of each package and the Claude API model names. Pin versions in `pubspec.yaml`.

---

## 5. Phases

Each phase ends with a **Done when** checklist. Phases 0–5 make up the MVP.

### Phase 0 — Repository & public project setup
- [ ] Create the public GitHub repo `hey-claude` with the MIT `LICENSE` (copyright Fran Na Jaya).
- [ ] `flutter create --platforms=linux,android --org dev.<yourhandle> hey_claude`.
- [ ] Add `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue templates.
- [ ] `.gitignore`: build outputs, `.env*`, `*.ppn`, `*.ggml`/`*.bin` models, `android/key.properties`, `*.jks`.
- [ ] Enable GitHub secret scanning + push protection; add a `gitleaks` step to CI.
- [ ] Turn on `analysis_options.yaml` with strict rules.
- [ ] CI (`ci.yml`): `flutter analyze`, `flutter test`, `flutter build linux`, `flutter build apk --debug`.

**Done when:** an empty app builds in CI for both platforms, and the repo is public with the license detected by GitHub.

### Phase 1 — Core layer (pure Dart, test first)
- [ ] Define the interfaces: `WakeEngine`, `SpeechCapture`, `Speaker`, `SecretStore`, `ClaudeCodeLauncher`.
- [ ] `ClaudeApiClient`:
  - `POST /v1/messages` with headers `x-api-key`, `anthropic-version`, `content-type`.
  - `stream: true` → SSE parser handling `message_start`, `content_block_delta`, `message_stop`, `error`, and `ping`.
  - Configurable model, `max_tokens`, system prompt ("You are a voice assistant; answer briefly in plain speech unless asked otherwise").
  - Retries with backoff on 429/5xx/overloaded; clear error messages for 401 (wrong key).
- [ ] `IntentRouter`: settings default + spoken prefixes ("code …", "chat …", "in project <name> …").
- [ ] `Pipeline` state machine: `idle → listening → transcribing → thinking → speaking → idle`, with cancel and timeout.
- [ ] Unit tests with fakes for every interface; SSE parser tests using recorded sample streams.

**Done when:** `flutter test` passes; a debug screen with a text box can send a typed prompt and stream back the answer on both platforms.

### Phase 2 — Settings, secrets, onboarding UI
- [ ] Onboarding: enter Claude API key (tested with a tiny request), Picovoice AccessKey, pick the wake word file, choose language.
- [ ] Settings: model, voice reply on/off, default mode (chat/code), silence timeout, mic sensitivity, theme.
- [ ] Keys go only into `SecretStore`; never logged, never shown after saving (only the last 4 characters).
- [ ] Conversation screen: streaming text, history list, copy and share buttons.

**Done when:** a fresh install walks through setup and keys survive restarts; nothing secret ends up in logs or shared preferences.

### Phase 3 — Wake word (both platforms)
- [ ] `PorcupineWakeEngine` using `porcupine_flutter`; load the right `.ppn` for each platform from app storage (the user imports it; nothing is committed).
- [ ] Until the user has a custom "Hey Claude" model, fall back to a built-in keyword (e.g. "Computer" / "Jarvis").
- [ ] Sensitivity slider; chime on detection; ignore new detections for ~2 s afterwards so it doesn't fire twice.
- [ ] Doc: `assets/wakeword/README.md` — how to train "Hey Claude" in Picovoice Console and export the Linux and Android files.

**Done when:** saying the wake word fires the chime reliably on both platforms, with no more than one false trigger per hour of normal background noise.

### Phase 4 — Speech to text
**Linux (whisper.cpp)**
- [ ] Add whisper.cpp as a git submodule in `native/whisper`; build it as a shared library with the Linux CMake.
- [ ] `dart:ffi` bindings: load the model once, run transcription in a background isolate.
- [ ] Record with `record` (16 kHz mono), use simple energy-based voice detection to tell when the user stopped talking.
- [ ] `tool/download_model.dart`: downloads the chosen model into the app's data folder and checks its checksum.

**Android**
- [ ] `speech_to_text` with silence detection; language taken from settings (en-US / id-ID).
- [ ] Handle permission denial, no recognizer installed, and no network (tell the user to install the offline language pack).

**Done when:** a 5-second spoken sentence is transcribed correctly in English and Indonesian; on Linux it takes under 2 s with the base model on a typical CPU.

### Phase 5 — End-to-end pipeline + background running (MVP)
**Linux**
- [ ] Tray icon (listening / busy / paused); menu: Pause listening, Open, Settings, Quit.
- [ ] Autostart: write `~/.config/autostart/hey-claude.desktop` (toggle in settings).
- [ ] A small popup with the streaming answer appears on wake; desktop notification when the window is hidden.
- [ ] Piper TTS: download the voice on first use, start it as a separate process, play the audio; cancel speaking if the wake word fires again.

**Android**
- [ ] Foreground service with `foregroundServiceType="microphone"`, permanent notification with Pause/Stop.
- [ ] Permissions: `RECORD_AUDIO`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MICROPHONE`, `POST_NOTIFICATIONS`, `RECEIVE_BOOT_COMPLETED` (optional start on boot).
- [ ] Ask the user to turn off battery optimization; link to dontkillmyapp.com for phone brands that kill background apps.
- [ ] `flutter_tts` for spoken answers; respect audio focus (pause when a call or music is playing).

**Done when:** on both platforms you can say "Hey Claude, what's the weather like on Mars?" with the app in the background and hear the answer, and it still works after 8 hours running.

### Phase 6 — Claude Code mode (Linux)
- [ ] Settings: project allowlist (name → folder), terminal command (detect `kitty`, `gnome-terminal`, `konsole`, `alacritty`, `wezterm`, `x-terminal-emulator`), default launch mode.
- [ ] Interactive: `<terminal> --working-directory <dir> -- claude "<prompt>"`, handling each terminal's own flags.
- [ ] Headless: `claude -p "<prompt>" --output-format stream-json` in `<dir>`, parse the streamed events into the UI; spoken summary at the end.
- [ ] Safety:
  - Only run in folders on the allowlist.
  - Never add flags that skip permission prompts.
  - Headless runs use only the tools allowed in the project's own Claude Code settings.
  - Show the transcribed prompt and ask for a confirm (voice "yes" or click) before running, on by default.
- [ ] Check that the `claude` CLI is installed and logged in; if not, show how to install it.

**Done when:** "Hey Claude, code in project us-stock: summarise the last 5 commits" opens a terminal (or streams headless output) in the right folder.

### Phase 7 — Quality, testing, accessibility
- [ ] Integration tests: pipeline with fake engines on the Linux desktop and an Android emulator.
- [ ] Test on real devices: at least two Android brands (e.g. Pixel + Samsung/Xiaomi), Ubuntu GNOME (Wayland) and KDE.
- [ ] Measure battery use (Android) and idle CPU (Linux); target under 3% CPU while idle.
- [ ] Error UX: no network, wrong key, rate limits, mic busy, model missing.
- [ ] Accessibility: screen-reader labels, large text, high-contrast theme.
- [ ] Optional crash reporting (off by default, opt in).

**Done when:** all CI checks pass, the manual test checklist in `docs/testing.md` is complete, and there are no known crashes.

### Phase 8 — Packaging & release
- [ ] **Android:** signed release APK (keystore kept in GitHub Actions secrets, never in the repo); later F-Droid and/or Play Store.
- [ ] **Linux:** tarball + AppImage first; Flatpak later (needs the mic/PipeWire and notification permissions).
- [ ] `release.yml`: when a tag `vX.Y.Z` is pushed, build and attach both packages to a GitHub Release with a changelog.
- [ ] Semantic versioning; `CHANGELOG.md`.
- [ ] README: install steps, screenshots/GIF, how to get the Claude API key and Picovoice AccessKey, privacy section.

**Done when:** v0.1.0 is published on GitHub Releases and installs cleanly on a fresh machine and phone.

### Phase 9 — Later
- **iOS:** a Siri Shortcut ("Hey Siri, ask Claude") that dictates and calls the API directly (doc only, no app), then maybe the Flutter app on iOS for use while it's open.
- **openWakeWord engine:** a second `WakeEngine` using ONNX Runtime, for a fully open-source wake word with no access key.
- **whisper.cpp on Android** for fully offline speech recognition.
- **Multi-turn:** remember the conversation for a few minutes so follow-up questions work without the wake word.
- **Optional hub:** small Go service so the phone can start Claude Code on the PC (the earlier plan).

---

## 6. Security & privacy (public repo)
- **Nothing secret in git:** API keys, AccessKeys, keystores and `.ppn` files are user-supplied and git-ignored; secret scanning + gitleaks in CI.
- **Keys stored safely:** only in `flutter_secure_storage`, never in logs, crash reports or exported settings.
- **What leaves the device:** wake word detection and speech to text run on the device. Only the transcribed text goes to the Claude API (plus the Picovoice key check, which sends no audio). The README states this.
- **Claude Code:** allowlisted folders only, a confirm step by default, no flags that skip permissions.
- **Pause:** a visible "listening" indicator and a one-tap pause on both platforms.

## 7. Licensing notes
- The project code is **MIT**.
- **Porcupine** is not MIT: its SDK has its own license, and each user needs their own AccessKey under Picovoice's terms (free tier for personal use). Custom wake word models may not be allowed to be redistributed, so the repo ships none; users make their own. The README must say this clearly.
- **whisper.cpp** (MIT) and **Piper** (check its license and each voice's license before bundling or auto-downloading).
- Add `THIRD_PARTY_NOTICES.md` listing every dependency and its license.

## 8. Risks

| Risk | Mitigation |
|---|---|
| Android brands kill the service | Foreground service + battery-optimization prompt + docs; restart when killed |
| Porcupine license/key friction for contributors | The `WakeEngine` interface + openWakeWord engine in Phase 9 |
| whisper too slow on old CPUs | Default to the `tiny`/`base` model, let the user pick |
| Wayland limits (tray, popups) | Test on GNOME + KDE; fall back to notifications |
| Claude Code doing something unwanted | Allowlist, confirm step, never skip permissions |
| API cost surprises | Show token usage per answer; optional daily limit in settings |

## 9. Milestones

| Milestone | Phases | Result |
|---|---|---|
| M1 — Talk to it by typing | 0–2 | Typed prompts streamed on both platforms |
| M2 — Talk to it by voice | 3–4 | Wake word + speech to text work in the foreground |
| **M3 — MVP** | 5 | Hands-free in the background on Linux + Android |
| M4 — Coding | 6 | Claude Code by voice on Linux |
| M5 — v0.1.0 public release | 7–8 | Signed APK + AppImage on GitHub Releases |
