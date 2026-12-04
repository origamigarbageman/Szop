#!/usr/bin/env python3
import argparse, re, shutil, subprocess, tempfile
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


def patch_index(html):
    print("\n--- Banishing Mira & Adding Slot 2 Audit Button ---")

    # 1. Whitelist-only spResolveName
    html = replace_exact(
        html,
        r"""function spResolveName(sp,raw,ctx){
  const n=String(raw||'').trim().replace(/^\{\{|\}\}$/g,'').replace(/^["'*]+|["'*]+$/g,'').trim();
  if(!n||n.length>40) return null;
  const l=n.toLowerCase(),U=ctx.user.toLowerCase(),Ch=ctx.char.toLowerCase();
  if(['you','user','player','me','i'].includes(l)||l===U) return ctx.user;
  if(['char','character','npc'].includes(l)||l===Ch||Ch.split(/\s+/)[0]===l) return ctx.char;
  for(const k of Object.keys(sp.actors||{})) if(k.toLowerCase()===l) return k;
  return n;
}""",
        r"""function spResolveName(sp,raw,ctx){
  const n=String(raw||'').trim().replace(/^\{\{|\}\}$/g,'').replace(/^["'*]+|["'*]+$/g,'').trim();
  if(!n||n.length>40) return null;
  const l=n.toLowerCase(),U=(ctx.user||'You').toLowerCase(),Ch=(ctx.char||'Character').toLowerCase();
  if(['you','user','player','me','i'].includes(l)||l===U) return ctx.user;
  if(['char','character','npc'].includes(l)||l===Ch||Ch.split(/\s+/)[0]===l) return ctx.char;
  const cast = (ctx.cast||[]).map(x=>(x.name||'').toLowerCase());
  for(const k of Object.keys(sp.actors||{})){
    const kl = k.toLowerCase();
    if(kl===l && (kl===U || kl===Ch || cast.includes(kl))) return k;
  }
  for(const c of (ctx.cast||[])){
    const cn = String(c.name||'');
    if(cn.toLowerCase()===l || cn.toLowerCase().split(/\s+/)[0]===l) return cn;
  }
  return null; // Whitelist only: silently drop phantom actors!
}""",
        "spResolveName: whitelist cast only (reject Mira/unknown actors)",
        already_marker="return null; // Whitelist only: silently drop phantom actors!",
    )

    # 2. Auto-purge unauthorized actors in spApply
    html = replace_exact(
        html,
        r"""function spApply(sp,pairs,ctx){
  let changed=0; sp.actors=sp.actors||{};""",
        r"""function spApply(sp,pairs,ctx){
  let changed=0; sp.actors=sp.actors||{};
  const valid = new Set([(ctx.user||'You').toLowerCase(), (ctx.char||'Character').toLowerCase(), ...(ctx.cast||[]).map(c=>(c.name||'').toLowerCase())]);
  for(const k of Object.keys(sp.actors)){
    if(!valid.has(k.toLowerCase())){ delete sp.actors[k]; changed++; }
  }""",
        "spApply: purge non-cast actors automatically",
        already_marker="if(!valid.has(k.toLowerCase())){ delete sp.actors[k]; changed++; }",
    )

    # 3. Dynamic char name in buildDeltaMessages example
    html = replace_exact(
        html,
        r"""// Stage 2 — micro-agent prompt: changed fields + (unset) baseline fields evidenced in the text
function buildDeltaMessages(sp,lastMsgs,ctx,opts={}){
  const sys='You are a continuity auditor for a roleplay. Compare CURRENT STATE with SCENE PREMISE and LAST MESSAGES.\n'+
    'Output ONLY lines for fields that CHANGED, PLUS any "(unset)" field that is clearly established in the text.\n'+
    'One change per line: Name.field=value or env.field=value (output "none" ONLY if nothing changed and no unset field is evidenced).\n'+
    'Never guess or invent unstated details (do not make up clothing or items not mentioned).\n'+
    'Scene fields: location, distance, tension (1-10), vibe (mood/atmosphere), props (visible items or features like campfire, mug on table), transition (one short line: what just happened), remember (injuries, promises, constraints).\n'+
    'Person fields: posture, clothing, holding, contact, physiological (breath, injury, warmth, arousal), emotional (mood/intent), markers. Use Name.present=no when someone leaves.\n'+
    'Facts only. No story, no commentary, no thinking.\n'+
    'Example 1 (filling unset fields):\nenv.location=forest clearing by a campfire\nenv.props=crackling campfire, tin mug\nenv.vibe=quiet, watchful\nYou.posture=sitting on a log by the fire\nMira.clothing=heavy wool cloak\n'+
    'Example 2 (small change):\nenv.transition=Mira stood up and closed the door\nMira.posture=standing by the door\nMira.emotional=wary, listening';""",
        r"""// Stage 2 — micro-agent prompt: changed fields + (unset) baseline fields evidenced in the text
function buildDeltaMessages(sp,lastMsgs,ctx,opts={}){
  const chName = (ctx && ctx.char) || 'Partner';
  const sys='You are a continuity auditor for a roleplay. Compare CURRENT STATE with SCENE PREMISE and LAST MESSAGES.\n'+
    'Output ONLY lines for fields that CHANGED, PLUS any "(unset)" field that is clearly established in the text.\n'+
    'One change per line: Name.field=value or env.field=value (output "none" ONLY if nothing changed and no unset field is evidenced).\n'+
    'Never guess or invent unstated details (do not make up clothing or items not mentioned).\n'+
    'Scene fields: location, distance, tension (1-10), vibe (mood/atmosphere), props (visible items or features like campfire, mug on table), transition (one short line: what just happened), remember (injuries, promises, constraints).\n'+
    'Person fields: posture, clothing, holding, contact, physiological (breath, injury, warmth, arousal), emotional (mood/intent), markers. Use Name.present=no when someone leaves.\n'+
    'Facts only. No story, no commentary, no thinking.\n'+
    'Example 1 (filling unset fields):\nenv.location=forest clearing by a campfire\nenv.props=crackling campfire, tin mug\nenv.vibe=quiet, watchful\nYou.posture=sitting on a log by the fire\n'+chName+'.clothing=heavy wool cloak\n'+
    'Example 2 (small change):\nenv.transition='+chName+' stood up and closed the door\n'+chName+'.posture=standing by the door\n'+chName+'.emotional=wary, listening';""",
        "buildDeltaMessages: swap hardcoded Mira with dynamic character name",
        already_marker="const chName = (ctx && ctx.char) || 'Partner';",
    )

    # 4. GBNF Grammar lock: remove generic [A-Z] fallback
    html = replace_exact(
        html,
        r"""function buildDeltaGrammar(sp,ctx){
  const names=new Set([ctx.user,ctx.char,...Object.keys((sp&&sp.actors)||{})].filter(Boolean));
  const q=x=>'"'+String(x).replace(/\\/g,'\\\\').replace(/"/g,'\\"')+'"';
  const actor=[...names].map(q).concat(['[A-Z][A-Za-z0-9_-]{1,23}']).join(' | ');""",
        r"""function buildDeltaGrammar(sp,ctx){
  const names=new Set([ctx.user,ctx.char,...(ctx.cast||[]).map(x=>x.name),...Object.keys((sp&&sp.actors)||{})].filter(Boolean));
  const q=x=>'"'+String(x).replace(/\\/g,'\\\\').replace(/"/g,'\\"')+'"';
  const actor=[...names].map(q).join(' | ') || '"Character"';""",
        "buildDeltaGrammar: lock actor grammar strictly to cast names (no regex fallback)",
        already_marker='const actor=[...names].map(q).join(\' | \') || \'"Character"\';',
    )

    # 5. Ensure ctx.cast is passed in auditStateAsync
    html = replace_exact(
        html,
        r"""async function auditStateAsync(ch, c, target){
  if(!cfg.phys || ch.id==='muse' || cfg.physMode==='script' || !target || !target.content) return;
  const ctx = {user: cfg.user||'You', char: (c&&c.name)||'Character'};""",
        r"""async function auditStateAsync(ch, c, target){
  if(!cfg.phys || ch.id==='muse' || cfg.physMode==='script' || !target || !target.content) return;
  const ctx = {user: cfg.user||'You', char: (c&&c.name)||'Character', cast: castChars(ch)};""",
        "auditStateAsync: pass cast to ctx",
        already_marker="const ctx = {user: cfg.user||'You', char: (c&&c.name)||'Character', cast: castChars(ch)};",
    )

    # 6. Add "Audit now (Slot 2)" button in Scene sheet
    html = replace_exact(
        html,
        r"""${ch.lastAudit?`<p class="hint" style="margin-top:-6px"><b>Last Slot 2 audit:</b> ${esc(ch.lastAudit)}</p>`:''}""",
        r"""<div class="row" style="margin-top:-6px;align-items:center;gap:8px"><p class="hint" style="margin:0;flex:1"><b>Last Slot 2 audit:</b> <span id="c-aud-st">${esc(ch.lastAudit||'None')}</span></p><button class="btn sm" data-a="aud_retry" id="c-aud-btn" title="Re-run Slot 2 state audit on the latest message">Audit now (Slot 2)</button></div>""",
        "Scene sheet: add live 'Audit now (Slot 2)' button",
        already_marker='id="c-aud-btn"',
    )

    # 7. Wire up the aud_retry click handler
    html = replace_exact(
        html,
        r""" else if(a==='state_rev'){const ta=$('#c-phys');if(ta){ta.value=_sceneOrigTxt;const rv=$('#c-srev');if(rv)rv.hidden=true;const sm=$('#c-smsg');if(sm)sm.textContent='Reverted.'}}""",
        r""" else if(a==='aud_retry'){
   if(!ch) return;
   const lastA = ch.msgs.filter(m=>m.content).at(-1);
   if(!lastA) return toast('No messages to audit yet.');
   const c = C(lastA.cid||ch.cid)||{name:'Character'};
   const stEl = $('#c-aud-st'), btn = $('#c-aud-btn');
   if(stEl){ stEl.style.color='var(--fg2)'; stEl.textContent='Running Slot 2 audit…'; }
   if(btn) btn.disabled = true;
   toast('Running Slot 2 audit…');
   try{
     await auditStateAsync(ch, c, lastA);
     if(stEl){ stEl.style.color='var(--leaf)'; stEl.textContent=ch.lastAudit||'Updated'; }
     const ta = $('#c-phys');
     if(ta && ch.spatial) ta.value = spPack(ch.spatial, true);
     toast('Slot 2 audit finished');
   }catch(err){
     if(stEl){ stEl.style.color='var(--red)'; stEl.textContent='Audit error: '+(err.message||err); }
     toast('Slot 2 audit failed: '+(err.message||err));
   }finally{
     if(btn) btn.disabled = false;
   }
 }
 else if(a==='state_rev'){const ta=$('#c-phys');if(ta){ta.value=_sceneOrigTxt;const rv=$('#c-srev');if(rv)rv.hidden=true;const sm=$('#c-smsg');if(sm)sm.textContent='Reverted.'}}""",
        "Click handler: wire aud_retry action",
        already_marker="else if(a==='aud_retry'){",
    )

    return html


def check_js_syntax(html):
    if not shutil.which("node"):
        return
    scripts = re.findall(r"<script>([\s\S]*?)</script>", html)
    if not scripts:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
        tf.write(scripts[-1])
        tmp = tf.name
    try:
        r = subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("JS syntax check failed:\n" + r.stderr)
        print("  [OK]   node --check passed with 0 syntax errors")
    finally:
        Path(tmp).unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--index", default=None, help="Explicit path to index.html")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if args.index:
        html_path = Path(args.index).resolve()
    else:
        p1 = root / "www" / "index.html"
        p2 = root / "index.html"
        html_path = p1 if p1.exists() else p2

    html = html_path.read_text(encoding="utf-8")
    html = patch_index(html)
    check_js_syntax(html)
    html_path.write_text(html, encoding="utf-8", newline="\n")
    print("\nDone. Mira is permanently banished and Audit Now is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())