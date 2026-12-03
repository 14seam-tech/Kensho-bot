"""Discord 通知。Webhook URL は環境変数 DISCORD_WEBHOOK_URL。"""
from __future__ import annotations

import os

import requests

METHOD_LABEL = {"x": "X", "instagram": "Insta", "line": "LINE", "postcard": "ハガキ", "web": "Web", "unknown": "?"}


def fmt_line(c: dict) -> str:
    m = "/".join(METHOD_LABEL.get(x, x) for x in c["methods"])
    w = f'{c["winners"]}名' if c.get("winners") else "人数?"
    v = (f'平均¥{c["avg_value_yen"]:,}' if c.get("avg_value_yen") else (f'¥{c["value_yen"]:,}' if c.get("value_yen") else "額?"))
    dl = (c.get("deadline") or "締切?")[5:].replace("-", "/")
    link = c.get("entry_url") or c["url"]
    title = (c.get("prize") or c.get("title") or "")[:40]
    return f'**{c["score"]:.1f}** [{m}] {title}｜{w}・{v}・〆{dl}\n<{link}>'


def send_discord(items: list[dict], header: str) -> bool:
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url or not items:
        return False
    # Discord は 1 メッセージ 2000 字まで
    chunks, cur = [], header
    for c in items:
        line = "\n" + fmt_line(c)
        if len(cur) + len(line) > 1900:
            chunks.append(cur)
            cur = ""
        cur += line
    chunks.append(cur)
    ok = True
    for ch in chunks:
        r = requests.post(url, json={"content": ch, "flags": 4}, timeout=15)  # flags=4: 埋め込みプレビュー抑止
        ok &= r.status_code in (200, 204)
    return ok


def send_discord_file(text: str, path: str | None) -> bool:
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        return False
    if path and os.path.exists(path):
        with open(path, "rb") as f:
            r = requests.post(url, data={"content": text[:1900], "flags": "4"},
                              files={"file": (os.path.basename(path), f, "image/png")}, timeout=30)
    else:
        r = requests.post(url, json={"content": text[:1900], "flags": 4}, timeout=15)
    return r.status_code in (200, 204)
