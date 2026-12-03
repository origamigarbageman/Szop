#!/usr/bin/env python3
import argparse, re, shutil, subprocess, sys, tempfile
from pathlib import Path


def replace_exact(src, old, new, label, already_marker=None):
    if already_marker and already_marker in src:
        print(f"  [SKIP] {label} (already applied)")
        return src
    if new in src:
        print(f"  [SKIP] {label} (already applied)")
        return src
    count = src.count(old)
    if count == 0:
        raise RuntimeError(f"Patch target not found for: {label}")
    if count > 1:
        raise RuntimeError(f"Patch target matched {count}x (expected 1) for: {label}")
    print(f"  [OK]   {label}")
    return src.replace(old, new, 1)


def apply_priority_1(html, kt):
    print("\n--- Applying Priority 1 ---")

    kt = replace_exact(
        kt,
        """        @JavascriptInterface fun memSet(scope: String, key: String, value: String, turn: Int) {
            scriptMemDb.set(scope, key, value, turn)
        }""",
        """        @JavascriptInterface fun memSet(scope: String, key: String, value: String, turn: Int) {
            scriptMemDb.set(scope, key, value, turn, "")
        }
        @JavascriptInterface fun memSet(scope: String, key: String, value: String, turn: Int, chatId: String) {
            scriptMemDb.set(scope, key, value, turn, chatId)
        }""",
        "MainActivity.kt: Bridge.memSet chatId overload",
        already_marker="fun memSet(scope: String, key: String, value: String, turn: Int, chatId: String)",
    )

    kt = replace_exact(
        kt,
        """/** Separate DB for script memory so a bad script cannot corrupt chats. */
class ScriptMemDb(ctx: Context) : SQLiteOpenHelper(ctx, "szop_scripts.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS mem (" +
            "scope TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, t INTEGER NOT NULL DEFAULT 0, " +
            "PRIMARY KEY (scope, k))"
        )
        db.execSQL("CREATE INDEX IF NOT EXISTS mem_scope_t ON mem(scope, t)")
    }
    override fun onUpgrade(db: SQLiteDatabase, oldV: Int, newV: Int) {}

    @Synchronized fun get(scope: String, key: String): String? {
        readableDatabase.rawQuery(
            "SELECT v FROM mem WHERE scope = ? AND k = ?", arrayOf(scope, key)
        ).use { c -> return if (c.moveToFirst()) c.getString(0) else null }
    }

    @Synchronized fun set(scope: String, key: String, value: String, turn: Int) {
        val cv = ContentValues().apply {
            put("scope", scope); put("k", key); put("v", value); put("t", turn)
        }
        writableDatabase.insertWithOnConflict("mem", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    @Synchronized fun del(scope: String, key: String) {
        writableDatabase.delete("mem", "scope = ? AND k = ?", arrayOf(scope, key))
    }

    @Synchronized fun list(scope: String, prefix: String): String {
        val arr = JSONArray()
        val sql = if (prefix.isEmpty())
            "SELECT k, v, t FROM mem WHERE scope = ? ORDER BY k"
        else
            "SELECT k, v, t FROM mem WHERE scope = ? AND k LIKE ? ORDER BY k"
        val args = if (prefix.isEmpty()) arrayOf(scope) else arrayOf(scope, "$prefix%")
        readableDatabase.rawQuery(sql, args).use { c ->
            while (c.moveToNext()) {
                arr.put(JSONObject().put("k", c.getString(0)).put("v", c.getString(1)).put("t", c.getInt(2)))
            }
        }
        return arr.toString()
    }

    /** Simple keyword search over key + value text. */
    @Synchronized fun search(query: String, limit: Int, scope: String): String {
        val arr = JSONArray()
        val words = query.lowercase().split(Regex("\\\\s+")).filter { it.isNotEmpty() }
        if (words.isEmpty()) return list(scope, "")
        readableDatabase.rawQuery(
            "SELECT k, v, t FROM mem WHERE scope = ?", arrayOf(scope)
        ).use { c ->
            val scored = ArrayList<Pair<Int, JSONObject>>()
            while (c.moveToNext()) {
                val k = c.getString(0) ?: ""
                val v = c.getString(1) ?: ""
                val hay = ("$k $v").lowercase()
                var s = 0
                for (w in words) if (hay.contains(w)) s++
                if (s > 0) scored.add(Pair(s, JSONObject().put("k", k).put("v", v).put("t", c.getInt(2)).put("score", s)))
            }
            scored.sortByDescending { it.first }
            for (i in 0 until minOf(limit.coerceAtLeast(1), scored.size)) arr.put(scored[i].second)
        }
        return arr.toString()
    }

    /** Remove rows written at or after fromTurn for the given chat/char scopes. */
    @Synchronized fun rollback(chatId: String, charId: String, fromTurn: Int) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            if (chatId.isNotEmpty())
                db.delete("mem", "scope = ? AND t >= ?", arrayOf("h:$chatId", fromTurn.toString()))
            if (charId.isNotEmpty())
                db.delete("mem", "scope = ? AND t >= ?", arrayOf("c:$charId", fromTurn.toString()))
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }
}""",
        """/** Separate DB for script memory so a bad script cannot corrupt chats. */
class ScriptMemDb(ctx: Context) : SQLiteOpenHelper(ctx, "szop_scripts.db", null, 2) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS mem (" +
            "scope TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, t INTEGER NOT NULL DEFAULT 0, " +
            "chat_id TEXT NOT NULL DEFAULT '', PRIMARY KEY (scope, k))"
        )
        db.execSQL("CREATE INDEX IF NOT EXISTS mem_scope_t ON mem(scope, t)")
        db.execSQL("CREATE INDEX IF NOT EXISTS mem_scope_chat_t ON mem(scope, chat_id, t)")
    }
    override fun onUpgrade(db: SQLiteDatabase, oldV: Int, newV: Int) {
        if (oldV < 2) {
            try { db.execSQL("ALTER TABLE mem ADD COLUMN chat_id TEXT NOT NULL DEFAULT ''") } catch (_: Exception) {}
            db.execSQL("CREATE INDEX IF NOT EXISTS mem_scope_chat_t ON mem(scope, chat_id, t)")
        }
    }

    @Synchronized fun get(scope: String, key: String): String? {
        readableDatabase.rawQuery(
            "SELECT v FROM mem WHERE scope = ? AND k = ?", arrayOf(scope, key)
        ).use { c -> return if (c.moveToFirst()) c.getString(0) else null }
    }

    @Synchronized fun set(scope: String, key: String, value: String, turn: Int, chatId: String = "") {
        val cv = ContentValues().apply {
            put("scope", scope); put("k", key); put("v", value); put("t", turn); put("chat_id", chatId)
        }
        writableDatabase.insertWithOnConflict("mem", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    @Synchronized fun del(scope: String, key: String) {
        writableDatabase.delete("mem", "scope = ? AND k = ?", arrayOf(scope, key))
    }

    @Synchronized fun list(scope: String, prefix: String): String {
        val arr = JSONArray()
        val sql = if (prefix.isEmpty())
            "SELECT k, v, t FROM mem WHERE scope = ? ORDER BY k"
        else
            "SELECT k, v, t FROM mem WHERE scope = ? AND k LIKE ? ORDER BY k"
        val args = if (prefix.isEmpty()) arrayOf(scope) else arrayOf(scope, "$prefix%")
        readableDatabase.rawQuery(sql, args).use { c ->
            while (c.moveToNext()) {
                arr.put(JSONObject().put("k", c.getString(0)).put("v", c.getString(1)).put("t", c.getInt(2)))
            }
        }
        return arr.toString()
    }

    /** Simple keyword search over key + value text (punctuation-stripped, deterministic tie-break). */
    @Synchronized fun search(query: String, limit: Int, scope: String): String {
        val arr = JSONArray()
        val words = query.lowercase().split(Regex("[^\\\\p{L}\\\\p{N}_]+")).filter { it.isNotEmpty() }
        if (words.isEmpty()) return list(scope, "")
        readableDatabase.rawQuery(
            "SELECT k, v, t FROM mem WHERE scope = ? ORDER BY t DESC, k ASC", arrayOf(scope)
        ).use { c ->
            val scored = ArrayList<Pair<Int, JSONObject>>()
            while (c.moveToNext()) {
                val k = c.getString(0) ?: ""
                val rawV = c.getString(1) ?: ""
                val searchV = if (rawV.startsWith("{\\"__szv\\":1,\\"v\\":"))
                    rawV.removePrefix("{\\"__szv\\":1,\\"v\\":").removeSuffix("}")
                else rawV
                val hay = ("$k $searchV").lowercase()
                var s = 0
                for (w in words) if (hay.contains(w)) s++
                if (s > 0) scored.add(Pair(s, JSONObject().put("k", k).put("v", rawV).put("t", c.getInt(2)).put("score", s)))
            }
            scored.sortByDescending { it.first }
            for (i in 0 until minOf(limit.coerceAtLeast(1), scored.size)) arr.put(scored[i].second)
        }
        return arr.toString()
    }

    /** Remove rows written by this chat at or after fromTurn (never clobbers other chats' char memories). */
    @Synchronized fun rollback(chatId: String, charId: String, fromTurn: Int) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            if (chatId.isNotEmpty())
                db.delete("mem", "scope = ? AND t >= ?", arrayOf("h:$chatId", fromTurn.toString()))
            if (charId.isNotEmpty() && chatId.isNotEmpty())
                db.delete("mem", "scope = ? AND chat_id = ? AND t >= ?", arrayOf("c:$charId", chatId, fromTurn.toString()))
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }
}""",
        "MainActivity.kt: ScriptMemDb schema v2 + chat_id rollback + clean search",
        already_marker="SQLiteOpenHelper(ctx, \"szop_scripts.db\", null, 2)",
    )

    html = replace_exact(
        html,
        r"""async function memGet(scope, key, chatId, charId, turn){
  const sk = memScopeKey(scope, chatId, charId);
  const n = await memNative('get', [sk, String(key||'')]);
  if(n!==null) return n;
  const bag = memLoadBucket(sk);
  const row = bag[String(key||'')];
  if(!row) return null;
  return row.v;
}
async function memSet(scope, key, val, chatId, charId, turn){
  const sk = memScopeKey(scope, chatId, charId);
  const k = String(key||'');
  const v = val==null?'':(typeof val==='string'?val:J.stringify(val));
  try{ await memQuotaCheck(sk, k, v) }catch(e){ console.warn('mem quota', e); throw e }
  const n = await memNative('set', [sk, k, v, turn|0]);
  if(n!==null) return true;
  const bag = memLoadBucket(sk);
  bag[k] = {v, t: turn|0};
  memSaveBucket(sk, bag);
  return true;
}
async function memDel(scope, key, chatId, charId){
  const sk = memScopeKey(scope, chatId, charId);
  const n = await memNative('del', [sk, String(key||'')]);
  if(n!==null) return true;
  const bag = memLoadBucket(sk);
  delete bag[String(key||'')];
  memSaveBucket(sk, bag);
  return true;
}
async function memList(scope, prefix, chatId, charId){
  const sk = memScopeKey(scope, chatId, charId);
  const n = await memNative('list', [sk, prefix==null?'':String(prefix)]);
  if(n!==null) return n;
  const bag = memLoadBucket(sk);
  const pre = prefix==null?'':String(prefix);
  return Object.keys(bag).filter(k=>!pre||k.startsWith(pre)).map(k=>({k, v:bag[k].v, t:bag[k].t|0}));
}
async function memSearch(q, k, scope, chatId, charId){
  const sk = memScopeKey(scope||'chat', chatId, charId);
  const n = await memNative('search', [String(q||''), k==null?5:+k, sk]);
  if(n!==null) return n;
  const list = await memList(scope||'chat', '', chatId, charId);
  const qq = String(q||'').toLowerCase().split(/\s+/).filter(Boolean);
  if(!qq.length) return list.slice(0, k||5);
  const scored = list.map(row=>{
    const hay = (row.k+' '+String(row.v||'')).toLowerCase();
    let s = 0; for(const w of qq) if(hay.includes(w)) s++;
    return {...row, score:s};
  }).filter(r=>r.score>0).sort((a,b)=>b.score-a.score);
  return scored.slice(0, k||5);
}""",
        r"""const memEncode=v=>J.stringify({__szv:1,v:v===undefined?null:v});
function memDecode(raw){
  if(raw===null||raw===undefined) return null;
  if(typeof raw==='object') return (raw.__szv===1 && 'v' in raw) ? raw.v : raw;
  if(typeof raw==='string'){
    try{ const p=J.parse(raw); if(p&&typeof p==='object'&&p.__szv===1&&'v' in p) return p.v; }catch{}
  }
  return raw;
}
async function memGet(scope, key, chatId, charId, turn){
  const sk = memScopeKey(scope, chatId, charId);
  const n = await memNative('get', [sk, String(key||'')]);
  if(n!==null) return memDecode(n);
  const bag = memLoadBucket(sk);
  const row = bag[String(key||'')];
  if(!row) return null;
  return memDecode(row.v);
}
async function memSet(scope, key, val, chatId, charId, turn){
  const sk = memScopeKey(scope, chatId, charId);
  const k = String(key||'');
  const v = memEncode(val);
  try{ await memQuotaCheck(sk, k, v) }catch(e){ console.warn('mem quota', e); throw e }
  const n = await memNative('set', [sk, k, v, turn|0, String(chatId||'')]);
  if(n!==null) return true;
  const bag = memLoadBucket(sk);
  bag[k] = {v, t: turn|0, c: String(chatId||'')};
  memSaveBucket(sk, bag);
  return true;
}
async function memDel(scope, key, chatId, charId){
  const sk = memScopeKey(scope, chatId, charId);
  const n = await memNative('del', [sk, String(key||'')]);
  if(n!==null) return true;
  const bag = memLoadBucket(sk);
  delete bag[String(key||'')];
  memSaveBucket(sk, bag);
  return true;
}
async function memList(scope, prefix, chatId, charId){
  const sk = memScopeKey(scope, chatId, charId);
  const n = await memNative('list', [sk, prefix==null?'':String(prefix)]);
  if(n!==null) return n.map(r=>({...r, v:memDecode(r.v)}));
  const bag = memLoadBucket(sk);
  const pre = prefix==null?'':String(prefix);
  return Object.keys(bag).filter(k=>!pre||k.startsWith(pre)).map(k=>({k, v:memDecode(bag[k].v), t:bag[k].t|0}));
}
async function memSearch(q, k, scope, chatId, charId){
  const sk = memScopeKey(scope||'chat', chatId, charId);
  const n = await memNative('search', [String(q||''), k==null?5:+k, sk]);
  if(n!==null) return n.map(r=>({...r, v:memDecode(r.v)}));
  const list = await memList(scope||'chat', '', chatId, charId);
  const qq = String(q||'').toLowerCase().split(/[^\p{L}\p{N}_]+/u).filter(Boolean);
  if(!qq.length) return list.slice(0, k||5);
  const scored = list.map(row=>{
    const vStr = typeof row.v==='string'?row.v:J.stringify(row.v??'');
    const hay = (row.k+' '+vStr).toLowerCase();
    let s = 0; for(const w of qq) if(hay.includes(w)) s++;
    return {...row, score:s};
  }).filter(r=>r.score>0).sort((a,b)=>(b.score-a.score)||(b.t-a.t));
  return scored.slice(0, k||5);
}""",
        "www/index.html: consistent memEncode/memDecode + chat_id + punctuation-safe search",
        already_marker="const memEncode=v=>J.stringify({__szv:1",
    )

    html = replace_exact(
        html,
        r"""  for(const sk of ['h:'+(chatId||'_'), 'c:'+(charId||'_')]){
    const bag = memLoadBucket(sk);
    let changed = false;
    for(const k of Object.keys(bag)){
      if((bag[k].t|0) >= (fromTurn|0)){ delete bag[k]; changed = true }
    }
    if(changed) memSaveBucket(sk, bag);
  }""",
        r"""  for(const sk of ['h:'+(chatId||'_'), 'c:'+(charId||'_')]){
    const bag = memLoadBucket(sk);
    let changed = false;
    for(const k of Object.keys(bag)){
      const row = bag[k];
      const sameChat = sk.startsWith('h:') || !row.c || row.c === String(chatId||'');
      if(sameChat && (row.t|0) >= (fromTurn|0)){ delete bag[k]; changed = true }
    }
    if(changed) memSaveBucket(sk, bag);
  }""",
        "www/index.html: localStorage memRollback chat_id check",
        already_marker="const sameChat = sk.startsWith('h:')",
    )

    html = replace_exact(
        html,
        r"""      mem:{
        get:(scope,key)=>rpc('memGet',[String(scope||'chat'),String(key||'')]),
        set:(scope,key,val)=>rpc('memSet',[String(scope||'chat'),String(key||''),val==null?'':(typeof val==='string'?val:JSON.stringify(val))]),
        del:(scope,key)=>rpc('memDel',[String(scope||'chat'),String(key||'')]),""",
        r"""      mem:{
        get:(scope,key)=>rpc('memGet',[String(scope||'chat'),String(key||'')]),
        set:(scope,key,val)=>rpc('memSet',[String(scope||'chat'),String(key||''),val===undefined?null:val]),
        del:(scope,key)=>rpc('memDel',[String(scope||'chat'),String(key||'')]),""",
        "www/index.html: worker mem.set pass raw val",
        already_marker="val===undefined?null:val",
    )

    html = replace_exact(
        html,
        r"""function scenePathGet(sp, path){
  if(!sp) return undefined;
  const p = String(path||'').trim();
  if(!p) return undefined;
  const parts = p.split('.').filter(Boolean);
  if(!parts.length) return undefined;
  let head = parts[0], rest = parts.slice(1);
  if(/^(env|scene|world)$/i.test(head)){ head = rest.shift(); if(!head) return sp }
  // env field
  if(!rest.length && (head in sp) && head !== 'actors') return sp[head];
  // actor.field
  const actors = sp.actors || {};
  // case-insensitive actor match
  let name = head;
  for(const k of Object.keys(actors)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
  if(!rest.length) return actors[name];
  const field = rest.join('.').toLowerCase();
  return actors[name] ? actors[name][field] : undefined;
}
function scenePathSet(sp, path, val){
  if(!sp) return false;
  const p = String(path||'').trim();
  if(!p) return false;
  let parts = p.split('.').filter(Boolean);
  if(!parts.length) return false;
  let head = parts[0], rest = parts.slice(1);
  if(/^(env|scene|world)$/i.test(head)){ head = rest.shift(); if(!head) return false }
  const clean = (v,max=120)=>{
    if(v==null) return '';
    if(typeof v==='number' && isFinite(v)) return v;
    return String(v).replace(/\s+/g,' ').trim().slice(0,max);
  };
  // env-level field
  if(!rest.length && head !== 'actors'){
    const field = head.toLowerCase();
    if(field==='tension'){
      const n = parseInt(val,10);
      if(!isFinite(n)) return false;
      sp.tension = Math.min(10,Math.max(1,n))+'/10';
      return true;
    }
    if(field==='props'){
      const arr = (Array.isArray(val)?val:String(val).split(/\s*[,;]\s*/)).map(x=>String(x).trim()).filter(Boolean).slice(0,10);
      sp.props = arr; return true;
    }
    sp[field] = clean(val, field==='transition'||field==='remember'?240:120);
    return true;
  }
  // actor field
  sp.actors = sp.actors || {};
  let name = head;
  for(const k of Object.keys(sp.actors)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
  if(!sp.actors[name]) sp.actors[name] = {};
  const field = rest.join('.').toLowerCase() || 'holding';
  if(field==='present'){
    if(/^(no|false|0|absent)$/i.test(String(val))) { /* leave marker */ sp.actors[name].present = 'no'; return true }
    delete sp.actors[name].present; return true;
  }
  sp.actors[name][field] = clean(val);
  return true;
}""",
        r"""function scenePathGet(sp, path){
  if(!sp) return undefined;
  const p = String(path||'').trim();
  if(!p) return undefined;
  const parts = p.split('.').filter(Boolean);
  if(!parts.length) return undefined;
  let head = parts[0], rest = parts.slice(1);
  if(/^(env|scene|world)$/i.test(head)){ head = rest.shift(); if(!head) return sp }
  if(!rest.length && head !== 'actors'){
    const ef = SP_ALIAS[head.toLowerCase()] || head.toLowerCase();
    if(SP_ENV_FIELDS.includes(ef)) return sp[ef];
  }
  const actors = sp.actors || {};
  let name = head;
  for(const k of Object.keys(actors)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
  if(!rest.length) return actors[name];
  const rawF = rest.join('.').toLowerCase();
  const field = SP_ALIAS[rawF] || rawF;
  return actors[name] ? actors[name][field] : undefined;
}
function scenePathSet(sp, path, val){
  if(!sp) return false;
  const p = String(path||'').trim();
  if(!p) return false;
  let parts = p.split('.').filter(Boolean);
  if(!parts.length) return false;
  let head = parts[0], rest = parts.slice(1);
  if(/^(env|scene|world)$/i.test(head)){ head = rest.shift(); if(!head) return false }
  const clean = (v,max=120)=>{
    if(v==null) return '';
    if(typeof v==='number' && isFinite(v)) return v;
    return String(v).replace(/\s+/g,' ').trim().slice(0,max);
  };
  if(!rest.length && head !== 'actors'){
    const rawF = head.toLowerCase();
    const field = SP_ALIAS[rawF] || rawF;
    if(!SP_ENV_FIELDS.includes(field)) return false;
    if(field==='tension'){
      const n = parseInt(val,10);
      if(!isFinite(n)) return false;
      sp.tension = Math.min(10,Math.max(1,n))+'/10';
      return true;
    }
    if(field==='props'){
      const arr = (Array.isArray(val)?val:String(val).split(/\s*[,;]\s*/)).map(x=>String(x).trim()).filter(Boolean).slice(0,10);
      sp.props = arr; return true;
    }
    sp[field] = clean(val, field==='transition'||field==='remember'?240:120);
    return true;
  }
  sp.actors = sp.actors || {};
  let name = head;
  for(const k of Object.keys(sp.actors)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
  const rawF = rest.join('.').toLowerCase() || 'holding';
  const field = SP_ALIAS[rawF] || rawF;
  if(field==='present'){
    if(/^(no|false|0|absent|left|gone|away|out)$/i.test(String(val).trim())){
      if(sp.actors[name]) delete sp.actors[name];
      return true;
    }
    if(!sp.actors[name]) sp.actors[name] = {};
    return true;
  }
  if(!SP_ACTOR_FIELDS.includes(field)) return false;
  if(!sp.actors[name]) sp.actors[name] = {};
  sp.actors[name][field] = clean(val);
  return true;
}""",
        "www/index.html: scenePathGet/Set SP_ALIAS + field validation",
        already_marker="const ef = SP_ALIAS[head.toLowerCase()]",
    )

    html = replace_exact(
        html,
        r"""    // scene path helpers (self-contained; no main-thread dependency)
    if(ctx.scene && typeof ctx.scene==='object'){
      const sp=ctx.scene;
      const pathGet=function(path){
        const parts=String(path||'').split('.').filter(Boolean); if(!parts.length) return undefined;
        let head=parts[0], rest=parts.slice(1);
        if(/^(env|scene|world)$/i.test(head)){ head=rest.shift(); if(!head) return sp }
        if(!rest.length && head!=='actors' && (head in sp)) return sp[head];
        const acts=sp.actors||{}; let name=head;
        for(const k of Object.keys(acts)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
        if(!rest.length) return acts[name];
        return acts[name]?acts[name][rest.join('.').toLowerCase()]:undefined;
      };
      const pathSet=function(path,val){
        const parts=String(path||'').split('.').filter(Boolean); if(!parts.length) return false;
        let head=parts[0], rest=parts.slice(1);
        if(/^(env|scene|world)$/i.test(head)){ head=rest.shift(); if(!head) return false }
        const clean=function(v,max){ if(v==null)return ''; if(typeof v==='number'&&isFinite(v))return v; return String(v).replace(/\s+/g,' ').trim().slice(0,max||120) };
        if(!rest.length && head!=='actors'){
          const field=head.toLowerCase();
          if(field==='tension'){ const n=parseInt(val,10); if(!isFinite(n))return false; sp.tension=Math.min(10,Math.max(1,n))+'/10'; return true }
          if(field==='props'){ sp.props=(Array.isArray(val)?val:String(val).split(/\s*[,;]\s*/)).map(function(x){return String(x).trim()}).filter(Boolean).slice(0,10); return true }
          sp[field]=clean(val, field==='transition'||field==='remember'?240:120); return true;
        }
        sp.actors=sp.actors||{}; let name=head;
        for(const k of Object.keys(sp.actors)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
        if(!sp.actors[name]) sp.actors[name]={};
        sp.actors[name][rest.join('.').toLowerCase()||'holding']=clean(val); return true;
      };""",
        r"""    // scene path helpers (self-contained; mirrors main-thread SP_ALIAS & SP_*_FIELDS)
    if(ctx.scene && typeof ctx.scene==='object'){
      const sp=ctx.scene;
      const ALIAS={loc:'location',place:'location',dist:'distance',pos:'posture',position:'posture',held:'holding',hold:'holding',item:'holding',items:'holding',wearing:'clothing',outfit:'clothing',clothes:'clothing',touch:'contact',mark:'markers',injuries:'markers',prop:'props',environment_props:'props',phys:'physiological',physical:'physiological',arousal:'physiological',stamina:'physiological',body:'physiological',mood:'emotional',emotion:'emotional',psych:'emotional',psychological:'emotional',feelings:'emotional',intent:'emotional',tone:'vibe',atmosphere:'vibe',trans:'transition',delta:'transition',change:'transition',note:'remember',notes:'remember',memory:'remember',details:'remember',secrets:'remember',continuity:'remember'};
      const ENV_F=new Set(['location','distance','tension','vibe','props','transition','remember']);
      const ACT_F=new Set(['posture','clothing','holding','contact','physiological','emotional','markers']);
      const pathGet=function(path){
        const parts=String(path||'').split('.').filter(Boolean); if(!parts.length) return undefined;
        let head=parts[0], rest=parts.slice(1);
        if(/^(env|scene|world)$/i.test(head)){ head=rest.shift(); if(!head) return sp }
        if(!rest.length && head!=='actors'){ const ef=ALIAS[head.toLowerCase()]||head.toLowerCase(); if(ENV_F.has(ef)) return sp[ef]; }
        const acts=sp.actors||{}; let name=head;
        for(const k of Object.keys(acts)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
        if(!rest.length) return acts[name];
        const rawF=rest.join('.').toLowerCase(), field=ALIAS[rawF]||rawF;
        return acts[name]?acts[name][field]:undefined;
      };
      const pathSet=function(path,val){
        const parts=String(path||'').split('.').filter(Boolean); if(!parts.length) return false;
        let head=parts[0], rest=parts.slice(1);
        if(/^(env|scene|world)$/i.test(head)){ head=rest.shift(); if(!head) return false }
        const clean=function(v,max){ if(v==null)return ''; if(typeof v==='number'&&isFinite(v))return v; return String(v).replace(/\s+/g,' ').trim().slice(0,max||120) };
        if(!rest.length && head!=='actors'){
          const rawF=head.toLowerCase(), field=ALIAS[rawF]||rawF;
          if(!ENV_F.has(field)) return false;
          if(field==='tension'){ const n=parseInt(val,10); if(!isFinite(n))return false; sp.tension=Math.min(10,Math.max(1,n))+'/10'; return true }
          if(field==='props'){ sp.props=(Array.isArray(val)?val:String(val).split(/\s*[,;]\s*/)).map(function(x){return String(x).trim()}).filter(Boolean).slice(0,10); return true }
          sp[field]=clean(val, field==='transition'||field==='remember'?240:120); return true;
        }
        sp.actors=sp.actors||{}; let name=head;
        for(const k of Object.keys(sp.actors)) if(k.toLowerCase()===head.toLowerCase()){ name=k; break }
        const rawF=rest.join('.').toLowerCase()||'holding', field=ALIAS[rawF]||rawF;
        if(field==='present'){
          if(/^(no|false|0|absent|left|gone|away|out)$/i.test(String(val).trim())){ if(sp.actors[name]) delete sp.actors[name]; return true }
          if(!sp.actors[name]) sp.actors[name]={}; return true;
        }
        if(!ACT_F.has(field)) return false;
        if(!sp.actors[name]) sp.actors[name]={};
        sp.actors[name][field]=clean(val); return true;
      };""",
        "www/index.html: worker pathGet/pathSet SP_ALIAS + field validation",
        already_marker="const ALIAS={loc:'location'",
    )

    html = replace_exact(
        html,
        r"""function whenEval2(expr, scene){
  if(!expr || !String(expr).trim()) return true;
  // Rewrite dotted forms into a tiny AST via regex + recursive descent on a cleaned token stream.
  // Supported:
  //   actor("Name").field OP value
  //   scene.field OP value
  //   true / false
  //   ( ... ) && ||
  const src = String(expr);""",
        r"""function whenEval2(expr, scene, macros){
  if(!expr || !String(expr).trim()) return true;
  let src = String(expr);
  if(macros){
    src = src.replace(/\{\{char\}\}/gi, macros.char||'').replace(/\{\{user\}\}/gi, macros.user||cfg.user||'You');
  }""",
        "www/index.html: whenEval2 macro expansion",
        already_marker="function whenEval2(expr, scene, macros)",
    )

    html = replace_exact(
        html,
        r"""    if(src.startsWith('>=',i)||src.startsWith('<=',i)||src.startsWith('==',i)||src.startsWith('!=',i)){push(src.slice(i,i+2));i+=2;continue}
    if(c==='>'||c==='<'||c==='~'){push(c);i++;continue}""",
        r"""    if(src.startsWith('>=',i)||src.startsWith('<=',i)||src.startsWith('==',i)||src.startsWith('!=',i)){push(src.slice(i,i+2));i+=2;continue}
    if(c==='!'||c==='>'||c==='<'||c==='~'){push(c);i++;continue}""",
        "www/index.html: whenEval2 tokenize '!'",
        already_marker="if(c==='!'||c==='>'||c==='<'||c==='~')",
    )

    html = replace_exact(
        html,
        r"""  function parseCmp(){
    if(peek()&&peek().t==='('){take(); const v=parseOr(); if(peek()&&peek().t===')')take(); return v}
    const left=parsePrim();
    const op=peek()&&['~','==','!=','>','<','>=','<='].includes(peek().t)?take().t:null;
    if(!op) return !!coerceBool(left);
    const right=parsePrim();
    return cmp(left, op, right);
  }
  function coerceBool(v){
    if(v&&typeof v==='object'&&v.__path) return !!resolvePath(v);
    return !!v;
  }""",
        r"""  function parseCmp(){
    if(peek()&&peek().t==='!'){take(); return !parseCmp()}
    if(peek()&&peek().t==='('){take(); const v=parseOr(); if(peek()&&peek().t===')')take(); return v}
    const left=parsePrim();
    const op=peek()&&['~','==','!=','>','<','>=','<='].includes(peek().t)?take().t:null;
    if(!op) return !!coerceBool(left);
    const right=parsePrim();
    return cmp(left, op, right);
  }
  function coerceBool(v){
    const raw = (v&&typeof v==='object'&&v.__path) ? resolvePath(v) : v;
    if(typeof raw==='string' && /^none$/i.test(raw.trim())) return false;
    return !!raw;
  }""",
        "www/index.html: whenEval2 unary '!' + 'none' falsy",
        already_marker="if(peek()&&peek().t==='!'){take(); return !parseCmp()}",
    )

    html = replace_exact(
        html,
        r"""  const whenOk=e=>{
    if(!e.when||!String(e.when).trim()) return true;
    try{ return whenEval2(e.when, o.scene||null) }catch{ return false }
  };""",
        r"""  const whenOk=e=>{
    if(!e.when||!String(e.when).trim()) return true;
    try{ return whenEval2(e.when, o.scene||null, o.macros||null) }catch{ return false }
  };""",
        "www/index.html: loreSelect pass macros to whenEval2",
        already_marker="whenEval2(e.when, o.scene||null, o.macros||null)",
    )

    html = replace_exact(
        html,
        r"""    for(const e of pool){
      if(chosen.has(e.id)||e.always||!e.adv.recursive)continue;""",
        r"""    for(const e of pool){
      if(chosen.has(e.id)||e.always||!e.adv.recursive||!whenOk(e))continue;""",
        "www/index.html: loreSelect check whenOk on recursive hits",
        already_marker="!e.adv.recursive||!whenOk(e)",
    )

    html = replace_exact(
        html,
        r"""const picked = loreSelect(pool, history, lt, ch.loreRt, sem, {max:cfg.embedTop||6, budget:+cfg.loreBudget||0, scene:ch.spatial});""",
        r"""const picked = loreSelect(pool, history, lt, ch.loreRt, sem, {max:cfg.embedTop||6, budget:+cfg.loreBudget||0, scene:ch.spatial, macros:{char:c.name,user:cfg.user||'You'}});""",
        "www/index.html: pass macros into loreSelect",
        already_marker="macros:{char:c.name,user:cfg.user||'You'}",
    )

    html = replace_exact(
        html,
        r"""async function llmPhysFallback(msgs, o={}){
  const url = (cfg.cloud ? (cfg.cloudUrl||'').replace(/\/$/,'') : (cfg.url||'').replace(/\/$/,'')) + '/v1/chat/completions';
  const headers = {'Content-Type':'application/json'};
  if(cfg.cloud && cfg.apiKey) headers.Authorization = 'Bearer '+cfg.apiKey;
  const body = physBody(msgs, o);
  if(cfg.cloud && cfg.cloudModel) body.model = cfg.cloudModel;
  const r = await fetch(url, {method:'POST', headers, signal:o.signal, body:J.stringify(body)});
  if(!r.ok) throw Error('HTTP '+r.status);
  const j = await r.json();
  return (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
}""",
        r"""async function llmPhysFallback(msgs, o={}){
  const url = writerBase() + '/chat/completions';
  const headers = writerHeaders();
  const body = physBody(msgs, o);
  if(cfg.cloud){
    if(cfg.cloudModel) body.model = cfg.cloudModel;
    delete body.min_p; delete body.top_k; delete body.repeat_penalty;
    delete body.chat_template_kwargs; delete body.grammar;
  }
  const r = await fetch(url, {method:'POST', headers, signal:o.signal, body:J.stringify(body)});
  if(!r.ok) throw Error('HTTP '+r.status);
  const j = await r.json();
  return (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
}""",
        "www/index.html: llmPhysFallback use writerBase/writerHeaders",
        already_marker="const url = writerBase() + '/chat/completions';",
    )

    html = replace_exact(
        html,
        r"""async function askCompletion(prompt, opts={}){
  const o = opts||{};
  const modelPref = String(o.model||'reasoner').toLowerCase();
  const wantRz = (modelPref==='reasoner'||modelPref==='slot2'||modelPref==='rz') && !!(cfg.rzKey&&cfg.rzModel);
  const maxTok = Math.max(8, Math.min(512, +(o.max_tokens||o.m||80)));
  const temp = o.temperature!=null ? +o.temperature : (o.t!=null?+o.t:0.4);
  const sys = o.system!=null ? String(o.system) : 'Reply with only the requested content. No preamble, no quotes around the whole answer.';
  const user = String(prompt==null?'':prompt);
  const useJson = !!o.json;
  const useCache = o.cache!==false;
  const cacheKey = useCache ? askHash([wantRz?'rz':'main', maxTok, temp, useJson?'1':'0', sys, user].join('\x1e')) : null;
  if(cacheKey && ASK_CACHE.has(cacheKey)){
    const hit = ASK_CACHE.get(cacheKey);
    return hit.v;
  }
  if(askDepth >= ASK_MAX_DEPTH) throw Error('ask: recursion limit');
  if(askCalls >= ASK_MAX_CALLS) throw Error('ask: per-turn call limit');
  if(askTokens + maxTok > ASK_MAX_TOKENS) throw Error('ask: per-turn token budget');
  askCalls++; askDepth++; askTokens += maxTok;
  try{
    const msgs = [{role:'system', content:sys}, {role:'user', content:user}];
    let text = '';
    if(wantRz){
      // Non-streaming reasoner call
      const base = rzBase();
      const body = { messages:msgs, max_tokens:maxTok, temperature:temp, stream:false, model:cfg.rzModel };
      if(RZ_O.test(cfg.rzModel)){ body.max_completion_tokens=maxTok; delete body.max_tokens; delete body.temperature; delete body.top_p }
      if(useJson) body.response_format = {type:'json_object'};
      const r = await fetch(base+'/chat/completions', {method:'POST', headers:rzHeaders(), body:J.stringify(body)});
      if(!r.ok){
        let detail=''; try{const j=await r.json(); detail=(j.error&&(j.error.message||j.error))||''}catch{}
        throw Error('ask HTTP '+r.status+(detail?': '+detail:''));
      }
      const j = await r.json();
      text = (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
    } else {
      // Writer path: try local daemon first, then cloud/local OpenAI-compatible
      const bodyBase = { messages:msgs, max_tokens:maxTok, temperature:temp, stream:false };
      if(useJson) bodyBase.response_format = {type:'json_object'};
      try{
        const url = 'http://127.0.0.1:9181/v1/chat/completions';
        const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:J.stringify({...bodyBase, chat_template_kwargs:{enable_thinking:false}})});
        if(r.ok){
          const j = await r.json();
          text = (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
        } else throw Error('daemon '+r.status);
      }catch(e){
        const url = (cfg.cloud ? (cfg.cloudUrl||'').replace(/\/$/,'') : (cfg.url||'').replace(/\/$/,'')) + '/v1/chat/completions';
        const headers = {'Content-Type':'application/json'};
        if(cfg.cloud && cfg.apiKey) headers.Authorization = 'Bearer '+cfg.apiKey;
        const body = {...bodyBase};
        if(cfg.cloud && cfg.cloudModel) body.model = cfg.cloudModel;
        // strip llama-only fields for cloud
        if(cfg.cloud){ delete body.min_p; delete body.top_k; delete body.repeat_penalty }
        else body.chat_template_kwargs = {enable_thinking:false};
        const r = await fetch(url, {method:'POST', headers, body:J.stringify(body)});
        if(!r.ok){
          let detail=''; try{const j=await r.json(); detail=(j.error&&(j.error.message||j.error))||''}catch{}
          throw Error('ask HTTP '+r.status+(detail?': '+detail:''));
        }
        const j = await r.json();
        text = (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
      }
    }
    let out = text;
    if(useJson){
      try{
        const m = text.match(/\{[\s\S]*\}|\[[\s\S]*\]/);
        out = m ? J.parse(m[0]) : J.parse(text);
      }catch{ /* leave as string */ }
    }
    if(cacheKey){
      if(ASK_CACHE.size >= ASK_CACHE_MAX){
        const first = ASK_CACHE.keys().next().value;
        ASK_CACHE.delete(first);
      }
      ASK_CACHE.set(cacheKey, {t:Date.now(), v:out});
    }
    return out;
  } finally {
    askDepth = Math.max(0, askDepth-1);
  }
}""",
        r"""function parseAskJson(raw){
  let s = String(raw||'').trim().replace(/^```(?:json)?\s*/i,'').replace(/```\s*$/,'').trim();
  const i0 = s.search(/[\{\[]/);
  if(i0<0) return null;
  const open = s[i0], close = open==='{'?'}':']';
  let depth=0, inStr=false, escCh=false;
  for(let i=i0;i<s.length;i++){
    const ch = s[i];
    if(escCh){ escCh=false; continue }
    if(ch==='\\'&&inStr){ escCh=true; continue }
    if(ch==='"'){ inStr=!inStr; continue }
    if(!inStr){
      if(ch===open) depth++;
      else if(ch===close && --depth===0){
        try{ return J.parse(s.slice(i0,i+1)) }catch{ return null }
      }
    }
  }
  return null;
}
async function askCompletion(prompt, opts={}){
  const o = opts||{};
  const modelPref = String(o.model||'reasoner').toLowerCase();
  const hasRz = !!(cfg.rzKey&&cfg.rzModel);
  const route = (modelPref==='reasoner'||modelPref==='rz') ? (hasRz?'rz':'slot2')
              : (modelPref==='slot2'||modelPref==='daemon') ? 'slot2'
              : (modelPref==='main'||modelPref==='writer') ? 'main'
              : (hasRz?'rz':'slot2');
  const maxTok = Math.max(8, Math.min(512, +(o.max_tokens||o.m||80)));
  const temp = o.temperature!=null ? +o.temperature : (o.t!=null?+o.t:0.4);
  const sys = o.system!=null ? String(o.system) : 'Reply with only the requested content. No preamble, no quotes around the whole answer.';
  const user = String(prompt==null?'':prompt);
  const useJson = !!o.json;
  const useCache = o.cache!==false;
  const modelId = route==='rz' ? cfg.rzModel : route==='slot2' ? 'slot2' : (cfg.cloud ? cfg.cloudModel : cfg.url);
  const cacheKey = useCache ? askHash([route, modelId||'', maxTok, temp, useJson?'1':'0', sys, user].join('\x1e')) : null;
  if(cacheKey && ASK_CACHE.has(cacheKey)) return ASK_CACHE.get(cacheKey).v;
  const b = o._budget || {calls:askCalls, depth:askDepth, tokens:askTokens, global:true};
  if(b.depth >= ASK_MAX_DEPTH) throw Error('ask: recursion limit');
  if(b.calls >= ASK_MAX_CALLS) throw Error('ask: per-turn call limit');
  if(b.tokens + maxTok > ASK_MAX_TOKENS) throw Error('ask: per-turn token budget');
  b.calls++; b.depth++; b.tokens += maxTok;
  if(b.global){ askCalls=b.calls; askDepth=b.depth; askTokens=b.tokens; }
  try{
    const msgs = [{role:'system', content:sys}, {role:'user', content:user}];
    let text = '';
    const callMain = async () => {
      const url = writerBase() + '/chat/completions';
      const body = { messages:msgs, max_tokens:maxTok, temperature:temp, stream:false };
      if(useJson) body.response_format = {type:'json_object'};
      if(cfg.cloud){ if(cfg.cloudModel) body.model = cfg.cloudModel; }
      else body.chat_template_kwargs = {enable_thinking:false};
      const r = await fetch(url, {method:'POST', headers:writerHeaders(), body:J.stringify(body)});
      if(!r.ok){
        let detail=''; try{const j=await r.json(); detail=(j.error&&(j.error.message||j.error))||''}catch{}
        throw Error('ask HTTP '+r.status+(detail?': '+detail:''));
      }
      const j = await r.json();
      return (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
    };
    if(route==='rz'){
      const base = rzBase();
      const body = { messages:msgs, max_tokens:maxTok, temperature:temp, stream:false, model:cfg.rzModel };
      if(RZ_O.test(cfg.rzModel)){ body.max_completion_tokens=maxTok; delete body.max_tokens; delete body.temperature; delete body.top_p }
      if(useJson) body.response_format = {type:'json_object'};
      const r = await fetch(base+'/chat/completions', {method:'POST', headers:rzHeaders(), body:J.stringify(body)});
      if(!r.ok){
        let detail=''; try{const j=await r.json(); detail=(j.error&&(j.error.message||j.error))||''}catch{}
        throw Error('ask HTTP '+r.status+(detail?': '+detail:''));
      }
      const j = await r.json();
      text = (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
    } else if(route==='slot2'){
      try{
        const body = { messages:msgs, max_tokens:maxTok, temperature:temp, stream:false, chat_template_kwargs:{enable_thinking:false} };
        if(useJson) body.response_format = {type:'json_object'};
        const r = await fetch('http://127.0.0.1:9181/v1/chat/completions', {method:'POST', headers:{'Content-Type':'application/json'}, body:J.stringify(body)});
        if(r.ok){
          const j = await r.json();
          text = (j.choices&&j.choices[0]&&j.choices[0].message&&j.choices[0].message.content||'').trim();
        } else throw Error('daemon '+r.status);
      }catch(e){
        text = await callMain();
      }
    } else {
      text = await callMain();
    }
    const out = useJson ? parseAskJson(text) : text;
    if(cacheKey && (!useJson || out!==null)){
      if(ASK_CACHE.size >= ASK_CACHE_MAX){
        const first = ASK_CACHE.keys().next().value;
        ASK_CACHE.delete(first);
      }
      ASK_CACHE.set(cacheKey, {t:Date.now(), v:out});
    }
    return out;
  } finally {
    b.depth = Math.max(0, b.depth-1);
    if(b.global) askDepth = b.depth;
  }
}""",
        "www/index.html: askCompletion routing + URL + balanced JSON + isolated budget",
        already_marker="function parseAskJson(raw)",
    )

    html = replace_exact(
        html,
        r"""  // Write scene mutations back
  if(sceneMuts.length && sceneSnap){
    const clean = J.parse(J.stringify(sceneSnap));
    delete clean.get; delete clean.set;
    ch.spatial = clean;
    trace.sceneMuts = sceneMuts.length;
    logs.push('[scene] '+sceneMuts.length+' write(s)');
  }""",
        r"""  // Write scene mutations back
  if(sceneMuts.length && sceneSnap){
    const clean = J.parse(J.stringify(sceneSnap));
    delete clean.get; delete clean.set;
    ch.spatial = clean;
    const _curA = ch.msgs.at(-1);
    if(_curA && _curA.role==='assistant' && cfg.phys) _curA.phys = spSummary(clean);
    trace.sceneMuts = sceneMuts.length;
    logs.push('[scene] '+sceneMuts.length+' write(s)');
  }""",
        "www/index.html: refresh a.phys after script scene writes",
        already_marker="const _curA = ch.msgs.at(-1);",
    )

    return html, kt


