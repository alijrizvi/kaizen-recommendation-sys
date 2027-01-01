"""The Ask routes (Phase 6.5, ADR-015 hybrid key, SPEC INV-18).

Free questions use the owner's key within the caps in `_budget`. With an X-Visitor-Key header
the visitor pays instead: the key goes to the agent for that one request and nowhere else.
Questions aren't stored either; the agent masks personal data before any model sees them.
"""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request, Response

from kaizen.agent import LLMError
from kaizen.api._budget import Budget
from kaizen.api._schemas import Allowance, AskAnswer, AskRequest
from kaizen.rag import default_retriever

_COOKIE = "kaizen_visitor"
_KEY_SHAPE = re.compile(r"sk-[A-Za-z0-9_-]{20,300}")
_CITATION = re.compile(r"\[r:([0-9a-f]{12})\]")


def _today() -> date:
    return datetime.now(UTC).date()


def _visitor(request: Request, response: Response) -> str:
    """This browser session's random id; it says nothing about the person."""
    visitor = request.cookies.get(_COOKIE)
    if not visitor:
        visitor = secrets.token_urlsafe(16)
        response.set_cookie(_COOKIE, visitor, httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return visitor


def _readable(answer: str) -> str:
    """[r:<chunk id>] -> [review 1], numbered in order of appearance."""
    order: dict[str, int] = {}
    return _CITATION.sub(lambda m: f"[review {order.setdefault(m[1], len(order) + 1)}]", answer)


def _sources(receipts: list[dict]) -> list[str]:
    names = [f"{r['metric']}, as of {r['as_of']}" if "metric" in r else r["tool"] for r in receipts]
    return list(dict.fromkeys(names))


def _model_error(err: LLMError, own_key: bool) -> tuple[int, str]:
    if own_key and err.status in (401, 403):
        return 400, "OpenAI refused that key. Check it and try again."
    if own_key and err.status == 429:
        return 400, "OpenAI says that key is out of credit or asking too often."
    return 502, "The AI service didn't answer. Please try again in a moment."


def add_ask_routes(app: FastAPI, gold_dir: Path, ask_fn: Callable, budget_path: Path,
                   resolve: Callable[[str], str]) -> None:
    budget = Budget(budget_path)
    retriever = default_retriever(gold_dir)          # shared, so its models load once, on first use

    def free_available(visitor: str) -> bool:
        return bool(os.environ.get("OPENAI_API_KEY")) and budget.available(visitor, _today())

    @app.get("/ask/allowance", response_model=Allowance)
    def allowance(request: Request, response: Response) -> Allowance:
        visitor = _visitor(request, response)
        return Allowance(free_available=free_available(visitor), free_used=budget.visitor_used(visitor))

    @app.post("/ask", response_model=AskAnswer)
    def ask_kaizen(body: AskRequest, request: Request, response: Response,
                   x_visitor_key: Annotated[str | None, Header()] = None) -> AskAnswer:
        visitor = _visitor(request, response)

        def error(status: int, message: str) -> HTTPException:
            # FastAPI drops `response` on errors; without the cookie a failed question has no owner
            cookie = response.headers.get("set-cookie")
            return HTTPException(status, message, headers={"set-cookie": cookie} if cookie else None)

        user_id = resolve(body.user) if body.user else None
        key = (x_visitor_key or "").strip() or None
        reservation = None
        if key is None:
            reservation = budget.reserve(visitor, _today()) if free_available(visitor) else None
            if reservation is None:
                raise error(402, "The free questions are used up for now. Add your own OpenAI key to keep asking.")
        elif not _KEY_SHAPE.fullmatch(key):
            raise error(400, "That doesn't look like an OpenAI key. It should start with sk-.")
        try:
            result = ask_fn(body.question, gold_dir, user_id=user_id, api_key=key, retriever=retriever)
        except LLMError as err:                      # the reserve stays: tokens may already be paid for
            raise error(*_model_error(err, own_key=key is not None)) from None
        if reservation is not None:
            budget.settle(reservation, result.cost_usd)
        return AskAnswer(answer=_readable(result.answer), blocked=result.blocked, sources=_sources(result.receipts),
                         cost_usd=result.cost_usd, free_used=budget.visitor_used(visitor))
