"""Plain agreements to a waiting preview are handled in code; everything else reaches the model."""
import pytest
from sqlalchemy import func, select

from app.agent import confirm
from app.models import Confirmation, Order

from fakes import FakeLLM, text, use
from test_agent import chat, dish, mcp_tools, results, say  # noqa: F401  (fixtures and helpers)


@pytest.mark.parametrize("msg", [
    "yes", "Yes.", "YES!", "y", "yeah", "yep", "ok", "okay", "sure", "confirm", "confirmed", "yes please", "yes, please",
    "go ahead", "yes go ahead", "place it", "place the order", "place this order", "order it", "yes, place the order",
    "do it", "proceed", "ok go ahead", "yes confirm",
])
def test_plain_agreements_are_recognised(msg):
    assert confirm.is_plain_yes(msg)


@pytest.mark.parametrize("msg", [
    "", "no", "no thanks", "not yet", "wait", "cancel", "yes but make it spicy", "yes and add a coke", "yes, two of them",
    "make it two", "what is the total?", "yes, cancel it", "ok but cheaper", "yes " * 20, "can you place it later",
    "I said yes to the other one", "yes, change the restaurant",
])
def test_anything_else_is_left_to_the_model(msg):
    assert not confirm.is_plain_yes(msg)


@pytest.mark.parametrize("msg,ok", [
    ("Yes, I confirm the total of ₹3430.", True), ("yes 3430", True), ("ok, 3,430", True), ("Confirm ₹3430", True),
    ("yes", False), ("yes ₹3000", False), ("no, 3430 is too much", False), ("yes but change it, 3430", False),
    ("cancel, 3430", False),
])
def test_amount_confirmation_needs_the_exact_total_and_no_hedging(msg, ok):
    assert confirm.confirms_amount(msg, 3430) is ok


def test_a_plain_yes_places_the_order_without_calling_the_model(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "order the cheapest", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)], [use("t2", "preview_order")], [text("Place it?")],
    ], mcp_tools)
    events, llm = say(session, u, row, "yes", [], mcp_tools)  # an empty script: any model call would fail
    assert llm.calls == []
    placed = results(events, "place_order")[0]
    assert placed["ok"] and placed["result"]["status"] == "PLACED"
    assert [e["type"] for e in events] == ["tool_call", "tool_result", "text", "cart", "done"]
    assert session.scalar(select(func.count()).select_from(Order)) == 1
    reply = next(e["text"] for e in events if e["type"] == "text")
    assert placed["result"]["order_id"] in reply and d.name in reply
    assert events[-2]["cart"]["empty"] is True and row.gate["pending"] is None
    # the next turn's model sees the order id in the history, so "cancel it" can work
    _, llm = say(session, u, row, "cancel it", [[text("ok")]], mcp_tools)
    assert placed["result"]["order_id"] in str(llm.calls[0]["messages"])


def test_the_code_path_still_goes_through_the_gate_and_the_service(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "order the cheapest", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)], [use("t2", "preview_order")], [text("Place it?")],
    ], mcp_tools)
    session.query(Confirmation).update({Confirmation.expires_at: Confirmation.created_at})  # expire the preview
    session.commit()
    events, llm = say(session, u, row, "yes", [], mcp_tools)
    assert llm.calls == [] and results(events, "place_order")[0]["ok"] is False
    assert session.scalar(select(func.count()).select_from(Order)) == 0
    assert "couldn't place" in next(e["text"] for e in events if e["type"] == "text")
    assert row.gate["pending"] is None  # a dead preview does not stay pending


def test_a_yes_with_a_change_goes_to_the_model(session, chat, mcp_tools):
    u, row = chat
    d = dish(session)
    say(session, u, row, "order the cheapest", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)], [use("t2", "preview_order")], [text("Place it?")],
    ], mcp_tools)
    events, llm = say(session, u, row, "yes but make it two", [
        [use("t3", "add_to_cart", dish_id=d.id, quantity=2, mode="set")], [text("Updated to two. Place it?")],
    ], mcp_tools)
    assert len(llm.calls) == 2 and not results(events, "place_order")
    assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_a_plain_yes_with_nothing_pending_goes_to_the_model(session, chat, mcp_tools):
    u, row = chat
    events, llm = say(session, u, row, "yes", [[text("Yes to what?")]], mcp_tools)
    assert len(llm.calls) == 1 and not results(events, "place_order")


