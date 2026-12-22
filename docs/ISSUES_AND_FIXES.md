# Issues we hit and how we fixed them

A running log of real problems found while building and deploying Twiggy Genie: what we saw, why it happened, what we changed, and how we know it stays fixed. Each fix has a test unless noted.

| # | Date | Area | Problem | Status |
|---|------|------|---------|--------|
| 1 | 21 Dec | Deploy | Seed crashed on Postgres (foreign key) | Fixed, regression test |
| 2 | 21 Dec | Deploy | Render build needed a full Python version | Fixed (config) |
| 3 | 21 Dec | Monitoring | Uptime monitor reported 401 on `/health` | Fixed, regression test |
| 4 | 22 Dec | Agent | Anthropic API 400 on thinking blocks | Fixed, regression test |
| 5 | 22 Dec | Agent | Model re-previewed after "yes" instead of placing | Fix in review, live check pending |
| 6 | 22 Dec | Agent | Duplicate add and markdown noise in replies | Fix in review (prompt) |
| 7 | 22 Dec | Tests | Biryani search returned 0 in Bengaluru | Test was wrong, not the code |
| 8 | 22 Dec | UI | Red `add_to_cart` looked like a bug | Guardrail working as designed |

## 1. Seed failed on Postgres: ForeignKeyViolation

**Seen:** first Render deploy failed while seeding. The log showed a foreign key violation inserting dishes.
**Cause:** SQLite (our tests and local runs) does not enforce foreign keys by default; Postgres does. The seed added restaurants and dishes in one batch, and the models declare no `relationship()`, so SQLAlchemy had no reason to order the inserts.
**Fix:** `session.flush()` after the restaurants and before the dishes.
**Guard:** `test_seed_respects_foreign_keys` seeds with `PRAGMA foreign_keys=ON`. It fails without the fix and passes with it.
**Lesson:** SQLite-only tests can hide production-only constraints. Tests now enforce foreign keys.

## 2. Render build: Python version

**Seen:** the build needs a fully qualified Python version.
**Fix:** `PYTHON_VERSION=3.13.5` set on the Render service, plus a `.python-version` file in the repo.

## 3. Uptime monitor: false "Down" with 401

**Seen:** UptimeRobot opened an incident with `401 Unauthorized` although the app was healthy.
**Cause:** the monitor probes with `HEAD`. `/health` only answered `GET`, so `HEAD` fell through to the MCP app mounted at `/`, which requires a bearer token.
**Fix:** `/health` accepts `GET` and `HEAD`.
**Guard:** `test_health_answers_head_for_uptime_monitors`. Confirmed live with `curl -I` (HTTP 200); the monitor went back to Up.
**Why it matters:** the free Render instance sleeps without pings, so the monitor must work.

## 4. Anthropic API 400: "each thinking block must contain thinking"

**Seen:** in the live chat, the first model call worked (search, add to cart), but the follow-up call after the tool results failed with a 400.
**Cause:** the model returns `thinking` blocks with a `signature`. When a turn uses tools, those blocks must be sent back unchanged. Our stream parser ignored the thinking and signature deltas, so we sent back empty blocks.
**Fix:** the parser now accumulates `thinking_delta` and `signature_delta`, and passes `redacted_thinking` through as received. Thinking is never shown to the user.
**Guard:** a stream-parser regression test using the event format.
**Note:** the first retry still failed because it hit the previous instance a few seconds before the new deploy went live. We checked the deploy time against the screenshot time before concluding the fix was wrong.

## 5. Model re-previewed after "yes" instead of placing the order

**Seen:** live chat. After the preview ("Should I place this order?") the user said "yes". The model called `view_cart` and `preview_order` again and asked again. No order was placed.
**What was and was not at fault:**
- The code gate did its job. It only refuses `place_order` too early, and the model never called it.
- The failure was the model's judgement. The prompt said what to do before the user's answer, not what to do with it. The confirmation id was only in an earlier tool result in the history.
**Fix:**
- The loop stores the pending confirmation id and total when a preview succeeds, and clears them on `add_to_cart` and `place_order`.
- The system prompt for the next turn gets a CURRENT STATE note: a preview is waiting, the user's message is the answer, call `place_order` with this id on a yes, do not preview again. High-value orders (above ₹2,000) get the two-step wording.
- The prompt now states explicitly that the reply to a preview is the answer.
**What stays in code:** the service still validates the id (bound to user and cart, 5-minute TTL, single use, another user's id is reported as not found). The note is a hint, not authority.
**Guard:** tests check the note appears when a preview is pending and is gone after placing or changing the cart. Removing the note makes them fail.
**Status:** unit tests pass; live re-test pending.
**Known limitation:** whether a message really is a "yes" is the model's call. Code guarantees only that the user spoke after the preview. The evals measure the rest.

## 6. Duplicate add and markdown noise

**Seen:** the model tried to add a dish that was already in the cart (refused by the budget check), and replies showed literal `**` because the UI renders plain text.
**Fix (prompt):** check the cart before adding; reply in plain text.
**Why plain text and not a markdown renderer:** the UI uses `textContent` only, so model output can never inject HTML.

## 7. A "failing" test that was a dataset fact

**Seen:** a search test for biryani in Bengaluru returned 0.
**Cause:** the dataset has biryani only in Hyderabad, Chennai and Mumbai. The code was right.
**Fix:** the test uses Hyderabad. This also shapes the evals: city matters for dish availability.

## 8. A red tool call that was correct

**Seen:** a red `add_to_cart` in the trace.
**Cause:** the cart already held one ₹286 biryani and the budget was ₹500; a second would be ₹572. The budget guardrail refused it, and the model told the user so.
**Lesson:** the trace shows guardrails working. Keep it visible.

## Working practices that came out of this

- Live checks catch what unit tests cannot: items 1, 3, 4 and 5 were all found by running against the deployed service.
- Every code fix ships with a regression test that was seen to fail before the fix.
- One branch and one pull request per change; `main` is protected and requires the `test` check.
- No secrets in the repo or history. The database URL and the API key live only in Render's environment.
