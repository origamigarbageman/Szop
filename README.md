# Szop

Local-first roleplay chat. Runs a GGUF through llama.cpp on-device. Models are **opened from their original folder** — nothing is copied into the app.

## Model loading (no copy)

- First launch / Settings → **Choose / change model** opens the system file picker.
- The app takes a persistable read grant and passes `/proc/self/fd/N` to llama-server so the multi-GB file stays where you put it.
- Recent models appear as one-tap buttons in Settings (reuses the same grant).

## Scripts (Janitor-style JS + more)

In Library → Scripts, plain text still works as reference beats.

For JavaScript, start the content with:

```
//js
```

### Context API

| API | Purpose |
|-----|---------|
| `context.state` | Per-chat object, **persisted** (real save states) |
| `context.private` | Per-chat object, persisted, **never** auto-injected into the prompt |
| `context.global` | Shared across **all** chats, persisted |
| `context.chat.*` | `last_message`, `message_count` / `turn`, `history`, `last_messages`, `user_name`, `conversation_id` |
| `context.character.personality` / `.scenario` / `.example_dialogs` | get/set → become Persona / Scenario / Examples |
| `context.inject(text)` | Append text to this turn’s system prompt |
| `context.toast(msg)` / `context.status(msg)` | UI feedback |
| `context.schedule(turns, payload)` | Fire inject/log after N more messages |
| `context.roll(n, sides)` | Dice |
| `context.pick(arr)` / `context.weighted([{w,v},…])` | Random helpers |
| `context.next.temp` / `context.next.max_tokens` | Override generation for this turn only |
| `context.onReply = (text) => cleaned` | Post-process the model reply before the user sees it |
| **`context.embed(text)`** | `async` → `Float32Array` via local `/v1/embeddings` |
| **`context.similarity(a, b)`** | `async` cosine similarity (strings or vectors) |
| **`context.searchLore(query, k?, entries?)`** | `async` rank lore / plain scripts by embedding |

Scripts may use top-level `await` (they run inside an async wrapper).

### Semantic lore (Settings)

Turn on **Semantic lore (local embeddings)**. Each send embeds the last user message and injects the closest character-lore + plain-script chunks. Quality depends on the loaded model supporting embeddings well (many chat models work; dedicated embed GGUFs are better if you point a second server at them later).

## Feedback loop (from Tavern)

- **👍 / 👎** on any assistant reply → stored in a local log
- **Library → Insights** shows rating counts and recent samples
- **Propose style rules from ratings** distills short guidance from your good/bad samples
- Active style rules are injected into **Muse** so it learns your taste over time

## Physical state tracking

When **Physical state tracking** is on in Settings:

- After each reply finishes, a short background call updates a live summary of clothing, posture, contact points, species markers and tension
- The summary is injected into the next system prompt so the writer stays consistent
- You can view/edit it any time from the Scene sheet

### Local model slots

| Slot | Port | Role |
|------|------|------|
| **Slot 1 — Main writer** | 9180 | Story replies (or Cloud Writer when enabled) |
| **Slot 2 — Mamba / state** | 9181 | Physical-state tracker; independent GGUF |
| **Embed** | 9182 | nomic-embed etc., lazy-start |

Swap either local GGUF anytime without touching the other. Slot 2 has Start / Stop / Unload controls.

### Daemon model (recommended)

In Settings → **Physical-state daemon**:

1. Pick a small GGUF (MambaHermes-3B Q4, mamba-370m, or any ≤1–3B chat model)
2. Szop starts a second `llama-server` on port **9181** (main writer stays on 9180)
3. Physical updates go to the daemon first; if it is down they fall back to the main model

The daemon uses fewer threads and a smaller context so both models can coexist in RAM. An optional GBNF grammar (`phys.gbnf`) constrains output length.

## Lorebooks

Library → **Lorebooks**. Each book has entries with:

- **Keys** — comma-separated triggers matched against the last user message
- **Content** — text injected when triggered
- **Always** — inject every turn
- **Priority** — higher first when many match

Keyword hits always run. When **Semantic lore** is on, embeddings also retrieve related entries (best with a dedicated nomic-embed model).

## Embedding model (nomic-embed-text)

**Good idea.** nomic-embed-text is small, strong at retrieval, and available as GGUF.

1. Settings → **Choose embed model** → pick your nomic GGUF
2. Leave **Lazy-start** on (default) — the embed server on port **9182** only boots when semantic lore needs it
3. Falls back to the main model’s `/v1/embeddings` if the sidecar is offline

## Cloud Writer (optional)

Settings → **Cloud Writer**. When enabled:

- Phys daemon and embed stay on-device
- Only the main story writer calls OpenRouter / Groq / OpenAI / Together / Fireworks / any OpenAI-compatible URL
- API key field appears only when Cloud Writer is on
- Local GGUF pickers remain available for when you switch back

API keys are stored in localStorage and **omitted from backup exports**.

## Settings

- Main model picker + recent list (native)
- Physical-state daemon model picker + status
- Name, about you, system instructions
- Creativity / reply length / memory
- Semantic lore toggle + hit count
- Physical state tracking toggle
- Server URL (default `http://127.0.0.1:9180`)
- Backup import/export

## Kojot coexistence

Kojot uses ports **8080–8082** and may keep a foreground service after you leave the app.
Szop uses **9180–9182** and loads its UI from app-private files (never from `http://127.0.0.1:8080/`).
If an old Szop build still opens Kojot, uninstall it, install build 15+, and clear app storage once.

## Build

GitHub Actions (`.github/workflows/apk.yml`) builds arm64 debug APK on every push.

Termux steps: see `SETUP-TERMUX.md`.

Package id: `com.szop.chat`