def apply_priority_2(html, kt):
    print("\n--- Applying Priority 2 ---")

    html = replace_exact(
        html,
        r"""function parseScriptHeader(code){
  // Collect //@when, //@trigger, //@name from the top of a //js script
  // Trigger forms:
  //   //@when <predicate>
  //   //@trigger keyword: /lantern/i   or   keyword: lantern
  //   //@trigger when: actor("Emily").holding ~ "lantern"
  //   //@trigger on: sceneChange
  //   //@trigger on: emit:myEvent
  //   //@name inventory
  const lines = String(code||'').split(/\n/);
  const meta = {when:null, name:null, triggers:[], needs:[]};
  let i=0;
  while(i<lines.length){
    const L=lines[i].trim();
    if(!L || L.startsWith('//js') || L.startsWith('/*js') || /^\"use\s+(js|advanced|worker)\"/i.test(L)){i++;continue}
    const mName = L.match(/^\/\/@\s*name\s*:?\s*(.+)$/i);
    if(mName){ meta.name = mName[1].trim().replace(/^["']|["']$/g,''); i++; continue }
    const mNeeds = L.match(/^\/\/@\s*needs\s*:?\s*(.+)$/i);
    if(mNeeds){
      meta.needs = mNeeds[1].split(/[,\s]+/).map(s=>s.trim().toLowerCase()).filter(Boolean);
      i++; continue;
    }
    const m = L.match(/^\/\/@\s*(when|trigger)\s*:?\s*(.+)$/i);
    if(m){
      if(m[1].toLowerCase()==='when') meta.when = m[2].trim();
      else {
        const raw = m[2].trim();
        const km = raw.match(/^keyword\s*:?\s*(.+)$/i);
        const wm = raw.match(/^when\s*:?\s*(.+)$/i);
        const om = raw.match(/^on\s*:?\s*(.+)$/i);
        if(km){
          let pat = km[1].trim();
          let re = null;
          if(pat.startsWith('/')){
            const end = pat.lastIndexOf('/');
            if(end>0){
              try{ re = new RegExp(pat.slice(1,end), pat.slice(end+1).replace(/[^gimsuy]/g,'')) }
              catch(e){ re = null }
            }
          }
          meta.triggers.push({type:'keyword', pattern:pat, re});
        } else if(wm){
          meta.triggers.push({type:'when', expr:wm[1].trim()});
        } else if(om){
          meta.triggers.push({type:'on', event:om[1].trim()});
        } else {
          // bare text treated as keyword
          meta.triggers.push({type:'keyword', pattern:raw, re:null});
        }
      }
      i++; continue;
    }
    if(L.startsWith('//@')){i++;continue}
    break;
  }
  return meta;
}
function sceneChangedThisTurn(ch){
  try{
    const u = [...(ch.msgs||[])].reverse().find(m=>m&&m.role==='user');
    if(!u || u.sp0===undefined) return false;
    return J.stringify(u.sp0||null) !== J.stringify(ch.spatial||null);
  }catch{ return false }
}
/** Returns true | false | 'emit-only' */
function scriptTriggerMatch(meta, ch, lastMsg){
  if(meta.when && !whenEval2(meta.when, ch.spatial)) return false;
  const trigs = meta.triggers||[];
  if(!trigs.length) return true;
  let hasPrimary=false, matched=false;
  for(const t of trigs){
    if(t.type==='on' && /^emit:/i.test(String(t.event||''))) continue;
    hasPrimary = true;
    if(t.type==='keyword'){
      const msg = String(lastMsg||'');
      if(t.re){ try{ if(t.re.test(msg)) matched=true }catch{} }
      else {
        const p = String(t.pattern||'').replace(/^\/|\/[gimsuy]*$/g,'');
        if(p && msg.toLowerCase().includes(p.toLowerCase())) matched=true;
      }
    } else if(t.type==='when'){
      if(whenEval2(t.expr, ch.spatial)) matched=true;
    } else if(t.type==='on'){
      const ev = String(t.event||'').toLowerCase();
      if(ev==='scenechange' || ev==='scene'){ if(sceneChangedThisTurn(ch)) matched=true }
      else if(ev==='user' || ev==='always' || ev==='turn'){ matched=true }
    }
  }
  if(!hasPrimary) return 'emit-only';
  return matched;
}""",
        r"""function parseScriptHeader(code){
  // Collect //@when, //@trigger, //@name, //@needs from the top of a //js script (tolerates normal comments)
  const lines = String(code||'').split(/\n/);
  const meta = {when:null, name:null, triggers:[], needs:[]};
  let i=0, inBlk=false;
  while(i<lines.length){
    const L=lines[i].trim();
    if(inBlk){ if(L.includes('*/')) inBlk=false; i++; continue }
    if(!L || L.startsWith('//js') || L.startsWith('/*js') || /^\"use\s+(js|advanced|worker)\"/i.test(L)){i++;continue}
    if(L.startsWith('/*')){ if(!L.includes('*/')) inBlk=true; i++; continue }
    const mName = L.match(/^\/\/@\s*name\s*:?\s*(.+)$/i);
    if(mName){ meta.name = mName[1].trim().replace(/^["']|["']$/g,''); i++; continue }
    const mNeeds = L.match(/^\/\/@\s*needs\s*:?\s*(.+)$/i);
    if(mNeeds){
      meta.needs = mNeeds[1].split(/[,\s]+/).map(s=>s.trim().toLowerCase()).filter(Boolean);
      i++; continue;
    }
    const m = L.match(/^\/\/@\s*(when|trigger)\s*:?\s*(.+)$/i);
    if(m){
      if(m[1].toLowerCase()==='when') meta.when = m[2].trim();
      else {
        const raw = m[2].trim();
        const km = raw.match(/^keyword\s*:?\s*(.+)$/i);
        const wm = raw.match(/^when\s*:?\s*(.+)$/i);
        const om = raw.match(/^on\s*:?\s*(.+)$/i);
        if(km){
          let pat = km[1].trim(), re = null;
          if(pat.startsWith('/')){
            const end = pat.lastIndexOf('/');
            if(end>0){
              try{ re = new RegExp(pat.slice(1,end), pat.slice(end+1).replace(/[^gimsuy]/g,'')) }
              catch(e){ re = null }
            }
          }
          meta.triggers.push({type:'keyword', pattern:pat, re});
        } else if(wm){
          meta.triggers.push({type:'when', expr:wm[1].trim()});
        } else if(om){
          meta.triggers.push({type:'on', event:om[1].trim()});
        } else {
          meta.triggers.push({type:'keyword', pattern:raw, re:null});
        }
      }
      i++; continue;
    }
    if(L.startsWith('//')){i++;continue}
    break;
  }
  return meta;
}
function sceneChangedThisTurn(ch){
  try{
    if(ch._lastScriptScene!==undefined) return J.stringify(ch._lastScriptScene||null) !== J.stringify(ch.spatial||null);
    const u = [...(ch.msgs||[])].reverse().find(m=>m&&m.role==='user');
    if(!u || u.sp0===undefined) return false;
    return J.stringify(u.sp0||null) !== J.stringify(ch.spatial||null);
  }catch{ return false }
}
/** Returns true | false | 'emit-only' */
function scriptTriggerMatch(meta, ch, lastMsg, macros){
  if(meta.when && !whenEval2(meta.when, ch.spatial, macros)) return false;
  const trigs = meta.triggers||[];
  if(!trigs.length) return true;
  let hasPrimary=false, matched=false;
  for(const t of trigs){
    if(t.type==='on' && /^(emit:|manual$|callable$)/i.test(String(t.event||''))) continue;
    hasPrimary = true;
    if(t.type==='keyword'){
      const msg = String(lastMsg||'');
      if(t.re){ try{ if(t.re.test(msg)) matched=true }catch{} }
      else {
        const p = String(t.pattern||'').replace(/^\/|\/[gimsuy]*$/g,'');
        if(p && msg.toLowerCase().includes(p.toLowerCase())) matched=true;
      }
    } else if(t.type==='when'){
      if(whenEval2(t.expr, ch.spatial, macros)) matched=true;
    } else if(t.type==='on'){
      const ev = String(t.event||'').toLowerCase();
      if(ev==='scenechange' || ev==='scene'){ if(sceneChangedThisTurn(ch)) matched=true }
      else if(ev==='user' || ev==='always' || ev==='turn'){ matched=true }
    }
  }
  if(!hasPrimary) return 'emit-only';
  return matched;
}""",
        "www/index.html: parseScriptHeader comments + manual trigger + sceneChange vs _lastScriptScene",
        already_marker="let i=0, inBlk=false;",
    )

    html = replace_exact(
        html,
        r"""    const st={persona:s.persona,scenario:s.scenario,examples:s.examples,injects:[],logs:[],next:{}};
    const listeners=new Map();""",
        r"""    const st={persona:s.persona,scenario:s.scenario,examples:s.examples,lore:s.charLore||'',injects:[],logs:[],next:{},event:null};
    const listeners=new Map();""",
        "www/index.html: worker st.event & st.lore",
        already_marker="lore:s.charLore||'',injects:[],logs:[],next:{},event:null",
    )

    html = replace_exact(
        html,
        r"""      on:(ev,fn)=>{const k=String(ev||'');if(typeof fn!=='function')return;if(!listeners.has(k))listeners.set(k,[]);listeners.get(k).push(fn)},
      emit:null, // filled in runAll
      run:null,  // filled in runAll
      next:st.next""",
        r"""      get event(){return st.event},
      on:(ev,fn)=>{const k=String(ev||'');if(typeof fn!=='function')return;if(!listeners.has(k))listeners.set(k,[]);listeners.get(k).push(fn)},
      emit:null, // filled in runAll
      run:null,  // filled in runAll
      next:st.next""",
        "www/index.html: worker ctx.event getter",
        already_marker="get event(){return st.event}",
    )

    html = replace_exact(
        html,
        r"""      // Primary unless the only triggers are emit:* (main already filtered, but respect flag)
      if(sc.emitOnly) { /* keep only for emit */ }
      else primary.push(sc);
    }
    const fired=new Set();
    const queue=[];
    let depth=0;
    ctx.emit=function(ev,payload){
      const k=String(ev||'');
      st.logs.push('[emit] '+k);
      const fns=listeners.get(k)||[];
      for(const fn of fns){
        try{const r=fn(payload); if(r&&typeof r.then==='function'){r.catch(e=>errors.push({name:'on:'+k,msg:(e&&e.message)||String(e)}))} }
        catch(e){errors.push({name:'on:'+k,msg:(e&&e.message)||String(e)})}
      }
      for(const sc of (emitHooks.get(k)||[])){
        if(!fired.has(sc._key)) queue.push(sc);
      }
    };
    ctx.run=function(name){
      const sc=byName.get(String(name||''));
      if(sc&&!fired.has(sc._key)){ st.logs.push('[run] '+sc._key); queue.push(sc); return true }
      st.logs.push('[run miss] '+name);
      return false;
    };
    async function runOne(sc){
      if(fired.has(sc._key)) return;
      fired.add(sc._key);
      postMessage({t:'cur',name:sc.name||sc._key});
      try{
        const fn=new Function('context','state','console','Math','Date','roll','pick','weighted','return (async()=>{\n'+sc.code+'\n})()');
        const r=fn(ctx,ctx.state,ctx.console,Math,Date,ctx.roll,ctx.pick,ctx.weighted);
        if(r&&typeof r.then==='function') await r;
      }catch(e){errors.push({name:sc.name||sc._key,msg:(e&&e.message)||String(e)})}
    }
    for(const sc of primary) await runOne(sc);
    while(queue.length && depth<MAX_DEPTH){
      depth++;
      const batch=queue.splice(0,queue.length);
      for(const sc of batch) await runOne(sc);
    }
    if(queue.length) st.logs.push('[emit] chain depth cap reached; '+queue.length+' skipped');
    postMessage({t:'done',r:{persona:st.persona,scenario:st.scenario,examples:st.examples,injects:st.injects,logs:st.logs,errors,
      state:jclone(ctx.state),priv:jclone(ctx.private),glob:jclone(ctx.global),next:jclone(st.next),nReply:replyFns.length,nAfter:afterFns.length,know:jclone((d.snap&&d.snap.know)||{}),scene:ctx.scene?jclone((()=>{const s=Object.assign({},ctx.scene); delete s.get; delete s.set; if(s.actors) s.actors=jclone(s.actors); return s})()):null,sceneMuts:st.sceneMuts||[]}});""",
        r"""      if(!sc.emitOnly && !sc.runOnly) primary.push(sc);
    }
    const fired=new Set();
    const queue=[];
    const listenerPending=[];
    let depth=0;
    ctx.emit=function(ev,payload){
      const k=String(ev||'');
      st.logs.push('[emit] '+k);
      const fns=listeners.get(k)||[];
      for(const fn of fns){
        try{
          const r=fn(payload);
          if(r&&typeof r.then==='function') listenerPending.push(r.catch(e=>errors.push({name:'on:'+k,msg:(e&&e.message)||String(e)})));
        }catch(e){errors.push({name:'on:'+k,msg:(e&&e.message)||String(e)})}
      }
      for(const sc of (emitHooks.get(k)||[])){
        if(!fired.has(sc._key)) queue.push({sc, event:{name:k, data:payload}});
      }
    };
    ctx.run=function(name){
      const sc=byName.get(String(name||''));
      if(sc&&!fired.has(sc._key)){ st.logs.push('[run] '+sc._key); queue.push({sc, event:null}); return true }
      st.logs.push('[run miss] '+name);
      return false;
    };
    async function runOne(sc, evObj){
      if(fired.has(sc._key)) return;
      fired.add(sc._key);
      postMessage({t:'cur',name:sc.name||sc._key});
      const prevEv=st.event; st.event=evObj||null;
      try{
        const fn=new Function('context','state','console','Math','Date','roll','pick','weighted','return (async()=>{\n'+sc.code+'\n})()');
        const r=fn(ctx,ctx.state,ctx.console,Math,Date,ctx.roll,ctx.pick,ctx.weighted);
        if(r&&typeof r.then==='function') await r;
      }catch(e){errors.push({name:sc.name||sc._key,msg:(e&&e.message)||String(e)})}
      finally{st.event=prevEv}
    }
    for(const sc of primary) await runOne(sc, null);
    while((queue.length && depth<MAX_DEPTH) || listenerPending.length){
      if(listenerPending.length){
        const ps=listenerPending.splice(0,listenerPending.length);
        await Promise.all(ps);
      }
      if(queue.length && depth<MAX_DEPTH){
        depth++;
        const batch=queue.splice(0,queue.length);
        for(const item of batch) await runOne(item.sc, item.event);
      } else if(!listenerPending.length) break;
    }
    if(queue.length) st.logs.push('[emit] chain depth cap reached; '+queue.length+' skipped');
    postMessage({t:'done',r:{persona:st.persona,scenario:st.scenario,examples:st.examples,lore:st.lore,injects:st.injects,logs:st.logs,errors,ran:[...fired],
      state:jclone(ctx.state),priv:jclone(ctx.private),glob:jclone(ctx.global),next:jclone(st.next),nReply:replyFns.length,nAfter:afterFns.length,know:jclone((d.snap&&d.snap.know)||{}),scene:ctx.scene?jclone((()=>{const s=Object.assign({},ctx.scene); delete s.get; delete s.set; if(s.actors) s.actors=jclone(s.actors); return s})()):null,sceneMuts:st.sceneMuts||[]}});""",
        "www/index.html: worker emit payload + await async listeners + runOnly + ran[]",
        already_marker="const listenerPending=[];",
    )

    html = replace_exact(
        html,
        r"""  let statusLine = null;
  askResetBudget();
  const lastMsgs = ch.msgs.filter(m=>m.content);
  const history = lastMsgs.map(m=>({role:m.role, message:m.content}));
  const turn = lastMsgs.length;

  const context = {
    chat: {
      last_message: lastMsgs.at(-1)?.content || '',
      message_count: turn,
      last_messages: history.slice(-12),
      history,
      user_name: cfg.user,
      conversation_id: ch.id,
      messages: history.slice(-12),
      turn
    },""",
        r"""  let statusLine = null, statusChanged = false;
  askResetBudget();
  const lastMsgs = ch.msgs.filter(m=>m.content);
  const history = lastMsgs.map(m=>({role:m.role, message:m.content}));
  const turn = lastMsgs.length;
  const lastUserObj = [...lastMsgs].reverse().find(m=>m.role==='user');
  const userTurn = lastMsgs.filter(m=>m.role==='user').length;

  const context = {
    chat: {
      last_message: lastMsgs.at(-1)?.content || '',
      last_user_message: (lastUserObj && lastUserObj.content) || '',
      message_count: turn,
      user_turn: userTurn,
      last_messages: history.slice(-12),
      history,
      user_name: cfg.user,
      conversation_id: ch.id,
      messages: history.slice(-12),
      turn
    },""",
        "www/index.html: context.chat.last_user_message + user_turn + statusChanged",
        already_marker="last_user_message:",
    )

    html = replace_exact(
        html,
        r"""    toast: (t)=>{ try{ toast(String(t)) }catch{} },
    status: (t)=>{ statusLine = t==null?null:String(t) },""",
        r"""    toast: (t)=>{ try{ toast(String(t)) }catch{} },
    status: (t)=>{ statusChanged = true; statusLine = (t==null||t==='')?null:String(t) },""",
        "www/index.html: context.status track explicit clear",
        already_marker="toast(String(t)) }catch{} },\n    status: (t)=>{ statusChanged = true;",
    )

    html = replace_exact(
        html,
        r"""    on: (ev, fn)=>{ /* filled after bus init */ },
    emit: (ev, payload)=>{ /* filled after bus init */ },
    run: (name)=>{ /* filled after bus init */ },
    // next-turn generation overrides
    next: nextOpts""",
        r"""    event: null,
    on: (ev, fn)=>{ /* filled after bus init */ },
    emit: (ev, payload)=>{ /* filled after bus init */ },
    run: (name)=>{ /* filled after bus init */ },
    // next-turn generation overrides
    next: nextOpts""",
        "www/index.html: in-thread context.event slot",
        already_marker="event: null,\n    on: (ev, fn)",
    )

    html = replace_exact(
        html,
        r"""  const jsList = [];
  const lastUserMsg = (context.chat && context.chat.last_message) || '';
  for(const sc of scripts){
    let code = sc.content || '';
    const isJs = /^\s*(\/\/\s*js|\/\*\s*js\s*\*|\"use\s+(js|advanced|worker)\")/i.test(code);
    if(!isJs){ if(code.trim()) extra.push(code); continue; }
    code = code.replace(/^\s*(\/\/\s*js|\/\*\s*js\s*\*|\"use\s+(js|advanced|worker)\")[^\n]*\n?/i,'');
    const meta = parseScriptHeader(code);
    const match = scriptTriggerMatch(meta, ch, lastUserMsg);
    if(match === false){
      const why = meta.when ? ('when: '+meta.when) : 'trigger';
      const nm = sc.name||meta.name||'unnamed';
      logs.push('[skip '+ nm +' '+why+']');
      trace.skipped.push({name:nm, why});
      continue;
    }
    if(meta.needs && meta.needs.length) trace.needs.push({name:sc.name||meta.name||'unnamed', needs:meta.needs});
    jsList.push({
      name: sc.name||meta.name||'unnamed',
      code, meta,
      emitOnly: match==='emit-only'
    });
  }""",
        r"""  const jsList = [];
  const lastUserMsg = (context.chat && context.chat.last_message) || '';
  const macros = {char: c.name, user: cfg.user||'You'};
  for(const sc of scripts){
    let code = sc.content || '';
    const isJs = /^\s*(\/\/\s*js|\/\*\s*js\s*\*|\"use\s+(js|advanced|worker)\")/i.test(code);
    if(!isJs){ if(code.trim()) extra.push(code); continue; }
    code = code.replace(/^\s*(\/\/\s*js|\/\*\s*js\s*\*|\"use\s+(js|advanced|worker)\")[^\n]*\n?/i,'');
    const meta = parseScriptHeader(code);
    const match = scriptTriggerMatch(meta, ch, lastUserMsg, macros);
    const nm = sc.name||meta.name||'unnamed';
    if(match === false){
      const why = meta.when ? ('when: '+meta.when) : 'trigger';
      logs.push('[skip '+ nm +' '+why+']');
      trace.skipped.push({name:nm, why});
      if(sc.name || meta.name){
        jsList.push({ name: nm, code, meta, runOnly: true });
      }
      continue;
    }
    if(meta.needs && meta.needs.length) trace.needs.push({name:nm, needs:meta.needs});
    jsList.push({
      name: nm,
      code, meta,
      emitOnly: match==='emit-only'
    });
  }""",
        "www/index.html: keep skipped named scripts callable via context.run()",
        already_marker="runOnly: true",
    )

    html = replace_exact(
        html,
        r"""        toast: (t)=>context.toast(t),
        status: (t)=>{ statusLine = t==null?null:String(t) },""",
        r"""        toast: (t)=>context.toast(t),
        status: (t)=>{ statusChanged = true; statusLine = (t==null||t==='')?null:String(t) },""",
        "www/index.html: worker RPC status handler",
        already_marker="toast: (t)=>context.toast(t),\n        status: (t)=>{ statusChanged = true;",
    )

    html = replace_exact(
        html,
        r"""          for(const L of (r.logs||[])){
            const em = String(L).match(/^\[emit\]\s+(.+)/); if(em) trace.emits.push(em[1]);
          }
          workerHost = res.host || null;""",
        r"""          if(Array.isArray(r.ran)) trace.ran.push(...r.ran);
          for(const L of (r.logs||[])){
            const em = String(L).match(/^\[emit\]\s+(.+)/); if(em) trace.emits.push(em[1]);
          }
          workerHost = res.host || null;""",
        "www/index.html: record actual ran scripts from worker",
        already_marker="if(Array.isArray(r.ran)) trace.ran.push(...r.ran);",
    )

    html = replace_exact(
        html,
        r"""        if(!sc.emitOnly) primary.push(sc);
      }
      const fired = new Set();
      const queue = [];
      let depth = 0;
      const MAX_DEPTH = 3;
      context.on = (ev, fn)=>{
        const k = String(ev||'');
        if(typeof fn!=='function') return;
        if(!listeners.has(k)) listeners.set(k, []);
        listeners.get(k).push(fn);
      };
      context.emit = (ev, payload)=>{
        const k = String(ev||'');
        logs.push('[emit] '+k);
        for(const fn of (listeners.get(k)||[])){
          try{ fn(payload) }catch(e){ extra.push('[on:'+k+': '+(e.message||e)+']') }
        }
        for(const sc of (emitHooks.get(k)||[])){
          if(!fired.has(sc._key)) queue.push(sc);
        }
      };
      context.run = (name)=>{
        const sc = byName.get(String(name||''));
        if(sc && !fired.has(sc._key)){ logs.push('[run] '+sc._key); queue.push(sc); return true }
        logs.push('[run miss] '+name);
        return false;
      };
      async function runOne(sc){
        if(fired.has(sc._key)) return;
        fired.add(sc._key);
        try{
          const fn = new Function('context','state','console','Math','Date','roll','pick','weighted',
            'return (async()=>{\n'+sc.code+'\n})()');
          const ret = fn(context, context.state, context.console, Math, Date, context.roll, context.pick, context.weighted);
          if(ret && typeof ret.then==='function') await ret;
        }catch(e){
          extra.push('[Script error in '+sc.name+': '+e.message+']');
          console.warn('Script error', sc.name, e);
        }
      }
      for(const sc of primary) await runOne(sc);
      while(queue.length && depth < MAX_DEPTH){
        depth++;
        const batch = queue.splice(0, queue.length);
        for(const sc of batch) await runOne(sc);
      }""",
        r"""        if(!sc.emitOnly && !sc.runOnly) primary.push(sc);
      }
      const fired = new Set();
      const queue = [];
      const listenerPending = [];
      let depth = 0;
      const MAX_DEPTH = 3;
      context.on = (ev, fn)=>{
        const k = String(ev||'');
        if(typeof fn!=='function') return;
        if(!listeners.has(k)) listeners.set(k, []);
        listeners.get(k).push(fn);
      };
      context.emit = (ev, payload)=>{
        const k = String(ev||'');
        logs.push('[emit] '+k);
        for(const fn of (listeners.get(k)||[])){
          try{
            const r = fn(payload);
            if(r && typeof r.then==='function') listenerPending.push(r.catch(e=>extra.push('[on:'+k+': '+(e.message||e)+']')));
          }catch(e){ extra.push('[on:'+k+': '+(e.message||e)+']') }
        }
        for(const sc of (emitHooks.get(k)||[])){
          if(!fired.has(sc._key)) queue.push({sc, event:{name:k, data:payload}});
        }
      };
      context.run = (name)=>{
        const sc = byName.get(String(name||''));
        if(sc && !fired.has(sc._key)){ logs.push('[run] '+sc._key); queue.push({sc, event:null}); return true }
        logs.push('[run miss] '+name);
        return false;
      };
      async function runOne(sc, evObj){
        if(fired.has(sc._key)) return;
        fired.add(sc._key);
        const prevEv = context.event; context.event = evObj||null;
        try{
          const fn = new Function('context','state','console','Math','Date','roll','pick','weighted',
            'return (async()=>{\n'+sc.code+'\n})()');
          const ret = fn(context, context.state, context.console, Math, Date, context.roll, context.pick, context.weighted);
          if(ret && typeof ret.then==='function') await ret;
        }catch(e){
          extra.push('[Script error in '+sc.name+': '+e.message+']');
          console.warn('Script error', sc.name, e);
        }finally{ context.event = prevEv }
      }
      for(const sc of primary) await runOne(sc, null);
      while((queue.length && depth < MAX_DEPTH) || listenerPending.length){
        if(listenerPending.length){ await Promise.all(listenerPending.splice(0, listenerPending.length)) }
        if(queue.length && depth < MAX_DEPTH){
          depth++;
          const batch = queue.splice(0, queue.length);
          for(const item of batch) await runOne(item.sc, item.event);
        } else if(!listenerPending.length) break;
      }
      trace.ran.push(...fired);""",
        "www/index.html: in-thread emit payload + async listeners + runOnly",
        already_marker="context.event = evObj||null;",
    )

    html = replace_exact(
        html,
        r"""  // Collect ran names from logs / worker
  for(const sc of jsList){ if(!sc.emitOnly) trace.ran.push(sc.name) }
  for(const L of logs){
    const em = String(L).match(/^\[emit\]\s+(.+)/); if(em) trace.emits.push(em[1]);
    const sk = String(L).match(/^\[skip\s+(.+?)\s/); /* already in skipped */
  }
  trace.injects = injects.length;
  ch.lastScriptTrace = trace;
  saveScriptState(ch.id, context.state);
  savePrivate(ch.id, context.private);
  saveGlobal(context.global);
  if(logs.length) extra.push('[Script log]\n'+logs.join('\n'));
  if(injects.length) extra.push(injects.join('\n\n'));
  if(statusLine) try{ const el=$('#status'); if(el) el.textContent=statusLine; else toast(statusLine) }catch{}""",
        r"""  for(const L of logs){
    const em = String(L).match(/^\[emit\]\s+(.+)/); if(em && !trace.emits.includes(em[1])) trace.emits.push(em[1]);
  }
  trace.injects = injects.length;
  ch.lastScriptTrace = trace;
  ch._lastScriptScene = spClone(ch.spatial || null);
  saveScriptState(ch.id, context.state);
  savePrivate(ch.id, context.private);
  saveGlobal(context.global);
  if(logs.length) extra.push('[Script log]\n'+logs.join('\n'));
  if(injects.length) extra.push(injects.join('\n\n'));
  if(statusChanged){
    ch.scriptStatus = statusLine || '';
    try{ const el=$('#status'); if(el){ el.textContent=ch.scriptStatus; el.style.display=ch.scriptStatus?'':'none' } }catch{}
  }""",
        "www/index.html: persist ch.scriptStatus + _lastScriptScene + deduplicated trace",
        already_marker="ch._lastScriptScene = spClone(ch.spatial || null);",
    )

    html = replace_exact(
        html,
        r"""  memMark(ch,v);live=$('#live');$('#ft').innerHTML=`<div class="dock">${!mu?dockBar(ch):''}<div class="comp"><textarea id="in" rows="1" placeholder="${mu?esc(musePh()):'Write as '+esc(cfg.user)+'…'}" enterkeyhint="send"></textarea><button class="send" id="go" data-a="go" aria-label="Send"></button></div></div>`;""",
        r"""  memMark(ch,v);live=$('#live');$('#ft').innerHTML=`<div class="dock">${!mu?`<div id="status" class="hint" style="max-width:720px;margin:0 auto 6px;${ch.scriptStatus?'':'display:none'}">${esc(ch.scriptStatus||'')}</div>`+dockBar(ch):''}<div class="comp"><textarea id="in" rows="1" placeholder="${mu?esc(musePh()):'Write as '+esc(cfg.user)+'…'}" enterkeyhint="send"></textarea><button class="send" id="go" data-a="go" aria-label="Send"></button></div></div>`;""",
        "www/index.html: render #status bar in chat dock",
        already_marker='id="status"',
    )

    html = replace_exact(
        html,
        r"""context.chat.last_message       the user's latest message (text)
context.chat.turn               number of messages so far
context.chat.user_name          the user's name""",
        r"""context.chat.last_message       the latest message (or previous NPC line in group chat)
context.chat.last_user_message  the user's latest message (always the user's text)
context.chat.turn               number of messages so far
context.chat.user_turn          number of user messages so far
context.chat.user_name          the user's name
context.event                   {name, data} when woken by //@trigger on: emit:<ev>""",
        "www/index.html: SB_API document new chat/event properties",
        already_marker="context.chat.last_user_message",
    )

    html = replace_exact(
        html,
        r"""const SB_CTX=new Set(['chat','character','state','private','global','scene','mem','know','console','Math','Date','roll','pick','weighted','inject','toast','status','schedule','embed','similarity','searchLore','onReply','afterReply','ask','on','emit','run','next']);
const SB_CHAT=new Set(['last_message','message_count','last_messages','history','user_name','conversation_id','messages','turn']);""",
        r"""const SB_CTX=new Set(['chat','character','state','private','global','scene','mem','know','event','console','Math','Date','roll','pick','weighted','inject','toast','status','schedule','embed','similarity','searchLore','onReply','afterReply','ask','on','emit','run','next']);
const SB_CHAT=new Set(['last_message','last_user_message','message_count','last_messages','history','user_name','conversation_id','messages','turn','user_turn']);""",
        "www/index.html: SB_CTX + SB_CHAT include event/last_user_message/user_turn",
        already_marker="'last_user_message'",
    )

    html = replace_exact(
        html,
        r"""    memGet:async(sc,k)=>memMock.has(mkKey(sc,k))?memMock.get(mkKey(sc,k)).v:null,
    memSet:async(sc,k,v,t)=>{memMock.set(mkKey(sc,k),{sc:String(sc||'chat'),k:String(k||''),v,t:t|0});return true},""",
        r"""    memGet:async(sc,k)=>memMock.has(mkKey(sc,k))?J.parse(J.stringify(memMock.get(mkKey(sc,k)).v)):null,
    memSet:async(sc,k,v,t)=>{memMock.set(mkKey(sc,k),{sc:String(sc||'chat'),k:String(k||''),v:v===undefined?null:J.parse(J.stringify(v)),t:t|0});return true},""",
        "www/index.html: sbExec memMock consistent JSON cloning",
        already_marker="J.parse(J.stringify(memMock.get(mkKey(sc,k)).v))",
    )

    return html, kt


