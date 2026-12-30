# Digital Health Reset (`digital-health`)

Reduce phone pull and reflexive scrolling without uninstalling your apps or locking yourself out.

## What it changes

- **Settings → Accessibility → Display & Text Size → Color Filters → Grayscale** *(confirmation required)*: lowers visual salience across apps.
- **Settings → Accessibility → Motion → Reduce Motion**: calms app transitions.
- **Settings → Home Screen & App Library → Newly Downloaded Apps**: routes new downloads to **App Library Only**.
- **Home Screen** *(confirmation required)*: removes approved distracting apps from the Home Screen without deleting them.
- **Settings → Screen Time → Downtime** *(manual step)*: intentionally left to you because Screen Time may request a passcode.

## Default parameters

- `enable_grayscale`: `true`
- `reduce_motion`: `true`
- `distracting_categories`: `social_media`, `short_video`, `news`, `games`

## Device test status

Draft v0.1.0 — validated against `schema/ios-setup.schema.json`, not yet benchmarked end-to-end against a physical iPhone Mirroring run.

## Rollback

- Turn **Color Filters** or **Reduce Motion** off under **Settings → Accessibility**.
- Re-add any hidden app from the **App Library** using **Add to Home Screen**.
- Adjust or disable **Downtime** under **Settings → Screen Time**.
