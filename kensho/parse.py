"""懸賞ページのパースと正規化。

koubo.jp の詳細ページは「ラベル → 値」の並びになっとるので、
th/td・dt/dd・見出し+次要素 のどれでも拾える汎用ロジックにしてある。
レイアウトが変わっても、ラベル名さえ残ってれば動く。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, asdict
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

LABELS = {
    "deadline": ["締切日", "締切", "応募締切"],
    "period": ["募集期間", "応募期間"],
    "organizer": ["主催者", "主催"],
    "prize": ["賞", "賞品", "プレゼント内容"],
    "content": ["募集内容", "内容"],
    "method": ["応募方法/応募先", "応募方法", "応募先"],
    "eligibility": ["応募資格"],
    "registration": ["応募時の会員登録", "会員登録"],
    "result": ["結果発表"],
    "source_url": ["出典", "主催者サイト"],
}


@dataclass
class Campaign:
    id: str
    url: str
    title: str = ""
    organizer: str = ""
    prize: str = ""
    content: str = ""
    method_text: str = ""
    eligibility: str = ""
    registration: str = ""
    deadline: str | None = None       # ISO 形式
    entry_url: str = ""               # 実際に応募する先（X のポスト等）
    methods: list[str] = field(default_factory=list)
    winners: int | None = None
    value_yen: int | None = None      # 一番いい賞の推定額（表示用）
    avg_value_yen: int | None = None  # 1当選あたりの平均額（スコア用）
    score: float = 0.0
    excluded_reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def norm(s: str) -> str:
    """全角数字や記号を半角に寄せて、空白を詰める。"""
    s = unicodedata.normalize("NFKC", s or "")
    return re.sub(r"\s+", " ", s).strip()


# ---------- 一覧ページ ----------

def extract_detail_links(html: str, base_url: str, pattern: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    rx = re.compile(pattern)
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"]).split("#")[0].split("?")[0]
        if rx.match(url) and url not in seen:
            seen.add(url)
            out.append(url)
    return out


# ---------- 詳細ページ ----------

def _label_map(soup: BeautifulSoup) -> dict[str, str]:
    """ページ内の「ラベル: 値」ペアを全部集める。"""
    pairs: dict[str, str] = {}

    def put(k: str, v: str):
        k, v = norm(k), norm(v)
        if k and v and k not in pairs:
            pairs[k] = v

    for tr in soup.find_all("tr"):
        th, td = tr.find(["th"]), tr.find("td")
        if th and td:
            put(th.get_text(" "), td.get_text(" "))
    for dt in soup.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd:
            put(dt.get_text(" "), dd.get_text(" "))
    # 見出し要素 → 次の兄弟要素 という素朴な並びにも対応
    for h in soup.find_all(["h2", "h3", "h4", "h5", "p", "div", "span", "li"]):
        txt = norm(h.get_text(" "))
        if len(txt) <= 12 and any(txt == lab for labs in LABELS.values() for lab in labs):
            nxt = h.find_next_sibling()
            if nxt:
                put(txt, nxt.get_text(" "))
    return pairs


def _pick(pairs: dict[str, str], key: str) -> str:
    for lab in LABELS[key]:
        if lab in pairs:
            return pairs[lab]
    return ""


def _find_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    return [urljoin(base_url, a["href"]) for a in soup.find_all("a", href=True)]


def parse_detail(html: str, url: str, today: date | None = None) -> Campaign:
    today = today or date.today()
    soup = BeautifulSoup(html, "html.parser")
    pairs = _label_map(soup)
    full_text = norm(soup.get_text(" "))

    # h1 がサイト名のことがあるので、<title> の「|」より前を優先
    title = ""
    if soup.title:
        title = norm(re.split(r"\s*[|｜]\s*", soup.title.get_text())[0])
    if not title or "Koubo" in title or "公募/コンテスト" in title:
        h1 = soup.find("h1")
        title = norm(h1.get_text(" ")) if h1 else ""

    cid = re.sub(r"\D", "", url.rsplit("/", 1)[-1]) or url
    c = Campaign(
        id=f"koubo:{cid}",
        url=url,
        title=title,
        organizer=_pick(pairs, "organizer"),
        prize=_pick(pairs, "prize"),
        content=_pick(pairs, "content"),
        method_text=_pick(pairs, "method"),
        eligibility=_pick(pairs, "eligibility"),
        registration=_pick(pairs, "registration"),
    )

    dl = parse_deadline(_pick(pairs, "deadline") or _pick(pairs, "period") or c.method_text, today)
    c.deadline = dl.isoformat() if dl else None

    c.entry_url = _entry_url(soup, url, pairs, c.method_text, full_text)

    blob = " ".join([c.method_text, c.content, c.prize, c.entry_url, full_text[:3000]])
    c.methods = classify_methods(c.method_text + " " + c.entry_url, blob)
    prize_text = " ".join([c.content, c.prize])
    c.winners = parse_winners(prize_text) or parse_winners(c.method_text)
    c.value_yen = estimate_value(" ".join([c.prize, c.content, c.title]))
    # 募集内容に人数の内訳があればそっちだけ使う（賞の欄と足すと二重計上になる）
    ev_text = c.content if parse_winners(c.content) else prize_text
    c.avg_value_yen = (average_value(ev_text, None, None)
                       or average_value(c.method_text, None, None)
                       or _fallback_avg(c.winners, c.value_yen))
    return c


def _fallback_avg(winners, top):
    """賞ごとの内訳が読めんとき。当選が多いほど大半は下位賞やろうという保守的な見積もり
    （上位賞が 3 本ある想定で、残りは 300 円扱い）。"""
    if not top:
        return None
    if not winners or winners <= 3:
        return top
    return int((3 * top + (winners - 3) * 300) / winners)


def _entry_url(soup, base, pairs, method_text, full_text) -> str:
    for a in soup.find_all("a", href=True):
        if norm(a.get_text(" ")) in ("主催者サイト", "公式サイト", "応募はこちら"):
            u = urljoin(base, a["href"])
            if "koubo.jp" not in u:
                return u.split("#")[0]
    for txt in (_pick(pairs, "source_url"), full_text, method_text):
        m = re.search(r"(?:出典|主催者サイト)\s*[:：]?\s*(https?://[^\s　「」()（）<>]+)", txt or "")
        if m:
            return m.group(1).split("#")[0]
    m = re.search(r"https?://[^\s　「」()（）<>]+", method_text or "")
    if m:
        return m.group(0).split("#")[0]
    ext = [urljoin(base, a["href"]) for a in soup.find_all("a", href=True)]
    sns = [l for l in ext if re.search(r"(x|twitter|instagram)\.com/[^/]+/(status|p)/", l)
           and "kouboguide" not in l]
    return (sns or [""])[0].split("#")[0]


def _all_values(text: str) -> list[int]:
    t = norm(text)
    vals = [int(float(n.replace(",", "")) * (10000 if man else 1)) for n, man in _YEN.findall(t)]
    for rx, v in _VALUE_HINTS:
        if re.search(rx, t, re.I) and (not vals or v >= 20000):
            vals.append(v)
            break
    return vals


def average_value(text: str, total_winners, top_value):
    """賞ごとに「人数×額」を足して総人数で割る＝1当選あたりの平均額。
    「1等◯◯ 1名、2等△△ 100名」なら △△ の額に引っ張られるのが正しい。"""
    t = norm(text)
    t = re.sub(r"([0-9,]+|[一二三四五六七八九十百千]+)\s*組\s*(?:[0-9]+|[一二三四五六七八九十]+)\s*名", r"\1組", t)
    ms = [m for m in _WIN.finditer(t) if (n := _to_int(m.group(1))) and n < 1_000_000]
    if not ms:
        return top_value
    before = [t[(ms[i - 1].end() if i else 0):m.start()] for i, m in enumerate(ms)]
    after = [t[m.end():(ms[i + 1].start() if i + 1 < len(ms) else len(t))] for i, m in enumerate(ms)]
    def calc(segs):
        pool, n_total = 0, 0
        for m, seg in zip(ms, segs):
            n = _to_int(m.group(1))
            vals = _all_values(seg)
            if not vals:
                v = 300  # 額が読めん賞（チケット・ノベルティ等）は控えめに
            elif "総額" in seg:
                v = max(vals) // n  # 「総額50万円分を136名に」→ 1人あたり
            elif "合計" in seg[-30:]:
                v = min(vals)  # 「1等◯◯、2等△△を合計1,000名」→ 大半は下位賞
            else:
                v = max(vals)
            pool += n * v
            n_total += n
        return sum(bool(_all_values(x)) for x in segs), int(pool / n_total)

    hb, vb = calc(before)
    ha, va = calc(after)
    # 額が多く読めた区切り方を採用。同点なら保守的に安い方
    if ha != hb:
        return va if ha > hb else vb
    return min(va, vb)



# ---------- 個別の抽出ロジック ----------

_DATE_FULL = re.compile(r"(20\d{2})\s*[年/.\-]\s*(\d{1,2})\s*[月/.\-]\s*(\d{1,2})")
_DATE_MD = re.compile(r"(?<!\d)(\d{1,2})\s*[月/]\s*(\d{1,2})\s*日?")


def parse_deadline(text: str, today: date) -> date | None:
    t = norm(text)
    found = [date(int(y), int(m), int(d)) for y, m, d in _DATE_FULL.findall(t)
             if 1 <= int(m) <= 12 and 1 <= int(d) <= 31]
    if found:
        return max(found)  # 期間表記なら後ろ側が締切
    for m, d in _DATE_MD.findall(t):
        m, d = int(m), int(d)
        if 1 <= m <= 12 and 1 <= d <= 31:
            y = today.year if (m, d) >= (today.month, today.day) else today.year + 1
            try:
                return date(y, m, d)
            except ValueError:
                continue
    return None


_KANJI_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
              "百": 100, "千": 1000}


def _to_int(s: str) -> int | None:
    s = s.replace(",", "")
    if s.isdigit():
        return int(s)
    if s and all(ch in _KANJI_NUM for ch in s):
        total, cur = 0, 0
        for ch in s:
            v = _KANJI_NUM[ch]
            if v >= 10:
                total += (cur or 1) * v
                cur = 0
            else:
                cur = v
        return total + cur
    return None


_WIN = re.compile(r"([0-9,]+|[一二三四五六七八九十百千]+)\s*(?:名|組|人|口)(?:様)?")


def parse_winners(text: str) -> int | None:
    """「A賞 1名、B賞 100名」みたいな表記は合算。"""
    t = norm(text)
    # 「1組2名様」は 1 組として数える
    t = re.sub(r"([0-9,]+|[一二三四五六七八九十百千]+)\s*組\s*(?:[0-9]+|[一二三四五六七八九十]+)\s*名", r"\1組", t)
    nums = []
    for raw in _WIN.findall(t):
        n = _to_int(raw)
        if n and n < 1_000_000:
            nums.append(n)
    if not nums:
        if "全員" in t:
            return 100000
        return None
    return sum(nums)


_YEN = re.compile(r"([0-9,]+(?:\.[0-9]+)?)\s*(万)?\s*円")

# 円表記が無いときの雑な推定（控えめ）
_VALUE_HINTS = [
    (r"旅行|宿泊|ペア招待|航空券", 50000),
    (r"iPhone|iPad|PS5|Switch|ゲーム機|ノートPC|パソコン|カメラ|α7", 60000),
    (r"家電|ドライヤー|掃除機|炊飯器|冷蔵庫|テレビ|イス|チェア|ソファ", 20000),
    (r"ギフト券|ギフトカード|商品券|QUOカード|図書カード|Amazon|えらべるPay|PayPay", 1000),
    (r"米|肉|牛|カニ|蟹|うなぎ|和牛|セット|詰め合わせ", 3000),
    (r"サイン|色紙|グッズ|ステッカー|缶バッジ", 1500),
    (r"サンプル|試供品|クーポン", 300),
]


def estimate_value(text: str) -> int | None:
    t = norm(text)
    vals = []
    for num, man in _YEN.findall(t):
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        vals.append(int(v * (10000 if man else 1)))
    for rx, v in _VALUE_HINTS:
        # 円表記があるときは、それを上回る高額品（旅行・家電など）のときだけ推定を足す
        if re.search(rx, t, re.I) and (not vals or v >= 20000):
            vals.append(v)
            break
    return max(vals) if vals else None


_METHOD_RX = [
    ("x", r"x\.com/|twitter\.com/|リポスト|リツイート|\bRT\b|旧Twitter|Xアカウント|公式X|X\(旧"),
    ("instagram", r"instagram|インスタ"),
    ("line", r"\bLINE\b|友だち追加"),
    ("postcard", r"はがき|ハガキ|葉書|郵便|〒"),
    ("web", r"WEB応募|応募フォーム|フォームから|サイトから|特設サイト|キャンペーンページ|専用ページ"),
]


def classify_methods(primary: str, blob: str) -> list[str]:
    """応募方法欄と応募先URLで判定。何も取れんときだけ本文全体を見る
    （本文にはサイドバーのタグ等が混ざるので誤判定しやすい）。"""
    def detect(text: str) -> list[str]:
        return [k for k, rx in _METHOD_RX if re.search(rx, text, re.I)]

    p = norm(primary)
    out = detect(p)
    if not out and re.search(r"https?://", p):
        out = ["web"]
    if not out:
        out = detect(norm(blob)[:1500])
    return out or ["unknown"]
