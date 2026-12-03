"""懸賞BOT メイン。

  python run.py                 # 収集 → スコアリング → 保存 → 通知
  python run.py --no-notify     # 通知なし
  python run.py --probe URL     # 詳細ページ1件のパース結果を表示（レイアウト変更時の確認用）
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from kensho.fetch import PoliteFetcher
from kensho.notify import send_discord
from kensho.parse import extract_detail_links, parse_detail, Campaign, _label_map
from kensho.render import render_index
from kensho.score import score

ROOT = Path(__file__).parent
STATE = ROOT / "state" / "campaigns.json"
DOCS = ROOT / "docs"
JST = timezone(timedelta(hours=9))


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def crawl(cfg: dict, state: dict, today: date) -> list[str]:
    """新しく見つけた懸賞の ID を返す。"""
    h = cfg["http"]
    new_ids = []
    for src in cfg["sources"]:
        f = PoliteFetcher(h["user_agent"], h["timeout_sec"], src["request_interval_sec"])
        links: list[str] = []
        for lu in src["list_urls"]:
            page = f.get(lu)
            if page:
                links += extract_detail_links(page, lu, src["detail_url_regex"])
        links = list(dict.fromkeys(links))
        known = {v["url"] for v in state.values()}
        todo = [u for u in links if u not in known][: src["max_details_per_run"]]
        print(f"[{src['name']}] 一覧 {len(links)}件 / 新規 {len(todo)}件")
        for u in todo:
            page = f.get(u)
            if not page:
                continue
            c = parse_detail(page, u, today)
            d = c.to_dict()
            d["first_seen"] = today.isoformat()
            d["notified"] = False
            state[c.id] = d
            new_ids.append(c.id)
    return new_ids


def rescore_all(cfg: dict, state: dict, today: date) -> None:
    keys = set(Campaign.__dataclass_fields__)
    for k, d in list(state.items()):
        c = Campaign(**{x: d[x] for x in keys if x in d})
        c.excluded_reason = ""
        score(c, cfg, today)
        d.update(score=c.score, excluded_reason=c.excluded_reason)
        # 締切から14日過ぎたら state から掃除
        if c.deadline and date.fromisoformat(c.deadline) < today - timedelta(days=14):
            del state[k]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--probe")
    args = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    today = datetime.now(JST).date()

    if args.probe:
        h = cfg["http"]
        f = PoliteFetcher(h["user_agent"], h["timeout_sec"], 0)
        page = f.get(args.probe)
        if not page:
            raise SystemExit("取得できへんかった")
        from bs4 import BeautifulSoup
        print("== ラベル ==")
        for k, v in _label_map(BeautifulSoup(page, "html.parser")).items():
            print(f"  {k}: {v[:80]}")
        soup = BeautifulSoup(page, "html.parser")
        print("== 外部リンク ==")
        for a in soup.find_all("a", href=True):
            if a["href"].startswith("http") and "koubo.jp" not in a["href"]:
                print(f"  [{' '.join(a.get_text(' ').split())[:30]}] {a['href'][:120]}")
        import re as _re
        print("== 出典まわり ==")
        for m in _re.finditer(r"(出典|主催者サイト|公式サイト).{0,120}", " ".join(soup.get_text(" ").split())):
            print("  " + m.group(0))
        c = score(parse_detail(page, args.probe, today), cfg, today)
        print("== パース結果 ==")
        print(json.dumps(c.to_dict(), ensure_ascii=False, indent=1))
        return

    state = load_state()
    new_ids = crawl(cfg, state, today)
    rescore_all(cfg, state, today)
    save_state(state)

    live = sorted(
        (d for d in state.values() if not d.get("excluded_reason")),
        key=lambda d: d["score"], reverse=True,
    )
    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(render_index(live), encoding="utf-8")
    (DOCS / "campaigns.json").write_text(json.dumps(live, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"有効 {len(live)}件 / 新規 {len(new_ids)}件 → docs/index.html")

    if args.no_notify:
        return
    min_s, top_n = cfg["scoring"]["min_score"], cfg["notify"]["top_n"]
    fresh = [d for d in live if not d.get("notified") and d["score"] >= min_s][:top_n]
    if fresh and send_discord(fresh, f"🎁 新着懸賞 {len(fresh)}件（{today:%m/%d}）"):
        for d in fresh:
            state[d["id"]]["notified"] = True
        save_state(state)
        print(f"Discord 通知 {len(fresh)}件")


if __name__ == "__main__":
    main()
