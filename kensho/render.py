"""GitHub Pages 用の一覧ページ（スマホで見る前提）。"""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone, timedelta

from .notify import METHOD_LABEL

JST = timezone(timedelta(hours=9))


def render_index(items: list[dict]) -> str:
    now = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    rows = []
    for c in items:
        m = " ".join(f'<span class="tag t-{x}">{METHOD_LABEL.get(x, x)}</span>' for x in c["methods"])
        link = html.escape(c.get("entry_url") or c["url"])
        title = html.escape((c.get("prize") or c.get("title") or "")[:80])
        org = html.escape(c.get("organizer") or "")
        w = f'{c["winners"]:,}名' if c.get("winners") else "人数?"
        v = (f'平均¥{c["avg_value_yen"]:,}' if c.get("avg_value_yen") else (f'¥{c["value_yen"]:,}' if c.get("value_yen") else "額?"))
        dl = html.escape(c.get("deadline") or "?")
        es = {"success": " ✅応募済", "filled": " 📝入力済"}.get(c.get("entry_status", ""), "")
        rows.append(f"""
<li data-m="{' '.join(c['methods'])}">
  <div class="sc">{c['score']:.1f}</div>
  <div class="bd">
    <a class="ttl" href="{link}" target="_blank" rel="noopener">{title}</a>
    <div class="meta">{m} {w}・{v}・〆{dl}{es}</div>
    <div class="org">{org} · <a href="{html.escape(c['url'])}" target="_blank" rel="noopener">詳細</a></div>
  </div>
</li>""")
    data = html.escape(json.dumps(len(items)))
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>懸賞リスト</title>
<style>
:root{{color-scheme:light dark;--bg:#fafaf9;--fg:#1c1917;--mut:#78716c;--line:#e7e5e4;--acc:#0f766e}}
@media(prefers-color-scheme:dark){{:root{{--bg:#1c1917;--fg:#f5f5f4;--mut:#a8a29e;--line:#292524;--acc:#2dd4bf}}}}
body{{margin:0;font:15px/1.5 system-ui,-apple-system,"Hiragino Sans",sans-serif;background:var(--bg);color:var(--fg)}}
header{{position:sticky;top:0;background:var(--bg);padding:12px 16px;border-bottom:1px solid var(--line)}}
h1{{font-size:17px;margin:0}} .up{{color:var(--mut);font-size:12px}}
.f{{display:flex;gap:6px;margin-top:8px;flex-wrap:wrap}}
.f button{{border:1px solid var(--line);background:none;color:var(--fg);border-radius:999px;padding:4px 12px;font-size:13px}}
.f button.on{{background:var(--acc);color:var(--bg);border-color:var(--acc)}}
ul{{list-style:none;margin:0;padding:0}}
li{{display:flex;gap:12px;padding:12px 16px;border-bottom:1px solid var(--line)}}
.sc{{font-variant-numeric:tabular-nums;font-weight:700;color:var(--acc);min-width:2.4em}}
.ttl{{color:var(--fg);font-weight:600;text-decoration:none}}
.meta,.org{{font-size:13px;color:var(--mut)}} .org a{{color:var(--mut)}}
.tag{{font-size:11px;border:1px solid var(--line);border-radius:4px;padding:0 5px;margin-right:2px}}
li.done{{opacity:.35}}
</style></head><body>
<header><h1>懸賞リスト <span class="up">{len(items)}件 · 更新 {now}</span></h1>
<div class="f">
<button class="on" data-f="all">全部</button><button data-f="x">X</button><button data-f="web">Web</button>
<button data-f="instagram">Insta</button><button data-f="line">LINE</button><button data-f="postcard">ハガキ</button>
<button data-f="hide">応募済み隠す</button>
</div></header>
<ul id="L">{''.join(rows)}</ul>
<script>
// 応募済みは端末ごとに覚えとく（タップしたら薄くなる）
let done={{}};try{{done=JSON.parse(localStorage.getItem('done')||'{{}}')}}catch(e){{}}
const L=[...document.querySelectorAll('#L li')];let hide=false,f='all';
L.forEach(li=>{{const a=li.querySelector('.ttl'),k=a.href;if(done[k])li.classList.add('done');
 a.addEventListener('click',()=>{{done[k]=1;li.classList.add('done');try{{localStorage.setItem('done',JSON.stringify(done))}}catch(e){{}}}})}});
function apply(){{L.forEach(li=>{{const okm=f==='all'||li.dataset.m.split(' ').includes(f);
 li.style.display=(okm&&!(hide&&li.classList.contains('done')))?'':'none'}})}}
document.querySelectorAll('.f button').forEach(b=>b.onclick=()=>{{
 if(b.dataset.f==='hide'){{hide=!hide;b.classList.toggle('on',hide)}}else{{f=b.dataset.f;
 document.querySelectorAll('.f button:not([data-f=hide])').forEach(x=>x.classList.toggle('on',x===b))}}apply()}});
</script>
<!-- {data} -->
</body></html>"""
