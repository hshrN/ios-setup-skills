# Adapter: Cua Driver (macOS + iPhone Mirroring)

Use this adapter when driving the Mac with [Cua Driver](https://github.com/trycua/cua/tree/main/libs/cua-driver/rust) (`cua-driver` CLI or MCP server).

## 1. Preflight

Verify the driver and permissions before binding to the window:

- Check installation: `cua-driver --version` and `cua-driver doctor` (or MCP `health_report`).
- Confirm Accessibility and Screen Recording permissions are granted. Never alter macOS permission settings silently—if missing, stop and ask the user.
- Call `list_windows` (or `list_apps` + `list_windows`) and locate the single live window belonging to **iPhone Mirroring** (`com.apple.ScreenContinuity`).
- If the app is not open or shows a connection prompt, paused banner, or "Unlock your iPhone" prompt, stop and ask the user to connect it first.

## 2. Two surfaces, two methods

macOS iPhone Mirroring renders the remote iOS screen inside an opaque container view rather than exposing individual iOS buttons, switches, or labels to macOS Accessibility APIs. Treat the session as two distinct surfaces:

| Surface (`target.surface`) | What Cua Driver uses |
| --- | --- |
| `host_macos` | Native window targeting (`pid`, `window_id`), `get_window_state`, macOS menu actions (`invoke_menu`), and keyboard shortcuts sent to the iPhone Mirroring window. |
| `ios_mirror` | Fresh targeted screenshot of the `iPhone Mirroring` window (`get_window_state` with `include_screenshot: true`, `include_accessibility_tree: false` when only re-capturing pixels), OCR / vision grounding to find the label inside that exact frame, then window-coordinate pointer input (`click`, `right_click` / long-press where supported, `scroll`). |

## 3. Useful iPhone Mirroring host shortcuts

Verified against Apple Support for macOS iPhone Mirroring:

- `Command-1` — Home Screen
- `Command-2` — App Switcher
- `Command-3` — Spotlight Search

Prefer `Command-1` and `Command-3` over swiping or tapping tiny dock icons: they are deterministic across iPhone screen sizes and window scales.

## 4. Checkpoints & cleanup

- Capture a fresh screenshot **before** each `ios_mirror` action if the screen may have changed, and **after** each state-changing step to compare against `expected_state`.
- Never reuse pixel coordinates across window resizes or after moving the window.
- Never invent `element_token` values for iOS controls inside the mirrored canvas.
- When finished, close out only the session lifecycle (`end_session` if you started one); do not kill a shared `cua-driver` daemon or close the user's iPhone Mirroring app unless asked.
