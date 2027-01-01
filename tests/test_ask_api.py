"""6.5: POST /ask. Free questions are capped per visitor and per day (INV-18); after that the
visitor's own key pays, and that key is never stored, logged or sent back (ADR-015)."""

from __future__ import annotations

import hashlib
import logging
from datetime import date
from types import SimpleNamespace

import duckdb
import pytest
from fastapi.testclient import TestClient

from kaizen.agent import LLMError, ScriptedLLM, ask
from kaizen.api import create_app
from kaizen.api._budget import Budget
from kaizen.spec import invariant_params

KEY = "sk-test_" + "a" * 40
UID = hashlib.sha256(b"user-1").hexdigest()


class FakeAgent:
    def __init__(self, cost=0.005, error=None):
        self.cost, self.error, self.calls = cost, error, []

    def __call__(self, question, gold_dir, **kwargs):
        self.calls.append({"question": question, **kwargs})
        if self.error:
            raise self.error
        return SimpleNamespace(answer="Great battery [r:0123456789ab]. 4.46 stars.", blocked=False, cost_usd=self.cost,
                               receipts=[{"metric": "bayesian_rating", "as_of": "2022-12-31"},
                                         {"tool": "search_reviews"}, {"tool": "search_reviews"}])


@pytest.fixture
def gold(tmp_path):
    path = tmp_path / "gold"
    path.mkdir()
    duckdb.sql(f"COPY (SELECT 'P1' AS product_id, false AS is_flagged) TO '{path}/dim_product.parquet' (FORMAT parquet)")
    duckdb.sql(f"COPY (SELECT '{UID}' AS user_id, 'P1' AS product_id, DATE '2023-01-01' AS as_of) "
               f"TO '{path}/fact_recommendation.parquet' (FORMAT parquet)")
    return path


