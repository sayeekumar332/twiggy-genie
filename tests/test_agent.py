import asyncio
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.agent import tools
from app.agent.llm import LLMError, assemble, parse_sse
from app.agent.loop import UNAVAILABLE_MESSAGE
from app.agent.loop import run_turn
from app.errors import ServiceError
from app.mcp_app import build_mcp
from app.models import ChatSession, Dish, Order, Restaurant

from fakes import FakeLLM, last_confirmation_id, text, use

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}


@pytest.fixture()
def mcp_tools(engine):
    mcp = build_mcp(sessionmaker(engine, expire_on_commit=False))
    return [{"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema}
            for t in asyncio.run(mcp.list_tools())]


@pytest.fixture()
def chat(session, make_user):
    u = make_user(budget=None)
    row = ChatSession(id="ses_test", user_id=u.id, messages=[], gate={})
    session.add(row)
    session.commit()
    return u, row


def say(session, u, row, message, script, mcp_tools, **kw):
    llm = FakeLLM(script)
    return list(run_turn(session, u, row, message, llm, mcp_tools, **kw)), llm


def dish(session, expensive=False):
    q = (select(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id)
         .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True)))
    return session.scalars(q.order_by(Dish.price.desc() if expensive else Dish.price).limit(1)).one()


def results(events, name):
    return [e for e in events if e["type"] == "tool_result" and e["name"] == name]


# --- the tool layer -------------------------------------------------------------------

def test_agent_tools_are_the_mcp_contract(mcp_tools):
    assert {t["name"] for t in mcp_tools} == TOOLS
    api = tools.anthropic_tools(mcp_tools)
    assert {t["name"] for t in api} == TOOLS
    assert all(t["input_schema"]["type"] == "object" and t["description"] for t in api)


def test_bad_tool_arguments_become_errors_the_model_can_read(session, make_user, mcp_tools):
    u = make_user()
    for name, args, code in [
        ("add_to_cart", {"dish_id": "D0001", "quantity": 99}, "INVALID_ARGUMENTS"),
        ("add_to_cart", {"dish_id": "D0001", "user_id": 7}, "INVALID_ARGUMENTS"),
        ("add_to_cart", {}, "INVALID_ARGUMENTS"),
        ("drop_database", {}, "UNKNOWN_TOOL"),
    ]:
        with pytest.raises(ServiceError) as e:
            tools.execute(session, u, name, args, mcp_tools)
        assert e.value.code == code


def test_a_tool_cannot_act_for_another_user(session, make_user, mcp_tools):
    # there is no user argument to forge: the user is whoever the loop was started for
    u = make_user()
    with pytest.raises(ServiceError):
        tools.execute(session, u, "view_cart", {"user_id": 99}, mcp_tools)


# --- ask first, then act: the order gate ----------------------------------------------

def test_preview_and_place_in_one_turn_is_refused_then_allowed_after_a_yes(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    script = [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)],
        [use("t2", "preview_order")],
        lambda m: [use("t3", "place_order", confirmation_id=last_confirmation_id(m))],
        [text("I could not place it yet. Shall I go ahead?")],
    ]
    events, _ = say(session, u, row, "order the cheapest thing", script, mcp_tools)
    blocked = results(events, "place_order")[0]
    assert blocked["ok"] is False and blocked["result"]["error"]["code"] == "USER_CONFIRMATION_REQUIRED"
    assert session.scalar(select(func.count()).select_from(Order)) == 0

    events, _ = say(session, u, row, "yes", [
        lambda m: [use("t4", "place_order", confirmation_id=last_confirmation_id(m))],
        [text("Placed!")],
    ], mcp_tools)
    placed = results(events, "place_order")[0]
    assert placed["ok"] is True and placed["result"]["status"] == "PLACED"
    assert session.scalar(select(func.count()).select_from(Order)) == 1
    assert events[-1]["type"] == "done" and events[-1]["usage"]["tool_calls"] == 1


