"""6.7: the made-up demo shows every label through the real rules, API and auditor."""

import json

from fastapi.testclient import TestClient

from kaizen.demo import create_demo_site, export_demo


def test_demo_shows_every_label_and_a_grounded_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "restored-after-the-test")
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("ok")
    site = TestClient(create_demo_site(tmp_path / "gold", web))
    picks = site.get("/api/recommendations/shopper-1").json()["picks"]
    assert [p["decision"] for p in picks] == ["Strong Buy", "Buy", "Wait", "Wait", "Skip"]
    assert all("(demo)" in p["product_name"] for p in picks)                     # nobody mistakes it for real data
    assert site.get("/api/products/D6").json()["decision_reason"] == "Suspicious listing"
    for question in ("What should I buy?", "Which laptops have the best ratings?", "Which headphones are more popular?"):
        body = site.post("/api/ask", json={"question": question, "user": "shopper-1"}).json()
        assert "laptops" not in question or "Laptop" in body["answer"] and "Lamp" not in body["answer"]
        assert body["answer"].startswith("[Demo answer]") and not body["blocked"] and body["sources"]


def test_export_saves_every_page_and_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "restored-after-the-test")
    export_demo(tmp_path)
    users = [u["id"] for u in json.loads((tmp_path / "demo-users.json").read_text())["users"]]
    answers = json.loads((tmp_path / "ask.json").read_text())
    assert list(answers) == users and all(len(a) == 3 for a in answers.values())
    for user in users:
        for pick in json.loads((tmp_path / f"recommendations/{user}.json").read_text())["picks"]:
            assert "(demo)" in json.loads((tmp_path / f"products/{pick['product_id']}.json").read_text())["product_name"]
