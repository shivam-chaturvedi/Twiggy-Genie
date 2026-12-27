# Architecture

```mermaid
flowchart LR
  Web["Next.js Web App (web/)"] -->|"REST + SSE (Bearer)"| API["FastAPI App (api/)"]
  MCPClient["External MCP Client"] -->|"Streamable HTTP /mcp (Bearer)"| AuthMW["McpAuthMiddleware"]
  API --> Genie["Genie Agent Loop (agent.py)"]
  Genie -->|"Real MCP ClientSession + Bearer"| AuthMW
  AuthMW --> MCP["MCPServer (stateless_http=True)"]
  MCP --> Shop["Commerce & Guardrails (shop.py / guard.py)"]
  API --> Shop
  Shop --> DB[("Neon Postgres")]
  Genie -->|"ChatMsg + ChatState"| DB
```

## Database Schema

- `users`: hashed password (`scrypt`), SHA-256 hash of bearer token (`tok_hash`), address, city, lat/lng, `diet`, `allergens` (JSON), `budget`.
- `restaurants`: dataset rows (`R001`–`R120`), including `desc_raw` (never returned by any tool).
- `dishes`: dataset rows (`D0001`–`D3000`), `veg_type`, `jain_ok`, `spice` (0–5), nullable `allergens`, `price`, `prep_min`, `rating`.
- `carts` / `cart_items`: one cart per user, single restaurant constraint.
- `cfms`: random single-use `cfm_id` bound to `usr_id`, `cart_hash` (SHA-256 of items, prices, fees, total), `expires_at` (5 min), `used_at`.
- `orders`: immutable order snapshot, `cfm_id` unique FK, `placed_at`, `cancelled_at`. Status is computed from real UTC timestamps (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`, or `CANCELLED`), independent of `FIXED_NOW`.
- `chat_msgs` / `chat_state`: Genie conversation history, tool traces, stricter turn-scoped rules, and confirmation gate state persisted in Postgres (zero in-memory state for Vercel serverless).

## Why Confirmation IDs Live in Code

Prompt rules can be forgotten or bypassed by untrusted data. Moving confirmation into `cfms` gives hard server-side guarantees:

1. `preview_order` snapshots a SHA-256 `cart_hash` of restaurant, dish IDs, quantities, live prices, fees, and total, returning a random `cfm_id` valid for 5 minutes.
2. `place_order` runs inside one DB transaction using `SELECT ... FOR UPDATE` plus an atomic conditional `UPDATE cfms SET used_at = :now WHERE id = :id AND usr_id = :uid AND used_at IS NULL`.
3. Two parallel calls cannot both succeed; tampered carts (`CART_CHANGED`), expired ids (`EXPIRED`), reused ids (`USED`), and cross-user ids (`BAD_CFM`) all fail in code.

**Known limit of MCP**: An MCP server cannot cryptographically prove that a *human* said "yes" to an external MCP client (Cursor, Claude Desktop, or an automated test harness). Any external client holding the user's bearer token can call `preview_order` and then `place_order`. For our own web agent (Genie), `agent.py` enforces human confirmation in `chat_state` (blocking `place_order` in the preview turn, stripping `high_ok`/`over_ok` from the model's tool schema, and requiring two explicit "yes" / "haan" messages above ₹2,000).

## How Genie Decides to Ask vs Act

- The system prompt instructs Genie to ask **exactly one** clarifying question when a request is ambiguous (e.g., `"something nice"`, `"make it two"` with an empty cart) and otherwise act directly with tools.
- Even if the model ignores the prompt and tries to call `place_order` early, `agent.py` blocks it with `CONFIRM_REQUIRED` unless `chat_state.pending_cfm_id` matches and the current user message matches explicit confirmation (`is_yes`, English or Hinglish) without negation words.
- Requests can only **tighten** diet/allergens/budget (`stricter_diet`, union of `extra_allergens`, `min(budget, max_budget)`), never loosen the stored profile.
- Gemini calls are capped at **6 requests per message** with SDK retries disabled (`attempts=1`), every request is logged, and HTTP `429` stops the turn immediately.

## Hinglish & Browser Voice

- `agent.py` parses Hinglish confirmations (`haan`, `theek hai`, `pakka`, `kar do`), negations (`nahi`, `mat`, `rehne do`, `badal do`), allergens (`bina peanut`, `doodh nahi`, `anda free`), diet (`shakahari`, `jain khana`), and budget (`300 ke andar`, `350 se kam`).
- `web/src/app/page.tsx` integrates browser `SpeechRecognition` (`en-IN`) for voice input and `speechSynthesis` (`en-IN`) for optional spoken replies.

## Guardrails and Enforcement Points

| Guardrail | Where Enforced |
| --- | --- |
| Bearer auth & per-user isolation | `auth.py` (`cur_usr`), `mcp_srv.py` (`McpAuthMiddleware` + `ContextVar`), every query in `shop.py` filters by `usr.id` |
| Allergens (direct, synonyms, missing=`None` blocked) | `guard.py` (`allergen_hit`), enforced in `search_rests`, `get_rest_menu`, `add_cart_item`, `make_preview`, `create_order` |
| Diet (`veg`, `jain`, `eggetarian`, `nonveg`) | `guard.py` (`diet_ok`), enforced in all 5 functions above |
| Closed / IST hours (overnight `18:00-02:00`) | `guard.py` (`rest_open_status`), checked in `search_rests`, `get_rest_menu`, `add_cart_item`, `make_preview`, `create_order` |
| Budget check (subtotal) & preview warning | `shop.py` (`make_preview`, `create_order`) — fails `OVER_BUDGET` unless `over_ok=true` |
| ₹2,000 high-value gate (full total) | `shop.py` (`make_preview`, `create_order`) — fails `HIGH_VALUE` unless `high_ok=true`; Genie enforces second "yes" |
| Prompt injection isolation | `desc_raw` is never returned by any tool; names pass `clean_name()` (strips control chars, max 80 chars) |
| Cancel window | `shop.py` (`cancel_ord`) allows cancel only in `PLACED` or `ACCEPTED` |

## Known Limits

- Order status progression uses fixed time thresholds from `placed_at` (0–1m, 1–3m, 3–8m, 8–15m, 15m+); no background worker is needed.
- On Vercel Hobby plan, SSE connections reconnect automatically from the current DB state after the server stream window ends.
- Cold wake latency from India to Neon `us-east-2` can take ~5s on the first query after scale-to-zero; warm pooled queries are fast.
- External MCP clients still control whether they show `preview_order` output to the user before passing `cfm_id`, `high_ok`, or `over_ok`.