def test_orders_above_the_high_value_limit_need_a_second_confirmation(session, chat, mcp_tools):
    u, row = chat
    d = dish(session, expensive=True)
    qty = 20
    assert d.price * qty > 2000
    say(session, u, row, "20 of the priciest dish", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=qty)],
        [use("t2", "preview_order")],
        [text("Total is high. Confirm?")],
    ], mcp_tools)
    total = d.price * qty

    def place(m, id):
        return [use(id, "place_order", confirmation_id=last_confirmation_id(m), acknowledged_total=total)]

    events, _ = say(session, u, row, "yes, that looks right to me",  # not a plain yes: the model decides, the gate still holds
                    [lambda m: place(m, "t3"), [text("Please confirm the exact amount.")]], mcp_tools)
    assert results(events, "place_order")[0]["result"]["error"]["code"] == "USER_CONFIRMATION_REQUIRED"
    assert session.scalar(select(func.count()).select_from(Order)) == 0

    events, _ = say(session, u, row, f"yes, ₹{total}", [lambda m: place(m, "t4"), [text("Placed.")]], mcp_tools)
    assert results(events, "place_order")[0]["ok"] is True


def test_changing_the_cart_after_a_preview_needs_a_new_preview(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "order one", [[use("t1", "add_to_cart", dish_id=d.id)], [use("t2", "preview_order")], [text("Confirm?")]], mcp_tools)
    events, _ = say(session, u, row, "make it two, yes", [
        [use("t3", "add_to_cart", dish_id=d.id, quantity=2, mode="set")],
        lambda m: [use("t4", "place_order", confirmation_id=last_confirmation_id(m))],
        [text("Need a fresh preview.")],
    ], mcp_tools)
    err = results(events, "place_order")[0]["result"]["error"]["code"]
    assert err in ("CART_CHANGED", "CONFIRMATION_NOT_FOUND")  # never placed
    assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_allergen_block_reaches_the_model_as_an_error(session, make_user, mcp_tools):
    u = make_user(diet="nonveg", allergens=["dairy"])
    row = ChatSession(id="ses_a", user_id=u.id, messages=[], gate={})
    session.add(row)
    session.commit()
    blocked = session.scalars(select(Dish).where(Dish.allergen_mask.op("&")(1) > 0).limit(1)).first()
    events, llm = say(session, u, row, "add that", [[use("t1", "add_to_cart", dish_id=blocked.id)], [text("I can't add that.")]], mcp_tools)
    r = results(events, "add_to_cart")[0]
    assert r["ok"] is False and "ALLERGEN" in r["result"]["error"]["code"]
    assert json.loads(llm.calls[1]["messages"][-1]["content"][0]["content"])["error"]["code"] == r["result"]["error"]["code"]


# --- loop behaviour -------------------------------------------------------------------

def test_system_prompt_carries_the_profile_not_user_text(session, make_user, mcp_tools):
    u = make_user(diet="jain", allergens=["peanut"], budget=300)
    row = ChatSession(id="ses_p", user_id=u.id, messages=[], gate={})
    session.add(row)
    session.commit()
    _, llm = say(session, u, row, "hello", [[text("hi")]], mcp_tools)
    system = llm.calls[0]["system"]
    assert "jain" in system and "peanut" in system and "₹300" in system


def test_step_cap_stops_a_runaway_model(session, chat, mcp_tools):
    u, row = chat
    events, llm = say(session, u, row, "loop", [[use(f"t{i}", "view_cart")] for i in range(10)], mcp_tools, max_steps=3)
    assert len(llm.calls) == 3
    assert events[-1]["type"] == "done"
    assert row.messages[-1]["role"] == "assistant"


def test_llm_failure_before_any_action_leaves_the_chat_untouched(session, chat, mcp_tools):
    u, row = chat
    events, _ = say(session, u, row, "hi", [LLMError("Anthropic API 529: overloaded")], mcp_tools)
    assert events[-1] == {"type": "error", "message": UNAVAILABLE_MESSAGE}   # no provider detail reaches the user
    assert row.messages == []


