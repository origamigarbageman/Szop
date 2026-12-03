# Szop

**Local-first roleplay chat for Android.** Szop runs a GGUF language model on your phone through an embedded `llama.cpp` server. Your characters, chats, lore and scripts stay on the device. Nothing is uploaded unless you deliberately switch on a cloud option.

> Scripting has its own guide: **[SCRIPTING.md](SCRIPTING.md)** (every `context.*` command, trigger and header, with examples). The app also has a searchable in-app FAQ under **Library → FAQ**.

---

## Contents

1. [What Szop is](#what-szop-is)
2. [Quick start](#quick-start)
3. [Loading models](#loading-models)
4. [The four tabs](#the-four-tabs)
5. [Building blocks](#building-blocks): characters, scenarios, prompts, packs, scripts, lorebooks
6. [Scene state tracking](#scene-state-tracking)
7. [Group chats](#group-chats)
8. [Rolling story memory](#rolling-story-memory)
9. [Reasoner (optional cloud planner)](#reasoner-optional-cloud-planner)
10. [Muse (brainstorm partner)](#muse-brainstorm-partner)
11. [Documents](#documents)
12. [Ratings and style rules](#ratings-and-style-rules)
13. [Settings reference](#settings-reference)
14. [Model slots and ports](#model-slots-and-ports)
15. [Privacy and security](#privacy-and-security)
16. [Backups](#backups)
17. [Building from source](#building-from-source)
18. [Project layout](#project-layout)
19. [Troubleshooting](#troubleshooting)
20. [License](#license)

---

## What Szop is

- A chat app for long-form roleplay and collaborative fiction, built around **small on-device models**. The prompt structure, state tracking, lore retrieval and scripting are all designed so a 3B–8B model on a phone can stay coherent.
- A single-page web UI (`www/index.html`) inside an Android WebView, plus a small Kotlin shell (`MainActivity.kt`) that starts and supervises `llama-server` processes.
- Everything is local by default: model, embeddings, scene-state helper and scripts all run on the device.

### Feature summary

| Area | What you get |
|---|---|
| Inference | Embedded `llama-server` (llama.cpp), arm64 Android, flash attention option |
| Models | Opens any `.gguf` in place (no multi-GB copy) via a persistable file grant |
| Model slots | Main writer, optional small "state daemon" model, optional embedding model |
| Characters | Persona, scenario, first message, example dialogue, lore and notes; JSON card import/export |
| Lorebooks | Keyword + regex + semantic retrieval, scan depth, secondary keys, sticky/cooldown/delay, groups, recursion, budgets, optional `When` predicate |
| Scripts | Plain-text beats or sandboxed JavaScript with persistent state, triggers, memory, model calls |
| Script builder | Writes scripts for small models in short, tested patches |
| Scene state | Posture, distance, held items, clothing, contact and mood tracked before every reply |
| Group chats | One shared transcript, one speaker per call, rule-based or Reasoner-driven director |
| Story memory | Rolling summary plus word-for-word retention of your important lines |
| Reasoner | Optional cloud planner that writes beat plans (or the reply itself) |
| Muse | Brainstorm chat with Character / Scenario / Lorebook / Script / Prompt / Anything modes |
| Documents | Read a story or wiki file in batches and extract editable notes |
| Feedback | 👍 / 👎 log, proposed style rules |
| Cloud writer | Optional OpenRouter / Groq / OpenAI-compatible fallback |

---

## Quick start

1. Install the APK (from Releases, or [build it yourself](#building-from-source)).
2. Open Szop and grant storage / "All files" access when asked.
3. **Settings → Choose / change model** and pick a `.gguf`.
4. **Characters** tab → **Chat** on a character → optionally pick a **Scenario** and a **Pack** → **Begin**.

The first time you change **Context size**, **Threads** or **Flash attention**, the model server restarts automatically.

The app ships with a built-in character (Szop, a scavenger-bard raccoon) so you can chat right away.

### Recommended first-time setup

| Step | Why |
|---|---|
| Pick a quantized model that fits in RAM with room to spare (Q4_K_M is a good default for phones) | Leaves memory for the KV cache |
| Set **Context size** to something your device handles (2048–32768 is the sane range; the app also caps it by device RAM) | Larger context = more RAM and slower |
| Add a small (≤1–3B) model as the **state daemon** (Slot 2) | Keeps scene state accurate without interrupting the writer |
| Add a **nomic-embed-text** GGUF as the embed model and enable **Semantic lore** | Finds lore by meaning, not only keywords |

---

## Loading models

- The first launch, and **Settings → Choose / change model**, open the system file picker.
- Szop keeps a persistable read grant and gives `llama-server` a `/proc/self/fd/N` path, so the file stays where you put it.
- Recently used models appear as one-tap buttons in Settings.
- Cancelling a main-model pick returns you to the chat if a model is still running.

---

## The four tabs

| Tab | Purpose |
|---|---|
| **Stories** | Your chats. Tap one to continue. |
| **Characters** | Character cards. **Chat** starts a story; the group option adds more characters. |
| **Library** | Scenarios, Prompts, Scripts, Packs, Lorebooks, Style rules, Insights, Documents, FAQ. |
| **Muse** | A separate brainstorm chat that drafts material you save into the other tabs. |

Message actions: copy, edit, regenerate (last reply only), rewind (on your own message: removes it and everything after), 👍 / 👎. The scene button at the top right of a story opens the **Scene sheet**.

`{{char}}` and `{{user}}` are placeholders you can use anywhere in cards, scenarios and prompts. `{{user}}` comes from **Settings → Your name**.

---

## Building blocks

### Characters

| Field | Meaning |
|---|---|
| Name / Tagline | The tagline is the one-line summary shown in lists |
| Persona | Personality, looks, voice, backstory |
| Default scenario | Used when you do not pick a scenario |
| First message | The opening reply |
| Example dialogue | Sample exchanges that teach the voice |
| Lore and notes | Always sent to the model for this character |

Fast ways to make one: **Characters → New character → Draft with Szop** (type one line), Muse in **Character** mode, import a card `.json`, or turn a document into a character.

### Scenarios

**Library → Scenarios**: a **Title**, a **Setting and premise**, and an **Opening narration** shown before the first message. Pick one when you begin a story or change it in the Scene sheet. The Scene sheet also has a **Custom scenario** box that overrides the chosen scenario.

### Prompts

**Library → Prompts**: reusable writing instructions (tone, pacing, length, things to avoid), sent as "Additional guidance" in the system prompt. Instructions meant for every story belong in **Settings → Roleplay instructions** instead.

### Packs

A **pack** bundles prompts and scripts. Pick the pack when you press **Begin** (or later in the Scene sheet).

> **Prompts and scripts only run when they are in the pack the story uses.** Lorebooks are different: any enabled lorebook can fire in any story.

### Scripts

Scripts run before every reply. Plain-text scripts are just notes the model can see. JavaScript scripts (first line `//js`) can count turns, track items, roll dice, change the mood, schedule events, remember facts, call a model and tidy replies. See **[SCRIPTING.md](SCRIPTING.md)**.

### Lorebooks

**Library → Lorebooks.** Each entry has a Title, Keys (comma-separated, `/regex/i` allowed), Content, Always, Enabled and Priority. Keyword hits always run; with **Semantic lore** on, embeddings also retrieve related entries.

Book-level settings:

| Setting | Meaning |
|---|---|
| Scan depth | Recent messages searched for keys (1 = your latest message only) |
| Max entries / Token budget | Per-book caps per turn (0 = none) |
| Case-sensitive / Whole words | Defaults for every entry |
| Recursive scanning | Fired entries can wake other entries (1–3 passes) |
| Insert lore | System prompt, or beside your latest message |
| Semantic search | Follow the global setting or keywords only, plus a strictness slider |

Entry-level settings: secondary keys with a rule (any / all / none / not-all), chance %, sticky turns, cooldown turns, delay turns, scan-depth / case / whole-word / insert overrides, inclusion group (only the top priority in a group fires), "cannot wake other entries", and an optional **When** predicate (same language as the script `//@when` header, see SCRIPTING.md).

Global limits (Settings): **Lore hits to inject** (1–12) and **Lore token budget**. Turns are counted in your messages; regenerating does not advance sticky or cooldown timers.

Tips for small models: keep entries to 1–3 sentences, use specific keys, keep Always entries few, set a token budget, and prefer secondary keys or groups over many near-duplicate entries.

---

## Scene state tracking

State is resolved **before** each reply, so the writer already knows about your move.

1. **Rules (0 ms, 0 tokens).** Instant detection of posture (sit / stand / kneel / crouch / lie), distance (step back / approach), breaking contact, and drawing or stowing items. It ignores quoted dialogue, other people's actions and negations ("I don't sit"). Works with no model loaded.
2. **Micro-agent (Slot 2).** Sees the current state, the character's previous reply and your message, and returns only what changed as flat `Name.field=value` lines (about 20–60 tokens, no grammar). Short timeout; if Slot 2 is offline or slow the rules still apply.
3. **Merge and inject.** The state is stored on the chat and appended to the newest turn as a compact `[Scene state]` table (strong recency, not buried in the system prompt).

The scene has environment fields (`location`, `distance`, `tension`, `vibe`, `props`, `transition`, `remember`) and per-person fields (`posture`, `clothing`, `holding`, `contact`, `physiological`, `emotional`, `markers`).

Edit it any time in **Scene sheet → Scene state** as `env.key=value` lines plus an `@actors` table. Clear the box to reset. Regenerate and rewind restore the state captured before that user turn.

**Settings → State updater:** Auto, Rules only, Rules + Slot 2 only, or Rules + main model (slower).

Scripts can read and write the scene (`context.scene`, `context.scene.set(...)`), and `//@when` predicates can test it.

---

## Group chats

Tick extra characters under **Add characters (group chat)** when you start a story, or use **Scene → Group chat → Add** on an existing story.

- **One shared transcript, one speaker per call.** A rule-based director picks who speaks next: addressed by name first, then Chatty/Quiet setting, whether they have spoken this turn, and how long they have been silent. Each line is appended before the next speaker is chosen, so characters react to each other.
- **Cache-friendly prompt.** The world, cast, relationships and transcript come first; only the speaking character's card and the instruction sit at the end, so `llama.cpp` reuses most of its work when the speaker changes. The prompt is a strict `[system, user]` pair, which every chat template accepts.
- **Guards.** A leading `Name:` is stripped, text written for another speaker is cut, and stop sequences are sent to the server.
- **Controls.** Chips above the message box make a character speak now. In the Scene sheet: Auto/Manual, most replies per turn, Quiet/Normal/Chatty per character, relationships text.
- **Merged opening scene.** Starting a group story runs one short "beat" call per character, then one merge call that writes a single opening scene with you and every character together. Premise precedence: custom scenario on the start sheet, then the chosen library scenario, then a scenario invented by merging the cast's own. Turn off in Settings → *Merge the cast into one opening scene*.
- Regenerate redoes only the last line. Scripts, lorebooks, scene state and notes apply to every speaker; in scripts, `context.character` is the character currently speaking.

---

## Rolling story memory

**Settings → Rolling story memory** (on by default) and **Memory summary size** (default 260 words). **Scene → Story memory** lets you view, edit, summarize now, clear, or switch it off for one story.

- When history outgrows its budget, the oldest turns are **folded into a summary** instead of being dropped. It runs only when needed, in small chunks, until the recent window is about half full again.
- **Your important lines and actions are kept word for word.** The summarizer only picks ids of your sentences, `*actions*` and `"speech"`; the app copies the exact text, so nothing is paraphrased or invented. If it picks none, a rule-based scorer (promises, oaths, secrets, threats, deals, lasting actions) fills in. Up to 20 are kept.
- The summary is rewritten, not appended, so it stays small. It sits in the system prompt, which also helps prompt caching.
- The summarizer is the Reasoner if it is on for that story, otherwise the main writer.
- Failure-safe: a failed summary falls back to plain trimming; rewinding into summarized turns drops the stale memory; a line in the chat marks where the summarized turns end.
- Memory is budgeted in tokens, calibrated once per chat against `llama-server`'s `/tokenize`, and capped to what fits in `n_ctx` after the system prompt and reply length.

---

## Reasoner (optional cloud planner)

**Settings → Reasoner (optional).** Off by default. With it off, unset or unreachable, Szop behaves exactly as without it.

| Mode | Behaviour |
|---|---|
| **Plan** | A cloud model reads the story, cast, active lore and scene state, and returns a short beat plan. Your normal writer (local or cloud) turns it into prose in the character's voice. |
| **Write** | The reasoner writes the reply itself. |

- **Beat gradient.** Beats sit on one axis, *ambient ↔ character ↔ story ↔ lore*, and declare where they start and drift to (e.g. `ambient→story`). The writer weaves each beat as one passage. Emphasis sliders set the overall mix; *Beats per plan* is Few / Normal / Rich.
- **Longer replies.** While a plan is active, reply length rises to *Reply length while active* (default 700 tokens; about 70% of that per speaker in groups).
- **Groups.** One plan chooses the speakers and gives each their own beats, replacing the rules director (untick to keep the rules director).
- **Fail-safe.** An error or a call over about 75 seconds means the reply is written without a plan. A `<think>` block is stripped from the output.
- **Switches.** Settings, the *Reasoner* chip above the message box, or *Off for this story* in the Scene sheet. The API key is excluded from backups.
- **Transparency.** Replies written from a plan have a *Scene plan* note you can open.
- Scripts can also call it with `context.ask(...)` (see SCRIPTING.md).

> While the Reasoner is on, the story so far, character cards, active lore and scene state are sent to the provider you configured.

---

## Muse (brainstorm partner)

Muse opens with a picker: **Character, Scenario, Lorebook, Script, Prompt, Anything**. Each mode swaps in its own format prompt and a suitable reply length so small models produce layouts the app can parse.

- Export from the **Save this reply** bar or the export icon on any Muse reply. It always opens the editor first; nothing is saved until you press Save.
- Lorebook replies can become a new lorebook or be added to an existing one.
- **Script mode** brainstorms in plain words, then hands off to the Script builder.
- **Settings → Muse system prompt** sets the partner's personality; the mode's format block is always added. *Import active style rules* bakes your learned rules into the base prompt; *Reset* restores the default.

---

## Documents

**Library → Documents** reads a story, wiki or notes file (`.txt`, `.md`, `.html`, …) in batches and extracts characters, relationships, places, rules and hooks into editable notes. From the notes you can **Attach as lore** to a character, **Make lorebook**, **Draft a character** or scenario, or **Send to Muse**. You can pause and resume; progress is kept. A small Slot 2 model reads without interrupting the main writer.

---

## Ratings and style rules

- 👍 / 👎 on any reply is logged locally.
- **Library → Insights** shows counts and recent samples.
- **Propose style rules from ratings** distils short guidance from your good and bad samples.
- Active style rules are injected into **Muse**, not into story chats. To shape story replies use Prompts or **Settings → Roleplay instructions**.

---

## Settings reference

| Setting | What it does |
|---|---|
| Choose / change model | Main GGUF (Slot 1) |
| Context size (`-c`) | Total tokens the server can hold; changing it restarts the server |
| Threads (`-t`) | CPU threads (4–8 on most phones) |
| Flash attention (`--flash-attn on/off`) | Lower memory and faster on supported hardware |
| Memory | Tokens of chat history sent (auto-capped to fit) |
| Reply length | Maximum tokens per reply |
| Power User Samplers | Min-P, Top-P, Top-K, repetition penalty, DRY, plus presets by model family |
| Writer backend | Local, or Cloud Writer (OpenRouter, Groq, OpenAI-compatible; Slot 2 and embeddings stay local) |
| State updater | Auto / Rules only / Rules + Slot 2 / Rules + main model |
| Physical-state daemon | Small GGUF for Slot 2 |
| Choose embed model, Lazy-start, Semantic lore | Embedding sidecar and semantic retrieval |
| Lore hits / Lore token budget | Global lore caps |
| Rolling story memory, Memory summary size | See above |
| Reasoner | See above |
| Roleplay instructions | System instructions for every story |
| Muse system prompt | Brainstorm partner persona |
| Your name | Value of `{{user}}` |
| Export / Import backup | See [Backups](#backups) |

---

## Model slots and ports

| Slot | Port | Role |
|---|---|---|
| **Slot 1, main writer** | 9180 | Story replies (or Cloud Writer when enabled) |
| **Slot 2, state daemon** | 9181 | Physical-state tracker and document reading; its own GGUF |
| **Embed** | 9182 | nomic-embed or similar; lazy-started, started with `--embeddings` |

- All servers run with `-np 1`. In the Android app the main address is `http://127.0.0.1:9180`.
- The state daemon uses fewer threads and a smaller context so both models can coexist in RAM. It runs without a grammar (small models loop on strict multi-line GBNF); `assets/phys.gbnf` is a per-request schema, not loaded globally.
- The embed server falls back to the main model's `/v1/embeddings` if the sidecar is offline.
- Lore vectors are pre-embedded when you save a lorebook or script (with Semantic lore on), cached in IndexedDB keyed by content hash and embed model, and scored in one typed-array pass.

---

## Privacy and security

- Characters, chats, lore, scripts and documents live in the app's own storage on the phone.
- Text leaves the device **only** if you enable **Cloud Writer** or **Reasoner** (and then only to the provider you set).
- Backups exclude your API key.
- Scripts run in a **Web Worker sandbox**: no `fetch`, XHR, WebSocket, `importScripts`, nested Workers, IndexedDB, `window`, `document` or `localStorage`. A compute watchdog (default 1500 ms) kills runaway scripts.
- Scripts that use `mem`, `ask`, `scene.write`, `emit` or `embed` declare it with `//@needs`; Szop asks once per device before they run.
- Local `llama-server` calls carry a per-launch API key (added only to `127.0.0.1:918x` requests).
- The WebView refuses `file://` requests outside the app's own `www` directory; `allowContentAccess` is off. The Android build sets `allowBackup=false` with data-extraction rules.
- Child processes are watchdogged: `llama-server` is started through a small `sh` wrapper (with a pidfile) that kills it when the app process disappears.

---

## Backups

**Settings → Export backup** saves characters, library, chats, documents and Muse (API key left out). **Import backup** restores one. If you see "Storage is full", export a backup and delete old chats.

---

## Building from source

### CI (GitHub Actions)

`.github/workflows/apk.yml` builds `llama-server` for arm64 (NDK, `android-28`, `armv8.2-a+dotprod`), packages it as `libllama_server.so`, copies `www/index.html` into the app assets and runs `gradle assembleDebug`. The result is uploaded as the `szop-apk` artifact (`szop.apk`). Check the workflow file for which `llama.cpp` ref it builds and whether a GitHub Release is published on every push or only on manual runs.

### Local requirements

- JDK 17, Gradle 8.9, Android SDK 34 (`minSdk 28`, `targetSdk 34`), arm64-v8a only.
- A `llama-server` binary built for arm64 Android, placed at `android/app/src/main/jniLibs/arm64-v8a/libllama_server.so`.
- `www/index.html` copied to `android/app/src/main/assets/index.html`.
- Application id / namespace: `com.szop.chat`.
- The debug build uses a fixed `debug.keystore`, so each build can update-install over the last one and keep your models and data.

### Termux

`SETUP-TERMUX.md` has copy-paste commands for installing `git` and `gh`, setting your identity, logging in to GitHub and pushing the project from a phone.

---

## Project layout

```
Szop/
├── README.md              this file
├── SCRIPTING.md           scripting guide and command reference
├── PATCHES.md             audit and change notes
├── SETUP-TERMUX.md        Termux + GitHub setup
├── Szop_Forge.html        companion single-file tool for generating/upgrading roleplay
│                          training conversations as JSONL
├── www/index.html         the whole app UI and engine (single file)
├── assets/phys.gbnf       per-request grammar for multi-character physical state
├── android/               Gradle project (Kotlin shell, MainActivity.kt)
└── .github/workflows/     APK build
```

---

## Troubleshooting

| Symptom | What to check |
|---|---|
| "Couldn't reach the model" | **Settings → Test connection**. Confirm a model is chosen. After swiping the app away, reopen it so the server restarts. |
| The character forgets things | Raise Memory and Context size; put lasting facts in Lore and notes or a lorebook; use a short author's note for what matters now. |
| Everything is slow | Smaller or more heavily quantized model; lower Context and Memory; State updater on Rules only or Slot 2; turn off Semantic lore if you have no embed model. |
| A script does nothing | Is it in the pack the story uses? Is the first line exactly `//js`? Is `context.` spelled right? Check **Scene → Script trace**. |
| A lore entry never fires | Lorebook and entry enabled? Keys present in the scanned messages (scan depth, whole words, case)? Secondary keys blocking? Chance / Delay / Cooldown / Group in play? Over a budget? |
| Script builder does nothing | It needs the model server running (**Test connection**). |
| A group character writes for someone else | Regenerate, set that character to Quiet, add relationships text in the Scene sheet. |
| Muse ignored the format | Ask it to "rewrite using the exact labels", lower Creativity, or switch mode. |
| Replies get cut off | Raise Reply length and make sure Context size leaves room for it. |

---

## License

Built around [llama.cpp](https://github.com/ggml-org/llama.cpp). Szop is free to use, modify and redistribute.

*Made for people who like their raccoons local and their roleplay private.*