@pytest.fixture
def make(gold, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-owner")

    def _make(agent):
        app = create_app(gold, ask_fn=agent, budget_path=tmp_path / "logs" / "budget.sqlite")
        return lambda: TestClient(app)                     # each client has its own cookies = a new visitor
    return _make


def _ask(client, **kwargs):
    return client.post("/ask", json={"question": "Which laptop is best?"}, **kwargs)


def test_owner_approved_caps():
    p = invariant_params("INV-18")
    assert (p["free_usd_per_visitor"], p["free_usd_per_day"]) == (0.10, 0.40)


def test_answer_has_sources_and_readable_citations(make):
    body = _ask(make(FakeAgent())()).json()
    assert body["answer"] == "Great battery [review 1]. 4.46 stars."
    assert body["sources"] == ["bayesian_rating, as of 2022-12-31", "search_reviews"]
    assert body["blocked"] is False and body["free_used"] == pytest.approx(0.05)


def test_visitor_allowance_runs_out_then_their_own_key_works(make):
    agent = FakeAgent(cost=0.03)
    client = make(agent)()
    codes = [_ask(client).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 402, 402]              # 0.09 spent: another question could pass $0.10
    assert len(agent.calls) == 3                           # refused questions never reach the model
    own = _ask(client, headers={"X-Visitor-Key": KEY})
    assert own.status_code == 200 and agent.calls[-1]["api_key"] == KEY


def test_daily_cap_covers_all_visitors_together(make):
    agent = FakeAgent(cost=0.10)
    new_visitor = make(agent)
    codes = [_ask(new_visitor()).status_code for _ in range(6)]
    assert codes == [200, 200, 200, 200, 402, 402]         # 4 x $0.10 = $0.40


def test_own_key_never_uses_the_free_allowance(make):
    client = make(FakeAgent(cost=5.0))()
    assert _ask(client, headers={"X-Visitor-Key": KEY}).json()["free_used"] == 0
    assert client.get("/ask/allowance").json() == {"free_available": True, "free_used": 0}


def test_failed_free_question_still_counts_because_it_may_have_cost_money(make):
    client = make(FakeAgent(error=LLMError("openai failed", status=500)))()
    assert _ask(client).status_code == 502
    assert client.get("/ask/allowance").json()["free_used"] > 0


def test_without_an_owner_key_visitors_need_their_own(make, monkeypatch):
    client = make(FakeAgent())()
    monkeypatch.delenv("OPENAI_API_KEY")
    assert client.get("/ask/allowance").json()["free_available"] is False
    assert _ask(client).status_code == 402
    assert _ask(client, headers={"X-Visitor-Key": KEY}).status_code == 200


def test_visitor_key_is_never_stored_logged_or_returned(make, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    ok = _ask(make(FakeAgent())(), headers={"X-Visitor-Key": KEY})
    refused = _ask(make(FakeAgent(error=LLMError("x", status=401)))(), headers={"X-Visitor-Key": KEY})
    malformed = _ask(make(FakeAgent())(), headers={"X-Visitor-Key": "hunter2 secret"})
    assert (ok.status_code, refused.status_code, malformed.status_code) == (200, 400, 400)
    assert KEY not in ok.text + refused.text + str(ok.headers) and "hunter2" not in malformed.text
    assert KEY not in caplog.text
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


def test_questions_are_not_stored(make, tmp_path):
    _ask(make(FakeAgent())())
    assert all(b"Which laptop" not in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())


def test_identity_comes_from_the_alias_never_a_raw_id(make):
    agent = FakeAgent()
    client = make(agent)()
    assert client.post("/ask", json={"question": "What should I buy?", "user": "shopper-1"}).status_code == 200
    assert agent.calls[0]["user_id"] == UID
    assert client.post("/ask", json={"question": "What should I buy?", "user": UID}).status_code == 422
    assert client.post("/ask", json={"question": "What should I buy?", "user": "shopper-99"}).status_code == 404


def test_question_length_is_limited_and_bad_requests_are_free(make):
    client = make(FakeAgent())()
    assert client.post("/ask", json={"question": "x" * 501}).status_code == 422
    assert client.post("/ask", json={"question": "  "}).status_code == 422
    assert client.get("/ask/allowance").json()["free_used"] == 0


def test_asking_never_changes_gold(make, gold):
    before = {f.name: f.read_bytes() for f in gold.iterdir()}
    _ask(make(FakeAgent())())
    assert {f.name: f.read_bytes() for f in gold.iterdir()} == before          # INV-07


# --- the ledger itself ---

def test_parallel_questions_cannot_pass_the_cap_together(tmp_path):
    budget = Budget(tmp_path / "b.sqlite")
    reserved = [budget.reserve("v1", date(2027, 1, 1)) for _ in range(8)]      # none has finished yet
    assert sum(r is not None for r in reserved) == 5                           # 5 x $0.02 = $0.10


def test_daily_cap_resets_but_the_visitor_cap_does_not(tmp_path):
    budget = Budget(tmp_path / "b.sqlite")
    for v in ("a", "b", "c", "d"):
        budget.settle(budget.reserve(v, date(2027, 1, 1)), 0.10)
    assert budget.reserve("new", date(2027, 1, 1)) is None                     # $0.40 used today
    assert budget.reserve("new", date(2027, 1, 2)) is not None
    assert budget.reserve("a", date(2027, 1, 2)) is None


def test_spend_survives_a_restart(tmp_path):
    first = Budget(tmp_path / "b.sqlite")
    first.settle(first.reserve("v", date(2027, 1, 1)), 0.10)
    assert Budget(tmp_path / "b.sqlite").reserve("v", date(2027, 1, 1)) is None


def test_agent_passes_the_key_to_both_models(monkeypatch, gold):
    import kaizen.agent as agent

    seen = []
    monkeypatch.setattr(agent, "make_llm", lambda provider, model, api_key=None: seen.append(api_key) or ScriptedLLM([]))
    ask("Best laptop?", gold, api_key=KEY, retriever=object())
    assert seen == [KEY, KEY]
