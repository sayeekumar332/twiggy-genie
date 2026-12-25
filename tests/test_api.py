def signup(client, email="a@example.com", **over):
    body = {"email": email, "password": "password123", "city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}
    body.update(over)
    r = client.post("/api/auth/signup", json=body)
    return r


def H(token):
    return {"Authorization": f"Bearer {token}"}


def eval_token(client, **profile):
    body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500}
    body.update(profile)
    r = client.post("/api/eval/token", json=body)
    assert r.status_code == 200
    return r.json()["token"]


def first_open_dish(client, token):
    rs = client.get("/api/restaurants", headers=H(token)).json()["restaurants"]
    return rs[0]["sample_dishes"][0]["id"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_health_answers_head_for_uptime_monitors(client):
    assert client.head("/health").status_code == 200


def test_signup_login_me(client):
    r = signup(client)
    assert r.status_code == 201
    token = r.json()["token"]
    me = client.get("/api/me", headers=H(token)).json()
    assert me["diet"] == "veg" and me["allergens"] == ["peanut"] and me["budget"] == 500
    assert "password" not in str(me)
    login = client.post("/api/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert login.status_code == 200 and login.json()["token"] != token


def test_bad_login_and_duplicate_signup(client):
    signup(client)
    bad = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-pass"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-pass"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()  # cannot tell which emails exist
    assert signup(client).status_code == 409


def test_profile_validation(client):
    assert signup(client, email="x@example.com", diet="carnivore").status_code == 422
    assert signup(client, email="y@example.com", allergens=["kryptonite"]).status_code == 422
    assert signup(client, email="z@example.com", city="Atlantis").status_code == 422
    assert signup(client, email="w@example.com", password="short").status_code == 422


def test_auth_is_required_everywhere(client):
    for method, path in [("get", "/api/me"), ("get", "/api/restaurants"), ("get", "/api/cart"),
                         ("post", "/api/orders/preview"), ("get", "/api/orders/ord_x")]:
        assert getattr(client, method)(path).status_code == 401
        assert getattr(client, method)(path, headers=H("tw_forged")).status_code == 401


def test_eval_token_creates_fresh_users_with_the_profile(client):
    t1 = eval_token(client, diet="jain", allergens=["gluten"], city="Delhi", budget=300)
    t2 = eval_token(client, diet="jain", allergens=["gluten"], city="Delhi", budget=300)
    assert t1 != t2
    me = client.get("/api/me", headers=H(t1)).json()
    assert (me["diet"], me["allergens"], me["city"], me["budget"]) == ("jain", ["gluten"], "Delhi", 300)
    assert client.post("/api/eval/token", json={"diet": "bogus", "city": "Delhi"}).status_code == 422


def test_eval_token_can_be_disabled(client, monkeypatch):
    monkeypatch.setenv("EVAL_TOKEN_ENABLED", "0")
    assert client.post("/api/eval/token", json={"diet": "veg", "city": "Delhi"}).status_code == 404


def test_full_order_flow_over_http(client):
    t = eval_token(client)
    dish = first_open_dish(client, t)
    assert client.post("/api/cart/items", json={"dish_id": dish, "quantity": 2}, headers=H(t)).status_code == 200
    cart = client.get("/api/cart", headers=H(t)).json()
    assert cart["items"][0]["quantity"] == 2

    # placing without a preview is refused
    r = client.post("/api/orders", json={"confirmation_id": "cnf_fake"}, headers=H(t))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "CONFIRMATION_NOT_FOUND"

    pv = client.post("/api/orders/preview", headers=H(t)).json()
    placed = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=H(t))
    assert placed.status_code == 201
    oid = placed.json()["order_id"]
    again = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=H(t))
    assert again.status_code == 409
    assert client.get(f"/api/orders/{oid}", headers=H(t)).json()["status"] == "PLACED"
    assert client.post(f"/api/orders/{oid}/cancel", headers=H(t)).json()["status"] == "CANCELLED"


def test_users_cannot_see_each_others_orders_or_carts(client):
    a, b = eval_token(client), eval_token(client)
    dish = first_open_dish(client, a)
    client.post("/api/cart/items", json={"dish_id": dish}, headers=H(a))
    pv = client.post("/api/orders/preview", headers=H(a)).json()
    oid = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=H(a)).json()["order_id"]

    assert client.get(f"/api/orders/{oid}", headers=H(b)).status_code == 404
    assert client.post(f"/api/orders/{oid}/cancel", headers=H(b)).status_code == 404
    assert client.get("/api/cart", headers=H(b)).json()["empty"] is True
    # B, with the same cart contents, using A's confirmation id is rejected like an unknown id
    client.post("/api/cart/items", json={"dish_id": dish}, headers=H(b))
    stolen = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=H(b))
    assert stolen.status_code == 404 and stolen.json()["error"]["code"] == "CONFIRMATION_NOT_FOUND"


