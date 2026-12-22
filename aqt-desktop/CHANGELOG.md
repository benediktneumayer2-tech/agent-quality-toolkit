# Changelog

## 0.5.1 — 2026-12-22

- **Security.** Contains the fix for programs named in a project's Git configuration. The notification for it reads "Program in the Git configuration".
- The tray menu's quiet state reads "You're all caught up" (German: "Alles erledigt").

## 0.5.0 — 2026-12-17

- On Windows, the updater stops the recorder before replacing its runtime and asks you to close a running session that AQT started.
- If a locked file blocks an update on Windows, cancelling keeps the installed version usable and restarts the writer task if the installer paused it. The installer leaves runtime folders it cannot identify as AQT's in place.
- Concurrent changes to desktop settings and additions to the machine list are kept. Unreadable desktop settings are left in place for repair.
- Overview and the desktop notification say when the recorder is writing to a different trail. The waiting count covers the records that can be filed in the selected trail.
