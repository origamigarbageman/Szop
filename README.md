# Szop

**Local-first roleplay chat.**  
Runs a GGUF model on-device with `llama.cpp`. Nothing is uploaded. Models stay in their original folders — the app never copies multi-GB files.

---

## Features

- **On-device inference** via embedded `llama-server`
- **No model copying** — opens GGUFs with a persistable file grant
- **Three local ports**
  - Slot 1 (port 9180) — main writer
  - Slot 2 (port 9181) — physical-state daemon + optional **local micro-director** when the cloud Reasoner is off
  - Embed (port 9182) — semantic lore + episodic scene recall
- **Multi-character group RP**
  - KV-cache-friendly prompts: shared world/cast/transcript prefix; only the speaker tail changes
  - **Continue**, **Scene** (narrator/ambient beat), and **Banter / Normal / Story** pace controls
  - Characters who leave the room (`present=no`) are not auto-picked
  - Per-character **Voice** field plus private stance/knowledge in the `[Now writing]` tail
- **Structured story memory** — rolling chronicle plus threads, relationships, knowledge, and kept lines from *all* speakers; **New Scene** folds and soft-resets transient spatial state
- **Episodic recall** — folded scene cards are embedded (when semantic lore is on) and retrieved by similarity to the current location and recent text
- **Scene state** — location, time, ambience, zones, per-actor posture/holding; updated after user *and* NPC turns
- **Semantic lore** keyed off chat history **and** spatial/present cast; optional character-scoped entries
- **Group transcript format** toggle (single block vs multi-turn `[Name]` messages)
- **Zero-token repetition guard** — soft constraint against recycled phrases/actions
- **Optional cloud Reasoner** for beat plans; group speakers get a one-line “upcoming beat” hand-off cue
- **Janitor-style scripts** (plain text *or* full JavaScript) with a **Script builder** that writes code for small models in tested patches (plan → skeleton → one patch at a time)
- **In-app FAQ** (Library → FAQ): searchable answers for every feature, with copy-ready script examples
- **Lorebook creator** with advanced settings — describe a world or paste notes and Szop drafts keyed entries for you to review
- **Muse modes** — Character, Scenario, Lorebook, Script, Prompt or Anything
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
- The app takes a persistable read grant, resolves the file's real path (document id, `readlink`, `_data`, then a size-checked search under Download/), and passes that path to llama-server. This is why **All files access** must be granted: llama-server runs as a separate process and cannot inherit the picker's file descriptor.
- Recent models appear as one-tap buttons in Settings (reuses the same grant).

---

## Scripts — How to write them

Go to **Library → Scripts**. The in-app **FAQ** (Library → FAQ) covers all of this with examples.

### Script builder (for small models)
**Library → Scripts → Build with Szop**, or **Muse → Script mode → Script builder**.

1. **Plan** — describe the idea; the model lists 2–5 small patches (track / inject / event / reply / style) and the saved variables.
2. **Skeleton** — the app builds the empty script from the plan. Reorder, rename, add or remove patches before any code exists.
3. **Patches** — *Write next patch* or *Write all*. Each patch gets a prompt made for its kind and is only 5–25 lines.
4. **Checks** — every patch is cleaned (fences/prose stripped), syntax-checked, linted against the real `context.*` API and test-run in the script Worker. Failures get up to two automatic repair attempts; a patch that still fails is commented out so the rest of the script runs.
5. **Test and save** — run sample messages and see what the writer would be told, then *Save as script*.

