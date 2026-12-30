# Calm Notifications (`calm-notifications`)

Batch non-urgent interruptions and keep lock-screen previews private without missing calls, messages, calendar alerts, or alarms.

## What it changes

- **Settings → Notifications → Show Previews:** sets previews to **When Unlocked**.
- **Settings → Notifications → Scheduled Summary** *(confirmation required)*: enables batched delivery and asks you to pick urgent vs. batched apps and delivery times.

## Default parameters

- `show_previews_mode`: `When Unlocked`
- `enable_scheduled_summary`: `true`
- `urgent_app_roles`: `phone`, `messages`, `calendar`, `alarms`

## Device test status

Draft v0.1.0 — validated against `schema/ios-setup.schema.json`, not yet benchmarked end-to-end against a physical iPhone Mirroring run.

## Rollback

- Restore **Show Previews** and toggle **Scheduled Summary** off under **Settings → Notifications**.
