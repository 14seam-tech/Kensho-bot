from datetime import date
from pathlib import Path

import yaml

from kensho.parse import (parse_detail, parse_deadline, parse_winners, estimate_value,
                          extract_detail_links)
from kensho.score import score

FX = Path(__file__).parent / "fixtures"
CFG = yaml.safe_load((Path(__file__).parent.parent / "config.yaml").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 3)


def load(name, url):
    return parse_detail((FX / name).read_text(encoding="utf-8"), url, TODAY)


def test_x_campaign():
    c = load("detail_x.html", "https://koubo.jp/contest/405443")
    assert c.id == "koubo:405443"
    assert c.deadline == "2026-12-07"
    assert c.organizer == "UJack"
    assert c.winners == 2
    assert c.methods == ["x"]           # サイドバーの「WEB応募可」「Instagram」に釣られへん
    assert c.entry_url == "https://x.com/UJack_JP/status/2120384416560320536"
    assert c.value_yen == 20000         # チェア → 家電・家具枠の推定
    score(c, CFG, TODAY)
    assert c.excluded_reason == "" and c.score > 0


def test_web_campaign():
    c = load("detail_web.html", "https://koubo.jp/contest/1")
    assert c.methods == ["web"]
    assert c.winners == 11               # 1組(2名) + 10名
    assert c.value_yen == 50000          # ハワイ旅行の推定 > ギフト券5,000円
    score(c, CFG, TODAY)
    assert c.score > 0


def test_receipt_excluded():
    c = load("detail_receipt.html", "https://koubo.jp/contest/2")
    score(c, CFG, TODAY)
    assert c.excluded_reason.startswith("除外ワード")


def test_deadline_variants():
    assert parse_deadline("~ 2026年12月7日（月）", TODAY) == date(2026, 12, 7)
    assert parse_deadline("締切12/07(月)の23:55まで", TODAY) == date(2026, 12, 7)
    assert parse_deadline("1/15まで", TODAY) == date(2027, 1, 15)
    assert parse_deadline("2026年11月1日〜2027年1月31日", TODAY) == date(2027, 1, 31)


def test_winners_and_value():
    assert parse_winners("A賞 1名様 B賞 100名様") == 101
    assert parse_winners("三名様") == 3
    assert estimate_value("Amazonギフト券 1万円分") == 10000
    assert estimate_value("QUOカード 500円分") == 500


def test_links():
    html = '<a href="/contest/123">a</a><a href="/contest/123#x">dup</a><a href="/contest/list?p=2">no</a>'
    assert extract_detail_links(html, "https://koubo.jp/category/present",
                                r'^https://koubo\.jp/contest/\d+$') == ["https://koubo.jp/contest/123"]


def test_expired():
    c = load("detail_x.html", "https://koubo.jp/contest/405443")
    score(c, CFG, date(2026, 12, 10))
    assert c.excluded_reason == "締切済み"