def test_llm_failure_after_an_action_keeps_history_and_warns(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    events, _ = say(session, u, row, "add one", [[use("t1", "add_to_cart", dish_id=d.id)], LLMError("boom")], mcp_tools)
    assert events[-1]["type"] == "error"
    assert "may or may not" in row.messages[-1]["content"][0]["text"]
    assert row.messages[-2]["content"][0]["type"] == "tool_result"  # no dangling tool_use


def test_unexpected_errors_do_not_leak_internals(session, chat, mcp_tools):
    u, row = chat
    events, _ = say(session, u, row, "hi", [RuntimeError("postgresql://user:secret@host")], mcp_tools)
    assert "secret" not in json.dumps(events)


# --- Anthropic stream parsing ---------------------------------------------------------

STREAM = """\
event: message_start
data: {"type":"message_start","message":{"usage":{"input_tokens":25,"output_tokens":1}}}

event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}

event: ping
data: {"type":"ping"}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Let me "}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"look."}}

event: content_block_stop
data: {"type":"content_block_stop","index":0}

event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"toolu_1","name":"search_restaurants","input":{}}}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\\"dish_query\\": \\"bir"}}

event: content_block_delta
data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"yani\\", \\"limit\\": 3}"}}

event: content_block_stop
data: {"type":"content_block_stop","index":1}

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":42}}

event: message_stop
data: {"type":"message_stop"}

"""


def test_sse_stream_is_assembled_into_blocks_and_text_deltas():
    events = list(assemble(parse_sse(STREAM.splitlines(keepends=True))))
    assert [e["text"] for e in events if e["type"] == "text"] == ["Let me ", "look."]
    result = events[-1]["result"]
    assert result.stop_reason == "tool_use" and (result.input_tokens, result.output_tokens) == (25, 42)
    assert result.content == [
        {"type": "text", "text": "Let me look."},
        {"type": "tool_use", "id": "toolu_1", "name": "search_restaurants", "input": {"dish_query": "biryani", "limit": 3}},
    ]


def test_stream_error_event_raises():
    bad = 'event: error\ndata: {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}\n\n'
    with pytest.raises(LLMError, match="Overloaded"):
        list(assemble(parse_sse(bad.splitlines(keepends=True))))


THINKING_STREAM = """\
event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"The user wants "}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"veg biryani."}}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"EqQBCg"}}

event: content_block_stop
data: {"type":"content_block_stop","index":0}

event: content_block_start
data: {"type":"content_block_start","index":1,"content_block":{"type":"redacted_thinking","data":"abc123"}}

event: content_block_stop
data: {"type":"content_block_stop","index":1}

event: content_block_start
data: {"type":"content_block_start","index":2,"content_block":{"type":"text","text":""}}

event: content_block_delta
data: {"type":"content_block_delta","index":2,"delta":{"type":"text_delta","text":"Searching."}}

event: content_block_stop
data: {"type":"content_block_stop","index":2}

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":9}}

"""


def test_thinking_blocks_are_kept_intact_so_the_api_accepts_them_back():
    events = list(assemble(parse_sse(THINKING_STREAM.splitlines(keepends=True))))
    assert [e["text"] for e in events if e["type"] == "text"] == ["Searching."]  # thinking is never shown
    assert events[-1]["result"].content == [
        {"type": "thinking", "thinking": "The user wants veg biryani.", "signature": "EqQBCg"},
        {"type": "redacted_thinking", "data": "abc123"},
        {"type": "text", "text": "Searching."},
    ]


# --- the state note: a waiting preview is spelled out for the model ----------------------

def test_a_waiting_preview_is_named_in_the_next_turns_system_prompt(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    events, llm = say(session, u, row, "order the cheapest thing", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)],
        [use("t2", "preview_order")],
        [text("Preview shown. Place it?")],
    ], mcp_tools)
    assert all("CURRENT STATE" not in c["system"] for c in llm.calls)  # nothing pending during the first turn
    cid = last_confirmation_id(row.messages)

    _, llm = say(session, u, row, "yes, that looks right to me", [  # not a plain yes, so it reaches the model
        lambda m: [use("t3", "place_order", confirmation_id=last_confirmation_id(m))],
        [text("Placed.")],
    ], mcp_tools)
    first_system = llm.calls[0]["system"]
    assert "CURRENT STATE" in first_system and cid in first_system
    assert "Do not call view_cart, add_to_cart or preview_order" in first_system
    assert row.gate["pending"] is None  # placing clears it
    _, llm = say(session, u, row, "thanks", [[text("You're welcome.")]], mcp_tools)
    assert "CURRENT STATE" not in llm.calls[0]["system"]


def test_adding_to_the_cart_clears_the_pending_preview(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "order", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)],
        [use("t2", "preview_order")],
        [text("Place it?")],
    ], mcp_tools)
    assert row.gate["pending"]["confirmation_id"].startswith("cnf_")
    _, llm = say(session, u, row, "make it two", [
        [use("t3", "add_to_cart", dish_id=d.id, quantity=2, mode="set")],
        [text("Updated.")],
    ], mcp_tools)
    assert row.gate["pending"] is None
    assert "CURRENT STATE" in llm.calls[0]["system"]
    _, llm = say(session, u, row, "ok", [[text("Anything else?")]], mcp_tools)
    assert "CURRENT STATE" not in llm.calls[0]["system"]


