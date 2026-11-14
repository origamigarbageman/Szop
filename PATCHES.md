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
