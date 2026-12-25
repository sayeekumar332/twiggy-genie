"""The agent loop: one user message in, a stream of events out.

Events (dicts): text, tool_call, tool_result, cart, error, done.

Two rules are enforced here in code rather than left to the prompt:
 1. place_order is refused unless the user has sent a message since the last preview_order
    (two messages when the total is above the high-value threshold). The model therefore
    cannot preview and place in one breath, whatever the conversation or a tool result says.
 2. A turn has a hard cap on model calls, so a confused model cannot loop forever.
What code cannot check is whether the user's message really was a "yes": that judgement is
the model's, guided by the prompt, and the evals measure it.
"""
from __future__ import annotations

import json
import logging
import secrets
from typing import Iterator

from sqlalchemy.orm import Session

from .. import guardrails, mealtime, schemas, services
from ..db import utcnow
from ..errors import ServiceError
from ..models import ChatSession, User
from . import confirm, tools
from .llm import LLMError
from .prompt import build_system_prompt

log = logging.getLogger("twiggy.agent")
UNAVAILABLE_MESSAGE = "The assistant is temporarily unavailable. Please try again in a few minutes."

MAX_STEPS = 10
MAX_RESULT_CHARS = 8000


def _check_gate(gate: dict) -> None:
    since = gate.get("since_preview")
    if since is None:
        return  # no preview this session: the service rejects an unknown confirmation id
    need = 2 if gate.get("high_value") else 1
    if since < need:
        what = ("ask the user to confirm the exact total again (it is above the high-value limit)"
                if gate.get("high_value") and since >= 1 else "show the preview and wait for the user's yes")
        raise ServiceError(
            "USER_CONFIRMATION_REQUIRED",
            f"Not placed. You must {what}; the user has not answered since the preview.",
        )


def _with_payment(name: str, args, gate: dict):
    """place_order always carries the payment method the user named (default: pay on delivery): the code decides it,
    not the model. The result is the arguments as run, and as shown in the trace."""
    if name == "place_order" and isinstance(args, dict):
        return {**args, "payment_method": gate.get("payment_method") or "cod"}
    return args


def _run_tool(session: Session, user: User, gate: dict, name: str, args, mcp_tools) -> tuple[bool, dict]:
    args = _with_payment(name, args, gate)
    try:
        if name == "place_order":
            _check_gate(gate)
        result = tools.execute(session, user, name, args, mcp_tools)
        session.commit()
    except ServiceError as e:
        session.rollback()
        return False, e.to_dict()
    if name == "preview_order":
        gate["since_preview"] = 0
        gate["high_value"] = bool(result["requires_total_acknowledgement"])
        gate["pending"] = {"confirmation_id": result["confirmation_id"], "total": result["total"],
                           "high_value": gate["high_value"]}
    elif name in ("add_to_cart", "place_order"):
        gate["since_preview"] = None
        gate["pending"] = None
        if name == "place_order":
            gate["payment_method"] = None
    return True, result


def _is_user_text(m: dict) -> bool:
    c = m["content"]
    return m["role"] == "user" and (isinstance(c, str) or any(b.get("type") == "text" for b in c))


def _for_api(messages: list[dict]) -> list[dict]:
    """The history as sent to the model: thinking blocks of earlier turns are left out.

    A thinking block is signed against the conversation prefix it was produced under, and that
    prefix includes the system prompt, which changes between turns (cart, pending preview). The
    API does not need earlier turns' thinking; it only requires the current turn's blocks to be
    passed back unchanged while tools are running, so those are kept. The stored history is
    left as it is."""
    last = max((i for i, m in enumerate(messages) if _is_user_text(m)), default=-1)
    out = []
    for i, m in enumerate(messages):
        if i < last and m["role"] == "assistant" and isinstance(m["content"], list):
            kept = [b for b in m["content"] if b.get("type") not in ("thinking", "redacted_thinking")]
            m = {**m, "content": kept}
        out.append(m)
    return out


def _history_end(messages: list[dict]) -> str:
    """Role, block types and the last 60 characters of the stored history's last message. It rides in the `done`
    event so the eval can show why a yes was or was not read as an offer (issue 25); the logs were not enough."""
    if not messages:
        return "empty"
    m = messages[-1]
    c = m.get("content")
    if isinstance(c, str):
        return f"{m.get('role')}:str:{c[-60:]!r}"
    types = [b.get("type") for b in c]
    text = " ".join(b.get("text", "") for b in c if b.get("type") == "text").strip()
    return f"{m.get('role')}:{types}:{text[-60:]!r}"


