"""Phase 4.2: read-only tools for the agent, exposed as an MCP server.

Promises: typed and validated inputs, structured errors the agent can act on (ask, don't
guess), bounded outputs, every result carries a receipt, nothing can write, and the MCP
server advertises every tool as read-only.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp import Client

from kaizen import tools
from kaizen.mcp_server import build_server
from kaizen.pipeline import LakePaths


@pytest.fixture
def gold(built_lake):
    return LakePaths(built_lake).gold


def test_query_metric_returns_rows_and_a_receipt(gold):
    out = tools.query_metric(gold, {"metric": "bayesian_rating", "top_n": 3, "as_of": "2022-06-30"})
    assert out["ok"] and 0 < len(out["rows"]) <= 3
    assert out["receipt"]["tool"] == "query_metric" and out["receipt"]["digest"]


@pytest.mark.parametrize(
    ("request_", "kind"),
    [
        ({"metric": "nope"}, "invalid_request"),
        ({"metric": "momentum", "filters": {"category": "Cameras"}}, "invalid_request"),
        ({"metric": "momentum", "top_n": 999}, "invalid_request"),
        ({"metric": "momentum", "sql": "DROP TABLE x"}, "invalid_request"),     # no free SQL field exists
        ({"metric": "price_changes"}, "coming_soon"),
    ],
)
def test_errors_are_structured_so_the_agent_can_ask(gold, request_, kind):
    out = tools.query_metric(gold, request_)
    assert out["ok"] is False and out["error"]["kind"] == kind
    assert out["error"]["message"]


def test_find_products_is_bounded_and_treats_wildcards_literally(gold):
    out = tools.find_products(gold, {"query": "Laptop", "limit": 2})
    assert out["ok"] and 0 < len(out["rows"]) <= 2
    assert all("laptop" in r["product_name"].lower() for r in out["rows"])
    assert tools.find_products(gold, {"query": "%%"})["rows"] == []           # '%' is literal, not "match all"
    evil = tools.find_products(gold, {"query": "x' OR 1=1 --"})
    assert evil["ok"] and evil["rows"] == []


def test_find_products_never_exposes_user_data(gold):
    out = tools.find_products(gold, {"query": "Kaizen", "limit": 25})
    assert len(out["rows"]) >= 10, "vacuous: no rows checked"
    for row in out["rows"]:
        assert "user_id" not in row and "review_id" not in row


def test_anomaly_status_explains_flags(gold):
    flagged = tools.anomaly_status(gold, {"product_id": "AUDIO1"})               # planted review burst
    assert flagged["ok"] and flagged["product"]["is_flagged"]
    assert "review_burst" in {f["reason"] for f in flagged["flags"]}
    clean = tools.anomaly_status(gold, {"product_id": "AUDIO0"})
    assert clean["ok"] and not clean["product"]["is_flagged"] and clean["flags"] == []
    missing = tools.anomaly_status(gold, {"product_id": "NOPE123"})
    assert missing["ok"] is False and missing["error"]["kind"] == "not_found"
    bad = tools.anomaly_status(gold, {"product_id": "x'; DROP"})
    assert bad["ok"] is False and bad["error"]["kind"] == "invalid_request"


def _mcp(gold, coro):
    async def run():
        async with Client(build_server(gold)) as client:
            return await coro(client)
    return asyncio.run(run())


def test_mcp_server_lists_every_tool_as_read_only(gold):
    listed = _mcp(gold, lambda c: c.list_tools())
    names = {t.name for t in listed.tools}
    assert names == {"list_metrics", "query_metric", "find_products", "anomaly_status", "recommend", "search_reviews"}
    for tool in listed.tools:
        assert tool.annotations.read_only_hint is True and tool.annotations.destructive_hint is False


def test_mcp_call_returns_the_same_answer_as_the_function(gold):
    args = {"metric": "avg_rating", "top_n": 2, "as_of": "2022-06-30"}
    result = _mcp(gold, lambda c: c.call_tool("query_metric", args))
    payload = result.structured_content if result.structured_content else json.loads(result.content[0].text)
    payload = payload.get("result", payload)
    direct = tools.query_metric(gold, args)
    assert payload["receipt"]["digest"] == direct["receipt"]["digest"]
