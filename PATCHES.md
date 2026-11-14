# Audit patches (build 29 → hardened)

Android shell (`MainActivity.kt`)
- `pick()` no longer hides the chat UI for Slot 2 / embed picks; cancelling a main-model pick returns to chat if a model is still running.
- All server start/stop goes through one lock + per-server generation counters (no double-server port races); stop work moved off the UI thread.
- Watchdog writes the real server pid to a pidfile; `stopProc` signals it directly (SIGTERM → SIGKILL), so a SIGKILL'd wrapper can't orphan llama-server.
- Embed server now starts with `--embeddings`; all servers use `-np 1`; per-launch `--api-key` (kill switch: `USE_API_KEY`).
- `n_ctx` capped by device RAM (32768, or 65536 on ≥11 GB).
- `useModel/useDaemon/useEmbed` resolve paths on a background thread; file search also matches file size.
- `embedReady()` does a real `/health` probe. Removed a no-op and a double-decode in `pathFromDocumentId`.
- WebView: `allowContentAccess=false`; any `file://` request outside our own www dir is refused.
- First launch no longer opens the picker on top of the All-files settings screen.

UI (`www/index.html`)
- Script Worker is locked down (no fetch/XHR/WebSocket/importScripts/Worker/IndexedDB/…), plus a page CSP that blocks remote `import()`.
- Removed the fail-open in-thread script fallback and the `scriptIsolation` opt-out.
- Fetch shim adds the local API key to `127.0.0.1:918x` calls only.

Build
- `allowBackup=false` + data-extraction rules; debug build is `isDebuggable=false`.
- CI: llama.cpp pinned to tag `b12387`; Releases only on manual runs; optional private keystore via secrets.

Feature: merged group intro (www/index.html)
- Starting a group story now runs one short "beat" call per character (where they are, mood, wants, opening words), then one merge call that writes a single opening scene with the user and every character together.
- Premise precedence: Custom scenario typed on the start sheet > chosen library scenario > a scenario the model invents by merging the cast's own scenarios (saved as the story scenario, so every later turn uses it, not just the first character's).
- New "Custom scenario (optional)" box on the start sheet (also works for single-character stories).
- On by default; Settings → "Merge the cast into one opening scene" turns it off. Any failure or Stop falls back to the old intro (scenario opening + each greeting).
- FAQ entry added under Group chats.
