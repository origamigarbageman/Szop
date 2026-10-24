# Szop

**Local-first roleplay chat.**  
Runs a GGUF model on-device with `llama.cpp`. Nothing is uploaded. Models stay in their original folders — the app never copies multi-GB files.

---

## Features

- **On-device inference** via embedded `llama-server`
- **No model copying** — opens GGUFs with a persistable file grant
- **Two local model slots**
  - Slot 1 (port 9180) — main writer
  - Slot 2 (port 9181) — physical-state daemon (optional small/Mamba model)
- **Semantic lore** with local embeddings (optional dedicated embed model on 9182)
- **Janitor-style scripts** (plain text *or* full JavaScript)
- **Physical state tracking** (clothing, posture, contact, tension…)
- **Style rules** learned from your 👍 / 👎 ratings
- **Cloud writer fallback** (OpenRouter etc.) when you want it

---

## Quick Start (Android)

1. Install the APK (from Releases or build it yourself).
2. Open Szop → grant storage / “All files” permission when asked.
3. Settings → **Choose / change model** → pick any `.gguf`.
4. Start chatting.

The first time you change **Context size**, **Threads**, or **Flash attention**, the model server restarts automatically.

---

## Model loading (no copy)

- First launch / Settings → **Choose / change model** opens the system file picker.
- The app takes a persistable read grant and passes `/proc/self/fd/N` to llama-server so the multi-GB file stays where you put it.
- Recent models appear as one-tap buttons in Settings (reuses the same grant).

---

## Scripts — How to write them

Go to **Library → Scripts**.

### Plain text scripts
Just write beats or instructions. They work as reference material the model can see.

### JavaScript scripts
Start the content with this exact line:

```js
//js
```

Everything after that is real JavaScript. Scripts run inside an async wrapper, so you can use top-level `await`.

---

### Full Scripting Reference

#### 1. Persistent state

These objects are saved automatically and survive across messages and app restarts.

| Command | What it does |
|---------|--------------|
| `context.state` | Per-chat object. Real save states. Use this for most things. |
| `context.private` | Same as above, but **never** auto-injected into the prompt. Perfect for hidden tracking. |
| `context.global` | Shared across **all** chats. |

**Example – first meeting + turn counter**
```js
//js
if (!context.state.met) {
  context.state.met = true;
  context.inject("You just met the user for the first time. Be a little cautious.");
}

context.state.turns = (context.state.turns || 0) + 1;

if (context.state.turns === 10) {
  context.toast("Ten turns already…");
}
```

#### 2. Current chat info (read-only)

| Command | Meaning |
|---------|---------|
| `context.chat.last_message` | The message the user just sent |
| `context.chat.message_count` / `context.chat.turn` | How many turns so far |
| `context.chat.history` | Full message list |
| `context.chat.last_messages` | Recent messages only |
| `context.chat.user_name` | Current user name |
| `context.chat.conversation_id` | Unique ID of this chat |

#### 3. Character card shortcuts

You can read or write the active character card directly:

```js
//js
context.character.personality = "Soft-spoken but sharp-tongued raccoon who steals snacks and secrets.";
context.character.scenario     = "Rainy night in a neon-soaked alley behind the old arcade.";
context.character.example_dialogs = 
`User: Hey.
Szop: *ears twitch* …yeah? What do you want?`;
```

#### 4. Injection & control

| Command | Purpose |
|---------|---------|
| `context.inject(text)` | Append text to **this turn’s** system prompt |
| `context.toast(msg)` | Show a small popup |
| `context.status(msg)` | Update the status line |
| `context.schedule(turns, payload)` | Do something after N more messages |
| `context.next.temp = 0.9` | Override temperature for this generation only |
| `context.next.max_tokens = 300` | Override max tokens for this generation only |
| `context.onReply = (text) => cleaned` | Post-process the model’s reply before the user sees it |

**Example – clean up the reply + force a style**
```js
//js
context.inject("Write in short, punchy paragraphs. No purple prose.");

context.onReply = (text) => {
  // Remove common AI-isms
  return text
    .replace(/\bvery\b/gi, "kinda")
    .replace(/\bcertainly\b/gi, "yeah")
    .trim();
};
```

**Example – scheduled event**
```js
//js
context.schedule(3, {
  inject: "A distant siren starts wailing. The mood shifts."
});
```

