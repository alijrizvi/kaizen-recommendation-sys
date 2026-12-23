"""Kaizen's read-only MCP server: the agent's tools (Phase 4.2).

Run:  KAIZEN_GOLD=data/03_processed uv run kaizen-mcp      (stdio transport)
Any MCP client (our agent, Claude, Cursor) can connect. Every tool is annotated
read-only, non-destructive and idempotent; the data layer enforces it (read-only views).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from kaizen import tools

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = (
    "Kaizen tools are read-only. Numbers must come from query_metric (governed definitions); "
    "call list_metrics first to see the menu. If a tool returns ok=false, ask the user to clarify "
    "instead of guessing. 'coming_soon' means the data doesn't exist yet: say so, never estimate."
)


def build_server(gold_dir: Path, retriever=None) -> MCPServer:
    server = MCPServer(name="kaizen", instructions=INSTRUCTIONS, version="0.1")
    if retriever is None:
        from kaizen.rag import default_retriever

        retriever = default_retriever(Path(gold_dir))         # models load on first search only

    @server.tool(annotations=READ_ONLY)
    def list_metrics() -> dict[str, Any]:
        """List governed metrics (name, description, unit, synonyms, status) and allowed filters."""
        return tools.list_metrics()

    @server.tool(annotations=READ_ONLY)
    def query_metric(
        metric: str,
        filters: dict[str, str | float | int] | None = None,
        top_n: int = 10,
        order: Literal["asc", "desc"] = "desc",
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Compute a governed metric (top_n rows, 1-50) with a receipt. Filters: see list_metrics."""
        payload = {"metric": metric, "filters": filters or {}, "top_n": top_n, "order": order}
        if as_of:
            payload["as_of"] = as_of
        return tools.query_metric(gold_dir, payload)

    @server.tool(annotations=READ_ONLY)
    def find_products(query: str, category: str | None = None, limit: int = 10) -> dict[str, Any]:
        """Find products by name (2-100 characters); returns ids to use with other tools."""
        payload = {"query": query, "limit": limit} | ({"category": category} if category else {})
        return tools.find_products(gold_dir, payload)

    @server.tool(annotations=READ_ONLY)
    def search_reviews(query: str, product_id: str | None = None, category: str | None = None,
                       k: int = 5) -> dict[str, Any]:
        """What reviewers say (hybrid search over review text, 1-8 chunks). Quote as opinion, cite chunk_id."""
        payload = {"query": query, "k": k} | ({"product_id": product_id} if product_id else {}) \
            | ({"category": category} if category else {})
        return tools.search_reviews(retriever, payload)

    @server.tool(annotations=READ_ONLY)
    def anomaly_status(product_id: str) -> dict[str, Any]:
        """Is a product flagged by the anomaly gate, and why (reasons, scores, plain-English meaning)."""
        return tools.anomaly_status(gold_dir, {"product_id": product_id})

    @server.tool(annotations=READ_ONLY)
    def recommend(user_id: str, top_n: int = 5) -> dict[str, Any]:
        """Pre-computed recommendations for a hashed user id (64 hex chars); % only if calibrated."""
        return tools.recommend(gold_dir, {"user_id": user_id, "top_n": top_n})

    return server


def main() -> None:
    build_server(Path(os.environ.get("KAIZEN_GOLD", "data/03_processed"))).run()


if __name__ == "__main__":
    main()
