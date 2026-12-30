# Minimal Home Screen (`minimal-home`)

A safe, reversible starter preset for clearing visual clutter off your iPhone Home Screen while keeping every app installed and searchable.

## What it changes

- **Settings → Home Screen & App Library → Newly Downloaded Apps:** sets new installs to **App Library Only**.
- **Settings → Home Screen & App Library → Show in App Library:** turns off App Library notification badges.
- **Home Screen (with confirmation):** moves approved non-essential apps off the Home Screen using **Remove from Home Screen** (never **Delete App**).

## Default parameters

- `keep_on_home_roles`: `phone`, `messages`, `camera`, `notes`, `calendar`, `maps`
- `remove_to_library_categories`: `social_media`, `short_video`, `news`, `shopping`, `games`
- `newly_downloaded_apps_destination`: `App Library Only`

## Device test status

Draft v0.1.0 — validated against `schema/ios-setup.schema.json`, not yet benchmarked end-to-end against a physical iPhone Mirroring run.

## Rollback

- Re-enable **Add to Home Screen** and **Show in App Library** under **Settings → Home Screen & App Library**.
- Restore any removed app icon by opening the **App Library**, pressing and holding the app, and selecting **Add to Home Screen**.
