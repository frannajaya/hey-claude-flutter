# Hey Claude

On-device "Hey Claude" wake phrase listener that hands off to Claude's own voice input. Linux, macOS, Windows, Android. User docs: `README.md`.

## Keep token use small
- Expect short prompts. Make sensible assumptions and state them; ask only when blocked.
- Read only the files the task needs, and only the relevant parts of long ones.
- Keep replies short. Don't repeat code or file contents back.
- Keep this file short too.

## Layout
- `desktop/heyclaude.py`: listener, key presses, autostart, CLI (Python 3.11+)
- `desktop/heyclaude_settings.py`: local settings page (`hey-claude settings`)
- `desktop/install.sh`, `install.ps1`: installers; they copy each Python file by name, so add new ones to both
- `android/app/src/main/java/dev/heyclaude/`: Kotlin app
- `plan.md`: long roadmap for an optional Flutter app that isn't built; there is no Flutter code here. Read it only for roadmap work.

## Test
- Desktop: `cd desktop && python3 -m unittest`
- Android: `android/fetch-model.sh`, then `cd android && gradle testDebugUnitTest assembleDebug`

## Rules
- Wake phrase audio stays on the device. No API keys or secrets in the repo.
- Keep it tiny: standard library first; no AndroidX or layout XML.
- Desktop changes must work on Linux, macOS and Windows; CI runs the tests on all three.
- `WakeDetector.kt` mirrors `Listener` in `heyclaude.py`; change detection logic in both.
- New config keys: add to `DEFAULTS` in `heyclaude.py` and to `config.example.toml`.