def _clean(blocks: list[dict]) -> list[dict]:
    return [b for b in blocks if not (b["type"] == "text" and not b["text"].strip())]


def _cart(session: Session, user: User) -> dict:
    return schemas.CartView(**services.view_cart(session, user)).model_dump()


def _quick_confirmation(session: Session, user: User, chat: ChatSession, messages: list[dict], gate: dict,
                        decision, mcp_tools: list[dict]) -> Iterator[dict]:
    """Handle a plain agreement to a waiting preview without the model (see confirm.py)."""
    kind, payload = decision
    usage = {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0, "tool_calls": 0}
    if kind == "ask_total":
        reply = confirm.ask_total_text(payload["total"], guardrails.HIGH_VALUE_THRESHOLD_INR)
        messages.append({"role": "assistant", "content": [{"type": "text", "text": reply}]})
    else:
        call_id = "toolu_code_" + secrets.token_hex(10)
        payload = _with_payment("place_order", payload, gate)
        yield {"type": "tool_call", "id": call_id, "name": "place_order", "input": payload}
        ok, result = _run_tool(session, user, gate, "place_order", payload, mcp_tools)
        usage["tool_calls"] = 1
        yield {"type": "tool_result", "id": call_id, "name": "place_order", "ok": ok, "result": result}
        reply = confirm.placed_text(result) if ok else confirm.failed_text(result["error"]["message"])
        if not ok:
            gate["pending"], gate["since_preview"] = None, None  # that preview is dead; a new one is needed
        messages.append({"role": "assistant", "content": [{"type": "tool_use", "id": call_id, "name": "place_order",
                                                           "input": payload}]})
        messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id,
                                                      "content": json.dumps(result, ensure_ascii=False),
                                                      "is_error": not ok}]})
        messages.append({"role": "assistant", "content": [{"type": "text", "text": reply}]})
    yield {"type": "text", "text": reply}
    chat.messages, chat.gate, chat.updated_at = list(messages), dict(gate), utcnow()
    session.commit()
    yield {"type": "cart", "cart": _cart(session, user)}
    yield {"type": "done", "usage": usage}


