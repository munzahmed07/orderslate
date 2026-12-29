from fastapi.testclient import TestClient

from api.main import create_app
from orderslate.models import OrderDraft
from orderslate.store import OrderStore


def test_duplicate_guard_window(tmp_path):
    st = OrderStore(tmp_path / "o.db")
    oid = st.create(OrderDraft(customer_id="K1", text="Maggi 2 peti"), "confirmed", now=1000)
    assert st.find_recent_duplicate("K1", "  maggi 2 PETI ", now=1300) == oid
    assert st.find_recent_duplicate("K1", "maggi 2 peti", now=1000 + 601) is None
    assert st.find_recent_duplicate("K2", "maggi 2 peti", now=1300) is None


def client(tmp_path, slate):
    return TestClient(create_app(slate=slate, data_dir=str(tmp_path)))


def test_clear_order_is_confirmed_and_exports_csv(tmp_path, slate):
    c = client(tmp_path, slate)
    r = c.post("/messages", json={"customer_id": "K002", "text": "3 case maggi, 1 case yippee"}).json()
    assert r["status"] == "confirmed"
    csv = c.get(f"/orders/{r['order_id']}/portalpilot.csv", params={"delivery_date": "2027-01-11"}).text
    assert csv.splitlines()[0] == "source_id,sku,qty,delivery_date,remarks"
    assert len(csv.splitlines()) == 3 and "MAGGI-70,3,2027-01-11" in csv


def test_resend_is_ignored(tmp_path, slate):
    c = client(tmp_path, slate)
    body = {"customer_id": "K002", "text": "3 case maggi"}
    first = c.post("/messages", json=body).json()
    second = c.post("/messages", json=body).json()
    assert second == {**second, "status": "duplicate_ignored", "order_id": first["order_id"]}


def test_clarification_round_trip(tmp_path, slate):
    c = client(tmp_path, slate)
    r = c.post("/messages", json={"customer_id": "K001", "text": "parle g 2 peti"}).json()
    assert r["status"] == "needs_clarification" and "Parle" in r["question"]
    oid = r["order_id"]
    assert c.get(f"/orders/{oid}/portalpilot.csv").status_code == 409
    done = c.post(f"/orders/{oid}/answer",
                  json={"add_lines": [{"sku": "PRLG-250", "qty": 2, "unit": "case"}]}).json()
    assert done["status"] == "confirmed"
    o = c.get(f"/orders/{oid}").json()
    assert [(x["sku"], x["qty"]) for x in o["lines"]] == [("PRLG-250", 2)]
    assert c.post(f"/orders/{oid}/answer", json={}).status_code == 409


def test_answers_are_validated(tmp_path, slate):
    c = client(tmp_path, slate)
    oid = c.post("/messages", json={"customer_id": "K001", "text": "parle g 2 peti"}).json()["order_id"]
    out = c.post(f"/orders/{oid}/answer", json={"add_lines": [{"sku": "NOT-A-SKU", "qty": 5},
                                                             {"sku": "PRLG-100", "qty": -3}]}).json()
    assert out["status"] == "cancelled"


def test_large_quantity_declined_drops_line(tmp_path, slate):
    c = client(tmp_path, slate)
    r = c.post("/messages", json={"customer_id": "K003", "text": "500 peti tata salt, 2 peti maggi"}).json()
    assert r["status"] == "needs_clarification" and r["confirm_qty"] == ["TSALT-1"]
    c.post(f"/orders/{r['order_id']}/answer", json={"confirm_qty": False})
    o = c.get(f"/orders/{r['order_id']}").json()
    assert [x["sku"] for x in o["lines"]] == ["MAGGI-70"]


def test_chat_page_escapes_html(tmp_path, slate):
    c = client(tmp_path, slate)
    c.post("/chat", data={"customer_id": "K008", "text": "<script>alert(1)</script> lux 1 peti"})
    page = c.get("/").text
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_bad_customer_id_rejected(tmp_path, slate):
    c = client(tmp_path, slate)
    assert c.post("/messages", json={"customer_id": "K 1;drop", "text": "x"}).status_code == 422
