"""ダミーフォームを使った自動応募の結合テスト（Chrome が無い環境ではスキップ）。"""
import functools
import http.server
import json
import os
import shutil
import threading
from pathlib import Path

import pytest

from kensho.autoentry import run_batch

FORMS = Path(__file__).parent / "forms"
CHROME = os.environ.get("CHROME_PATH") or shutil.which("google-chrome")
PROFILE = {"sei": "山田", "mei": "太郎", "sei_kana": "ヤマダ", "mei_kana": "タロウ",
           "zip": "577-0001", "pref": "大阪府", "city": "東大阪市", "address1": "テスト町1-2-3",
           "address2": "テストマンション101", "tel": "090-1234-5678", "email": "test@example.com",
           "birth": "1995-01-04", "gender": "男性"}

pytestmark = pytest.mark.skipif(not CHROME, reason="Chrome なし")


@pytest.fixture(scope="module")
def server():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(FORMS))
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


def run(server, page, tmp_path, submit=True):
    items = [{"id": f"t:{page}", "entry_url": f"{server}/{page}"}]
    cfg = {"submit": submit, "answer_unknown_choices": True}
    return run_batch(items, PROFILE, cfg, tmp_path, CHROME)[0][1]


def test_full_flow_from_landing(server, tmp_path):
    r = run(server, "landing.html", tmp_path)
    assert r.status == "success", r.note


def test_dry_run_stops_before_submit(server, tmp_path):
    r = run(server, "form.html", tmp_path, submit=False)
    assert r.status == "filled"
    assert Path(r.screenshot).exists()


def test_captcha_skipped(server, tmp_path):
    assert run(server, "captcha.html", tmp_path).status == "skip_captcha"


def test_freetext_skipped(server, tmp_path):
    assert run(server, "freetext.html", tmp_path).status == "skip_freetext"


def test_values_entered(server, tmp_path):
    """確認画面に出た値で、各欄に正しく入ったかを見る。"""
    from playwright.sync_api import sync_playwright
    from kensho.autoentry import fill_form, _click, NEXT_BTN_RX
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        pg = b.new_page()
        pg.goto(f"{server}/form.html")
        status, _ = fill_form(pg, PROFILE, True)
        assert status == "filled"
        _click(pg, NEXT_BTN_RX)
        pg.wait_for_url("**/confirm.html")
        d = json.loads(pg.inner_text("#d"))
        b.close()
    assert d["last_name"] == "山田" and d["first_name"] == "太郎"
    assert d["last_kana"] == "ヤマダ" and d["first_kana"] == "タロウ"
    assert d["zip1"] == "577" and d["zip2"] == "0001"
    assert d["pref"] == "27" and d["city"] == "東大阪市" and d["addr"] == "テスト町1-2-3"
    assert d["building"] == "テストマンション101"
    assert d["email"] == d["email_confirm"] == "test@example.com"
    assert (d["by"], d["bm"], d["bd"]) == ("1995", "1", "4")
    assert d["sex"] == "m" and d["agree"] == "on"
    assert "news" not in d   # メルマガは勝手にチェックせえへん
