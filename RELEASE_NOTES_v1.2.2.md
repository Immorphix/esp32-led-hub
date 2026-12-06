# LED Hub v1.2.2

Patch release: per-scenario strip selection and enable toggles.

## Changes
- Scenarios tab: added "Для ленты" selector for both scenarios (Motion / Night) — each scenario can target Strip #1, Strip #2, or Both.
- Motion scenario: when one strip is selected, only that strip's settings are shown; test/animation controls only the selected target.
- Added enable/disable toggles for Motion (PIR) scenario and Night mode scenario.
- Night mode now respects the enabled flag and selected strip target.
- Config: added `scenarios.motion.enabled/target` and `scenarios.night.enabled/target` (old configs remain compatible; defaults preserved).

## Assets
- `LED_Hub_v1.2.2_win64.zip` — Windows portable app (PyInstaller, folder build). Place `vosk-model-small-ru-0.22` next to `LED_Hub.exe` for voice control.
- `firmware_flash_v1.2.0.zip` — ESP32 firmware flash package (FW 1.2.0, unchanged).

## Notes
- No firmware changes in this release (firmware stays at FW 1.2.0).
