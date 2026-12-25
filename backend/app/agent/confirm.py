"""Deterministic handling of the clearest confirmations.

Placing an order is the step that matters most, and "did the user just say yes?" is easy to
decide for the plain cases. So when a preview is waiting and the user's whole message is a plain
agreement, the loop places the order itself (through the same gate and service checks as a model
call would pass). Above the high-value limit it asks for the exact amount, and places only when
the next message contains that amount. Anything else ("yes, but make it spicy", "make it two",
"what is the total?", a refusal) is left to the model.
"""
from __future__ import annotations

import re

_FILLER = r"(?:please|pls|thanks|thank you|now|then)"
_YES = (r"(?:yes|yeah|yep|yup|y|ok|okay|sure|confirm|confirmed|correct|proceed|go ahead|do it|go for it|"
        r"haan|haa|han|ha|haanji|ji haan|ji|theek hai|thik hai|theek|bilkul|chalega|kar do|kardo|karo|"
        r"हां|हाँ|हा|जी हां|जी हाँ|जी|ठीक है|बिल्कुल|चलेगा|कर दो|कर दीजिए|करो)")  # + Hinglish, Devanagari
_PLACE = r"(?:place|order|send)(?: the| this| my)?(?: order)?(?: it)?(?: kar do| kardo| karo)?"
_PLAIN_YES = re.compile(
    rf"^(?:{_YES}|{_PLACE})(?:[ ,.!]+(?:{_YES}|{_PLACE}|{_FILLER}))*[ ,.!]*$", re.I)
_W = r"(?<![\w\u0900-\u097f])"      # word edges that also work with Devanagari (\b treats vowel signs as non-letters)
_WE = r"(?![\w\u0900-\u097f])"
_AGREES = re.compile(_W + r"(yes|yeah|yep|yup|ok|okay|sure|confirm|confirmed|correct|right|proceed|go ahead|place|order|"
                     r"haan|han|ha|theek hai|thik hai|bilkul|kar do|kardo|karo|हां|हाँ|ठीक है|बिल्कुल|कर दो|करो)" + _WE, re.I)
_REFUSES = re.compile(_W + r"(no|not|don't|dont|do not|cancel|stop|wait|hold|change|instead|but|except|without|"
                      r"nahi|nahin|nhi|na|mat|ruko|rukiye|badlo|badal|lekin|par|magar|bina|chhodo|chodo|rehne do|"
                      r"नहीं|नही|मत|रुको|रुकिए|बदलो|लेकिन|पर|मगर|बिना|रहने दो|छोड़ो)" + _WE, re.I)


# Payment is simulated. The method is decided from the user's own words, in code, so a plain "yes" placed by
# code and an order placed by the model both use what the user asked for (default: pay on delivery).
_PAYMENT_WORDS = {
    "upi": re.compile(r"(?<![\w])(upi|gpay|g pay|google pay|phonepe|phone pe|paytm|bhim)(?![\w])", re.I),
    "card": re.compile(r"(?<![\w])(card|credit|debit)(?![\w])", re.I),
    "cod": re.compile(r"(?<![\w])(cash|cash on delivery|pay on delivery|pay at delivery|cod)(?![\w])|नकद", re.I),
}
PAYMENT_LABEL = {"cod": "pay on delivery", "upi": "UPI", "card": "card"}


def payment_from_text(text: str):
    """The payment method named in this message ("pay by UPI", "card please"), the last one if several, else None."""
    best, where = None, -1
    for method, rx in _PAYMENT_WORDS.items():
        for m in rx.finditer(text):
            if m.start() > where:
                best, where = method, m.start()
    return best


def is_plain_yes(text: str) -> bool:
    t = text.strip().lower()
    return bool(t) and len(t) <= 40 and bool(_PLAIN_YES.match(t))


_OFFER_YES = re.compile(rf"^{_YES}(?![\w\u0900-\u097f])", re.I)


def offered_question(messages: list[dict], text: str):
    """The agent's own last question, when this message is a yes to it (and no preview is waiting).

    Returns the text of the assistant's last message if it ended with a question and the user's
    reply starts with an agreement and carries no hedge ("yes, go with the cheapest one"), else None.
    The loop puts that question into the system prompt for this turn (issue 21 and 25)."""
    t = text.strip()
    if not t or len(t) > 80 or not _OFFER_YES.match(t) or _REFUSES.search(t):
        return None
    if not messages or messages[-1].get("role") != "assistant":
        return None
    content = messages[-1]["content"]
    said = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content if b.get("type") == "text")
    said = said.strip()
    return said[-600:] if said.endswith("?") else None


_LOOKUP = re.compile(
    r"\b(search|look for|look up|look at|find|show|list|check|browse|see|cheaper|different|else|other|another|more|"
    r"alternatives?|options?|similar|nearby|menu|"
    r"dikhaun|dikhao|dekhun|dekho|dhundu|dhoondu|dhundun|khojun|aur koi|doosra|dusra|sasta|alag)\b", re.I)