def apply_priority_3(html, kt):
    print("\n--- Applying Priority 3 ---")

    html = replace_exact(
        html,
        r"""async function llm(msgs,o={}){
  const base=o.rz?rzBase():writerBase();
  const body={
    stream:true,
    messages:msgs,
    max_tokens:o.m??cfg.m,
    temperature:o.t??cfg.t,
    min_p:o.min_p??cfg.min_p??0.05,
    top_p:o.top_p??cfg.top_p??1.0,
    top_k:o.top_k??cfg.top_k??0,
    repeat_penalty:o.rep_pen??cfg.rep_pen??1.05,
    dry_multiplier:o.dry_mult??cfg.dry_mult??0.0,
    dry_base:o.dry_base??cfg.dry_base??1.75,
    dry_allowed_length:o.dry_len??cfg.dry_len??2,
    dry_penalty_last_n:o.dry_range??cfg.dry_range??2048
  };
  if(o.stop&&o.stop.length) body.stop=o.stop.slice(0,4);""",
        r"""async function llm(msgs,o={}){
  const base=o.rz?rzBase():writerBase();
  const nx=o.next||{};
  const body={
    stream:true,
    messages:msgs,
    max_tokens:nx.max_tokens??o.m??cfg.m,
    temperature:nx.temp??o.t??cfg.t,
    min_p:nx.min_p??o.min_p??cfg.min_p??0.05,
    top_p:nx.top_p??o.top_p??cfg.top_p??1.0,
    top_k:nx.top_k??o.top_k??cfg.top_k??0,
    repeat_penalty:nx.rep_pen??o.rep_pen??cfg.rep_pen??1.05,
    dry_multiplier:nx.dry_mult??o.dry_mult??cfg.dry_mult??0.0,
    dry_base:nx.dry_base??o.dry_base??cfg.dry_base??1.75,
    dry_allowed_length:nx.dry_len??o.dry_len??cfg.dry_len??2,
    dry_penalty_last_n:nx.dry_range??o.dry_range??cfg.dry_range??2048
  };
  const stops=[...(o.stop||[]), ...(Array.isArray(nx.stop)?nx.stop:nx.stop?[nx.stop]:[])].filter(Boolean);
  if(stops.length) body.stop=stops.slice(0,4);""",
        "www/index.html: llm() forward full context.next options",
        already_marker="const nx=o.next||{};",
    )

    html = replace_exact(
        html,
        r"""        get example_dialogs(){return st.examples},set example_dialogs(v){st.examples=String(v||'')},
        name:s.charName,lore:s.charLore""",
        r"""        get example_dialogs(){return st.examples},set example_dialogs(v){st.examples=String(v||'')},
        get lore(){return st.lore},set lore(v){st.lore=String(v||'')},
        name:s.charName""",
        "www/index.html: worker context.character.lore setter",
        already_marker="get lore(){return st.lore},set lore(v)",
    )

    html = replace_exact(
        html,
        r"""  async function doReply(d){
    const ctx=C.ctx;let out=d.text;const errors=[];
    for(const fn of replyFns){
      try{let r=fn(out);if(r&&typeof r.then==='function')r=await r;if(r!=null)out=String(r)}
      catch(e){errors.push((e&&e.message)||String(e))}
    }
    postMessage({t:'reply-res',id:d.id,text:out,errors,state:jclone(ctx.state),priv:jclone(ctx.private),glob:jclone(ctx.global)});
  }
  async function doAfter(d){
    const ctx=C.ctx;const errors=[];
    for(const fn of afterFns){
      try{let r=fn(d.text);if(r&&typeof r.then==='function')await r}
      catch(e){errors.push((e&&e.message)||String(e))}
    }
    postMessage({t:'after-res',id:d.id,errors,state:jclone(ctx.state),priv:jclone(ctx.private),glob:jclone(ctx.global)});
  }""",
        r"""  function hookTail(){
    const ctx=C.ctx, st=C.st;
    const sc=ctx.scene?jclone((()=>{const s=Object.assign({},ctx.scene); delete s.get; delete s.set; if(s.actors) s.actors=jclone(s.actors); return s})()):null;
    const muts=jclone(st.sceneMuts||[]); st.sceneMuts.length=0;
    return {state:jclone(ctx.state),priv:jclone(ctx.private),glob:jclone(ctx.global),know:jclone((C.snap&&C.snap.know)||{}),scene:sc,sceneMuts:muts};
  }
  async function doReply(d){
    const ctx=C.ctx;let out=d.text;const errors=[];C.st.sceneMuts.length=0;
    for(const fn of replyFns){
      try{let r=fn(out);if(r&&typeof r.then==='function')r=await r;if(r!=null)out=String(r)}
      catch(e){errors.push((e&&e.message)||String(e))}
    }
    postMessage({t:'reply-res',id:d.id,text:out,errors,...hookTail()});
  }
  async function doAfter(d){
    const ctx=C.ctx;const errors=[];C.st.sceneMuts.length=0;
    for(const fn of afterFns){
      try{let r=fn(d.text);if(r&&typeof r.then==='function')await r}
      catch(e){errors.push((e&&e.message)||String(e))}
    }
    postMessage({t:'after-res',id:d.id,errors,...hookTail()});
  }""",
        "www/index.html: worker doReply/doAfter return know & sceneMuts",
        already_marker="function hookTail()",
    )

    html = replace_exact(
        html,
        r"""  async function runAll(d){
    C=build(d.snap);const {ctx,st,listeners}=C;const errors=[];""",
        r"""  async function runAll(d){
    C=build(d.snap);C.snap=d.snap;const {ctx,st,listeners}=C;const errors=[];""",
        "www/index.html: worker keep C.snap reference for hookTail",
        already_marker="C=build(d.snap);C.snap=d.snap;",
    )

    html = replace_exact(
        html,
        r"""async function runAdvancedScripts(scripts,c,ch){
  const state = loadScriptState(ch.id);
  const priv = loadPrivate(ch.id);
  const glob = loadGlobal();
  let persona = c.persona||'';
  let scenario = ch.scene || (byId('scens',ch.scid) ? (byId('scens',ch.scid).title+'. '+byId('scens',ch.scid).setting) : c.scenario) || '';
  let examples = c.examples||'';""",
        r"""const _afterPend = new Map();
function trackAfterReply(ch, after, disp, text){
  const p = Promise.all(after.map(fn=>Promise.resolve().then(()=>fn(text)).catch(e=>console.warn('afterReply',e))))
    .finally(()=>{ if(_afterPend.get(ch.id)===p) _afterPend.delete(ch.id); if(disp)try{disp()}catch{} });
  _afterPend.set(ch.id, p);
}
function scHistPrepare(ch){
  const idx = ch.msgs.length - 1;
  if(idx < 0) return -1;
  ch.scHist = ch.scHist || {};
  if(ch.scHist[idx]){
    saveScriptState(ch.id, J.parse(J.stringify(ch.scHist[idx].state||{})));
    savePrivate(ch.id, J.parse(J.stringify(ch.scHist[idx].priv||{})));
  } else {
    ch.scHist[idx] = {state: loadScriptState(ch.id), priv: loadPrivate(ch.id)};
    for(const k of Object.keys(ch.scHist)) if(+k < idx - 24) delete ch.scHist[k];
  }
  return idx;
}
function scHistRevert(ch, idx){
  if(idx == null || idx < 0 || !ch.scHist || !ch.scHist[idx]) return;
  saveScriptState(ch.id, J.parse(J.stringify(ch.scHist[idx].state||{})));
  savePrivate(ch.id, J.parse(J.stringify(ch.scHist[idx].priv||{})));
  delete ch.scHist[idx];
}
function scHistRollback(ch, fromIdx){
  if(!ch.scHist) return;
  const keys = Object.keys(ch.scHist).map(Number).filter(k=>k>=fromIdx).sort((a,b)=>a-b);
  if(keys.length){
    const snap = ch.scHist[keys[0]];
    if(snap){
      saveScriptState(ch.id, J.parse(J.stringify(snap.state||{})));
      savePrivate(ch.id, J.parse(J.stringify(snap.priv||{})));
    }
    for(const k of keys) delete ch.scHist[k];
  }
}
async function runAdvancedScripts(scripts,c,ch,opts={}){
  const dryRun = !!(opts && opts.dryRun);
  if(!dryRun && _afterPend.has(ch.id)){ try{ await _afterPend.get(ch.id) }catch{} }
  const scIdx = dryRun ? -1 : scHistPrepare(ch);
  const state = loadScriptState(ch.id);
  const priv = loadPrivate(ch.id);
  const glob = loadGlobal();
  const turnBudget = {calls:0, depth:0, tokens:0};
  let persona = c.persona||'';
  let scenario = ch.scene || (byId('scens',ch.scid) ? (byId('scens',ch.scid).title+'. '+byId('scens',ch.scid).setting) : c.scenario) || '';
  let examples = c.examples||'';
  let lore = c.lore||'';""",
        "www/index.html: scHist snapshot + _afterPend serialization + dryRun + character.lore",
        already_marker="const _afterPend = new Map();",
    )

    html = replace_exact(
        html,
        r"""      get example_dialogs(){return examples}, set example_dialogs(v){examples=String(v||'')},
      name: c.name,
      lore: c.lore||''""",
        r"""      get example_dialogs(){return examples}, set example_dialogs(v){examples=String(v||'')},
      get lore(){return lore}, set lore(v){lore=String(v||'')},
      name: c.name""",
        "www/index.html: in-thread context.character.lore setter",
        already_marker="get lore(){return lore}, set lore(v){lore=String(v||'')}",
    )

    html = replace_exact(
        html,
        r"""    mem: {
      get: (scope, key) => memGet(scope, key, ch.id, c.id, turn),
      set: (scope, key, val) => memSet(scope, key, val, ch.id, c.id, turn),
      del: (scope, key) => memDel(scope, key, ch.id, c.id),
      list: (scope, prefix) => memList(scope, prefix, ch.id, c.id),
      search: (q, k, scope) => memSearch(q, k, scope, ch.id, c.id)
    },""",
        r"""    mem: {
      get: (scope, key) => memGet(scope, key, ch.id, c.id, turn),
      set: (scope, key, val) => dryRun ? true : memSet(scope, key, val, ch.id, c.id, turn),
      del: (scope, key) => dryRun ? true : memDel(scope, key, ch.id, c.id),
      list: (scope, prefix) => memList(scope, prefix, ch.id, c.id),
      search: (q, k, scope) => memSearch(q, k, scope, ch.id, c.id)
    },""",
        "www/index.html: dryRun guard on context.mem.set/del",
        already_marker="dryRun ? true : memSet",
    )

    html = replace_exact(
        html,
        r"""    searchLore: async (query, k=4, entries)=>{
      const pool = entries || collectLoreEntries(c,ch,scripts);""",
        r"""    searchLore: async (query, k=4, entries)=>{
      const pool = entries || collectLoreEntries(c,ch,scripts).filter(e=>e.id!=='char-lore');""",
        "www/index.html: exclude char-lore from searchLore to prevent double injection",
        already_marker="collectLoreEntries(c,ch,scripts).filter(e=>e.id!=='char-lore');",
    )

    html = replace_exact(
        html,
        r"""    ask: (prompt, opts) => askCompletion(prompt, opts),""",
        r"""    ask: (prompt, opts) => askCompletion(prompt, {...(opts||{}), _budget: turnBudget}),""",
        "www/index.html: pass isolated per-turn budget to askCompletion",
        already_marker="_budget: turnBudget",
    )

    html = replace_exact(
        html,
        r"""        memSet: (scope,key,val)=>memSet(scope,key,val,ch.id,c.id,turn),
        memDel: (scope,key)=>memDel(scope,key,ch.id,c.id),
        memList: (scope,prefix)=>memList(scope,prefix,ch.id,c.id),
        memSearch: (q,k,scope)=>memSearch(q,k,scope,ch.id,c.id),
        memRollback: (fromTurn)=>memRollback(ch.id,c.id,fromTurn),
        ask: (prompt,opts)=>askCompletion(prompt,opts||{})""",
        r"""        memSet: (scope,key,val)=>dryRun?true:memSet(scope,key,val,ch.id,c.id,turn),
        memDel: (scope,key)=>dryRun?true:memDel(scope,key,ch.id,c.id),
        memList: (scope,prefix)=>memList(scope,prefix,ch.id,c.id),
        memSearch: (q,k,scope)=>memSearch(q,k,scope,ch.id,c.id),
        memRollback: (fromTurn)=>memRollback(ch.id,c.id,fromTurn),
        ask: (prompt,opts)=>askCompletion(prompt,{...(opts||{}), _budget: turnBudget})""",
        "www/index.html: worker RPC dryRun + isolated ask budget",
        already_marker="dryRun?true:memSet",
    )

    html = replace_exact(
        html,
        r"""          persona = r.persona; scenario = r.scenario; examples = r.examples;""",
        r"""          persona = r.persona; scenario = r.scenario; examples = r.examples; if(r.lore!==undefined) lore = r.lore;""",
        "www/index.html: apply r.lore from worker",
        already_marker="if(r.lore!==undefined) lore = r.lore;",
    )

    html = replace_exact(
        html,
        r"""  // Write scene mutations back
  if(sceneMuts.length && sceneSnap){
    const clean = J.parse(J.stringify(sceneSnap));
    delete clean.get; delete clean.set;
    ch.spatial = clean;
    const _curA = ch.msgs.at(-1);
    if(_curA && _curA.role==='assistant' && cfg.phys) _curA.phys = spSummary(clean);
    trace.sceneMuts = sceneMuts.length;
    logs.push('[scene] '+sceneMuts.length+' write(s)');
  }
  for(const L of logs){
    const em = String(L).match(/^\[emit\]\s+(.+)/); if(em && !trace.emits.includes(em[1])) trace.emits.push(em[1]);
  }
  trace.injects = injects.length;
  ch.lastScriptTrace = trace;
  ch._lastScriptScene = spClone(ch.spatial || null);
  saveScriptState(ch.id, context.state);
  savePrivate(ch.id, context.private);
  saveGlobal(context.global);
  if(logs.length) extra.push('[Script log]\n'+logs.join('\n'));
  if(injects.length) extra.push(injects.join('\n\n'));
  if(statusChanged){
    ch.scriptStatus = statusLine || '';
    try{ const el=$('#status'); if(el){ el.textContent=ch.scriptStatus; el.style.display=ch.scriptStatus?'':'none' } }catch{}
  }

  // onReply callbacks live inside the worker; expose one async wrapper that round-trips the text.
  if(workerHost && workerHost.reply){
    onReplyFns.push(async (text)=>{
      const rr = await workerHost.reply(text);
      if(!rr){ try{ toast('An onReply script timed out and was skipped') }catch{} return null }
      (rr.errors||[]).forEach(m=>console.warn('onReply', m));
      saveScriptState(ch.id, rr.state); savePrivate(ch.id, rr.priv); saveGlobal(rr.glob);
      return rr.text===text ? null : rr.text;
    });
  }
  // afterReply: side-effects after the reply is committed (mem extraction, etc). Non-blocking for the user.
  if(workerHost && workerHost.after){
    afterReplyFns.push(async (text)=>{
      const rr = await workerHost.after(text);
      if(!rr){ console.warn('afterReply timed out or worker gone'); return }
      (rr.errors||[]).forEach(m=>console.warn('afterReply', m));
      try{ saveScriptState(ch.id, rr.state); savePrivate(ch.id, rr.priv); saveGlobal(rr.glob) }catch(e){ console.warn('afterReply save', e) }
    });
  }
  return {
    persona, scenario, examples,
    extra: extra.filter(Boolean).join('\n\n---\n\n'),
    state: context.state,
    onReplyFns,
    afterReplyFns,
    nextOpts,
    loreRecent,
    dispose: ()=>{ if(workerHost) workerHost.dispose() }
  };""",
        r"""  const applyHookTail = (rr)=>{
    saveScriptState(ch.id, rr.state); savePrivate(ch.id, rr.priv); saveGlobal(rr.glob);
    if(rr.know && typeof rr.know==='object') ch.castKnow = {...(ch.castKnow||{}), ...rr.know};
    if(rr.scene && (rr.sceneMuts||[]).length){
      ch.spatial = rr.scene;
      const _a = ch.msgs.at(-1);
      if(_a && _a.role==='assistant' && cfg.phys) _a.phys = spSummary(rr.scene);
    }
  };
  if(!dryRun){
    // Write scene mutations back
    if(sceneMuts.length && sceneSnap){
      const clean = J.parse(J.stringify(sceneSnap));
      delete clean.get; delete clean.set;
      ch.spatial = clean;
      const _curA = ch.msgs.at(-1);
      if(_curA && _curA.role==='assistant' && cfg.phys) _curA.phys = spSummary(clean);
      trace.sceneMuts = sceneMuts.length;
      logs.push('[scene] '+sceneMuts.length+' write(s)');
    }
    for(const L of logs){
      const em = String(L).match(/^\[emit\]\s+(.+)/); if(em && !trace.emits.includes(em[1])) trace.emits.push(em[1]);
    }
    trace.injects = injects.length;
    ch.lastScriptTrace = trace;
    ch._lastScriptScene = spClone(ch.spatial || null);
    saveScriptState(ch.id, context.state);
    savePrivate(ch.id, context.private);
    saveGlobal(context.global);
  }
  if(logs.length) extra.push('[Script log]\n'+logs.join('\n'));
  if(injects.length) extra.push(injects.join('\n\n'));
  if(!dryRun && statusChanged){
    ch.scriptStatus = statusLine || '';
    try{ const el=$('#status'); if(el){ el.textContent=ch.scriptStatus; el.style.display=ch.scriptStatus?'':'none' } }catch{}
  }

  // onReply callbacks live inside the worker; expose one async wrapper that round-trips the text.
  if(workerHost && workerHost.reply){
    onReplyFns.push(async (text)=>{
      const rr = await workerHost.reply(text);
      if(!rr){ try{ toast('An onReply script timed out and was skipped') }catch{} return null }
      (rr.errors||[]).forEach(m=>console.warn('onReply', m));
      applyHookTail(rr);
      return rr.text===text ? null : rr.text;
    });
  }
  // afterReply: side-effects after the reply is committed (mem extraction, etc). Non-blocking for the user.
  if(workerHost && workerHost.after){
    afterReplyFns.push(async (text)=>{
      const rr = await workerHost.after(text);
      if(!rr){ console.warn('afterReply timed out or worker gone'); return }
      (rr.errors||[]).forEach(m=>console.warn('afterReply', m));
      try{ applyHookTail(rr); save() }catch(e){ console.warn('afterReply save', e) }
    });
  }
  return {
    persona, scenario, examples, lore, scIdx,
    extra: extra.filter(Boolean).join('\n\n---\n\n'),
    state: context.state,
    onReplyFns,
    afterReplyFns: dryRun ? [] : afterReplyFns,
    nextOpts,
    loreRecent,
    dispose: ()=>{ if(workerHost) workerHost.dispose() }
  };""",
        "www/index.html: dryRun save guard + applyHookTail + return lore/scIdx/loreRecent",
        already_marker="const applyHookTail = (rr)=>",
    )

    html = replace_exact(
        html,
        r"""    const persona = ran.persona || c.persona;
    const scenario = ran.scenario || sc;
    const examples = ran.examples || c.examples;
    // Scene state is NOT in the system prompt any more: it rides with the newest turn (see below).
    sys = mac([cfg.sys, `Character: ${c.name}`, persona&&`Persona: ${persona}`, scenario&&`Scenario: ${scenario}`,
      c.lore&&`World notes:\n${c.lore}`, gKnowBlock(c,ch), examples&&`Example dialogue:\n${examples}`,
      pp.length&&`Additional guidance:\n${pp.join('\n\n')}`,
      ran.extra&&`Active scripts / beats:\n${ran.extra}`,
      cfg.me&&`About ${cfg.user}: ${cfg.me}`
    ].filter(Boolean).join('\n\n'), c);
    const _rm = rzMode(ch);
    if(_rm==='plan'){
      if(live) live.innerHTML = '<span class="think">Planning the scene…</span>';
      const pl = await rzPlanTurn(ch, {cast:[c], who:[c], scenario, extra:[ran.extra, ran.loreRecent].filter(Boolean).join('\n\n'), signal: ctrl&&ctrl.signal});
      if(pl){ planTxt = rzBlock(pl, c, true); nextOpts.max_tokens = Math.max(nextOpts.max_tokens||cfg.m||512, cfg.rzLen||700) }
    } else if(_rm==='write'){ nextOpts.max_tokens = Math.max(nextOpts.max_tokens||cfg.m||512, cfg.rzLen||700) }""",
        r"""    const persona = ran.persona || c.persona;
    const scenario = ran.scenario || sc;
    const examples = ran.examples || c.examples;
    const lore = ran.lore != null ? ran.lore : c.lore;
    const scriptMax = nextOpts.max_tokens;
    // Scene state is NOT in the system prompt any more: it rides with the newest turn (see below).
    sys = mac([cfg.sys, `Character: ${c.name}`, persona&&`Persona: ${persona}`, scenario&&`Scenario: ${scenario}`,
      lore&&`World notes:\n${lore}`, gKnowBlock(c,ch), examples&&`Example dialogue:\n${examples}`,
      pp.length&&`Additional guidance:\n${pp.join('\n\n')}`,
      ran.extra&&`Active scripts / beats:\n${ran.extra}`,
      cfg.me&&`About ${cfg.user}: ${cfg.me}`
    ].filter(Boolean).join('\n\n'), c);
    const _rm = rzMode(ch);
    if(_rm==='plan'){
      if(live) live.innerHTML = '<span class="think">Planning the scene…</span>';
      const pl = await rzPlanTurn(ch, {cast:[c], who:[c], scenario, extra:[ran.extra, ran.loreRecent].filter(Boolean).join('\n\n'), signal: ctrl&&ctrl.signal});
      if(pl){ planTxt = rzBlock(pl, c, true); if(scriptMax==null) nextOpts.max_tokens = Math.max(cfg.m||512, cfg.rzLen||700) }
    } else if(_rm==='write'){ if(scriptMax==null) nextOpts.max_tokens = Math.max(cfg.m||512, cfg.rzLen||700) }""",
        "www/index.html: prompt() use ran.lore + preserve explicit script max_tokens",
        already_marker="const scriptMax = nextOpts.max_tokens;",
    )

    html = replace_exact(
        html,
        r"""  return { messages:[{role:'system',content:sys}, ...h], onReplyFns, afterReplyFns, nextOpts, dispose, plan:planTxt, rz:rzMode(ch)==='write' };""",
        r"""  return { messages:[{role:'system',content:sys}, ...h], onReplyFns, afterReplyFns, nextOpts, dispose, scIdx, plan:planTxt, rz:rzMode(ch)==='write' };""",
        "www/index.html: prompt() return scIdx",
        already_marker="dispose, scIdx, plan:planTxt",
    )
    html = replace_exact(
        html,
        r"""  let nextOpts = {};
  let dispose = null;""",
        r"""  let nextOpts = {};
  let dispose = null;
  let scIdx = -1;""",
        "www/index.html: prompt() hoist scIdx",
        already_marker="let scIdx = -1;",
    )
    html = replace_exact(
        html,
        r"""    dispose = ran.dispose || null;
    loreTail = ran.loreRecent || '';""",
        r"""    dispose = ran.dispose || null;
    scIdx = ran.scIdx ?? -1;
    loreTail = ran.loreRecent || '';""",
        "www/index.html: prompt() capture ran.scIdx",
        already_marker="scIdx = ran.scIdx ?? -1;",
    )

    html = replace_exact(
        html,
        r"""pr=await prompt(c,ch);a.plan=pr.plan||undefined;a.promptSnap=snapPrompt(pr.messages);let out=await llm(pr.messages,{signal:ctrl.signal,rz:pr.rz,t:pr.nextOpts&&pr.nextOpts.temp,m:pr.nextOpts&&pr.nextOpts.max_tokens,on:t=>{const q=splitThink(t);a.think=q.think||undefined;a.content=q.text;if(!raf)raf=requestAnimationFrame(()=>{raf=0;if(live){live.innerHTML=(q.thinking&&!a.content)?'<span class="think">Thinking…</span>':md(a.content);$('#v').scrollTop=$('#v').scrollHeight}})}});
  {const f=splitThink(out);if(f.think)a.think=f.think;out=f.text}
  if(pr.onReplyFns)for(const fn of pr.onReplyFns){try{const r=await fn(out);if(r!=null)out=String(r)}catch(e){console.warn('onReply',e)}}a.content=out;
  // Non-destructive regenerate: append this take to alts
  if(a._regenPending){ delete a._regenPending; ensureAlts(a); a.alts.push(altSnapshot(a)); a.altIdx=a.alts.length-1; }
  else if(!a.alts){ a.alts=[altSnapshot(a)]; a.altIdx=0; }
  else if(a.alts&&a.alts.length&&a.altIdx!=null){ a.alts[a.altIdx]=altSnapshot(a); }
 }catch(e){if(e.name!=='AbortError')a.error=e.message||'Failed'}
 finally{ctrl=null;setBusy(false);if(!a.content&&!a.error)ch.msgs.pop();save();render();if(a.content&&!a.error){auditStateAsync(ch,c,a);const after=pr&&pr.afterReplyFns;const disp=pr&&pr.dispose;if(after&&after.length){const t=a.content;Promise.all(after.map(fn=>Promise.resolve().then(()=>fn(t)).catch(e=>console.warn('afterReply',e)))).finally(()=>{if(disp)try{disp()}catch{}})}else if(disp){try{disp()}catch{}}}else if(pr&&pr.dispose){try{pr.dispose()}catch{}}}}""",
        r"""pr=await prompt(c,ch);a.plan=pr.plan||undefined;a.promptSnap=snapPrompt(pr.messages);let out=await llm(pr.messages,{signal:ctrl.signal,rz:pr.rz,next:pr.nextOpts,t:pr.nextOpts&&pr.nextOpts.temp,m:pr.nextOpts&&pr.nextOpts.max_tokens,on:t=>{const q=splitThink(t);a.think=q.think||undefined;a.content=q.text;if(!raf)raf=requestAnimationFrame(()=>{raf=0;if(live){live.innerHTML=(q.thinking&&!a.content)?'<span class="think">Thinking…</span>':md(a.content);$('#v').scrollTop=$('#v').scrollHeight}})}});
  {const f=splitThink(out);if(f.think)a.think=f.think;out=f.text}
  if(pr.onReplyFns)for(const fn of pr.onReplyFns){try{const r=await fn(out);if(r!=null)out=String(r)}catch(e){console.warn('onReply',e)}}a.content=out;
  // Non-destructive regenerate: append this take to alts
  if(a._regenPending){ delete a._regenPending; ensureAlts(a); a.alts.push(altSnapshot(a)); a.altIdx=a.alts.length-1; }
  else if(!a.alts){ a.alts=[altSnapshot(a)]; a.altIdx=0; }
  else if(a.alts&&a.alts.length&&a.altIdx!=null){ a.alts[a.altIdx]=altSnapshot(a); }
 }catch(e){if(e.name!=='AbortError')a.error=e.message||'Failed'}
 finally{ctrl=null;setBusy(false);if(!a.content&&pr&&pr.scIdx>=0)scHistRevert(ch,pr.scIdx);if(!a.content&&!a.error)ch.msgs.pop();save();render();if(a.content&&!a.error){auditStateAsync(ch,c,a);const after=pr&&pr.afterReplyFns;const disp=pr&&pr.dispose;if(after&&after.length){trackAfterReply(ch,after,disp,a.content)}else if(disp){try{disp()}catch{}}}else if(pr&&pr.dispose){try{pr.dispose()}catch{}}}}""",
        "www/index.html: run() nextOpts + trackAfterReply + scHistRevert",
        already_marker="trackAfterReply(ch,after,disp,a.content)",
    )

    html = replace_exact(
        html,
        r"""  const ex=ran.examples||c.examples,persona=ran.persona||c.persona;
  const card=mac([`[Now writing: ${c.name}]`,persona&&`Persona: ${persona}`,c.lore&&`World notes:\n${c.lore}`,gKnowBlock(c,ch),ex&&`Example dialogue:\n${ex}`].filter(Boolean).join('\n'),c);
  const ask=`Write ONLY ${c.name}'s next turn: ${planBlock?'following the scene plan above, about one short paragraph per beat, ':'1 to 3 short paragraphs, '}*actions* in asterisks, speech in quotes. Do not begin with "${c.name}:". Do not write for ${[cfg.user,...others.map(x=>x.name)].join(' or ')}. React to the last lines; you may speak to another character directly.`;
  const tail=[spBlock,ran.loreRecent,ran.extra&&`Active scripts / beats:\n${ran.extra}`,noteTxt,planBlock,card,ask].filter(Boolean).join('\n\n');
  const nextOpts=ran.nextOpts||{};if(!nextOpts.max_tokens)nextOpts.max_tokens=Math.min(cfg.m||512,350);if(planBlock||rzMode(ch)==='write')nextOpts.max_tokens=Math.max(nextOpts.max_tokens,Math.round((cfg.rzLen||700)*0.7));""",
        r"""  const ex=ran.examples||c.examples,persona=ran.persona||c.persona,lore=ran.lore!=null?ran.lore:c.lore;
  const card=mac([`[Now writing: ${c.name}]`,persona&&`Persona: ${persona}`,lore&&`World notes:\n${lore}`,gKnowBlock(c,ch),ex&&`Example dialogue:\n${ex}`].filter(Boolean).join('\n'),c);
  const ask=`Write ONLY ${c.name}'s next turn: ${planBlock?'following the scene plan above, about one short paragraph per beat, ':'1 to 3 short paragraphs, '}*actions* in asterisks, speech in quotes. Do not begin with "${c.name}:". Do not write for ${[cfg.user,...others.map(x=>x.name)].join(' or ')}. React to the last lines; you may speak to another character directly.`;
  const tail=[spBlock,ran.loreRecent,ran.extra&&`Active scripts / beats:\n${ran.extra}`,noteTxt,planBlock,card,ask].filter(Boolean).join('\n\n');
  const nextOpts=ran.nextOpts||{}, scriptMax=nextOpts.max_tokens;
  if(!nextOpts.max_tokens)nextOpts.max_tokens=Math.min(cfg.m||512,350);
  if((planBlock||rzMode(ch)==='write') && scriptMax==null)nextOpts.max_tokens=Math.max(nextOpts.max_tokens,Math.round((cfg.rzLen||700)*0.7));""",
        "www/index.html: gPrompt() use ran.lore + respect explicit script max_tokens",
        already_marker="if((planBlock||rzMode(ch)==='write') && scriptMax==null)",
    )

    html = replace_exact(
        html,
        r"""  return{messages:[{role:'system',content:sys},{role:'user',content:transcript+'\n\n'+tail}],onReplyFns:ran.onReplyFns||[],afterReplyFns:ran.afterReplyFns||[],nextOpts,dispose:ran.dispose||null,stop,rz:rzMode(ch)==='write'};""",
        r"""  return{messages:[{role:'system',content:sys},{role:'user',content:transcript+'\n\n'+tail}],onReplyFns:ran.onReplyFns||[],afterReplyFns:ran.afterReplyFns||[],nextOpts,dispose:ran.dispose||null,scIdx:ran.scIdx,stop,rz:rzMode(ch)==='write'};""",
        "www/index.html: gPrompt() return scIdx",
        already_marker="dispose:ran.dispose||null,scIdx:ran.scIdx,stop",
    )

    html = replace_exact(
        html,
        r"""    pr=await gPrompt(c,ch,opts.planBlock||'');a.plan=opts.planBlock||undefined;a.promptSnap=snapPrompt(pr.messages);
    let out=await llm(pr.messages,{signal:ctrl.signal,rz:pr.rz,t:pr.nextOpts.temp,m:pr.nextOpts.max_tokens,stop:pr.stop,
      on:t=>{const q=splitThink(t);a.think=q.think||undefined;a.content=gClean(q.text,c,ch);if(!raf)raf=requestAnimationFrame(()=>{raf=0;if(live){live.innerHTML=(q.thinking&&!a.content)?'<span class="think">Thinking…</span>':md(a.content);$('#v').scrollTop=$('#v').scrollHeight}})}});
    {const f=splitThink(out);if(f.think)a.think=f.think;out=f.text}
    out=gClean(out,c,ch);
    for(const fn of pr.onReplyFns||[]){try{const r=await fn(out);if(r!=null)out=String(r)}catch(e){console.warn('onReply',e)}}
    a.content=out;
    if(a._regenPending){ delete a._regenPending; ensureAlts(a); a.alts.push(altSnapshot(a)); a.altIdx=a.alts.length-1; }
    else if(!a.alts){ a.alts=[altSnapshot(a)]; a.altIdx=0; }
  }catch(e){if(e.name!=='AbortError')a.error=e.message||'Failed'}
  finally{
    const after=pr&&pr.afterReplyFns; const disp=pr&&pr.dispose;
    if(a.content&&!a.error&&after&&after.length){
      const t=a.content;
      Promise.all(after.map(fn=>Promise.resolve().then(()=>fn(t)).catch(e=>console.warn('afterReply',e)))).finally(()=>{if(disp)try{disp()}catch{}});
    } else if(disp){ try{disp()}catch{} }
  }""",
        r"""    pr=await gPrompt(c,ch,opts.planBlock||'');a.plan=opts.planBlock||undefined;a.promptSnap=snapPrompt(pr.messages);
    let out=await llm(pr.messages,{signal:ctrl.signal,rz:pr.rz,next:pr.nextOpts,t:pr.nextOpts.temp,m:pr.nextOpts.max_tokens,stop:pr.stop,
      on:t=>{const q=splitThink(t);a.think=q.think||undefined;a.content=gClean(q.text,c,ch);if(!raf)raf=requestAnimationFrame(()=>{raf=0;if(live){live.innerHTML=(q.thinking&&!a.content)?'<span class="think">Thinking…</span>':md(a.content);$('#v').scrollTop=$('#v').scrollHeight}})}});
    {const f=splitThink(out);if(f.think)a.think=f.think;out=f.text}
    out=gClean(out,c,ch);
    for(const fn of pr.onReplyFns||[]){try{const r=await fn(out);if(r!=null)out=String(r)}catch(e){console.warn('onReply',e)}}
    a.content=out;
    if(a._regenPending){ delete a._regenPending; ensureAlts(a); a.alts.push(altSnapshot(a)); a.altIdx=a.alts.length-1; }
    else if(!a.alts){ a.alts=[altSnapshot(a)]; a.altIdx=0; }
  }catch(e){if(e.name!=='AbortError')a.error=e.message||'Failed'}
  finally{
    if(!a.content&&pr&&pr.scIdx>=0)scHistRevert(ch,pr.scIdx);
    const after=pr&&pr.afterReplyFns; const disp=pr&&pr.dispose;
    if(a.content&&!a.error&&after&&after.length){
      trackAfterReply(ch,after,disp,a.content);
    } else if(disp){ try{disp()}catch{} }
  }""",
        "www/index.html: genTurn() nextOpts + trackAfterReply + scHistRevert",
        already_marker="if(!a.content&&pr&&pr.scIdx>=0)scHistRevert(ch,pr.scIdx);\n    const after=pr&&pr.afterReplyFns",
    )

    html = replace_exact(
        html,
        r"""  sys += `\n\n[Cast]\n` + cast.map(c=>{
    const body = [c.persona, c.lore].filter(Boolean).join('\n');
    const know = gKnowGet(ch, c);
    let block = `### ${c.name}\n${(body||c.tagline||'').slice(0,900)}`;
    if(know) block += `\n[Private — ${c.name} only; show only via their subtext/actions unless they reveal it]\n${know.slice(0,600)}`;
    return block;
  }).join('\n\n');""",
        r"""  sys += `\n\n[Cast]\n` + cast.map(c=>{
    const pTxt = (c.id===p0.id && ran.persona) ? ran.persona : c.persona;
    const lTxt = (c.id===p0.id && ran.lore!=null) ? ran.lore : c.lore;
    const eTxt = (c.id===p0.id && ran.examples) ? ran.examples : '';
    const body = [pTxt, lTxt, eTxt&&`Example dialogue:\n${eTxt}`].filter(Boolean).join('\n');
    const know = gKnowGet(ch, c);
    let block = `### ${c.name}\n${(body||c.tagline||'').slice(0,900)}`;
    if(know) block += `\n[Private — ${c.name} only; show only via their subtext/actions unless they reveal it]\n${know.slice(0,600)}`;
    return block;
  }).join('\n\n');""",
        "www/index.html: gEnsemblePrompt() apply ran.persona/lore/examples",
        already_marker="const pTxt = (c.id===p0.id && ran.persona)",
    )

    html = replace_exact(
        html,
        r"""  if(spBlock) tailParts.push(spBlock);
  tailParts.push(`[Character reactions — weave ALL of these into one scene]\n${plan}\n\nWrite the next scene now.`);""",
        r"""  if(spBlock) tailParts.push(spBlock);
  if(ran.loreRecent) tailParts.push(ran.loreRecent);
  tailParts.push(`[Character reactions — weave ALL of these into one scene]\n${plan}\n\nWrite the next scene now.`);""",
        "www/index.html: gEnsemblePrompt() include ran.loreRecent on user turn",
        already_marker="if(ran.loreRecent) tailParts.push(ran.loreRecent);",
    )

    html = replace_exact(
        html,
        r"""    dispose: ran.dispose||null,
    plan,
    rz: rzMode(ch)==='write'""",
        r"""    dispose: ran.dispose||null,
    scIdx: ran.scIdx,
    plan,
    rz: rzMode(ch)==='write'""",
        "www/index.html: gEnsemblePrompt() return scIdx",
        already_marker="scIdx: ran.scIdx,\n    plan,",
    )

    html = replace_exact(
        html,
        r"""let out = await llm(pr.messages, {
      signal: ctrl.signal,
      rz: pr.rz,
      t: pr.nextOpts.temp,
      m: pr.nextOpts.max_tokens,""",
        r"""let out = await llm(pr.messages, {
      signal: ctrl.signal,
      rz: pr.rz,
      next: pr.nextOpts,
      t: pr.nextOpts.temp,
      m: pr.nextOpts.max_tokens,""",
        "www/index.html: genEnsembleTurn() forward full nextOpts",
        already_marker="rz: pr.rz,\n      next: pr.nextOpts,",
    )

    html = replace_exact(
        html,
        r"""    const after = pr&&pr.afterReplyFns, disp = pr&&pr.dispose;
    if(a.content && !a.error && after && after.length){
      const t=a.content;
      Promise.all(after.map(fn=>Promise.resolve().then(()=>fn(t)).catch(e=>console.warn('afterReply',e)))).finally(()=>{ if(disp) try{disp()}catch{} });
    } else if(disp){ try{disp()}catch{} }""",
        r"""    if(!a.content && pr && pr.scIdx>=0) scHistRevert(ch, pr.scIdx);
    const after = pr&&pr.afterReplyFns, disp = pr&&pr.dispose;
    if(a.content && !a.error && after && after.length){
      trackAfterReply(ch, after, disp, a.content);
    } else if(disp){ try{disp()}catch{} }""",
        "www/index.html: genEnsembleTurn() trackAfterReply + scHistRevert",
        already_marker="if(!a.content && pr && pr.scIdx>=0) scHistRevert(ch, pr.scIdx);",
    )

    html = replace_exact(
        html,
        r"""  let ran={};try{ran=await runAdvancedScripts(scriptList,first,ch)}catch(e){console.warn('plan scripts',e)}""",
        r"""  let ran={};try{ran=await runAdvancedScripts(scriptList,first,ch,{dryRun:true})}catch(e){console.warn('plan scripts',e)}""",
        "www/index.html: rzPlanGroup() pass dryRun:true",
        already_marker="runAdvancedScripts(scriptList,first,ch,{dryRun:true})",
    )

    html = replace_exact(
        html,
        r"""else if(a==='rew'){if(busy)return;const m0=ch.msgs[i];if(m0&&m0.sp0!==undefined)ch.spatial=spClone(m0.sp0);try{await memRollback(ch.id,(C(ch.cid)||{}).id||'',i)}catch{};ch.msgs.length=i;save();render()}""",
        r"""else if(a==='rew'){if(busy)return;const m0=ch.msgs[i];if(m0&&m0.sp0!==undefined)ch.spatial=spClone(m0.sp0);scHistRollback(ch,i);const memTurn=ch.msgs.slice(0,i).filter(m=>m.content).length+1;try{await memRollback(ch.id,(C(ch.cid)||{}).id||'',memTurn)}catch{};ch.msgs.length=i;save();render()}""",
        "www/index.html: rew rollback scHist + aligned memTurn",
        already_marker="scHistRollback(ch,i);",
    )

    return html, kt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--only", default="1,2,3")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    html_path = root / "www" / "index.html"
    kt_path = root / "android/app/src/main/java/com/szop/chat/MainActivity.kt"
    html = html_path.read_text(encoding="utf-8")
    kt = kt_path.read_text(encoding="utf-8")
    want = {x.strip() for x in args.only.split(",")}
    if "1" in want: html, kt = apply_priority_1(html, kt)
    if "2" in want: html, kt = apply_priority_2(html, kt)
    if "3" in want: html, kt = apply_priority_3(html, kt)
    html_path.write_text(html, encoding="utf-8", newline="\n")
    kt_path.write_text(kt, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