def test_high_value_orders_are_confirmed_in_code_in_two_steps(session, chat, mcp_tools):
    u, row = chat
    d = dish(session, expensive=True)
    qty = 20
    total = d.price * qty
    assert total > 2000
    say(session, u, row, "20 of the priciest", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=qty)], [use("t2", "preview_order")], [text("Place it?")],
    ], mcp_tools)

    events, llm = say(session, u, row, "yes", [], mcp_tools)  # first agreement: ask for the amount, no tools
    assert llm.calls == [] and not results(events, "place_order")
    assert f"₹{total}" in next(e["text"] for e in events if e["type"] == "text")
    assert session.scalar(select(func.count()).select_from(Order)) == 0

    events, llm = say(session, u, row, "yes", [], mcp_tools)  # a bare yes again is not the exact amount
    assert llm.calls == [] and not results(events, "place_order")

    events, llm = say(session, u, row, f"Yes, I confirm the total of ₹{total}.", [], mcp_tools)
    assert llm.calls == [] and results(events, "place_order")[0]["ok"] is True
    assert session.scalar(select(func.count()).select_from(Order)) == 1


def test_a_wrong_amount_does_not_place_a_high_value_order(session, chat, mcp_tools):
    u, row = chat
    d = dish(session, expensive=True)
    say(session, u, row, "20 of the priciest", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=20)], [use("t2", "preview_order")], [text("Place it?")],
    ], mcp_tools)
    say(session, u, row, "yes", [], mcp_tools)
    events, llm = say(session, u, row, "yes, ₹100", [[text("That is not the total.")]], mcp_tools)  # reaches the model
    assert len(llm.calls) == 1 and not results(events, "place_order")
    assert session.scalar(select(func.count()).select_from(Order)) == 0


def _asked(text):
    return [{"role": "user", "content": "veg dosa under 200"},
            {"role": "assistant", "content": [{"type": "text", "text": text}]}]


@pytest.mark.parametrize("reply", ["yes", "yes, go with the cheapest one", "Yeah sure", "ok do it", "yes please"])
def test_a_yes_to_the_agents_question_is_recognised(reply):
    q = "Should I raise the limit to ₹272 and add the Masala Dosa (Large)?"
    assert confirm.offered_question(_asked(q), reply) == q


@pytest.mark.parametrize("reply", ["yes but make it two", "no", "what is the total?", "yes, instead the other one", "x" * 90])
def test_hedged_refused_or_unrelated_replies_are_not_a_yes_to_the_offer(reply):
    assert confirm.offered_question(_asked("Should I raise the limit?"), reply) is None


def test_no_offer_when_the_agents_last_message_was_not_a_question_or_the_user_spoke_last():
    assert confirm.offered_question(_asked("Added it to your cart."), "yes") is None
    assert confirm.offered_question([{"role": "user", "content": "hi"}], "yes") is None
    assert confirm.offered_question([], "yes") is None


@pytest.mark.parametrize("offer,needs_lookup", [
    ("Should I raise the limit to ₹272 and add the Masala Dosa (Large) from Sweet Corner 85?", False),
    ("Should I add it to your cart?", False),
    ("Should I replace your cart with this one?", False),
    ("Do you want to go with one of these?", False),
    ("Do you want the Masala Dosa (Large)?", False),
    ("Shall I look for something else under ₹200?", True),
    ("Want me to search another city?", True),
    ("Would you like to see the menu?", True),
    ("Do you want something cheaper?", True),
    ("Anything else?", True),
])
def test_only_questions_that_offer_a_new_lookup_keep_the_lookup_tools(offer, needs_lookup):
    assert confirm.offer_needs_lookup(offer) is needs_lookup


@pytest.mark.parametrize("reply", [
    "I couldn't find any veg dosa under ₹200. The cheapest ones cost ₹272:\n- Sweet Corner 85: Masala Dosa, ₹272, rated 4.6\n"
    "Should I add the ₹272 Masala Dosa from Sweet Corner 85 to your cart, even though it's over ₹200?",
    "No veg dosa in Bengaluru is under ₹200. The cheapest is ₹272. I looked at the menu and checked the list.\n\n"
    "Should I raise the dish limit to ₹272 and add it to your cart?",
    "Bengaluru has no veg dosa under ₹200. Should I go over your ₹200 limit and add it to your cart?",
])
def test_the_earlier_sentences_of_the_reply_do_not_decide_whether_the_offer_is_an_action(reply):
    assert confirm.offer_needs_lookup(reply) is False


def test_the_final_question_is_what_counts_for_a_lookup_offer():
    assert confirm.offer_needs_lookup("I will add it. Shall I look for something else?") is True
    assert confirm.offer_needs_lookup("I looked and could not find one. Do you want to go with the cheapest?") is False


@pytest.mark.parametrize("msg", [
    "haan", "Haan.", "haan kar do", "theek hai", "ji haan", "bilkul", "chalega", "kar do", "order kar do", "haan, order kar do",
    "ok theek hai", "han", "ji",
])
def test_plain_hinglish_agreements_are_recognised(msg):
    assert confirm.is_plain_yes(msg)


