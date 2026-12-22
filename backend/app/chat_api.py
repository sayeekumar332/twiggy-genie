"""POST /api/chat streams the agent's reply as server-sent events; GET /api/chat/{id} replays it."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
from typing import Iterator, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import schemas, services
from .agent.llm import AnthropicClient
from .agent.loop import run_turn
from .api import current_user
from .db import utcnow
from .errors import ServiceError
from .models import ChatSession, ChatUsage, User

router = APIRouter(prefix="/api/chat")

MAX_USER_MESSAGES_PER_SESSION = 30


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    session_id: Optional[str] = None


def default_llm_factory():
    key = os.environ.get("LLM_API_KEY", "").strip()
    if not key:
        raise ServiceError("CHAT_UNAVAILABLE", "The assistant is not configured on this server (LLM_API_KEY is not set).")
    return AnthropicClient(key, os.environ.get("LLM_MODEL", "").strip() or "claude-sonnet-5-5",
                           max_tokens=int(os.environ.get("LLM_MAX_TOKENS", "1024")))


def _tool_specs(request: Request) -> list[dict]:
    """Tool definitions straight from the MCP server (cached after the first call)."""
    specs = getattr(request.app.state, "mcp_tool_specs", None)
    if specs is None:
        tools = asyncio.run(request.app.state.mcp.list_tools())  # runs in a worker thread: no loop here
        specs = [{"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema} for t in tools]
        request.app.state.mcp_tool_specs = specs
    return specs


def _count_turn(db: Session, user: User) -> None:
    cap = int(os.environ.get("CHAT_MAX_TURNS_PER_DAY", "60"))
    day = utcnow().strftime("%Y-%m-%d")
    row = db.get(ChatUsage, (user.id, day))
    if row is None:
        row = ChatUsage(user_id=user.id, day=day, turns=0)
        db.add(row)
    if row.turns >= cap:
        raise ServiceError("CHAT_LIMIT", f"Daily chat limit of {cap} messages reached. Try again tomorrow.")
    row.turns += 1
    db.commit()


def _sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.get("/status")
def status():
    return {"enabled": bool(os.environ.get("LLM_API_KEY", "").strip())}


@router.post("")
def chat(body: ChatIn, request: Request, user: User = Depends(current_user)):
    factory = request.app.state.session_factory
    llm = request.app.state.llm_factory()          # raises CHAT_UNAVAILABLE without a key
    specs = _tool_specs(request)
    with factory() as s:
        u = s.get(User, user.id)
        chat_row = s.get(ChatSession, body.session_id) if body.session_id else None
        if body.session_id and (chat_row is None or chat_row.user_id != u.id):
            raise ServiceError("NOT_FOUND", "No such chat session.")  # another user's id looks the same
        if chat_row and sum(1 for m in chat_row.messages if isinstance(m["content"], str)) >= MAX_USER_MESSAGES_PER_SESSION:
            raise ServiceError("CHAT_LIMIT", "This chat is full. Start a new chat.")
        _count_turn(s, u)
        session_id = chat_row.id if chat_row else "ses_" + secrets.token_hex(8)
        user_id = u.id

    def stream() -> Iterator[str]:
        with factory() as s:
            u = s.get(User, user_id)
            row = s.get(ChatSession, session_id)
            if row is None:
                row = ChatSession(id=session_id, user_id=user_id, messages=[], gate={})
                s.add(row)
                s.commit()
            yield _sse({"type": "session", "session_id": session_id})
            for event in run_turn(s, u, row, body.message, llm, specs):
                yield _sse(event)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/{session_id}")
def history(session_id: str, request: Request, user: User = Depends(current_user)):
    with request.app.state.session_factory() as s:
        row = s.get(ChatSession, session_id)
        if row is None or row.user_id != user.id:
            raise ServiceError("NOT_FOUND", "No such chat session.")
        out = []
        for m in row.messages:
            if isinstance(m["content"], str):
                out.append({"role": "user", "text": m["content"]})
                continue
            for b in m["content"]:
                if m["role"] == "assistant" and b["type"] == "text":
                    out.append({"role": "assistant", "text": b["text"]})
                elif b["type"] == "tool_use":
                    out.append({"role": "tool", "name": b["name"], "input": b["input"]})
        u = s.get(User, user.id)
        cart = schemas.CartView(**services.view_cart(s, u)).model_dump()
        return {"session_id": row.id, "messages": out, "cart": cart}
