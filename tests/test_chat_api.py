import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.main import create_app

from fakes import FakeLLM, text, use


def make_client(engine, script):
    app = create_app(session_factory=sessionmaker(engine, expire_on_commit=False), engine=engine)
    holder = {"llm": FakeLLM(script)}
    app.state.llm_factory = lambda: holder["llm"]
    return TestClient(app), holder


def token(c, **profile):
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
    return c.post("/api/eval/token", json=body).json()["token"]


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}


def events(response):
    out = []
    for chunk in response.text.split("\n\n"):
        data = [l for l in chunk.split("\n") if l.startswith("data:")]
        if data:
            out.append(json.loads(data[0][5:]))
    return out


def test_chat_requires_a_token(engine):
    c, _ = make_client(engine, [])
    assert c.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_chat_is_unavailable_without_an_api_key(engine, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    app = create_app(session_factory=sessionmaker(engine, expire_on_commit=False), engine=engine)  # real factory
    c = TestClient(app)
    r = c.post("/api/chat", headers=auth(token(c)), json={"message": "hi"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "CHAT_UNAVAILABLE"
    assert c.get("/api/chat/status").json() == {"enabled": False}


def test_streams_session_text_cart_and_done(engine):
    c, _ = make_client(engine, [[text("Hello there")]])
    r = c.post("/api/chat", headers=auth(token(c)), json={"message": "hi"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    ev = events(r)
    assert ev[0]["type"] == "session" and ev[0]["session_id"].startswith("ses_")
    assert "".join(e["text"] for e in ev if e["type"] == "text") == "Hello there"
    assert ev[-1]["type"] == "done" and ev[-2]["type"] == "cart" and ev[-2]["cart"]["empty"] is True


def test_session_continues_and_history_replays(engine):
    c, holder = make_client(engine, [[text("one")], [text("two")]])
    tok = token(c)
    sid = events(c.post("/api/chat", headers=auth(tok), json={"message": "first"}))[0]["session_id"]
    c.post("/api/chat", headers=auth(tok), json={"message": "second", "session_id": sid})
    sent = holder["llm"].calls[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    h = c.get(f"/api/chat/{sid}", headers=auth(tok)).json()
    assert [m["text"] for m in h["messages"]] == ["first", "one", "second", "two"]


def test_other_users_cannot_read_or_continue_a_session(engine):
    c, _ = make_client(engine, [[text("a")], [text("b")]])
    sid = events(c.post("/api/chat", headers=auth(token(c)), json={"message": "mine"}))[0]["session_id"]
    other = token(c)
    assert c.get(f"/api/chat/{sid}", headers=auth(other)).status_code == 404
    assert c.post("/api/chat", headers=auth(other), json={"message": "x", "session_id": sid}).status_code == 404


def test_daily_limit_caps_llm_spend(engine, monkeypatch):
    monkeypatch.setenv("CHAT_MAX_TURNS_PER_DAY", "2")
    c, _ = make_client(engine, [[text("a")], [text("b")], [text("c")]])
    tok = token(c)
    assert c.post("/api/chat", headers=auth(tok), json={"message": "1"}).status_code == 200
    assert c.post("/api/chat", headers=auth(tok), json={"message": "2"}).status_code == 200
    r = c.post("/api/chat", headers=auth(tok), json={"message": "3"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "CHAT_LIMIT"


def test_message_length_is_bounded(engine):
    c, _ = make_client(engine, [])
    r = c.post("/api/chat", headers=auth(token(c)), json={"message": "x" * 1001})
    assert r.status_code == 422


def test_tool_use_over_http_updates_the_cart_event(engine):
    c, _ = make_client(engine, [[use("t1", "search_restaurants", dish_query="biryani", limit=1)], [text("Found one.")]])
    ev = events(c.post("/api/chat", headers=auth(token(c, diet="nonveg", city="Hyderabad")), json={"message": "biryani?"}))
    kinds = [e["type"] for e in ev]
    assert kinds[:4] == ["session", "tool_call", "tool_result", "cart"]
    assert ev[2]["ok"] is True and ev[2]["result"]["count"] == 1


def test_home_page_is_served(engine):
    c, _ = make_client(engine, [])
    r = c.get("/")
    assert r.status_code == 200 and "Twiggy" in r.text