LOOKUP_TOOLS = ("search_restaurants", "get_menu")


def offer_needs_lookup(offer: str) -> bool:
    """True when the closing question itself offers to search or show something new.

    A yes to "Should I add the Masala Dosa to your cart?" or "Do you want to go with one of these?" never needs
    another search: the dishes and their ids are already in the conversation. A yes to "Shall I look for something
    cheaper?" does. Words in earlier sentences ("I couldn't find any dosa") do not count: see final_question."""
    return bool(_LOOKUP.search(final_question(offer)))


def final_question(offer: str) -> str:
    """Only the closing question: Genie's earlier sentences ("I couldn't find any dosa...") are not the offer."""
    parts = [p for p in re.split(r"(?<=[.!?:])\s+|\n+", offer.strip()) if p.strip()]
    return parts[-1] if parts else offer


def confirms_amount(text: str, total: int) -> bool:
    """An agreement that contains the exact total, e.g. 'Yes, I confirm the total of ₹3430'."""
    if len(text) > 200 or not _AGREES.search(text) or _REFUSES.search(text):
        return False
    numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text) if n.replace(",", "").isdigit()]
    return total in numbers


_ORDER_Q = re.compile(
    r"\b(place|placing|order|confirm|go ahead|proceed|total|checkout|check out|pay|payment|upi|cod|cash|card|"
    r"preview|looks? good|looks? right|correct|ready|submit|send it|okay|ok|right|good|fine|do it|everything|all set|sounds? good|works? for you|happy with|what you wanted|want it|this one|kar doon|karun|kar du|bhej|mangau|mangaun|"
    r"mangwa|confirm kar)\b|ऑर्डर|कर दूं|कर दूँ|भेज", re.I)


def last_question_is_other(messages: list[dict]) -> bool:
    """True when the agent's last message asks a question that is not about placing the order.

    A bare "yes" answers the last question. If that was "Should I empty the cart or keep it?", the waiting
    preview must not be placed by it (issue 23). The last question sentence counts wherever it sits: Genie often
    adds a statement after it ("... It currently holds 1 x Masala Dosa, ₹272."). A message with no question, or
    whose last question is about the order (place, total, payment, confirm), keeps the plain-yes path."""
    if not messages or messages[-1].get("role") != "assistant":
        return False
    content = messages[-1]["content"]
    said = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content if b.get("type") == "text")
    sentences = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", said.strip()) if p.strip()]
    questions = [p for p in sentences if p.endswith("?")]
    if not questions:
        return False
    return not _ORDER_Q.search(questions[-1])


def decide(text: str, gate: dict, messages: list[dict] | None = None):
    """What to do with this user message, or None to leave it to the model.

    ("place", args)            place the pending order now
    ("ask_total", pending)     ask for the exact amount (high-value order, first agreement)
    """
    pending, since = gate.get("pending"), gate.get("since_preview")
    if not pending or since is None or since < 1:
        return None
    if messages is not None and last_question_is_other(messages):
        return None  # the yes answers another question; the model handles it (issue 23)
    if not pending.get("high_value"):
        return ("place", {"confirmation_id": pending["confirmation_id"]}) if is_plain_yes(text) else None
    if since >= 2 and confirms_amount(text, pending["total"]):
        return ("place", {"confirmation_id": pending["confirmation_id"], "acknowledged_total": pending["total"]})
    if is_plain_yes(text) or confirms_amount(text, pending["total"]):
        return ("ask_total", pending)
    return None


def payment_text(payment) -> str:
    if not payment:
        return ""
    m = payment["method"]
    return "pay on delivery (simulated, no money moves)" if m == "cod" else f"{PAYMENT_LABEL[m]}, paid (simulated, no money moves)"


def placed_text(order: dict) -> str:
    lines = [f"- {i['quantity']} x {i['name']}: ₹{i['unit_price'] * i['quantity']}" for i in order["items"]]
    eta = order.get("eta_minutes_remaining")
    return "\n".join(["Your order is placed.", "", f"- Restaurant: {order['restaurant']['name']}", *lines,
                      f"- Total: ₹{order['total']}",
                      *([f"- Payment: {payment_text(order.get('payment'))}"] if order.get("payment") else []),
                      *([f"- ETA: about {eta} minutes"] if eta else []),
                      f"- Order id: {order['order_id']}"])


def ask_total_text(total: int, limit: int) -> str:
    return (f"The total is ₹{total}, above ₹{limit}, so I need you to confirm the exact amount. "
            f"Reply with it to place the order, for example: Yes, ₹{total}.")


def failed_text(message: str) -> str:
    return (f"I couldn't place the order: {message} Nothing was ordered. "
            f"Tell me if you'd like me to prepare a fresh preview.")
