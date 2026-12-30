# Adapter: Generic Open-Source Computer-Use Tool

Any open-source computer-use driver can run `ios-setup-skills` presets as long as it satisfies the capabilities declared in `driver_requirements.capabilities` inside a preset's `setup.json`.

## Required capability mapping

| Schema capability | Required behavior |
| --- | --- |
| `window_targeting` | Identify and restrict actions to the single macOS **iPhone Mirroring** window (`com.apple.ScreenContinuity`). |
| `screenshot` | Capture the live window image cleanly after every navigation or mutation step. |
| `ocr_or_vision` | Locate iOS labels, switches, and dialog buttons visually from the latest capture. Never rely on fixed pixel coordinates or assume an iOS accessibility tree exists. |
| `pointer_click` | Tap a grounded coordinate inside the mirrored window. |
| `pointer_long_press` | Press and hold an app icon or tile (or trigger the equivalent context action inside iPhone Mirroring). |
| `pointer_scroll` | Scroll vertically or horizontally inside iOS Settings and Home Screen pages. |
| `keyboard_shortcut` | Send `Command-1` (Home Screen), `Command-2` (App Switcher), and `Command-3` (Spotlight) to the iPhone Mirroring window. |
| `text_input` | Type into Spotlight or Settings search bars when locating an app or preference. |

## Verification contract

Your driver wrapper must never treat "action dispatched" as step success. After each state-changing step:

1. Capture a fresh image of the exact `iPhone Mirroring` window.
2. Evaluate `expected_state` (`window_visible`, `screen_contains`, `toggle_state`, `option_selected`, `label_absent_from_home`, `checkpoint_saved`, or `user_confirmed`).
3. If the result does not match, execute `on_mismatch` strictly (`retry_once`, `skip_and_log`, `ask_user`, or `abort`).

## Refusal boundaries

If a driver lacks a capability required by a preset (for example `pointer_long_press` on a Home Screen cleanup step), do **not** simulate it recklessly. Mark that step `manual_step` / blocked, report what is needed, and continue only with independent safe steps.
