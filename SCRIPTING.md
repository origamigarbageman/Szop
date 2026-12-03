# Szop Scripting Guide

Everything you can do with Szop scripts: how they run, every header and trigger, every `context.*` command with what it does and an example, limits, debugging and ready-to-use recipes.

This guide was checked against the app's script runtime (`www/index.html`, the script Worker and the context builder). Where the code does something the in-app FAQ does not mention, it is marked **(from the code)**.

---

## Contents

1. [Mental model](#1-mental-model)
2. [Your first script](#2-your-first-script)
3. [Script file anatomy: `//js` and headers](#3-script-file-anatomy)
4. [The `//@when` predicate language](#4-the-when-predicate-language)
5. [Command reference](#5-command-reference)
   - [5.1 Plain names](#51-plain-names-available-without-context)
   - [5.2 Persistent state](#52-persistent-state)
   - [5.3 Reading the chat and character](#53-reading-the-chat-and-character)
   - [5.4 Talking to the writer and the UI](#54-talking-to-the-writer-and-the-ui)
   - [5.5 Hooks on the reply](#55-hooks-on-the-reply)
   - [5.6 Randomness](#56-randomness)
   - [5.7 Lore and embeddings](#57-lore-and-embeddings)
   - [5.8 Script memory (`context.mem`)](#58-script-memory-contextmem)
   - [5.9 Asking a model (`context.ask`)](#59-asking-a-model-contextask)
   - [5.10 Scene (`context.scene`)](#510-scene-contextscene)
   - [5.11 Script-to-script (`emit`, `on`, `run`)](#511-script-to-script-emit-on-run)
   - [5.12 Private knowledge (`context.know`)](#512-private-knowledge-contextknow)
6. [Execution order and lifecycle](#6-execution-order-and-lifecycle)
7. [Limits and the sandbox](#7-limits-and-the-sandbox)
8. [The Script builder](#8-the-script-builder)
9. [Recipes](#9-recipes)
10. [Debugging and common mistakes](#10-debugging-and-common-mistakes)
11. [Cheat sheet](#11-cheat-sheet)

---

## 1. Mental model

A **script** is a note or a tiny program that runs **before every reply**.

- A **plain-text script** (no `//js` line) is just text. The model can see it as reference material.
- A **JavaScript script** (first line `//js`) is code. It can read the chat, keep state, and decide what to tell the writer model for this one reply.

Three rules explain most behaviour:

1. **Scripts only run when they are in a pack**, and the story must be using that pack. (Library → Packs → tick the script, then pick that pack on **Begin** or in the Scene sheet.) Lorebooks are the exception: any enabled lorebook can fire in any story.
2. **The model never sees your variables.** `state`, `private` and `global` are bookkeeping. Only text you pass to `context.inject()` (and plain-text scripts) reaches the model.
3. **Regenerating a reply runs your scripts again.** Anything that counts, rolls or schedules must be guarded so it does not happen twice (see [the turn guard](#the-turn-guard)).

What a script can do in one sentence each:

| I want to… | Use |
|---|---|
| Tell the writer something for this reply | `context.inject(text)` |
| Remember something between turns | `state`, `private`, `global`, `context.mem` |
| Make something happen in N messages | `context.schedule(n, text)` |
| Change reply temperature or length once | `context.next.temp`, `context.next.max_tokens` |
| Edit the finished reply before display | `context.onReply = fn` |
| Do work after the reply is shown | `context.afterReply = fn` |
| Run only in certain situations | `//@when`, `//@trigger` headers |
| Read or change who holds what, tension, location | `context.scene` |
| Ask a model a side question | `await context.ask(...)` |
| Search lore by meaning | `await context.searchLore(...)` |
| Chain scripts together | `context.emit`, `context.on`, `context.run` |

---

## 2. Your first script

1. **Library → Scripts → New script.** Name it `counter`.
2. Paste:

```js
//js
if (state.seen !== context.chat.turn) {
  state.seen = context.chat.turn;
  state.turns = (state.turns || 0) + 1;
}
if (state.turns === 3) {
  context.inject("The mood warms slightly. Let a small kindness slip out.");
}
```

3. **Library → Packs → New pack**, tick `counter`.
4. Start a story: **Characters → Chat → pick your pack → Begin**.
5. Send three messages. On the third reply the writer receives the instruction.

If nothing happens, open **Scene → Script trace**: it shows which scripts ran, which were skipped and why, and any errors.

Prefer not to write code? Use the [Script builder](#8-the-script-builder), or a plain-text script like:

```
Szop never admits he took anything. If pressed, he changes the subject to food
and offers the user a very suspicious snack.
```

---

## 3. Script file anatomy

```js
//js                              ← line 1: marks this as code
//@name inventory                 ← optional headers, directly after //js
//@when scene.tension >= 6
//@trigger keyword: /lantern/i
//@needs mem, ask

// ...your code, top-level await allowed...
```

### The `//js` line

The very first line must be exactly one of these (leading whitespace is fine):

```
//js
/*js*/
"use js"        (also: "use advanced", "use worker")
```

Anything else makes the whole script plain text. The `//js` line is stripped before the code runs.

### Headers

Headers are comment lines that start with `//@`, placed **right after the `//js` line and before your code**. Blank lines between headers are allowed. The first non-header line ends the header block. Any unrecognised `//@something` line is ignored.

| Header | Form | Meaning |
|---|---|---|
| `//@name` | `//@name inventory` | Names the script so `context.run("inventory")` can find it, and labels it in the trace. Quotes are optional. Without it the script uses its Library name. |
| `//@when` | `//@when <predicate>` | The script only runs when the [predicate](#4-the-when-predicate-language) is true for the current scene. |
| `//@trigger keyword:` | `//@trigger keyword: /lantern/i` or `keyword: lantern` | Runs only if your latest message matches. A `/regex/flags` is a regex; plain text is a case-insensitive substring. A bare `//@trigger lantern` is treated as `keyword: lantern`. |
| `//@trigger when:` | `//@trigger when: scene.tension >= 7` | Same predicate language, but as a trigger (see how it combines below). |
| `//@trigger on: sceneChange` | | Runs on turns where the scene state changed since your last message. (`scene` is an alias.) |
| `//@trigger on: user` | | Runs every turn. (`always` and `turn` are aliases.) |
| `//@trigger on: emit:NAME` | `//@trigger on: emit:loot` | Idle until another script calls `context.emit("loot")` or `context.run(...)`. |
| `//@needs` | `//@needs mem, ask, scene.write` | Declares capabilities. Szop asks once per device, then remembers. Names: `mem`, `ask`, `scene.write`, `emit`, `embed`. |

### How `@when` and `@trigger` combine

- `//@when` is a **gate**: if it is false, the script is skipped.
- Then, if there are `//@trigger` lines, **at least one** non-emit trigger must match (they are OR-ed).
- No triggers at all means the script runs every turn (subject to `@when`).
- A script whose **only** triggers are `on: emit:...` never runs by itself; it runs when something emits or `run`s it. **(emit-only scripts)**

```js
//js
//@name tension-alarm
//@when scene.tension >= 7
//@trigger keyword: /\b(run|hide|scream)\b/i
//@trigger on: sceneChange
// Runs only if tension >= 7 AND (message says run/hide/scream OR the scene just changed).
```

### About `//@needs`

The app asks for consent the first time a pack's script declares a capability, and remembers the answer per device. If you decline, the scripts do not run (you get a toast). **(from the code)** The runtime does not itself block a call you forgot to declare, but declare everything you use anyway: it is the contract the user agrees to, and it appears in the trace.

---

## 4. The `//@when` predicate language

A deliberately small expression language (no `eval`). It is used by `//@when`, `//@trigger when:` and the lorebook entry **When** field.

### Values

| Form | Meaning |
|---|---|
| `scene.location` `scene.distance` `scene.tension` `scene.vibe` `scene.transition` `scene.remember` `scene.props` | Environment fields. `scene.props` is a comma-joined string. |
| `actor("Name").posture` `.clothing` `.holding` `.contact` `.physiological` `.emotional` `.markers` | A person's field. Name match is case-insensitive. Unknown actor gives an empty value. |
| `"text"` or `'text'` | String literal |
| `42`, `-3`, `0.5` | Number literal |
| `/regex/flags` | Regex literal (use with `~`) |
| `true`, `false` | Booleans |

### Operators

| Operator | Meaning |
|---|---|
| `~` | **Contains** (case-insensitive substring) when the right side is a string; **regex test** when the right side is a regex |
| `==` `!=` | Equality. A number compared with numeric-looking text is compared numerically. |
| `>` `<` `>=` `<=` | Numeric comparison. Text like `"5/10"` is read as `5`. |
| `&&` `||` | And / or |
| `( )` | Grouping |

A bare path with no operator (`actor("Emily").holding`) is true when it is non-empty. **There is no `!` (not).** Use `!=` or a regex that excludes.

### Examples

```
actor("Emily").holding ~ "lantern"
actor("Emily").emotional ~ /jealous|angry/i && scene.tension >= 6
scene.location ~ "kitchen" || scene.location ~ "pantry"
scene.tension >= 8
actor("Szop").posture == "sitting"
actor("Kestrel").contact ~ "Szop"
```

`scene.tension` is stored as `"N/10"` (clamped 1–10) and compares numerically, so `scene.tension >= 6` works as you would expect.

Errors in a predicate never crash the chat; an unparseable predicate evaluates to false (the script is skipped).

---

## 5. Command reference

Inside a script, `context` is always available. The names `state`, `roll`, `pick`, `weighted`, `Math`, `Date` and `console` are also available as plain variables. Scripts are wrapped in an **async function**, so you can use `await` at the top level.

### 5.1 Plain names (available without `context.`)

| Name | Same as | Notes |
|---|---|---|
| `state` | `context.state` | |
| `roll(n, sides)` | `context.roll` | |
| `pick(list)` | `context.pick` | |
| `weighted(items)` | `context.weighted` | |
| `Math`, `Date` | standard | |
| `console.log(...)` | `context.console.log` | Output is kept in the script log (visible in the trace). It is not shown in the chat. |

---

### 5.2 Persistent state

Three objects, saved automatically after your scripts finish. Keep **plain data only** (numbers, text, booleans, arrays, plain objects). Functions, `Map`/`Set` and circular objects are lost.

| Object | Scope | Survives | Notes |
|---|---|---|---|
| `context.state` | This chat | Messages, app restarts | Use for most things. Rolled with save states. |
| `context.private` | This chat | Same | Same as `state`, but meant for hidden bookkeeping and secrets. Never auto-injected. |
| `context.global` | **All chats** | Same | Shared across every story. |

> Neither `state` nor `private` is shown to the model. Only what you `inject` is.
> `context.private._sched` is used internally by `schedule`. Do not use that key.

**Example: first meeting and a turn counter**

```js
//js
if (!state.met) {
  state.met = true;
  context.inject("You just met the user for the first time. Be a little cautious.");
}
if (state.seen !== context.chat.turn) {
  state.seen = context.chat.turn;
  state.turns = (state.turns || 0) + 1;
}
if (state.turns === 10) context.toast("Ten exchanges already...");
```

**Example: cross-chat memory with `global`**

```js
//js
context.global.storiesStarted = context.global.storiesStarted || 0;
if (!state.counted) { state.counted = true; context.global.storiesStarted++; }
context.status("Stories started: " + context.global.storiesStarted);
```

#### The turn guard

Because regenerate re-runs scripts, wrap anything that must happen **once per turn**:

```js
if (state.seen !== context.chat.turn) {
  state.seen = context.chat.turn;
  // counters, rolls, schedules, one-shot flags go here
}
```

---

### 5.3 Reading the chat and character

Read-only information about the current moment.

| Command | Value |
|---|---|
| `context.chat.last_message` | The message you just sent (string) |
| `context.chat.turn` | Number of non-empty messages so far, yours **and** the character's, including the one you just sent. One exchange adds 2. |
| `context.chat.message_count` | Same number as `turn` |
| `context.chat.last_messages` | The last 12 messages as `{role, message}` |
| `context.chat.messages` | Same as `last_messages` **(from the code)** |
| `context.chat.history` | Every message, same shape |
| `context.chat.user_name` | Your display name |
| `context.chat.conversation_id` | Unique id of this chat |
| `context.character.name` | The character's name (in a group chat, the one speaking now) |
| `context.character.lore` | The character's lore text |

Roles in message objects are `"user"` and `"assistant"`.

**Example: react to the last thing the character said**

```js
//js
const prev = context.chat.history.filter(m => m.role === "assistant").at(-1);
if (prev && /\?\s*$/.test(prev.message) && context.chat.last_message.length < 12) {
  context.inject("The user answered curtly. Notice it, and don't push.");
}
```

#### Overriding the character for one reply

These are readable **and writable**. Changes apply to this reply only. The saved character card is not changed, so set them again each turn.

| Property | What it is |
|---|---|
| `context.character.personality` | The persona text sent to the model |
| `context.character.scenario` | The scenario text |
| `context.character.example_dialogs` | The example dialogue |

```js
//js
if (context.scene && parseInt(context.scene.get("tension"), 10) >= 8) {   // tension is stored as "N/10"
  context.character.personality += "\nUnder pressure, Szop's sentences get short and clipped.";
}
context.character.scenario = "Rainy night in a neon-soaked alley behind the old arcade.";
```

---

### 5.4 Talking to the writer and the UI

#### `context.inject(text)`

Adds `text` to the model's notes **for this reply only**. Empty text is ignored. You can call it several times. This is the main way a script influences the story.

```js
context.inject("Write in short, punchy paragraphs. No purple prose.");
```

Keep injections to one short sentence each; small models follow short instructions best.

#### `context.toast(message)`

Shows a small popup to **you** (not the model).

```js
context.toast("Ten turns already...");
```

#### `context.status(message)`

Sets a status line in the app. Pass `null` to clear it. Not shown to the model.

```js
context.status("Affinity " + state.aff);
context.status(null);   // clear
```

#### `context.schedule(n, payload)`

After `n` more messages, inject `payload`. `n` counts **messages** (yours and the replies), so `4` is about two exchanges. `payload` is a string or `{ text: "..." }`. It is stored in `context.private._sched` with a due turn of `now + n`, and fires on the first later run where the turn has reached it.

```js
//js
if (!state.siren) {                       // guard: don't re-schedule on regenerate
  state.siren = true;
  context.schedule(4, "A distant siren starts wailing. The mood shifts.");
}
```

#### `context.next`

Overrides for the **next generation only**.

| Property | Effect |
|---|---|
| `context.next.temp` | Sampling temperature |
| `context.next.max_tokens` | Maximum reply length |

```js
//js
if (/\b(fight|attack|run|duck|help!)/i.test(context.chat.last_message)) {
  context.next.temp = 0.7;
  context.next.max_tokens = 200;
  context.inject("Keep this reply short, tense and urgent.");
}
```

(When a Reasoner plan is active the reply length is raised to at least the plan length, so a smaller `max_tokens` may be overridden upward.)

---

### 5.5 Hooks on the reply

#### `context.onReply = fn`

`fn(text)` receives the **finished reply** and returns the text to show. Return `null`/`undefined` to leave it unchanged. It may be `async`. If several scripts set `onReply`, they all run, in order, each receiving the previous result. **(from the code)**

```js
//js
context.onReply = (text) =>
  text.replace(/\bcertainly\b/gi, "yeah")
      .replace(/\s+\u2014\s+/g, ", ")
      .trim();
```

Use `onReply` when you need to **edit** the visible text.

#### `context.afterReply = fn`

`fn(text)` runs **after the reply is on screen**. Use it for background work such as extracting facts into `mem` without making the reader wait. The return value is ignored. Multiple scripts can each register one. It has a softer time limit (see [Limits](#7-limits-and-the-sandbox)). **(multiple handlers: from the code)**

```js
//js
//@needs mem, ask
context.afterReply = async (text) => {
  const fact = await context.ask(
    "Extract one short continuity fact from this reply, or NONE:\n" + text,
    { max_tokens: 40, cache: true }
  );
  if (fact && !/^none\b/i.test(fact)) {
    await context.mem.set("chat", "fact_" + context.chat.turn, fact);
  }
};
```

> Changes to `state`, `private` and `global` made inside `onReply` or `afterReply` are saved.

---

### 5.6 Randomness

#### `context.roll(n, sides)`

Total of `n` dice with `sides` faces. Defaults: 1 die, 6 sides.

```js
const damage = context.roll(2, 6);   // 2d6
```

#### `context.pick(list)`

One random item from an array, or `null` if empty.

```js
const mood = context.pick(["curious", "annoyed", "playful"]);
```

#### `context.weighted(items)`

A random item by weight. Items are `{ w, v }` (weight, value). A bare value counts as weight 1.

```js
const loot = context.weighted([
  { w: 5, v: "a half-eaten sandwich" },
  { w: 3, v: "a shiny bottlecap" },
  { w: 1, v: "a real gold coin" }
]);
context.inject("Szop found: " + loot);
```

**Example: dice on request** (`roll 2d6` or `roll d20` in your message)

```js
//js
const m = context.chat.last_message.match(/\broll (\d*)d(\d+)\b/i);
if (m) {
  const n = Math.min(+m[1] || 1, 10);
  const sides = Math.min(+m[2], 100);
  const total = context.roll(n, sides);
  context.inject("The user rolled " + n + "d" + sides + " and got " + total + ". Narrate the outcome honestly.");
}
```

**Example: weather that changes every few turns**

```js
//js
if (!state.weather || (context.chat.turn % 6 === 0 && state.wxTurn !== context.chat.turn)) {
  state.wxTurn = context.chat.turn;
  state.weather = context.weighted([
    { w: 5, v: "a light drizzle" },
    { w: 3, v: "clear and windy" },
    { w: 1, v: "a sudden thunderstorm" }
  ]);
}
context.inject("Weather right now: " + state.weather + ". Mention it only when it matters.");
context.status("Weather: " + state.weather);
```

---

### 5.7 Lore and embeddings

These need **Settings → Semantic lore** and an embedding model. They are asynchronous: always `await` them. If embeddings are unavailable they throw, so wrap them in `try/catch` when the script must keep working without them. Time spent waiting on embeddings does **not** count against the script's compute limit.

#### `await context.embed(text)`

Returns the embedding vector for `text`.

```js
const vec = await context.embed("rainy alley at night");
```

#### `await context.similarity(a, b)`

How close two texts (or a text and a vector) are, roughly 0 to 1.

```js
const score = await context.similarity("soft fur", "fluffy tail");
```

#### `await context.searchLore(query, count, entries?)`

Searches lorebooks **and plain-text scripts** by meaning and returns the best matches. `count` defaults to 4. `entries` is an optional pool to restrict the search. Each hit is:

| Field | Meaning |
|---|---|
| `h.text` | The lore text (**not** `h.content`) |
| `h.source` | Where it came from |
| `h.keys` | Its keys |
| `h.score` | Similarity score |

```js
//js
const hits = await context.searchLore(context.chat.last_message, 3);
for (const h of hits) {
  if (h.score > 0.3) context.inject(h.text);
}
```

---

### 5.8 Script memory (`context.mem`)

A small persistent key-value store that survives across turns without stuffing everything into `state`. Everything is **async**. Declare `//@needs mem`.

| Command | Returns | Meaning |
|---|---|---|
| `await context.mem.set(scope, key, value)` | `true` | Store a value. Objects are stored as JSON. |
| `await context.mem.get(scope, key)` | value or `null` | Read one key. Missing gives `null`. |
| `await context.mem.del(scope, key)` | `true` | Delete a key. |
| `await context.mem.list(scope, prefix?)` | `[{k, v, t}]` | All keys, optionally by key prefix. `t` is the turn the value was written. |
| `await context.mem.search(query, k?, scope?)` | rows, best first | Keyword search across keys and values. `k` defaults to 5, `scope` to `"chat"`. |

**Scopes**

| Scope | Shared by |
|---|---|
| `"chat"` | This story only (default) |
| `"char"` | This character across all stories |
| `"global"` | Everything |

**Rollback safety.** Each write is tagged with the message index. When you **regenerate or rewind**, writes from the discarded turns are rolled back, so memory stays consistent with the visible story.

**Quotas** (a write over quota throws): at most **200 keys per scope**, **8192 bytes per value**, **256 KB per scope**.

> Values come back as stored. If you store an object, treat the result of `get` defensively: it may be parsed already or still be a JSON string, depending on the storage path. A safe pattern is `typeof v === "string" ? JSON.parse(v) : v` inside a `try`.

```js
//js
//@needs mem
await context.mem.set("chat", "last_gift", "lantern");
const gift = await context.mem.get("chat", "last_gift");          // "lantern"
const hits = await context.mem.search("betrayal", 3, "chat");
for (const h of hits) context.inject("Remember: " + (h.v || h));
const all = await context.mem.list("chat", "fact_");              // [{k, v, t}, ...]
await context.mem.del("chat", "last_gift");
```

---

### 5.9 Asking a model (`context.ask`)

A one-shot completion from inside a script. Declare `//@needs ask`.

```js
const text = await context.ask(prompt, options);
```

| Option | Default | Meaning |
|---|---|---|
| `model` | `"reasoner"` | `"reasoner"` (aliases `"slot2"`, `"rz"`) uses the cloud Reasoner **if it is configured**, otherwise falls back to the main writer. `"main"` uses the writer model. Using the reasoner leaves the writer's prompt cache alone. |
| `max_tokens` (or `m`) | 80 | Clamped to 8–512 |
| `temperature` (or `t`) | 0.4 | Sampling temperature |
| `system` | "Reply with only the requested content…" | Override the system message |
| `json` | false | Ask for JSON and try to parse it. Check what you get back and guard for failure. |
| `cache` | true | Identical calls (same prompt, options and backend) return a cached answer. Up to 64 are kept. |

**Per-turn limits** (exceeding one throws; wrap in `try/catch` if it is optional):

| Limit | Value |
|---|---|
| Calls per turn | 4 |
| Nesting depth | 2 |
| Total `max_tokens` per turn | 600 |

`ask` costs tokens (and time) every call. Prefer small `max_tokens`, `cache: true`, and `afterReply` for work the reader should not wait for.

```js
//js
//@needs ask
//@when actor("Emily").emotional ~ /jealous|angry/ && scene.tension >= 6
const thought = await context.ask(
  "One sentence: what is Emily privately thinking right now?",
  { model: "reasoner", max_tokens: 60, cache: true }
);
context.inject("Emily's private thought (do not state outright): " + thought);
```

---

### 5.10 Scene (`context.scene`)

`context.scene` is a **snapshot of the current scene state** for this turn, with helpers to read and write it. See *Scene state tracking* in the README for how the state is kept.

#### Fields

| Environment | Notes |
|---|---|
| `location` | Free text |
| `distance` | e.g. "touching distance" |
| `tension` | Stored `"N/10"` |
| `vibe` | Free text |
| `props` | Array of strings |
| `transition` | Last scene change, free text |
| `remember` | Short continuity note |
| `actors` | `{ "Name": { posture, clothing, holding, contact, physiological, emotional, markers } }` |

#### `context.scene.get(path)`

Reads a value by path. The prefixes `env.`, `scene.` and `world.` are optional. Actor names are case-insensitive.

```js
context.scene.get("tension");            // "5/10"
context.scene.get("location");
context.scene.get("Emily.holding");      // "lantern"
context.scene.get("Emily");              // the whole actor object
```

#### `context.scene.set(path, value)`  ·  needs `//@needs scene.write`

Updates the live scene for this turn **and the next**. Returns `true` on success.

| Path | Behaviour |
|---|---|
| `tension` | Parsed as an integer and clamped to 1–10, stored as `"N/10"`. Non-numbers are rejected (`false`). |
| `props` | Array, or text split on commas/semicolons; max 10 items |
| `transition`, `remember` | Text, up to 240 characters |
| any other environment field | Text, up to 120 characters |
| `Name.field` | Sets that actor's field (text up to 120), e.g. `Emily.holding`. Creates the actor if missing. Always include the field name. |

```js
//js
//@needs scene.write
//@name panic
if (/\b(gun|knife|scream)\b/i.test(context.chat.last_message)) {
  context.scene.set("tension", 9);
  context.scene.set("vibe", "frightened, urgent");
  context.scene.set("Emily.emotional", "terrified");
}
if (/\bhand(s|ed)? (her|him|them) the lantern\b/i.test(context.chat.last_message)) {
  context.scene.set("Emily.holding", "lantern");
}
```

**Reading scene in `//@when`** is covered in [section 4](#4-the-when-predicate-language). **Trace:** scene writes appear in **Scene → Script trace**.

---

### 5.11 Script-to-script (`emit`, `on`, `run`)

Lets one script hand work to another **in the same pack and the same turn**. Declare `//@needs emit`.

#### `context.emit(name, payload?)`

Fires an event. It (1) calls any listeners registered in this turn with `context.on(name, fn)`, passing `payload`, and (2) queues every script that has `//@trigger on: emit:name`. (Scripts triggered by an emit do not receive the payload; use `state` to pass data.)

#### `context.on(name, fn)`

Registers an in-turn listener for an event. Handy for a script to react to its own or an earlier script's emit.

#### `context.run(scriptName)`

Queues a script by its `//@name` (or Library name) to run this turn. Returns `true` if found and not already run, `false` otherwise (`[run miss]` shows in the log).

**Rules:** each script runs **at most once per turn**; chains stop after **depth 3**; emit-only scripts never run on their own.

```js
//js
//@name detector
//@needs emit
//@trigger keyword: /\b(loot|treasure|chest)\b/i
context.emit("loot");
```

```js
//js
//@name inventory
//@trigger on: emit:loot
state.loot = (state.loot || 0) + 1;
context.inject("Party loot count: " + state.loot);
```

---

### 5.12 Private knowledge (`context.know`)  *(from the code)*

Per-character private knowledge for cast members, used with characters that have a **private knowledge** field (group chats). Static knowledge lives on the card; scripts can add story-time knowledge. Names or ids are accepted as `ref`, case-insensitive for names.

| Command | Returns | Meaning |
|---|---|---|
| `context.know.get(ref)` | text (`""` if none/unknown) | Card knowledge plus whatever scripts added |
| `context.know.set(ref, text)` | `true` / `false` if no such cast member | Replace the runtime knowledge for that character |
| `context.know.append(ref, text)` | `true` / `false` | Add a line to it |

```js
//js
if (/\bsecret\b/i.test(context.chat.last_message) && !state.toldKestrel) {
  state.toldKestrel = true;
  context.know.append("Kestrel", "Szop admitted he took the lantern.");
}
```

This is the least-documented part of the API; test it in a small group story and check the effect in **Script trace** before relying on it.

---

## 6. Execution order and lifecycle

Each time a reply is generated (including regenerate):

1. **Scene state** is resolved from your message (rules, then the optional state daemon).
2. **Due schedules** fire: anything from `context.schedule` whose turn has arrived is added to this reply's injections.
3. **Scripts are collected from the pack**, in pack order:
   - Plain-text scripts are added as notes.
   - JS scripts are parsed; `//@when` and `//@trigger` decide whether each runs. Skipped scripts are logged with the reason.
4. **Capability check:** declared `//@needs` are confirmed once per device.
5. **Scripts run top to bottom** in a Web Worker. Emit-only scripts run when queued (depth ≤ 3, once each).
6. **Results are merged:** `inject` text goes to the writer's notes; `state`/`private`/`global` are saved; `next.*` overrides apply; scene writes are applied; script errors become a note line.
7. **The reply is generated.**
8. **`onReply` handlers** run on the finished text (in order).
9. The reply is shown. **`afterReply` handlers** run.

In a **group chat** the steps run per speaker call; `context.character` is whoever is speaking.

---

## 7. Limits and the sandbox

| Item | Limit |
|---|---|
| Compute time per run | **1500 ms** (advanced setting `scriptTimeout`). Time spent waiting on `await` of embeddings, `mem`, `ask` does not count. |
| Exceeding it | The script is killed, **its changes for that turn are discarded**, the reply still generates, and you get a toast. |
| `afterReply` time | `max(4 × limit, 12 s)` |
| `ask` | 4 calls, depth 2, 600 total `max_tokens` per turn |
| `mem` | 200 keys / 8192 B per value / 256 KB per scope |
| Emit chains | Depth 3, each script once per turn |
| `scene.set` | Tension 1–10; props ≤ 10 items; text ≤ 120 (240 for `transition`/`remember`) |
| Last-messages window | 12 messages |

**Not available** inside scripts: `window`, `document`, `localStorage`, `fetch`, XMLHttpRequest, WebSocket, `importScripts`, nested Workers, IndexedDB. Scripts cannot touch the page or the network; they can only use `context`.

**Errors never break the chat.** An exception in one script is caught, added to the model's notes for that turn as `[Script error in NAME: message]`, recorded in the trace, and the other scripts still run. (Fix errors quickly: the model sees that line.)

---

## 8. The Script builder

For small models, which fail when asked for a whole script. The app owns the structure and the model writes one short patch at a time.

Open it from **Library → Scripts → Build with Szop** or **Muse → Script mode → Script builder**.

1. **Plan.** Describe the idea. The model lists 2–5 small patches and the saved variables.
2. **Skeleton.** The app builds the empty script from the plan. Reorder, rename, add or remove patches before any code exists.
3. **Patches.** *Write next patch* or *Write all*. Each patch is 5–25 lines and uses a prompt made for its kind.
4. **Checks.** Each patch is cleaned (fences and prose stripped), syntax-checked, linted against the real `context.*` API and test-run in the same sandbox real scripts use. Failures get up to **two automatic repair attempts**. A patch that still fails is **commented out** so the rest runs.
5. **Test and save.** Run the whole script on sample messages, see what the writer would be told, then **Save as script**.

Each patch is wrapped in its own `try { }`, so one broken patch never stops the others.

**Patch kinds**

| Kind | Job | Typical API |
|---|---|---|
| **Track** | Read your message, update saved state | `context.chat.last_message`, `state.*` (no `inject`) |
| **Inject** | Turn state into one short instruction | `context.inject`, `context.status` (no state changes) |
| **Event** | Occasional random or scheduled happenings | `roll`, `pick`, `weighted`, `schedule` (guarded by turn) |
| **Reply** | Clean the finished reply | `context.onReply` |
| **Style** | Change temperature or length once | `context.next.temp`, `context.next.max_tokens` |

If a patch says **needs attention**: open it, read the red note (syntax error, unknown `context.` function, runtime error), edit by hand (it re-checks as you type), tap **Rewrite**, or reword *What it does*.

---

## 9. Recipes

All of these work as-is. Put each in its own script, add it to a pack, and start a story with that pack.

### Relationship meter driven by keywords

```js
//js
const msg = context.chat.last_message.toLowerCase();
if (state.aff === undefined) state.aff = 0;
if (state.affSeen !== context.chat.turn) {
  state.affSeen = context.chat.turn;
  if (/\b(thanks|thank you|please|sorry)\b/.test(msg)) state.aff += 1;
  if (/\b(shut up|stupid|hate you)\b/.test(msg)) state.aff -= 2;
  state.aff = Math.max(-5, Math.min(10, state.aff));
}
let tone = "neutral and guarded";
if (state.aff >= 6) tone = "warm, teasing and openly fond";
else if (state.aff >= 2) tone = "friendly but still testing the user";
else if (state.aff <= -2) tone = "cold, curt and suspicious";
context.inject("Current attitude toward the user: " + tone + ".");
context.status("Affinity " + state.aff);
```

### Simple inventory from what you say

```js
//js
state.items = state.items || [];
const msg = context.chat.last_message;
const word = "([a-z']+(?: [a-z']+)?)";
const clean = x => x.toLowerCase().replace(/ (and|then|but|to|on|in|so)$/, "");
const take = msg.match(new RegExp("\\b(?:pick up|take|grab|pocket) (?:the |a |an )?" + word, "i"));
const drop = msg.match(new RegExp("\\b(?:drop|toss|discard) (?:the |a |an |my )?" + word, "i"));
if (take && !state.items.includes(clean(take[1]))) state.items.push(clean(take[1]));
if (drop) state.items = state.items.filter(x => x !== clean(drop[1]));
if (state.items.length) context.inject("The user is carrying: " + state.items.join(", ") + ".");
```

(Rough by design. For exact tracking, let the scene state handle `holding`, or write to it with `context.scene.set`.)

### Hidden secret that slips out later

```js
//js
if (!context.private.secret) context.private.secret = "the lantern is cursed";
if (state.seen !== context.chat.turn) {
  state.seen = context.chat.turn;
  state.turns = (state.turns || 0) + 1;
}
if (state.turns >= 8 && !state.revealed) {
  state.revealed = true;
  context.inject("Nervously let slip that " + context.private.secret + ". Do not explain further.");
}
```

### Escalate tension and shorten replies in a fight

```js
//js
//@needs scene.write
//@name fight
//@trigger keyword: /\b(fight|attack|punch|run|duck|help!)/i
context.scene.set("tension", 8);
context.next.temp = 0.7;
context.next.max_tokens = 200;
context.inject("Keep this reply short, tense and urgent.");
```

### Only react when a character holds an item and tension is high

```js
//js
//@name lantern-fear
//@when actor("Emily").holding ~ "lantern" && scene.tension >= 6
context.inject("Emily keeps glancing at the lantern as though it might go out. Her voice drops.");
```

### Clean up the reply

```js
//js
context.onReply = (text) => text
  .replace(/\bcertainly\b/gi, "yeah")
  .replace(/\s+\u2014\s+/g, ", ")
  .trim();
```

### Scheduled event

```js
//js
if (!state.siren) {
  state.siren = true;
  context.schedule(4, "A distant siren starts wailing. The mood shifts and everyone glances toward the sound.");
}
```

### Search your lore by meaning

```js
//js
try {
  const hits = await context.searchLore(context.chat.last_message, 3);
  for (const h of hits) if (h.score > 0.3) context.inject(h.text);
} catch (e) { /* embeddings off: carry on */ }
```

### Continuity facts: extract after each reply, recall before the next

```js
//js
//@name continuity
//@needs mem, ask
const facts = await context.mem.search(context.chat.last_message, 3, "chat");
for (const f of facts) context.inject("Continuity: " + (f.v || f));

context.afterReply = async (text) => {
  const fact = await context.ask(
    "Extract ONE short continuity fact (a promise, injury, object, or secret) from this reply, or NONE:\n" + text,
    { model: "reasoner", max_tokens: 40, cache: true }
  );
  if (fact && !/^none\b/i.test(fact.trim())) {
    await context.mem.set("chat", "fact_" + context.chat.turn, fact.trim());
  }
};
```

### Detector + handler with emit

```js
//js
//@name detector
//@needs emit
//@trigger keyword: /\b(loot|treasure|chest)\b/i
context.emit("loot");
context.on("loot", () => context.status("Loot signal fired"));
```

```js
//js
//@name inventory
//@trigger on: emit:loot
state.loot = (state.loot || 0) + 1;
context.inject("Party loot count: " + state.loot);
```

### A mood that changes every few turns, rolled once per turn

```js
//js
if (state.moodTurn !== context.chat.turn && context.chat.turn % 6 === 0) {
  state.moodTurn = context.chat.turn;
  state.mood = context.pick(["curious", "restless", "sleepy", "mischievous"]);
}
if (state.mood) context.inject("Szop is feeling " + state.mood + " right now.");
```

---

## 10. Debugging and common mistakes

**Where to look**

- **Scene → Script trace** shows, for the last turn: scripts that ran, scripts skipped and why (`when: ...` or trigger), declared needs, emits, scene writes and errors.
- The model sees error text as `[Script error in NAME: message]`. If a reply mentions a script error, that is why.
- A script killed by the time limit gives a toast and a note that its changes were discarded.

**Checklist when a script does nothing**

1. Is the script in the **pack** the story was started with?
2. Is line 1 exactly `//js` (or `/*js*/`)? Otherwise it is plain text.
3. Are headers directly after the `//js` line, before code?
4. Is `//@when` or `//@trigger` hiding it? Check the trace for `[skip ...]`.
5. Is `context.` spelled right? An unknown function throws.
6. Did you `inject`? Setting `state` alone never reaches the model.

| Mistake | Fix |
|---|---|
| Counter goes up twice after regenerate | Use the [turn guard](#the-turn-guard) |
| `schedule` fires twice, or a one-shot repeats | Guard with a `state` flag |
| `h.content` is undefined | Lore hits use **`h.text`** |
| Predicate with `!` never works | There is no `!`. Use `!=` or a regex |
| `scene.tension == 5` does not match | Compare with `>=`/`<=`, or `==` against a number (it is compared numerically) |
| `await` on embeddings throws | Embeddings are not enabled/ready: wrap in `try/catch` |
| `mem.get` returns a string where you stored an object | Parse defensively (see 5.8) |
| `onReply` returns nothing and the text vanishes | It only replaces the text when you return a value other than `null`/`undefined`; return the new string |
| Script loops and is killed | Keep compute short; the limit is about 1.5 s |
| `ask` throws "per-turn call limit" | You hit 4 calls / 600 tokens in one turn; lower `max_tokens` or use `cache: true` |
| Emitted script never runs | It must be in the **same pack**, have `//@trigger on: emit:NAME`, and not already have run this turn |
| Variables are not "known" by the model | Only `inject` text and plain scripts are visible to the model |
| `context.character.personality = ...` seems to reset | It applies to this reply only; set it every turn |

---

## 11. Cheat sheet

```
HEADER (right after //js)
  //@name NAME
  //@when PREDICATE
  //@trigger keyword: /re/i | text
  //@trigger when: PREDICATE
  //@trigger on: sceneChange | user | emit:NAME
  //@needs mem, ask, scene.write, emit, embed

PREDICATE
  scene.location|distance|tension|vibe|transition|remember|props
  actor("Name").posture|clothing|holding|contact|physiological|emotional|markers
  ~  ==  !=  >  <  >=  <=   &&  ||   ( )     literals: "text" 42 /re/i true false

STATE
  state  private  global                      saved; never shown to the model

CHAT (read-only)
  context.chat.last_message / turn / message_count / last_messages / messages / history
  context.chat.user_name / conversation_id
  context.character.name / lore
  context.character.personality / scenario / example_dialogs   (writable, this reply only)

CONTROL
  context.inject(text)      context.toast(text)      context.status(text|null)
  context.schedule(n, text|{text})
  context.next.temp = 0.7   context.next.max_tokens = 200
  context.onReply = text => newText
  context.afterReply = async text => { }

RANDOM
  context.roll(n, sides)   context.pick(list)   context.weighted([{w, v}])

LORE / EMBEDDINGS (async)
  context.embed(text)   context.similarity(a, b)   context.searchLore(q, k, pool?)  -> [{text, source, keys, score}]

MEMORY (async, //@needs mem)    scopes: chat | char | global
  context.mem.set(scope, key, val)   .get(scope, key)   .del(scope, key)
  context.mem.list(scope, prefix?)   .search(query, k?, scope?)

MODEL CALL (async, //@needs ask)
  context.ask(prompt, { model:"reasoner"|"main", max_tokens, temperature, system, json, cache })

SCENE (//@needs scene.write to modify)
  context.scene.get(path)    context.scene.set(path, value)    context.scene.<field>

SCRIPT-TO-SCRIPT (//@needs emit)
  context.emit(name, payload?)   context.on(name, fn)   context.run(scriptName)

PRIVATE KNOWLEDGE (group chats)
  context.know.get(ref)   .set(ref, text)   .append(ref, text)

PLAIN NAMES
  state roll pick weighted Math Date console
```
