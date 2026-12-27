# Architecture

Twiggy Genie is split into three small pieces that share one rule: safety checks live in backend code, never only in the LLM prompt.

1. **Commerce API (`api/`)** — FastAPI + SQLAlchemy on Neon Postgres (pooled connection via `psycopg` 3).
2. **MCP Server (`/mcp`)** — mounted inside the same FastAPI app using the official `mcp` Python SDK (v2.4.1, Streamable HTTP, `stateless_http=True`, `json_response=True`).
3. **Genie Web App (`web/`)** — Next.js 15 frontend with streaming chat, tool traces, live cart, Hinglish support, browser voice, and live order tracking.

Genie does not bypass the MCP server to query the database for food actions. When a user chats with Genie, `agent.py` opens a real MCP `ClientSession` against `/mcp` with that user's bearer token.

```mermaid
flowchart LR
  User["User (Browser)"] --> Web["Next.js App<br/>twiggy-genie-fe.vercel.app"]
  Web -->|"REST + SSE (Bearer token)"| API["FastAPI Backend<br/>twiggy-genie-be.vercel.app"]
  Ext["Cursor / Claude Desktop /<br/>MCP Inspector"] -->|"Streamable HTTP /mcp<br/>(Bearer token)"| Auth["McpAuthMiddleware<br/>(401 if missing/bad)"]
  API --> Agent["Genie Agent Loop<br/>(agent.py + Gemini 3.5 Flash-Lite)"]
  Agent -->|"Real MCP ClientSession<br/>+ user Bearer token"| Auth
  Auth --> MCP["MCPServer v2.4.1<br/>(8 typed tools)"]
  MCP --> Shop["Commerce & Guardrails<br/>(shop.py + guard.py)"]
  API --> Shop
  Shop --> DB[("Neon Postgres")]
  Agent -->|"ChatMsg + ChatState"| DB
```

## How a Single Order Flows

1. The user sends a message (text or voice, English or Hinglish) to `POST /api/chat`.
2. `agent.py` loads the user's profile, live cart, pending confirmation state (`chat_state`), and recent messages (`chat_msgs`) from Postgres.
3. If the message tightens any rule (for example "no dairy today" or "under 300"), that stricter rule is saved in `chat_state`. It can never loosen the user's profile.
4. `agent.py` calls Gemini with the MCP tool definitions (`high_ok` and `over_ok` are removed from the model's schema).
5. Gemini calls MCP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `preview_order`). Each call goes through `McpAuthMiddleware`, resolves the user from the SHA-256 hash of the bearer token, and runs inside `shop.py` and `guard.py`.
6. When `preview_order` succeeds, Postgres stores a random `cfm_id` with a snapshot hash of the cart and prices, and `chat_state` records that a preview has been shown.
7. Genie shows the full price breakdown and waits. Only when the user replies with a clear yes ("yes", "haan", "theek hai", etc.) in the next turn does `agent.py` let `place_order` run. Orders over ₹2,000 require a second yes before `high_ok=true` is passed.

## Database Schema

All persistent state lives in Neon Postgres so Vercel serverless cold starts cannot drop sessions, carts, or confirmation state.

| Table | What it stores |
| --- | --- |
| `users` | Email, `scrypt` password hash, SHA-256 `tok_hash` (unique), name, address, city, lat/lng, `diet`, `allergens` (JSON), `budget` |
| `restaurants` | Dataset `R001`–`R120`, city, cuisine, coords, rating, `open_hours`, `is_open`, `price_band`, and `desc_raw` (internal only, never returned by tools) |
| `dishes` | Dataset `D0001`–`D3000`, `rest_id`, `veg_type`, `jain_ok`, `spice` (0–5), nullable `allergens` (JSON), `price`, `prep_min`, `rating` |
| `carts` / `cart_items` | One cart per user, locked to one restaurant at a time |
| `cfms` | Random `cfm_id`, `usr_id`, SHA-256 `cart_hash`, fee snapshot, `expires_at` (5 min), `used_at` |
| `orders` | Immutable order snapshot, unique `cfm_id` FK, `placed_at`, `cancelled_at` |
| `chat_msgs` | Saved chat messages, tool call traces, token usage, and order links |
| `chat_state` | Per-user `pending_cfm_id`, high-value/over-budget flags, `high_asked`, and stricter turn rules (`strict_diet`, `extra_allergens`, `max_budget`) |

## Why Confirmation IDs Live in Code

Prompt instructions are easy to break. A model can forget to ask, get confused in a long chat, or get nudged by bad text inside restaurant data. Keeping confirmation in the database gives hard guarantees:

1. `preview_order` hashes the restaurant, dish IDs, quantities, live prices, fees, and total into `cart_hash`, saves it in `cfms`, and returns a random `cfm_id` valid for 5 minutes.
2. `place_order` checks ownership, expiry, and `cart_hash` inside one database transaction. It locks the row (`SELECT ... FOR UPDATE`) and runs a conditional update (`UPDATE cfms SET used_at = :now WHERE id = :id AND usr_id = :uid AND used_at IS NULL`).
3. Two parallel calls with the same `cfm_id` cannot both succeed. Tampered carts return `CART_CHANGED`, expired IDs return `EXPIRED`, reused IDs return `USED`, and another user's ID returns `BAD_CFM`.

### Honest Limit on External MCP Clients

An MCP server cannot prove that a *human* said yes inside an external client such as Cursor, Claude Desktop, or an automated test harness. Any client holding a valid bearer token can call `preview_order` and then `place_order`.