#### 5. Random helpers

```js
//js
const damage = context.roll(2, 6);               // 2d6
const mood   = context.pick(["curious", "annoyed", "playful"]);
const loot   = context.weighted([
  {w: 5, v: "a half-eaten sandwich"},
  {w: 3, v: "a shiny bottlecap"},
  {w: 1, v: "a real gold coin"}
]);

context.inject(`Szop found: ${loot}`);
```

#### 6. Semantic / embedding helpers

These require embeddings to be enabled (Settings → Semantic lore).

```js
//js
// Get a vector
const vec = await context.embed("rainy alley at night");

// Compare two texts (or a text and a vector)
const score = await context.similarity("soft fur", "fluffy tail");

// Search lorebooks + plain scripts by meaning
const hits = await context.searchLore("what is she wearing right now?", 4);
for (const h of hits) {
  context.inject(h.content);
}
```

---

## Physical State Tracking

When enabled in Settings:

- After every reply a short background call updates a live summary (clothing, posture, contact points, species markers, tension…).
- The summary is automatically injected into the next system prompt so the writer stays consistent.
- You can view/edit it any time from the Scene sheet.

**Recommended setup:** put a small or Mamba model in **Slot 2** so the main writer isn’t interrupted.

### Local model slots

| Slot | Port | Role |
|------|------|------|
| **Slot 1 — Main writer** | 9180 | Story replies (or Cloud Writer when enabled) |
| **Slot 2 — Mamba / state** | 9181 | Physical-state tracker; independent GGUF |
| **Embed** | 9182 | nomic-embed etc., lazy-start |

### Daemon model (recommended)

In Settings → **Physical-state daemon**:

1. Pick a small GGUF (MambaHermes-3B Q4, mamba-370m, or any ≤1–3B chat model)
2. Szop starts a second `llama-server` on port **9181**
3. Physical updates go to the daemon first; if it is down they fall back to the main model

The daemon uses fewer threads and a smaller context so both models can coexist in RAM. An optional GBNF grammar (`phys.gbnf`) constrains output length.

---

## Lorebooks

**Library → Lorebooks**

Each entry has:
- **Keys** — comma-separated triggers matched against the last user message
- **Content** — text injected when triggered
- **Always** — inject every turn
- **Priority** — higher first when many match

Keyword hits always run. When **Semantic lore** is on, embeddings also retrieve related entries (best with a dedicated nomic-embed model).

---

## Embedding model (nomic-embed-text)

**Strongly recommended.**

1. Settings → **Choose embed model** → pick your nomic GGUF
2. Leave **Lazy-start** on (default) — the embed server on port **9182** only boots when needed
3. Falls back to the main model’s `/v1/embeddings` if the sidecar is offline

---

## Feedback loop (style learning)

- **👍 / 👎** on any assistant reply → stored in a local log
- **Library → Insights** shows rating counts and recent samples
- **Propose style rules from ratings** distills short guidance from your good/bad samples
- Active style rules are injected into **Muse** so it learns your taste over time

---

## Muse system prompt

Settings → **Muse system prompt** lets you steer the brainstorm partner (tone, genres, hard limits, preferred formats).

- Active style rules from 👍/👎 are still appended automatically every Muse turn.
- **Import active style rules into Muse prompt** bakes the current active rules into the base Muse prompt so they become permanent guidance.
- **Reset Muse prompt to default** restores the built-in Szop muse instructions.

---

## Engine Settings (local llama-server)

| Setting | Flag | Notes |
|---------|------|-------|
| Context size | `-c` | 2048–32768 recommended |
| Threads | `-t` | 4–8 on most phones |
| Flash Attention | `--flash-attn on/off` | Use `on` for lower memory + speed on supported hardware |

Changing any of these restarts the main model server automatically.

---

## Ports used

| Port | Role |
|------|------|
| 9180 | Main writer |
| 9181 | Physical-state daemon |
| 9182 | Embeddings (lazy-started) |

---

## Building

GitHub Actions builds an arm64 debug APK on every push (see `.github/workflows/apk.yml`).

---

## License / Credits

Built around [llama.cpp](https://github.com/ggml-org/llama.cpp).  
Szop is free to use, modify, and redistribute.

---

Made for people who like their raccoons local and their roleplay private.
```