@pytest.mark.parametrize("msg", [
    "nahi", "haan nahi", "ruko", "rehne do", "haan par sasta wala", "theek hai lekin do karo", "kar do cancel",
    "haan, aur ek coke", "mat karo", "bina onion ke kar do", "haan " * 12,
])
def test_hinglish_hedges_and_refusals_are_left_to_the_model(msg):
    assert not confirm.is_plain_yes(msg)


def test_hinglish_amount_confirmation():
    assert confirm.confirms_amount("haan, 3430 theek hai", 3430)
    assert not confirm.confirms_amount("nahi, 3430 bahut zyada hai", 3430)
    assert not confirm.confirms_amount("haan par 3000", 3430)


def test_a_hinglish_yes_to_the_agents_own_question_is_an_offer_answer():
    asked = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "Kya main limit 272 kar dun?"}]
    assert confirm.offered_question(asked, "haan, theek hai")
    assert confirm.offered_question(asked, "kar do")
    assert confirm.offered_question(asked, "haan par sasta wala") is None
    assert confirm.offered_question(asked, "nahi") is None


def test_a_hinglish_question_that_offers_a_lookup_needs_the_tools():
    assert confirm.offer_needs_lookup("Kuch sasta dikhaun?")
    assert confirm.offer_needs_lookup("Doosra restaurant dekhun?")
    assert not confirm.offer_needs_lookup("Kya main ise cart mein daal dun?")


@pytest.mark.parametrize("msg", ["हां", "हाँ कर दो", "हां कर दो", "ठीक है", "जी हां", "बिल्कुल", "कर दो", "जी"])
def test_plain_devanagari_agreements_are_recognised(msg):
    assert confirm.is_plain_yes(msg)


@pytest.mark.parametrize("msg", ["नहीं", "हां नहीं", "रुको", "हां लेकिन सस्ता वाला", "ठीक है पर दो करो", "कर दो रद्द"])
def test_devanagari_hedges_and_refusals_are_left_to_the_model(msg):
    assert not confirm.is_plain_yes(msg)


def test_devanagari_answers_to_the_agents_own_question():
    asked = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "क्या मैं लिमिट 272 कर दूँ?"}]
    assert confirm.offered_question(asked, "हां कर दो")
    assert confirm.offered_question(asked, "ठीक है")
    assert confirm.offered_question(asked, "हां लेकिन सस्ता वाला") is None
    assert confirm.offered_question(asked, "नहीं") is None
    assert confirm.confirms_amount("हां, 3430 ठीक है", 3430)
    assert not confirm.confirms_amount("नहीं, 3430 ज्यादा है", 3430)


@pytest.mark.parametrize("msg,method", [
    ("pay by UPI", "upi"), ("yes, GPay please", "upi"), ("I'll pay with card", "card"), ("debit card", "card"),
    ("cash on delivery", "cod"), ("pay on delivery", "cod"), ("upi no wait, card", "card"), ("card, no, cash", "cod"),
    ("yes", None), ("veg biryani under 300", None), ("a discard pile", None),
])
def test_payment_method_is_read_from_the_users_words(msg, method):
    assert confirm.payment_from_text(msg) == method


def _preview(session, u, row, mcp_tools):
    d = dish(session)
    say(session, u, row, "order the cheapest", [
        [use("t1", "add_to_cart", dish_id=d.id, quantity=1)], [use("t2", "preview_order")], [text("Place it?")],
    ], mcp_tools)
    return d


def test_a_plain_yes_placed_by_code_uses_the_payment_the_user_named_earlier(session, chat, mcp_tools):
    u, row = chat
    _preview(session, u, row, mcp_tools)
    say(session, u, row, "pay by UPI", [[text("Noted: UPI, simulated. Place it?")]], mcp_tools)
    events, llm = say(session, u, row, "yes", [], mcp_tools)
    placed = results(events, "place_order")[0]
    assert llm.calls == [] and placed["ok"]
    assert placed["result"]["payment"]["method"] == "upi" and placed["result"]["payment"]["status"] == "PAID"
    assert next(e for e in events if e["type"] == "tool_call")["input"]["payment_method"] == "upi"
    assert "Payment: UPI, paid (simulated" in next(e["text"] for e in events if e["type"] == "text")
    assert row.gate["payment_method"] is None   # used once, then forgotten


def test_without_a_named_method_the_order_is_pay_on_delivery_even_if_the_model_asks_for_card(session, chat, mcp_tools):
    u, row = chat
    _preview(session, u, row, mcp_tools)
    cid = row.gate["pending"]["confirmation_id"]
    events, _ = say(session, u, row, "yes, but make it quick", [
        [use("t3", "place_order", confirmation_id=cid, payment_method="card")], [text("done")]], mcp_tools)
    placed = results(events, "place_order")[0]
    assert placed["ok"] and placed["result"]["payment"]["method"] == "cod"