def run_turn(session: Session, user: User, chat: ChatSession, text: str, llm,
             mcp_tools: list[dict], max_steps: int = MAX_STEPS) -> Iterator[dict]:
    base_messages = list(chat.messages)
    messages = list(base_messages)
    gate = dict(chat.gate or {})
    if gate.get("since_preview") is not None:
        gate["since_preview"] += 1
    messages.append({"role": "user", "content": text})
    named = confirm.payment_from_text(text)
    if named:
        gate["payment_method"] = named  # simulated payment; applied when the order is placed
    decision = confirm.decide(text, gate, base_messages)
    if decision is not None:
        yield from _quick_confirmation(session, user, chat, messages, gate, decision, mcp_tools)
        return
    try:
        offer = confirm.offered_question(base_messages, text)
        no_lookup = bool(offer) and not confirm.offer_needs_lookup(offer)
        if offer:  # one line per yes, so a wrong decision can be read from the logs (issue 25)
            log.warning("offer note: closing question=%r no_lookup=%s", confirm.final_question(offer), no_lookup)
    except Exception:  # the note is an extra; a bug in it must never end the turn (the stream would just stop)
        log.exception("offer classification failed; continuing without the offer note")
        offer, no_lookup = None, False
    full_tools = tools.anthropic_tools(mcp_tools)
    api_tools = full_tools
    if no_lookup:  # a yes to "add it?" must not turn into another search (issue 25)
        api_tools = [t for t in full_tools if t["name"] not in confirm.LOOKUP_TOOLS]
    try:
        now = mealtime.suggest_for_now(session, user)
    except Exception:  # the suggestions are an extra; a bug in them must never end the turn
        log.exception("time-of-day suggestions failed; continuing without them")
        now = None
    system = build_system_prompt(user, gate, _cart(session, user), services.past_orders(session, user),
                                 offer=offer, no_lookup=no_lookup, latest=text, now=now)
    usage = {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0, "tool_calls": 0,
             "offer_detected": bool(offer), "no_lookup": no_lookup, "history_end": _history_end(base_messages)}
    acted = False

    def save(msgs):
        # a copy: assigning the same list again, after it grew, looks unchanged to SQLAlchemy when the session
        # keeps its objects after commit (expire_on_commit=False), and the last reply would never be stored (issue 25)
        chat.messages, chat.gate, chat.updated_at = list(msgs), dict(gate), utcnow()
        session.commit()

    try:
        asked_again = False
        spoke = False  # has any text gone out this turn
        for _ in range(max_steps):
            result = None
            for attempt in (0, 1):
                try:
                    for ev in llm.stream(system, _for_api(messages), api_tools):
                        if ev["type"] == "text":
                            spoke = spoke or bool(ev["text"].strip())
                            yield ev
                        else:
                            result = ev["result"]
                    break
                except LLMError as e:
                    # Safety net for the restricted tool list: if the provider refuses it, try once with every tool.
                    if attempt == 0 and no_lookup and api_tools is not full_tools and not spoke:
                        log.warning("restricted tool list refused (%s); retrying with all tools", e)
                        api_tools = full_tools
                        continue
                    raise
            usage["llm_calls"] += 1
            usage["input_tokens"] += result.input_tokens
            usage["output_tokens"] += result.output_tokens
            if result.stop_reason != "tool_use" and not any(
                    b["type"] == "text" and b["text"].strip() for b in result.content):
                # The model ended its turn with nothing to say (seen after a menu lookup). Ask
                # once more; if it is silent again, say so instead of leaving a blank reply.
                log.warning("empty model reply: stop_reason=%s blocks=%s output_tokens=%s tool_calls_this_turn=%s retry=%s",
                            result.stop_reason, [b["type"] for b in result.content], result.output_tokens,
                            usage["tool_calls"], asked_again)
                if not asked_again:
                    asked_again = True
                    continue
                note = "I looked that up but could not put an answer together. Could you say it again?"
                result.content = [{"type": "text", "text": note}]
                spoke = True
                yield {"type": "text", "text": note}
            messages.append({"role": "assistant", "content": _clean(result.content)})
            if result.stop_reason != "tool_use":
                break
            tool_results = []
            for block in (b for b in result.content if b["type"] == "tool_use"):
                block["input"] = _with_payment(block["name"], block["input"], gate)
                usage["tool_calls"] += 1
                yield {"type": "tool_call", "id": block["id"], "name": block["name"], "input": block["input"]}
                ok, payload = _run_tool(session, user, gate, block["name"], block["input"], mcp_tools)
                acted = True
                yield {"type": "tool_result", "id": block["id"], "name": block["name"], "ok": ok, "result": payload}
                body = json.dumps(payload, ensure_ascii=False)
                if len(body) > MAX_RESULT_CHARS:
                    body = body[:MAX_RESULT_CHARS] + " ...[truncated]"
                tool_results.append({"type": "tool_result", "tool_use_id": block["id"],
                                     "content": body, "is_error": not ok})
            messages.append({"role": "user", "content": tool_results})
            save(messages)
            yield {"type": "cart", "cart": _cart(session, user)}
        else:
            note = "I've done as much as I can in one go. Tell me how you'd like to continue."
            messages.append({"role": "assistant", "content": [{"type": "text", "text": note}]})
            spoke = True
            yield {"type": "text", "text": note}
    except Exception as e:  # LLM outage, bad stream, anything unexpected
        session.rollback()
        if acted:
            # tools already changed the cart or orders: keep the history, and say so
            note = ("Something went wrong while I was working, so the last step may or may not "
                    "have gone through. Check your cart and orders before continuing.")
            messages.append({"role": "assistant", "content": [{"type": "text", "text": note}]})
            save(messages)
        if isinstance(e, ServiceError):
            msg = e.message
        elif isinstance(e, LLMError):
            log.warning("model provider error: %s", e)      # the detail (credit, overload, key) goes to the log, not to the user
            msg = UNAVAILABLE_MESSAGE
        else:
            msg = "Unexpected error. Please try again."
        yield {"type": "error", "message": msg}
        return
    if not spoke:
        # Whatever the cause, a turn never ends without a word to the user.
        log.warning("turn ended without any text (tool_calls=%s, llm_calls=%s)", usage["tool_calls"], usage["llm_calls"])
        note = "I could not put an answer together. Could you say that again?"
        messages.append({"role": "assistant", "content": [{"type": "text", "text": note}]})
        yield {"type": "text", "text": note}
    save(messages)
    yield {"type": "cart", "cart": _cart(session, user)}
    yield {"type": "done", "usage": usage}