Each patch is wrapped in its own `try { }`, so one broken patch never stops the others.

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
// n counts messages (yours and the replies), so 4 is about two exchanges.
// The payload is a string (or {text: "..."}) that gets injected when it comes due.
context.schedule(4, "A distant siren starts wailing. The mood shifts.");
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
  if (h.score > 0.3) context.inject(h.text);   // hits have .text, .source, .keys, .score
}
```

---

## Physical State Tracking (pre-flight)

State is resolved **before** each reply, so the writer already knows about your move:

1. **Rules (0 ms, 0 tokens)** – instant detection of posture (sit/stand/kneel/crouch/lie), distance (step back / approach), breaking contact, and drawing/stowing items. Ignores quoted dialogue, other people's actions and negations ("I don't sit"). Works with no model loaded.
2. **Micro-agent (Slot 2)** – sees the current state, the character's previous reply and your message, and returns *only what changed* as flat `Name.field=value` lines (~20–60 tokens, no grammar). Short timeout; if Slot 2 is offline or slow the rules still apply.
3. **Merge → inject** – the state is stored on the chat and sent as a compact table appended to the newest turn (strong recency), not buried in the system prompt.

Regenerate and rewind restore the state captured before that user turn. Edit the state any time from the Scene sheet (`env.key=value` lines + an `@actors` table); clear the box to reset. Settings → *State updater*: Auto, Rules only, Rules + Slot 2 only, or Rules + main model (slower).

**Recommended setup:** a small (≤1–3B) model in **Slot 2** so the main writer isn't interrupted.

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
3. State deltas go to the daemon; if it is down the instant rules still keep the scene state moving

The daemon uses fewer threads and a smaller context so both models can coexist in RAM. No grammar is used (small models loop on strict multi-line GBNF).

---

## Lorebooks

**Library → Lorebooks**

Each entry has **Title** (label), **Keys** (comma-separated; `/regex/i` allowed), **Content**, **Always**, **Enabled** and **Priority**. Keyword hits always run; with **Semantic lore** on, embeddings also retrieve related entries.

### Advanced book settings
| Setting | Meaning |
|---|---|
| Scan depth | Recent messages searched for keys (1 = your latest message) |
| Max entries / Token budget | Caps for this book per turn (0 = none) |
| Case-sensitive / Whole words | Defaults for all entries |
| Recursive scanning | Fired entries can wake other entries (1–3 passes) |
| Insert lore | System prompt, or beside your latest message |
| Semantic search | Follow Settings or keywords only, plus strictness |

### Advanced entry settings
Secondary keys with a rule (any / all / none / not-all), chance %, sticky turns, cooldown turns, delay turns, scan-depth/case/whole-word/insert overrides, inclusion group (only the top priority fires) and "cannot wake other entries". Turns count your messages; regenerating a reply does not advance timers.

Global limits live in Settings: **Lore hits to inject** and **Lore token budget**.

---

## Group chats

Tick extra characters under **Add characters (group chat)** when you start a story, or use **Scene → Group chat → Add** on any story.

- **One shared transcript, one speaker per call.** A rule-based director picks who talks next: addressed by name first, then Chatty/Quiet setting, whether they've spoken this turn, and how long they've been silent. Each line is appended before the next speaker is chosen, so characters react to each other.
- **Cache-friendly prompt.** System (world, cast, relationships) and transcript come first; only the speaking character's card and the instruction sit at the end, so llama.cpp reuses most of its work when the speaker changes. The prompt is a strict `[system, user]` pair, which every chat template accepts.
- **Guards.** A leading `Name:` is stripped, text written for another speaker is cut, and stop sequences are sent to the server.
- **Controls.** Chips above the message box make a character speak now. Scene sheet: Auto/Manual, most replies per turn, Quiet/Normal/Chatty per character, relationships text.
- Regenerate redoes only the last line; scripts, lorebooks, scene state and notes apply to every speaker.

Planned next: per-character backends (cloud + local mix), a parallel "intent" pass, private knowledge per character.

---

## Reasoner (optional cloud planner)

Settings → **Reasoner (optional)**. Off by default; with it off, unset or unreachable, Szop behaves exactly as before.

- **Plan mode:** a cloud reasoner reads the story, cast cards, active lore (including lorebook hits and scripts) and scene state, and returns a short beat plan. Your normal writer, local or cloud, turns it into prose in the character's voice.
- **Write mode:** the reasoner writes the reply itself.
- **Beat gradient:** beats are not typed boxes. Each beat sits on one axis, *ambient ↔ character ↔ story ↔ lore*, and declares where it starts and drifts to (for example `ambient→story`, `character→lore`, or a single layer). The writer weaves each beat as one continuous passage. Emphasis sliders set the overall mix; *Beats per plan* is Few / Normal / Rich.
- **Longer replies:** while a plan is active, reply length rises to *Reply length while active* (default 700 tokens; about 70% of that per speaker in group chats).
- **Group chats:** one plan chooses the speakers and gives each their own beats, replacing the rules director (untick to keep the rules director). Chips plan just one character.
- **Fail-safe:** if the call errors or takes over about 75 seconds, the reply is written without a plan. A `<think>` block is stripped from the reasoner's output.
- **Switches:** Settings, the *Reasoner* chip above the message box, or *Off for this story* in the Scene sheet. The API key is excluded from backups.
- **Transparency:** replies written from a plan have a *Scene plan* note you can open.

---

## Rolling story memory

Settings → **Rolling story memory** (on by default) and **Memory summary size**. Scene → **Story memory** to view, edit, summarize now, clear, or switch off for one story.

- When history outgrows its budget, the oldest turns are **folded into a summary** instead of being dropped. It happens before the reply, only when needed, in small chunks (so small models cope), until the recent window is about half full again.
- **Your own important lines and actions are kept word for word.** The summarizer only picks ids of your sentences, `*actions*` and `"speech"`; the app copies the exact text, so nothing is paraphrased or invented (unknown ids are ignored). If it picks none, a rule-based scorer (promises, oaths, secrets, threats, deals, lasting actions) fills in. Up to 20 are kept.
- The summary is *rolled* (rewritten, not appended) so it stays small. It goes in the system prompt, so it also benefits the prompt cache; group chats put it in the shared prefix.
- The summarizer is the Reasoner if it is on for that story, otherwise the main writer. The Reasoner also receives the memory, so "Recent messages" still knows the whole story.
- Safe by design: a failed summary falls back to plain trimming; rewinding into summarized turns drops the stale memory; a line in the chat marks where the summarized turns end.

---

## Muse modes

Muse opens with a picker: **Character, Scenario, Lorebook, Script, Prompt, Anything**. Each mode swaps in its own strict format prompt and a suitable reply length, so small models produce layouts the app can parse. Export from the *Save this reply* bar or the export icon on any Muse reply; it always opens the editor first. Lorebook replies can become a new lorebook or be added to an existing one. Script mode brainstorms in plain words, then hands off to the Script builder.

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

Settings → **Muse system prompt** sets the brainstorm partner's personality and hard limits. The format block for the chosen mode is always added.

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


---

## Engine notes (build 29)

- **Memory is budgeted in tokens**, calibrated once per chat against llama-server's `/tokenize` and capped to what fits in `n_ctx` after the system prompt and reply length.
- **Scripts run in a Web Worker** with a compute-time watchdog (`cfg.scriptTimeout`, default 1500 ms; time spent awaiting embeddings doesn't count). A runaway loop is killed, the reply still generates, and the script's changes for that turn are discarded. `window`/`document`/`localStorage` are not available to scripts. `context.*` is unchanged. Set `cfg.scriptIsolation=false` to fall back to in-thread execution.
- **Lore vectors are pre-embedded** when you save a lorebook/script (with Semantic lore on), stored in IndexedDB keyed by content hash + embed model, and scored in one typed-array pass. Retrieved lore is injected as a compact `@lore` table.
- **Child processes are watchdogged**: llama-server is started via a small `sh` wrapper that kills it when the app process disappears (swipe from Recents).
- **Lore engine**: sticky/cooldown use per-chat activation history keyed by entry id and your message count, so regenerate and rewind are safe. Character lore is no longer sent twice.


---

## Local API key

The Android shell starts all three llama-servers with a random per-launch `--api-key`; the page's
`fetch` shim adds it to calls to `127.0.0.1:9180-9182`. This stops other apps (or a web page hitting
localhost) from using your model or reading prompts. If chat stops working after updating, set
`USE_API_KEY = false` in `MainActivity.kt` and rebuild. That means the key (or the CORS preflight)
is the cause.

## Signing

By default CI signs with the committed `debug.keystore` (public password), so anyone could ship an
APK that installs over yours. To use a private key, add repo secrets `SZOP_KEYSTORE_B64`
(`base64 -w0 my.jks`), `SZOP_KS_PASS`, `SZOP_KEY_ALIAS`, `SZOP_KEY_PASS`. **Changing the signing key
forces a one-time uninstall, which deletes app data, so export a backup first.**