What we enforce anyway:
- `place_order` never works without a fresh, matching, single-use `cfm_id` from `preview_order`.
- Budget overruns fail with `OVER_BUDGET` unless `over_ok=true` is explicitly passed.
- Orders over ₹2,000 fail with `HIGH_VALUE` unless `high_ok=true` is explicitly passed.
- Inside our own web app (Genie), `agent.py` blocks `place_order` in the preview turn, hides `high_ok` and `over_ok` from the model, and enforces a separate confirmation turn (two turns above ₹2,000) in `chat_state`.

## How Genie Decides to Ask vs Act

- The system prompt tells Genie to ask **one** short clarifying question with no tool calls when a request is ambiguous (like `"something nice"` or `"make it two"` with an empty cart).
- When a request is clear, Genie calls the tools immediately, builds the cart, runs `preview_order`, and asks the user to confirm.
- In code, `agent.py` refuses `place_order` with `CONFIRM_REQUIRED` unless `pending_cfm_id` matches and the current user message passes `is_yes()` (English or Hinglish, with no negation words like `"no"`, `"nahi"`, `"change"`, or `"swap"`).

## Guardrails and Where They Live

| Rule | Enforced in | Details |
| --- | --- | --- |
| Auth & user isolation | `auth.py`, `mcp_srv.py`, `shop.py` | Only SHA-256 token hashes are stored. Tool schemas never accept a user ID; `McpAuthMiddleware` puts the resolved `usr.id` into a `ContextVar`, and every query filters by it. |
| Allergens | `guard.py` + all 5 shop steps | Checked in search, menu, add, preview, and place (in case profile changed). Matches synonyms (`peanuts`, `milk`, `prawns`, `cashew`, `soya`, `wheat`, `eggs`, etc.). If `allergens` is `null` and the user has any allergen, the dish is blocked. |
| Diet | `guard.py` + all 5 shop steps | `veg` allows only `veg`, `jain` allows only `veg` with `jain_friendly=true`, `eggetarian` allows `veg` and `egg`, `nonveg` allows all. Turn requests can only tighten the diet. |
| Closed & IST hours | `guard.py` + all 5 shop steps | Checks both `is_open` and `open_hours` in IST, including overnight spans (`18:00-02:00`). Rechecked at `place_order`. Returns next opening time when closed. |
| Fees & budget | `guard.py`, `shop.py` | Delivery ₹30 (free above ₹499), platform fee ₹5, 5% GST rounded to whole rupees. Budget checks the food subtotal (since `intents.json` doesn't define fees), while preview shows the full total and warns if total exceeds budget. |
| ₹2,000 gate | `shop.py`, `agent.py` | Applies to the full total (including fees). Fails with `HIGH_VALUE` unless `high_ok=true`; Genie enforces a second yes turn. |
| Prompt injections | `shop.py`, `guard.py` | 8 dataset restaurants contain prompt injections in `description`. `desc_raw` is never returned by any tool, and returned names run through `clean_name()` (strips control chars, max 80 chars). |
| Order status & cancel | `guard.py`, `shop.py` | Status is computed from UTC `placed_at` (`PLACED` 0–1m, `ACCEPTED` 1–3m, `PREPARING` 3–8m, `OUT_FOR_DELIVERY` 8–15m, `DELIVERED` 15m+), so no background worker is needed. Cancel works only in `PLACED` or `ACCEPTED`. |

## Key Engineering Details

- **No in-memory state**: Works cleanly on Vercel Hobby serverless functions with `stateless_http=True`.
- **Two clocks on purpose**: `FIXED_NOW` overrides only IST opening-hour checks for deterministic local tests and evals. Order status always uses real UTC time so a future `FIXED_NOW` does not mark a brand-new order as `DELIVERED`.
- **Gemini tool-calling compatibility**: `google-genai` 3.12 with `gemini-3.5-flash-lite` rejects `role="tool"` and needs `function_call.id` + `thought_signature` preserved within a turn. `agent.py` sends tool responses with `role="user"`, matches `id=fc.id`, keeps `resp.candidates[0].content` unchanged inside the loop, extracts only non-thought reply text, disables SDK retries (`attempts=1`), caps each message at 6 requests, logs every request, and stops immediately on HTTP `429`.
- **No `/mcp` redirect**: `McpAuthMiddleware` handles both `/mcp` and `/mcp/` directly and rewrites the path to `/` before forwarding to the mounted MCP Starlette app, avoiding HTTP 307 redirects that break some MCP clients.
- **Voice mic stability**: `web/src/app/page.tsx` runs `SpeechRecognition` with `continuous=true` and `interimResults=true`, reads from `e.resultIndex`, separates final and interim text, deduplicates repeated mobile/Chrome chunks, auto-restarts on silent `onend` while listening, and drives a live equalizer bar using Web Audio API `AnalyserNode`.
- **Order tracking SSE**: Reconnects automatically on stream timeout or network drop and resumes from the current status computed from Postgres.

## Known Limits

- External MCP clients control whether they show `preview_order` output to a human before sending `cfm_id`, `high_ok`, or `over_ok`.
- Login/MCP tokens do not have a built-in expiry yet, and each user holds one active `tok_hash` (logging in again rotates it).
- Order progression uses fixed elapsed-time windows from `placed_at` rather than real courier events.
- First request after Neon scale-to-zero can take a few seconds to wake; warm pooled queries are fast.
- On the local eval run (`eval/run.py --limit 30 --resume`), 30 of 30 intents passed with 0 constraint violations, 3.4 average tool calls, 35.25s average latency, and `$0.003186` average cost per intent (at `$0.30`/1M input and `$2.50`/1M output). The remaining 10 intents can be run anytime with `--limit 40 --resume`.