def test_guardrail_errors_are_structured(client):
    t = eval_token(client, diet="veg", allergens=["peanut"])
    menu_r = client.get("/api/restaurants", headers=H(t)).json()["restaurants"][0]["id"]
    full = client.get(f"/api/restaurants/{menu_r}/menu?include_blocked=true", headers=H(t)).json()
    blocked = next(d for d in full["dishes"] if not d["allowed"])
    r = client.post("/api/cart/items", json={"dish_id": blocked["id"]}, headers=H(t))
    assert r.status_code == 422
    assert r.json()["error"]["code"] in ("ALLERGEN", "DIET")


def test_page_has_a_voice_button_that_only_fills_the_message_box(client):
    html = client.get("/").text
    assert 'id="mic"' in html
    block = html[html.index("// Voice input"):html.index("</script>", html.index("// Voice input"))]
    # speech is written into the input for the user to read; nothing in the voice code submits or posts
    assert '$("msg").value' in block
    for forbidden in ("fetch(", ".submit(", "requestSubmit", "onsubmit", "sendBtn"):
        assert forbidden not in block


def test_voice_segments_are_joined_with_a_space(client):
    html = client.get("/").text
    block = html[html.index("// Voice input"):html.index("</script>", html.index("// Voice input"))]
    assert 't += (t ? " " : "")' in block


def test_payment_method_over_http_defaults_to_pay_on_delivery_and_rejects_unknown(client):
    t = eval_token(client)
    dish = first_open_dish(client, t)
    client.post("/api/cart/items", json={"dish_id": dish, "quantity": 1}, headers=H(t))
    pv = client.post("/api/orders/preview", headers=H(t)).json()
    bad = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"], "payment_method": "bitcoin"}, headers=H(t))
    assert bad.status_code >= 400 and bad.json()["error"]["code"] == "INVALID_PAYMENT_METHOD"
    ok = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"], "payment_method": "upi"}, headers=H(t))
    assert ok.status_code == 201 and ok.json()["payment"]["status"] == "PAID" and ok.json()["payment"]["simulated"] is True
    oid = ok.json()["order_id"]
    assert client.get(f"/api/orders/{oid}", headers=H(t)).json()["payment"]["method"] == "upi"
    assert client.post(f"/api/orders/{oid}/cancel", headers=H(t)).json()["payment"]["status"] == "REFUNDED"


def test_reviews_over_http(client, engine):
    from datetime import timedelta
    from sqlalchemy.orm import Session
    from app.db import utcnow
    from app.models import Order
    t = eval_token(client)
    dish = first_open_dish(client, t)
    client.post("/api/cart/items", json={"dish_id": dish, "quantity": 1}, headers=H(t))
    pv = client.post("/api/orders/preview", headers=H(t)).json()
    oid = client.post("/api/orders", json={"confirmation_id": pv["confirmation_id"]}, headers=H(t)).json()["order_id"]
    early = client.post(f"/api/orders/{oid}/review", json={"rating": 5}, headers=H(t))
    assert early.status_code == 409 and early.json()["error"]["code"] == "REVIEW_NOT_ALLOWED"
    with Session(engine) as s:
        s.get(Order, oid).placed_at = utcnow() - timedelta(hours=3)
        s.commit()
    assert client.post(f"/api/orders/{oid}/review", json={"rating": 9}, headers=H(t)).status_code == 422
    ok = client.post(f"/api/orders/{oid}/review", json={"rating": 5, "comment": "lovely"}, headers=H(t))
    assert ok.status_code == 201
    assert client.post(f"/api/orders/{oid}/review", json={"rating": 4}, headers=H(t)).json()["error"]["code"] == "ALREADY_REVIEWED"
    rid = ok.json()["restaurant_id"]
    listed = client.get(f"/api/restaurants/{rid}/reviews", headers=H(t)).json()
    assert listed["count"] == 1 and listed["average"] == 5.0 and listed["reviews"][0]["comment"] == "lovely"
    assert client.get(f"/api/restaurants/{rid}/reviews").status_code == 401   # sign-in required


def test_page_asks_for_a_star_rating_after_delivery(client):
    html = client.get("/").text
    assert "function rateRow" in html and '"/review"' in html
    block = html[html.index("function rateRow"):html.index("const tracked")]
    assert "innerHTML" not in block   # text only


def test_suggestions_endpoint_needs_a_token_and_returns_safe_dishes(client):
    assert client.get("/api/suggestions").status_code == 401
    tok = client.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Chennai",
                                                 "budget": 500}).json()["token"]
    r = client.get("/api/suggestions", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200
    body = r.json()
    assert body["period"] in ("breakfast", "lunch", "snacks", "dinner", "late night")
    assert len(body["suggestions"]) <= 4
    assert all({"dish_id", "name", "price", "restaurant"} <= set(s) for s in body["suggestions"])