def test_the_model_cannot_swap_the_method_the_user_named(session, chat, mcp_tools):
    u, row = chat
    _preview(session, u, row, mcp_tools)
    cid = row.gate["pending"]["confirmation_id"]
    events, _ = say(session, u, row, "yes, pay by UPI but quickly", [
        [use("t3", "place_order", confirmation_id=cid, payment_method="card")], [text("done")]], mcp_tools)
    assert results(events, "place_order")[0]["result"]["payment"]["method"] == "upi"


def test_the_prompt_mentions_a_named_payment_and_says_payment_is_simulated(session, chat, mcp_tools):
    u, row = chat
    from app.agent.prompt import SYSTEM_PROMPT, build_system_prompt
    assert "Payment is simulated" in SYSTEM_PROMPT
    assert "pay by UPI" in build_system_prompt(u, {"payment_method": "upi"})
    assert "PAYMENT\nThe user asked" not in build_system_prompt(u, {})


def test_reply_language_is_decided_in_code_from_the_latest_message(chat):
    from app.agent.prompt import build_system_prompt, reply_language
    u, _ = chat
    assert reply_language("chicken biryani for two") == "english"
    assert reply_language("make it two") == "english"
    assert reply_language("they do not have it, what can I do") == "english"
    assert reply_language("yes") == "english"
    assert reply_language("ek masala dosa chahiye, 200 ke andar") == "hinglish"
    assert reply_language("haan par sasta wala") == "hinglish"
    assert reply_language("एक मसाला डोसा चाहिए") == "hindi"
    assert "REPLY LANGUAGE FOR THIS TURN: English" in build_system_prompt(u, {}, latest="chicken biryani for two")
    assert "Devanagari" in build_system_prompt(u, {}, latest="एक डोसा")
    assert "REPLY LANGUAGE" not in build_system_prompt(u, {})


def test_the_prompt_carries_the_time_of_day_list_only_when_there_is_one(chat):
    from app.agent.prompt import build_system_prompt
    u, _ = chat
    now = {"period": "lunch", "time_ist": "13:05", "suggestions": [
        {"dish_id": "D0001", "name": "Masala Dosa", "price": 120, "rating": 4.5,
         "restaurant": {"id": "R001", "name": "Dosa House"}}]}
    p = build_system_prompt(u, {}, now=now)
    assert "TIME OF DAY" in p and "13:05" in p and "lunch time" in p and "D0001" in p
    assert "Never add one to the cart" in p and "changes no rule" in p
    assert "TIME OF DAY" not in build_system_prompt(u, {})
    assert "TIME OF DAY" not in build_system_prompt(u, {}, now={"period": "lunch", "time_ist": "13:05", "suggestions": []})


def test_prompt_tells_the_model_a_hidden_dish_exists(chat):
    from app.agent.prompt import build_system_prompt
    u, _ = chat
    p = build_system_prompt(u, {})
    assert "hidden_for_your_profile" in p and "never that it is not on Twiggy" in p


# --- issue 23: a bare yes must not place a waiting preview when it answers another question -------------------

def _a(text):
    return [{"role": "user", "content": "x"}, {"role": "assistant", "content": [{"type": "text", "text": text}]}]


@pytest.mark.parametrize("last,other", [
    ("Do you want me to empty the cart or keep it?", True),
    ("Should I look for something cheaper?", True),
    ("Would you like a different dessert instead?", True),
    ("Shall I place this order?", False),
    ("Total is ₹409. Want me to go ahead?", False),
    ("Here is your preview. Reply yes to confirm.", False),     # no question mark: unchanged
    ("Pay by UPI or cash, and shall I proceed?", False),
    ("Kya main order kar doon?", False),
    ("Should I empty the cart or keep it? It currently holds 1 x Masala Dosa (Large) from Sweet Corner 85, ₹272.", True),
    ("Should I empty the cart or keep it?\nIt holds 1 x Masala Dosa, total ₹272.", True),
    ("Want it spicier? Total: ₹272. Shall I place this order?", False),
    ("Keep the ₹272 dosa or empty the cart?", True),
    ("Is that okay?", False),
    ("Does everything look right?", False),
])
def test_last_question_decides_whether_a_bare_yes_is_for_the_preview(last, other):
    from app.agent import confirm
    assert confirm.last_question_is_other(_a(last)) is other
    gate = {"pending": {"confirmation_id": "cnf_x", "total": 409, "high_value": False}, "since_preview": 1}
    decision = confirm.decide("yes", gate, _a(last))
    assert (decision is None) is other


def test_decide_without_history_behaves_as_before():
    from app.agent import confirm
    gate = {"pending": {"confirmation_id": "cnf_x", "total": 409, "high_value": False}, "since_preview": 1}
    assert confirm.decide("yes", gate)[0] == "place"
    assert confirm.decide("yes", gate, [])[0] == "place"