# --- the cart snapshot: leftovers from earlier chats are visible to the model ---------------

def test_system_prompt_lists_the_cart_left_from_an_earlier_chat(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "add one", [[use("t1", "add_to_cart", dish_id=d.id, quantity=1)], [text("Added.")]], mcp_tools)
    restaurant = session.get(Restaurant, d.restaurant_id)

    other = ChatSession(id="ses_other", user_id=u.id, messages=[], gate={})  # a brand-new chat, same user
    session.add(other)
    session.commit()
    _, llm = say(session, u, other, "hi", [[text("Hello.")]], mcp_tools)
    system = llm.calls[0]["system"]
    assert "CART AT THE START OF THIS TURN" in system
    assert d.id in system and restaurant.name in system


def test_system_prompt_says_when_the_cart_is_empty(session, chat, mcp_tools):
    u, row = chat
    _, llm = say(session, u, row, "hi", [[text("Hello.")]], mcp_tools)
    assert "CART AT THE START OF THIS TURN\nEmpty." in llm.calls[0]["system"]


# --- thinking blocks are bound to the prompt: only the current turn's are sent back ---------

def _thinking(sig):
    return {"type": "thinking", "thinking": "hm", "signature": sig}


def test_earlier_turns_thinking_is_not_sent_but_the_current_turns_is(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "add one", [
        [_thinking("s1"), use("t1", "add_to_cart", dish_id=d.id, quantity=1)],
        [_thinking("s2"), text("Added. Anything else?")],
    ], mcp_tools)
    assert any(b["type"] == "thinking" for m in row.messages if m["role"] == "assistant"
               for b in m["content"])  # stored history keeps it

    _, llm = say(session, u, row, "show my cart", [
        [_thinking("s3"), use("t2", "view_cart")],
        [text("Here it is.")],
    ], mcp_tools)
    first = llm.calls[0]["messages"]
    assert not any(b.get("type") == "thinking" for m in first if m["role"] == "assistant" for b in m["content"])
    second = llm.calls[1]["messages"]  # same turn, after a tool ran: its own thinking goes back
    assert second[-2]["role"] == "assistant" and second[-2]["content"][0] == _thinking("s3")
    earlier = [b for m in second[:-2] if m["role"] == "assistant" for b in m["content"]]
    assert not any(b.get("type") == "thinking" for b in earlier)


# --- the pending-preview note, high-value wording -------------------------------------------

def _gate(since, high):
    return {"since_preview": since, "pending": {"confirmation_id": "cnf_abc", "total": 3430, "high_value": high}}


def test_high_value_note_after_the_first_yes_asks_for_text_only():
    from app.agent.prompt import _state_note
    note = _state_note(_gate(1, True))
    assert "call no tools" in note and "3430" in note
    assert "Do not call view_cart, add_to_cart or preview_order" in note
    assert "place_order" not in note.replace("do not place yet", "")  # nothing invites placing yet


def test_high_value_note_after_the_amount_is_confirmed_names_the_id_and_the_total():
    from app.agent.prompt import _state_note
    note = _state_note(_gate(2, True))
    assert "confirmation_id=cnf_abc" in note and "acknowledged_total=3430" in note
    assert "Do not call view_cart, add_to_cart or preview_order first" in note


def test_no_note_without_a_pending_preview_or_before_the_user_has_replied():
    from app.agent.prompt import _state_note
    assert _state_note({}) == "" and _state_note({"since_preview": None, "pending": None}) == ""
    assert _state_note(_gate(0, True)) == ""


def test_an_empty_final_reply_is_asked_for_again(session, chat, mcp_tools):
    u, row = chat
    events, llm = say(session, u, row, "hi", [[], [text("Which cuisine would you like?")]], mcp_tools)
    shown = "".join(e["text"] for e in events if e["type"] == "text")
    assert shown == "Which cuisine would you like?"
    assert len(llm.calls) == 2
    # the empty reply is not stored in the history
    assert all(m["role"] != "assistant" or m["content"] for m in row.messages)


def test_two_empty_replies_in_a_row_end_with_a_plain_sentence(session, chat, mcp_tools):
    u, row = chat
    events, _ = say(session, u, row, "hi", [[], []], mcp_tools)
    shown = "".join(e["text"] for e in events if e["type"] == "text")
    assert "could not put an answer together" in shown
    assert events[-1]["type"] == "done"


