import time

import pytest
from fastapi.testclient import TestClient

from api.demo import create_demo
from orderslate.catalog import DATA, load_catalog
from orderslate.llm import LLMClient, LLMError
from orderslate.models import ExtractedOrder
from orderslate.public_llm import GuardedLLM, Window

SECRET = "AIza-not-a-real-key"


class FakeModel(LLMClient):
    """Answers like the offline rules but counts as the real model; can be told to fail."""

    def __init__(self, fail_after: int | None = None):
        super().__init__("offline")
        self.model, self.n, self.fail_after = "gemini-test", 0, fail_after

    def structured(self, *a, **k):
        self.n += 1
        if self.fail_after is not None and self.n > self.fail_after:
            raise LLMError(f"gemini call failed: 429 RESOURCE_EXHAUSTED key={SECRET}")
        return super().structured(*a, **k)


@pytest.fixture(autouse=True)
def no_host_settings(monkeypatch):
    monkeypatch.setattr("orderslate.public_llm.RETRY_WAIT_S", 0.0)
    for k in ("GEMINI_API_KEY", "VERCEL", "DEMO_DAILY_CALLS"):
        monkeypatch.delenv(k, raising=False)


def order(c, text="2 peti maggi", **headers):
    return c.post("/demo/order", json={"text": text}, headers=headers)


def test_without_a_key_rules_answer_and_say_so():
    r = order(TestClient(create_demo())).json()
    assert r["engine"] == "rules" and r["note"]
    assert [(x["sku"], x["qty"]) for x in r["lines"]] == [("MAGGI-70", 2)]


def test_model_failure_falls_back_without_leaking_the_error():
    for ok_calls in (0, 1):  # fails while reading, or later while matching
        m = FakeModel(fail_after=ok_calls)
        c = TestClient(create_demo([m]))
        r = order(c)
        assert r.json()["engine"] == "rules" and r.json()["lines"][0]["sku"] == "MAGGI-70"
        assert SECRET not in r.text and "429" not in r.text
        order(c)
        n = m.n
        assert order(c).json()["engine"] == "rules" and m.n == n  # breaker: after two failures, not called again


def test_backup_model_takes_over_and_is_named(caplog):
    for ok_calls in (0, 1):
        backup = FakeModel()
        backup.model = "gemini-backup"
        r = order(TestClient(create_demo([FakeModel(fail_after=ok_calls), backup]))).json()
        assert r["engine"] == "gemini" and backup.n == 2 - ok_calls
        assert r["model"] == ("gemini-backup" if ok_calls == 0 else "gemini-test and gemini-backup")
    assert "model=gemini-test status=429" in caplog.text and SECRET not in caplog.text


def test_slow_model_is_overtaken_by_the_backup():
    class Slow(FakeModel):
        def structured(self, *a, **k):
            time.sleep(1.5)
            return super().structured(*a, **k)

    slow, fast = Slow(), FakeModel()
    llm = GuardedLLM([slow, fast], hedge_s=0.05)
    t = time.monotonic()
    llm.structured("extract_order", "", "", ExtractedOrder, hints={"text": "2 peti maggi"})
    assert time.monotonic() - t < 1 and fast.n == 1


def test_unexpected_sdk_errors_do_not_crash_the_page():
    class Broken(FakeModel):
        def structured(self, *a, **k):
            raise RuntimeError("503 UNAVAILABLE raw SDK error")

    r = order(TestClient(create_demo([Broken()])))
    assert r.status_code == 200 and r.json()["engine"] == "rules" and "SDK" not in r.text


def test_daily_allowance_stops_model_calls():
    m = FakeModel()
    c = TestClient(create_demo([m], daily_calls=3))
    engines = [order(c, **{"x-real-ip": str(i)}).json()["engine"] for i in range(4)]
    assert engines == ["gemini", "rules", "rules", "rules"] and m.n == 3


def test_one_visitor_cannot_use_everyones_share():
    c = TestClient(create_demo([FakeModel()], ai_per_visitor=1, requests_per_visitor=3))
    got = [order(c, **{"x-real-ip": "1.1.1.1"}) for _ in range(4)]
    assert [g.status_code for g in got] == [200, 200, 200, 429]
    assert [g.json()["engine"] for g in got[:3]] == ["gemini", "rules", "rules"]
    assert order(c, **{"x-real-ip": "2.2.2.2"}).json()["engine"] == "gemini"


def test_free_key_is_not_used_where_terms_forbid_it(monkeypatch):
    m = FakeModel()
    c = TestClient(create_demo([m]))
    assert order(c, **{"x-vercel-ip-country": "DE"}).json()["engine"] == "rules"
    assert order(c, **{"x-vercel-ip-country": "IN"}).json()["engine"] == "gemini"
    monkeypatch.setenv("VERCEL", "1")
    assert order(c).json()["engine"] == "rules"  # country unknown on the public host


def test_demo_catalogue_extends_the_measured_one():
    measured, demo = load_catalog(), load_catalog(str(DATA / "demo_catalog.csv"))
    assert demo[:len(measured)] == measured and len({i.sku for i in demo}) == len(demo) > 140


def test_question_then_answer_and_validation():
    c = TestClient(create_demo())
    r = order(c, "500 peti tata salt, parle g 4 peti").json()
    assert r["confirm_qty"][0]["sku"] == "TSALT-1" and len(r["questions"][0]["options"]) == 3
    assert (r["questions"][0]["qty"], r["questions"][0]["unit"]) == (4, "case")  # not asked twice
    line = {"sku": "TSALT-1", "qty": 500, "unit": "case"}
    add = [{"sku": "PRLG-250", "qty": 4, "unit": "case"}]
    done = c.post("/demo/answer", json={"lines": [line], "confirm_qty": ["TSALT-1"], "keep_large": False,
                                        "add_lines": add}).json()
    assert [(x["sku"], x["qty"]) for x in done["lines"]] == [("PRLG-250", 4)] and "PRLG-250,4," in done["csv"]
    assert c.post("/demo/answer", json={"lines": [{**line, "sku": "=cmd()"}]}).status_code == 422
    assert c.post("/demo/answer", json={"lines": [{**line, "qty": -1}]}).status_code == 422
    assert order(c, "x" * 301).status_code == 422


def test_page_hides_key_and_api_docs(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    c = TestClient(create_demo())
    page = c.get("/")
    assert page.status_code == 200 and SECRET not in page.text and "simulated" in page.text
    assert "script-src 'nonce-" in page.headers["content-security-policy"]
    assert c.get("/docs").status_code == c.get("/openapi.json").status_code == 404


def test_window_expires():
    w = Window(1, 10)
    assert w.take("a", 0) and not w.take("a", 9) and w.take("a", 10)
