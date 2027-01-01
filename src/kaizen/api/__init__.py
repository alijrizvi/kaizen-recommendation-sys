"""The Kaizen web API (Phase 6, ADR-015): thin, read-only routes over the tested Python core.

    app = create_app(gold_dir)      # uvicorn serves it; tests use FastAPI's TestClient
    create_site(gold_dir, web_dir)  # production (6.7): the built web app at / and the API at /api
    openapi_schema()                # the contract, committed as contracts/openapi.json (6.2)

Everything is read-only except the spend ledger behind POST /ask (`_ask`, `_budget`, INV-18).
Routes only translate HTTP <-> the read-only tools (`kaizen.tools`), so the API, the MCP server
and the agent all read Gold the same way. Demo users are aliases ("shopper-1"…): hashed ids
never reach the browser, and identity comes from the server (INV-05, ADR-013).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from kaizen import tools
from kaizen._duck import gold_connection
from kaizen.agent import ask
from kaizen.api._ask import add_ask_routes
from kaizen.api._schemas import DemoUser, DemoUsers, Health, Pick, ProductPage, Recommendations
from kaizen.decision import decide
from kaizen.product import product_page

__all__ = ["create_app", "create_site", "openapi_schema"]

DEMO_USERS = 5
_DEMO_SQL = """
SELECT DISTINCT r.user_id
FROM gold.fact_recommendation AS r
JOIN gold.dim_product AS p USING (product_id)
WHERE NOT p.is_flagged
ORDER BY r.user_id
LIMIT $n
"""


def _require_scored(gold_dir: Path) -> None:
    if not (gold_dir / "fact_recommendation.parquet").exists():
        raise HTTPException(503, "Recommendations haven't been scored yet.")


def _snapshot_date(gold_dir: Path) -> date:
    """The date the served picks were scored for, so every page shows the same snapshot."""
    _require_scored(gold_dir)
    con = gold_connection(gold_dir, ("fact_recommendation",))
    as_of = con.execute("SELECT max(CAST(as_of AS DATE)) FROM gold.fact_recommendation").fetchall()[0][0]
    con.close()
    if as_of is None:
        raise HTTPException(503, "Recommendations haven't been scored yet.")
    return as_of


def _demo_ids(gold_dir: Path) -> list[str]:
    _require_scored(gold_dir)
    con = gold_connection(gold_dir, ("dim_product", "fact_recommendation"))
    ids = [row[0] for row in con.execute(_DEMO_SQL, {"n": DEMO_USERS}).fetchall()]
    con.close()
    return ids


def _resolve(gold_dir: Path, alias: str) -> str:
    """A demo alias ("shopper-1") to its hashed id; anything else is a 404."""
    index = {f"shopper-{i}": uid for i, uid in enumerate(_demo_ids(gold_dir), start=1)}
    if alias not in index:
        raise HTTPException(404, "Unknown demo user.")
    return index[alias]


def create_app(gold_dir: Path | str, *, ask_fn=ask, budget_path: Path | str = Path("logs/ask_budget.sqlite")) -> FastAPI:
    gold_dir = Path(gold_dir)
    app = FastAPI(title="Kaizen API", version="0.1.0",
                  description="Read-only API over Kaizen's Gold lake (ADR-015).")

    @app.get("/health", response_model=Health)
    def health() -> Health:
        return Health(status="ok")

    @app.get("/demo-users", response_model=DemoUsers)
    def demo_users() -> DemoUsers:
        ids = _demo_ids(gold_dir)
        return DemoUsers(users=[DemoUser(id=f"shopper-{i}", label=f"Shopper {i}")
                                for i in range(1, len(ids) + 1)])

    @app.get("/recommendations/{user}", response_model=Recommendations)
    def recommendations(user: str) -> Recommendations:
        out = tools.recommend(gold_dir, {"user_id": _resolve(gold_dir, user), "top_n": 5})
        if not out["ok"]:
            kind = out["error"]["kind"]
            raise HTTPException(503 if kind == "not_ready" else 404, out["error"]["message"])
        rows = out["rows"]
        advice = decide(gold_dir, [r["product_id"] for r in rows], date.fromisoformat(str(rows[0]["as_of"])[:10]))
        # Skips go last (INV-17); the sort is stable, so the rest keep the model's order.
        rows = sorted(rows, key=lambda r: advice[r["product_id"]].label == "Skip")
        return Recommendations(
            user=user,
            as_of=str(rows[0]["as_of"]),
            model_version=rows[0]["model_version"],
            percentage_shown=out["receipt"]["percentage_shown"],
            picks=[Pick(**{k: v for k, v in r.items() if k in Pick.model_fields} | {"rank": position},
                        decision=advice[r["product_id"]].label,
                        decision_reason=advice[r["product_id"]].reason) for position, r in enumerate(rows, start=1)],
        )

    @app.get("/products/{product_id}", response_model=ProductPage)
    def product(product_id: str) -> ProductPage:
        page = product_page(gold_dir, product_id, _snapshot_date(gold_dir))
        if page is None:
            raise HTTPException(404, "Unknown product.")
        return ProductPage(**page)

    add_ask_routes(app, gold_dir, ask_fn, Path(budget_path), lambda alias: _resolve(gold_dir, alias))

    return app


_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
                               "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def create_site(gold_dir: Path | str, web_dir: Path | str, **kwargs) -> FastAPI:
    """The web app and its API on one address, so no CORS and a same-site visitor cookie."""
    site = FastAPI(openapi_url=None)

    @site.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.update(_SECURITY_HEADERS)
        return response

    site.mount("/api", create_app(gold_dir, **kwargs))
    site.mount("/", StaticFiles(directory=web_dir, html=True))
    return site


def openapi_schema() -> dict:
    """The API contract (6.2), built without touching data: the source for the TypeScript types."""
    return create_app(Path("unused")).openapi()