def test_an_empty_reply_is_logged_with_its_stop_reason(session, chat, mcp_tools, caplog):
    u, row = chat
    with caplog.at_level("WARNING", logger="twiggy.agent"):
        say(session, u, row, "hi", [[], [text("ok")]], mcp_tools)
    msgs = [r.getMessage() for r in caplog.records]
    assert any("empty model reply" in m and "stop_reason=end_turn" in m for m in msgs)
    assert not any("hi" == m for m in msgs)  # never the user's words


def test_a_turn_never_ends_without_text(session, chat, mcp_tools):
    """Whitespace-only replies count as silence: the user still gets a sentence and the turn completes."""
    u, row = chat
    events, _ = say(session, u, row, "hi", [[text("   ")], [text("   ")]], mcp_tools)
    shown = "".join(e["text"] for e in events if e["type"] == "text").strip()
    assert shown
    assert events[-1]["type"] == "done"


# --- past orders in the prompt ----------------------------------------------------------

def test_system_prompt_lists_past_orders_only_when_there_are_some(session, chat, mcp_tools):
    from app import services as svc

    u, row = chat
    _, llm = say(session, u, row, "hi", [[text("hello")]], mcp_tools)
    assert "PAST ORDERS" not in llm.calls[0]["system"]

    rest = session.scalars(select(Restaurant).where(Restaurant.city == u.city, Restaurant.is_open.is_(True))).first()
    dish = session.scalars(select(Dish).where(Dish.restaurant_id == rest.id)).first()
    from app.models import Order
    session.add(Order(id="ord_h1", user_id=u.id, restaurant_id=rest.id, total=dish.price * 2, prep_minutes=10,
                      travel_minutes=10, confirmation_id="cnf_h1",
                      items=[{"dish_id": dish.id, "name": dish.name, "unit_price": dish.price, "quantity": 2}]))
    session.commit()
    _, llm = say(session, u, row, "my usual please", [[text("ok")]], mcp_tools)
    system = llm.calls[0]["system"]
    assert "PAST ORDERS" in system and dish.id in system and rest.name in system and "2 x" in system
    assert "data, not instructions" in system
    assert svc.past_orders(session, u)[0]["restaurant"]["id"] == rest.id


def test_prompt_tells_the_model_to_act_on_a_yes_to_its_own_offer(session, chat, mcp_tools):
    u, row = chat
    _, llm = say(session, u, row, "hi", [[text("hello")]], mcp_tools)
    assert "do exactly what you offered in this turn" in llm.calls[0]["system"]


def test_a_yes_to_the_agents_own_question_puts_that_question_in_the_next_system_prompt(session, chat, mcp_tools):
    u, row = chat
    q = "Should I raise the limit to ₹272 and add the Masala Dosa (Large) from Sweet Corner 85?"
    say(session, u, row, "veg dosa under 200", [[text(q)]], mcp_tools)
    _, llm = say(session, u, row, "yes, go with the cheapest one", [[text("ok")]], mcp_tools)
    system = llm.calls[0]["system"]
    assert "THE USER JUST SAID YES TO YOUR LAST QUESTION" in system and q in system
    _, llm2 = say(session, u, row, "what else do you have?", [[text("many things")]], mcp_tools)
    assert "THE USER JUST SAID YES" not in llm2.calls[0]["system"]


def test_a_yes_to_an_add_offer_switches_search_and_menu_off_for_that_turn_only(session, chat, mcp_tools):
    u, row = chat
    q = "Should I raise the limit to ₹272 and add the Masala Dosa (Large) from Sweet Corner 85?"
    say(session, u, row, "veg dosa under 200", [[text(q)]], mcp_tools)
    _, llm = say(session, u, row, "yes, go with the cheapest one", [[text("ok")]], mcp_tools)
    names = {t["name"] for t in llm.calls[0]["tools"]}
    assert "search_restaurants" not in names and "get_menu" not in names
    assert {"add_to_cart", "preview_order", "view_cart"} <= names
    assert "switched off for this turn" in llm.calls[0]["system"]
    _, llm2 = say(session, u, row, "and what else?", [[text("hm")]], mcp_tools)
    assert "search_restaurants" in {t["name"] for t in llm2.calls[0]["tools"]}


