"""Webフォーム懸賞の自動応募（Playwright）。

方針
- CAPTCHA / ログイン / ファイル添付 / 自由記述の必須欄 があるフォームは触らずスキップ
- 個人情報は環境変数 KENSHO_PROFILE（GitHub Secrets）から読む。ログには一切出さへん
- config の autoentry.submit が false の間は「入力まで」で止めてスクショだけ撮る
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import sync_playwright, Page, Locator, TimeoutError as PWTimeout

CAPTCHA_RX = re.compile(r"recaptcha|hcaptcha|turnstile|captcha|画像認証|認証コード", re.I)
SUCCESS_RX = re.compile(r"応募が完了|応募完了|受け付けました|受付けました|受付完了|ありがとうございま|送信が完了|送信完了|エントリー完了")
ERROR_RX = re.compile(r"入力してください|選択してください|正しく入力|入力に誤り|必須項目です|エラーがあります")
ENTRY_LINK_RX = re.compile(r"応募する|応募フォーム|応募はこちら|エントリーする|エントリーはこちら|今すぐ応募|WEBで応募|Webで応募")
NEXT_BTN_RX = re.compile(r"確認|次へ|応募|送信|エントリー|同意して")
FINAL_BTN_RX = re.compile(r"送信|応募する|この内容で|エントリーする|登録する|完了")

# (キー, 判定用の正規表現) 上から順に評価。先に当たったものを採用
FIELD_RULES: list[tuple[str, str]] = [
    ("email2", r"(メール|mail).*(確認|再入力|confirm|again|re[-_]?enter)|(確認|confirm).*(メール|mail)"),
    ("email", r"メール|e-?mail|mail"),
    ("tel", r"電話|携帯|tel|phone"),
    ("zip", r"郵便|〒|zip|postal|postcode"),
    ("pref", r"都道府県|pref"),
    ("city", r"市区町村|市区郡|city"),
    ("address2", r"建物|マンション|ビル名|部屋|address_?2|addr2|building"),
    ("address1", r"住所|番地|address|addr"),
    ("sei_kana", r"(セイ|姓.*(カナ|フリガナ|ふりがな))|((last|family|sei).*kana)|(kana.*(last|family|sei))"),
    ("mei_kana", r"(メイ|名.*(カナ|フリガナ|ふりがな))|((first|given|mei).*kana)|(kana.*(first|given|mei))"),
    ("name_kana", r"フリガナ|ふりがな|カナ|kana|furigana"),
    ("sei", r"姓|苗字|last_?name|family_?name|\bsei\b|name_?1|name1"),
    ("mei", r"(?<!氏)名(?!前)|first_?name|given_?name|\bmei\b|name_?2|name2"),
    ("name", r"氏名|お名前|名前|name"),
    ("birth_y", r"(生年|birth).*(年|year)|birth_?y"),
    ("birth_m", r"(生年|birth).*(月|month)|birth_?m"),
    ("birth_d", r"(生年|birth).*(日|day)|birth_?d"),
    ("birth", r"生年月日|誕生日|birth"),
    ("age", r"年齢|年代|\bage\b"),
    ("gender", r"性別|gender|\bsex\b"),
    ("agree", r"同意|規約|個人情報|プライバシー|agree|policy|consent"),
]


@dataclass
class Result:
    status: str      # success / filled / skip_captcha / skip_login / skip_freetext / no_form / error
    note: str = ""
    screenshot: str | None = None


def load_profile() -> dict:
    raw = os.environ.get("KENSHO_PROFILE", "")
    if not raw:
        raise SystemExit("KENSHO_PROFILE が未設定")
    prof = json.loads(raw)
    # GitHub Actions のログで個人情報を伏せ字にする
    for v in prof.values():
        for part in re.split(r"[\s\-]", str(v)):
            if len(part) >= 2:
                print(f"::add-mask::{part}")
    return prof


def _derive(prof: dict) -> dict:
    p = dict(prof)
    p.setdefault("name", f'{prof.get("sei","")} {prof.get("mei","")}'.strip())
    p.setdefault("name_kana", f'{prof.get("sei_kana","")} {prof.get("mei_kana","")}'.strip())
    p["email2"] = prof.get("email", "")
    z = re.sub(r"\D", "", prof.get("zip", ""))
    p["zip"], p["zip1"], p["zip2"] = z, z[:3], z[3:]
    t = re.sub(r"\D", "", prof.get("tel", ""))
    p["tel_digits"] = t
    if len(t) == 11:
        p["tel1"], p["tel2"], p["tel3"] = t[:3], t[3:7], t[7:]
    else:
        p["tel1"], p["tel2"], p["tel3"] = t[:2], t[2:6], t[6:]
    b = prof.get("birth", "")  # YYYY-MM-DD
    if re.match(r"\d{4}-\d{2}-\d{2}", b):
        p["birth_y"], p["birth_m"], p["birth_d"] = b[:4], str(int(b[5:7])), str(int(b[8:10]))
    return p


def _describe(page: Page, el: Locator) -> str:
    """name/id/placeholder/ラベル/同じ行の見出し をまとめて判定用テキストにする。"""
    return el.evaluate(
        """e => {
          const bits = [e.name, e.id, e.placeholder, e.getAttribute('aria-label'), e.title];
          if (e.id) { const l = document.querySelector(`label[for="${CSS.escape(e.id)}"]`); if (l) bits.push(l.innerText); }
          const lab = e.closest('label'); if (lab) bits.push(lab.innerText);
          const row = e.closest('tr, dl, li, .form-group, .row, fieldset, p, div');
          if (row) { const h = row.querySelector('th, dt, legend, .label, label'); if (h) bits.push(h.innerText); }
          if (row && !bits.join('').trim()) bits.push(row.innerText.slice(0, 40));
          return bits.filter(Boolean).join(' | ').slice(0, 200);
        }"""
    )


def _is_required(el: Locator, desc: str) -> bool:
    try:
        req = el.evaluate("e => e.required || e.getAttribute('aria-required') === 'true'")
    except Exception:
        req = False
    return bool(req) or "必須" in desc or "*" in desc


def _classify(desc: str) -> str | None:
    for key, rx in FIELD_RULES:
        if re.search(rx, desc, re.I):
            return key
    return None


def _fill_text(el: Locator, key: str, p: dict, seen: dict) -> bool:
    maxlen = el.evaluate("e => e.maxLength")
    v = None
    if key == "zip":
        v = p["zip1"] if maxlen == 3 else p["zip2"] if maxlen == 4 else (p.get("zip_hyphen") or p["zip"])
    elif key == "tel":
        n = seen.get("tel", 0)
        if 0 < maxlen <= 4:
            v = [p["tel1"], p["tel2"], p["tel3"]][min(n, 2)]
        else:
            v = p.get("tel_hyphen") or p["tel_digits"]
        seen["tel"] = n + 1
    elif key == "address1" and "pref_in_address" not in seen and not seen.get("has_pref"):
        v = f'{p.get("pref","")}{p.get("city","")}{p.get("address1","")}'
        seen["pref_in_address"] = True
    elif key == "address1" and not seen.get("has_city"):
        v = f'{p.get("city","")}{p.get("address1","")}'
    else:
        v = p.get(key)
    if not v:
        return False
    el.fill(str(v))
    return True


def _select(el: Locator, key: str, p: dict) -> bool:
    opts = el.evaluate("e => [...e.options].map(o => [o.value, o.text.trim()])")
    if key.startswith("birth"):
        # 生年月日のプルダウンは選択肢の数で 年/月/日 を見分ける（ラベルが共通のことが多い）
        nums = [int(d) for o in opts if (d := re.sub(r"\D", "", o[1]))]
        if any(x >= 1900 for x in nums):
            key = "birth_y"
        else:
            key = "birth_m" if len(nums) <= 12 else "birth_d"
    want = {
        "pref": p.get("pref", ""),
        "birth_y": p.get("birth_y", ""), "birth_m": p.get("birth_m", ""), "birth_d": p.get("birth_d", ""),
        "gender": p.get("gender", ""), "age": p.get("age_band", ""),
    }.get(key, "")
    if not want:
        return False
    for val, txt in opts:
        if want and (txt == want or val == want or txt.startswith(want) or re.sub(r"\D", "", txt) == want):
            el.select_option(value=val)
            return True
    if key == "age":
        for val, txt in opts:
            if want[:2] in txt:
                el.select_option(value=val)
                return True
    return False


def _first_real_option(el: Locator) -> bool:
    opts = el.evaluate("e => [...e.options].map(o => [o.value, o.text.trim(), o.disabled])")
    for val, txt, dis in opts:
        if val and not dis and not re.search(r"選択|----|未選択", txt):
            el.select_option(value=val)
            return True
    return False


def _find_form_page(page: Page) -> Page:
    """フォームが無いページなら「応募する」系のリンクを最大2回たどる。"""
    for _ in range(2):
        if page.locator("form input:visible, form select:visible, form textarea:visible").count() >= 2:
            return page
        link = page.get_by_role("link", name=ENTRY_LINK_RX).first
        btn = page.get_by_role("button", name=ENTRY_LINK_RX).first
        target = link if link.count() else btn if btn.count() else None
        if target is None:
            return page
        try:
            with page.context.expect_page(timeout=4000) as newp:
                target.click()
            page = newp.value
        except PWTimeout:
            pass
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(1500)
    return page


def _blocker(page: Page) -> str | None:
    html = page.content()
    if CAPTCHA_RX.search(html) or page.locator("iframe[src*=captcha], iframe[src*=turnstile]").count():
        return "skip_captcha"
    if page.locator("input[type=password]:visible").count():
        return "skip_login"
    if page.locator("input[type=file]:visible").count():
        return "skip_file"
    return None


def fill_form(page: Page, prof: dict, answer_unknown_choices: bool) -> tuple[str, str]:
    p = _derive(prof)
    seen: dict = {}
    filled, unknown_req = [], []

    fields = page.locator("input:visible, select:visible, textarea:visible")
    # 都道府県/市区町村の欄があるかを先に見ておく（住所の組み立て方が変わる）
    for i in range(fields.count()):
        d = _describe(page, fields.nth(i))
        k = _classify(d)
        if k == "pref":
            seen["has_pref"] = True
        if k == "city":
            seen["has_city"] = True

    radio_groups_done: set[str] = set()
    for i in range(fields.count()):
        el = fields.nth(i)
        tag = el.evaluate("e => e.tagName.toLowerCase()")
        typ = (el.get_attribute("type") or "text").lower()
        if typ in ("hidden", "submit", "button", "image", "reset", "search"):
            continue
        desc = _describe(page, el)
        key = _classify(desc)
        req = _is_required(el, desc)

        if typ == "checkbox":
            if key == "agree" or (req and not key):
                if not el.is_checked():
                    el.check(force=True)
                filled.append("agree" if key == "agree" else "checkbox")
            continue

        if typ == "radio":
            name = el.get_attribute("name") or desc
            if name in radio_groups_done:
                continue
            group = page.locator(f'input[type=radio][name="{name}"]')
            done = False
            if key == "gender" and p.get("gender"):
                for j in range(group.count()):
                    if p["gender"][:1] in _describe(page, group.nth(j)) + (group.nth(j).get_attribute("value") or ""):
                        group.nth(j).check(force=True)
                        done = True
                        break
            if not done and (req or key) and answer_unknown_choices:
                group.first.check(force=True)
                done = True
            if done:
                radio_groups_done.add(name)
                filled.append(key or "radio")
            elif req:
                unknown_req.append(desc[:30])
            continue

        if tag == "select":
            ok = _select(el, key, p) if key else False
            if not ok and (req or key) and answer_unknown_choices:
                ok = _first_real_option(el)
            if ok:
                filled.append(key or "select")
            elif req:
                unknown_req.append(desc[:30])
            continue

        # text / email / tel / number / textarea
        if key and key not in ("agree", "gender"):
            if _fill_text(el, key, p, seen):
                filled.append(key)
                continue
        if req:
            unknown_req.append(desc[:30])

    if unknown_req:
        return "skip_freetext", f"答えられへん必須欄: {', '.join(unknown_req[:3])}"
    if not filled:
        return "no_form", "入力できる欄が無い"
    return "filled", f"入力: {', '.join(dict.fromkeys(filled))}"


def _click(page: Page, rx: re.Pattern) -> bool:
    for role in ("button",):
        b = page.get_by_role(role, name=rx)
        if b.count():
            b.last.click()
            return True
    inp = page.locator("input[type=submit], input[type=image], button[type=submit]")
    for i in range(inp.count()):
        v = (inp.nth(i).get_attribute("value") or inp.nth(i).get_attribute("alt") or "")
        if rx.search(v) or i == inp.count() - 1:
            inp.nth(i).click()
            return True
    return False


def enter_one(page: Page, url: str, prof: dict, submit: bool, answer_unknown_choices: bool,
              shot_path: Path) -> Result:
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        page = _find_form_page(page)
        b = _blocker(page)
        if b:
            return Result(b, page.url)
        status, note = fill_form(page, prof, answer_unknown_choices)
        if status != "filled":
            return Result(status, note)
        page.screenshot(path=str(shot_path), full_page=True)
        if not submit:
            return Result("filled", note + "（送信OFF）", str(shot_path))

        # 送信 → 確認画面 → 送信 … 最大3段
        for step in range(3):
            if not _click(page, NEXT_BTN_RX if step == 0 else FINAL_BTN_RX):
                break
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except PWTimeout:
                pass
            page.wait_for_timeout(1500)
            body = page.inner_text("body")
            if SUCCESS_RX.search(body):
                page.screenshot(path=str(shot_path), full_page=True)
                return Result("success", note, str(shot_path))
            if ERROR_RX.search(body):
                page.screenshot(path=str(shot_path), full_page=True)
                return Result("error", "入力エラーで止まった", str(shot_path))
        page.screenshot(path=str(shot_path), full_page=True)
        return Result("unknown", "送信はしたが完了画面を確認できず", str(shot_path))
    except Exception as e:  # noqa: BLE001
        return Result("error", f"{type(e).__name__}: {str(e)[:120]}")


def run_batch(items: list[dict], prof: dict, cfg: dict, out_dir: Path,
              chrome_path: str | None = None) -> list[tuple[dict, Result]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with sync_playwright() as pw:
        kw = {"args": ["--no-sandbox"]}
        if chrome_path:
            kw["executable_path"] = chrome_path
        browser = pw.chromium.launch(**kw)
        ctx = browser.new_context(locale="ja-JP", viewport={"width": 1280, "height": 900})
        for it in items:
            page = ctx.new_page()
            shot = out_dir / f'{it["id"].replace(":", "_")}.png'
            r = enter_one(page, it["entry_url"], prof, cfg["submit"], cfg["answer_unknown_choices"], shot)
            print(f'[autoentry] {it["id"]} → {r.status} {r.note}')
            results.append((it, r))
            page.close()
        browser.close()
    return results
