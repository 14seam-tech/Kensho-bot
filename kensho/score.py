"""スコアリング。中身は全部 config.yaml の重みで調整できる。"""
from __future__ import annotations

import math
from datetime import date

from .parse import Campaign


def score(c: Campaign, cfg: dict, today: date | None = None) -> Campaign:
    today = today or date.today()
    s = cfg["scoring"]
    text = " ".join([c.title, c.content, c.prize, c.method_text, c.eligibility])

    # --- 除外判定 ---
    if c.deadline and date.fromisoformat(c.deadline) < today:
        c.excluded_reason = "締切済み"
    for kw in s.get("exclude_keywords", []):
        if not c.excluded_reason and kw in text:
            c.excluded_reason = f"除外ワード: {kw}"
    if not c.excluded_reason and c.methods and all(m in s.get("exclude_methods", []) for m in c.methods):
        c.excluded_reason = f"除外方法: {','.join(c.methods)}"
    if c.excluded_reason:
        c.score = -1.0
        return c

    winners = c.winners or 1
    value = c.avg_value_yen or c.value_yen or 500

    sc = s["weight_winners"] * math.log10(winners + 1)
    sc += s["weight_value"] * math.log10(value + 1)

    # 一番ラクな応募方法のペナルティを採用
    pen = s["effort_penalty"]
    sc -= min(pen.get(m, pen["unknown"]) for m in (c.methods or ["unknown"]))

    if "必要" in c.registration:
        sc -= s["member_registration_penalty"]
    if any(k in text for k in ("クイズ", "アンケート")):
        sc -= s["quiz_penalty"]

    if c.deadline:
        days = (date.fromisoformat(c.deadline) - today).days
        if days <= s["deadline_soon_days"]:
            sc += s["deadline_soon_bonus"]

    c.score = round(sc, 2)
    return c