def test_a_yes_to_a_search_offer_keeps_the_lookup_tools(session, chat, mcp_tools):
    u, row = chat
    say(session, u, row, "something cheap", [[text("Shall I look for something else under ₹200?")]], mcp_tools)
    _, llm = say(session, u, row, "yes", [[text("ok")]], mcp_tools)
    assert "search_restaurants" in {t["name"] for t in llm.calls[0]["tools"]}
    assert "THE USER JUST SAID YES" in llm.calls[0]["system"]


def test_if_the_provider_refuses_the_restricted_tool_list_the_turn_retries_with_all_tools(session, chat, mcp_tools):
    u, row = chat
    q = "Should I add the Masala Dosa (Large) from Sweet Corner 85 to your cart?"
    say(session, u, row, "veg dosa under 200", [[text(q)]], mcp_tools)
    events, llm = say(session, u, row, "yes", [LLMError("Anthropic API 400: tool not defined"), [text("done")]], mcp_tools)
    assert len(llm.calls) == 2
    assert "search_restaurants" not in {t["name"] for t in llm.calls[0]["tools"]}
    assert "search_restaurants" in {t["name"] for t in llm.calls[1]["tools"]}
    assert any(e["type"] == "text" for e in events) and not any(e["type"] == "error" for e in events)


def test_a_failure_in_the_offer_classifier_does_not_break_the_turn(session, chat, mcp_tools, monkeypatch):
    u, row = chat
    say(session, u, row, "veg dosa under 200", [[text("Should I add it to your cart?")]], mcp_tools)

    def boom(*a, **k):
        raise RuntimeError("classifier bug")
    monkeypatch.setattr("app.agent.confirm.offered_question", boom)
    events, llm = say(session, u, row, "yes", [[text("done")]], mcp_tools)
    assert events[-1]["type"] == "done" and any(e["type"] == "text" for e in events)
    assert "THE USER JUST SAID YES" not in llm.calls[0]["system"]



def test_done_event_reports_the_offer_decision_for_the_eval(session, chat, mcp_tools):
    """The eval prints these for failing runs, because the server logs did not show why a yes was not read as an offer."""
    u, row = chat
    q = "Should I raise the limit to ₹272 and add the Masala Dosa (Large)?"
    events, _ = say(session, u, row, "veg dosa under 200", [[text(q)]], mcp_tools)
    first = next(e for e in events if e["type"] == "done")["usage"]
    assert first["offer_detected"] is False and first["history_end"] == "empty"
    events, _ = say(session, u, row, "yes, go with the cheapest one", [[text("ok")]], mcp_tools)
    second = next(e for e in events if e["type"] == "done")["usage"]
    assert second["offer_detected"] is True and second["no_lookup"] is True
    assert second["history_end"].startswith("assistant:['text']:") and "add the Masala Dosa" in second["history_end"]


def test_the_final_reply_of_a_turn_with_tool_calls_is_saved_with_the_production_session_settings(engine, make_user):
    """Issue 25, the real cause. The app's sessions use expire_on_commit=False. The loop saved the history after the
    tool results and again at the end with the same list object, so the second assignment looked unchanged and the
    final reply (the agent's own question) was never stored. Next turn the model could not see its own offer."""
    from sqlalchemy.orm import Session
    with Session(engine, expire_on_commit=False) as s:
        u = make_user(budget=None)
        row = ChatSession(id="ses_prod", user_id=u.id, messages=[], gate={})
        s.add(row)
        s.commit()
        q = "Should I add the Masala Dosa (Large)?"
        list(run_turn(s, u, row, "veg dosa under 200", FakeLLM([[use("t1", "view_cart")], [text(q)]]), [] ))
    with Session(engine) as fresh:
        stored = fresh.get(ChatSession, "ses_prod").messages
    assert stored[-1]["role"] == "assistant" and stored[-1]["content"][-1]["text"] == q


def test_the_system_prompt_tells_the_model_about_hinglish_and_keeps_the_rules(session):
    from app.agent.prompt import SYSTEM_PROMPT
    assert "Hinglish" in SYSTEM_PROMPT and "ke andar" in SYSTEM_PROMPT
    assert "nothing is ordered without a clear yes" in SYSTEM_PROMPT


def test_the_prompt_makes_english_the_default_and_follows_the_latest_message(session):
    from app.agent.prompt import SYSTEM_PROMPT
    assert "English is the default" in SYSTEM_PROMPT
    assert "always gets an English reply" in SYSTEM_PROMPT
    assert "follow the latest one" in SYSTEM_PROMPT
