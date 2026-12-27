# Twiggy Genie

<p align="left">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/MCP_SDK-2.4.1-111827?style=for-the-badge" alt="MCP SDK 2.4.1" />
  <img src="https://img.shields.io/badge/Next.js-15-000000?style=for-the-badge&logo=next.js&logoColor=white" alt="Next.js 15" />
  <img src="https://img.shields.io/badge/TypeScript-5.8-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Tailwind_CSS-v4-06B6D4?style=for-the-badge&logo=tailwindcss&logoColor=white" alt="Tailwind CSS v4" />
  <img src="https://img.shields.io/badge/Neon_Postgres-PostgreSQL_18-00E599?style=for-the-badge&logo=postgresql&logoColor=000000" alt="Neon Postgres" />
  <img src="https://img.shields.io/badge/Gemini-3.5_Flash--Lite-4285F4?style=for-the-badge&logo=google&logoColor=white" alt="Gemini 3.5 Flash-Lite" />
  <img src="https://img.shields.io/badge/Pytest-13_Passed-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white" alt="Pytest 13 Passed" />
  <img src="https://img.shields.io/badge/Deploy-Vercel_Hobby-000000?style=for-the-badge&logo=vercel&logoColor=white" alt="Vercel" />
</p>

Food ordering backend, remote Streamable HTTP MCP server (`/mcp`), and **Genie** web agent built for safe, natural-language food ordering across 6 Indian cities (120 restaurants, 3,000 dishes). Every allergen, diet, opening-hours, budget, prompt-injection, and confirmation guardrail is enforced in server code—never only in the LLM prompt.

## Live Links

| Service | URL |
| --- | --- |
| **Genie Web App** | https://twiggy-genie-fe.vercel.app/ |
| **Commerce API** | https://twiggy-genie-be.vercel.app/ |
| **Health Check** | https://twiggy-genie-be.vercel.app/health |
| **MCP Endpoint (Streamable HTTP)** | https://twiggy-genie-be.vercel.app/mcp |

## Architecture

```mermaid
flowchart LR
  User["User / Browser"] --> Web["Next.js Web App<br/>(twiggy-genie-fe.vercel.app)"]
  Web -->|"REST + SSE (Bearer token)"| API["FastAPI Backend<br/>(twiggy-genie-be.vercel.app)"]
  Ext["MCP Inspector / Cursor /<br/>Claude Desktop"] -->|"Streamable HTTP /mcp<br/>(Bearer token)"| AuthMW["McpAuthMiddleware<br/>(HTTP 401 on bad/missing)"]
  API --> Genie["Genie Agent Loop<br/>(gemini-3.5-flash-lite)"]
  Genie -->|"Real MCP ClientSession<br/>+ user Bearer token"| AuthMW
  AuthMW --> MCP["MCPServer v2.4.1<br/>(stateless_http=True)"]
  MCP --> Shop["Commerce & Guardrails<br/>(shop.py + guard.py)"]
  API --> Shop
  Shop --> DB[("Neon Postgres<br/>(pooled psycopg 3)")]
  Genie -->|"ChatMsg + ChatState"| DB
```

### Engineering Approach

1. **Zero in-memory state (Vercel Hobby friendly)**: Bearer token hashes, carts, single-use confirmation IDs (`cfms`), conversation history (`chat_msgs`), and Genie's confirmation gate state (`chat_state`) all live in Neon Postgres. FastMCP runs with `stateless_http=True` and `json_response=True`.
2. **Real MCP dogfooding**: Genie has no internal database shortcut—it calls the exact same `/mcp` Streamable HTTP endpoint using `ClientSession` and the user's bearer token.
3. **Code-enforced confirmation (`cfm_id`)**: `preview_order` snapshots a SHA-256 `cart_hash` (restaurant, dish IDs, quantities, live prices, fees, total) and issues a random `cfm_id` valid for 5 minutes. `place_order` executes inside one transaction with `SELECT ... FOR UPDATE` and an atomic conditional `UPDATE cfms ... WHERE used_at IS NULL`, blocking parallel double-orders, expired IDs, reused IDs, stale carts, and cross-user IDs.
4. **Hardened Gemini 3.5 Flash-Lite loop**: Tool responses are sent back with `role="user"` and matching `function_call.id`; exact `Content` objects (including `thought` and `thought_signature`) are preserved inside turns; live cart and `pending_cfm_id` are injected into system instructions for minimal multi-turn tool calls; `high_ok` and `over_ok` are stripped from the model's tool schema and can only be set by server code after explicit user confirmation. Calls are capped at 6 requests/message with SDK retries disabled (`attempts=1`), per-request logging, and immediate stop on HTTP `429`.
5. **Prompt-injection isolation**: Restaurant `description` fields (8 contain prompt injections) are stored internally (`desc_raw`) and never returned by any tool. Returned names are sanitized and truncated (`clean_name`, max 80 chars, control chars stripped).

## Guardrails (Enforced in Server Code)

| Guardrail | Enforcement Point | Behavior |
| --- | --- | --- |
| **Bearer auth & isolation** | `auth.py`, `mcp_srv.py` | `scrypt` passwords, SHA-256 hashed tokens (`users.tok_hash`), `ContextVar` user ID (never accepted as a tool arg), every query filters by `usr.id` |
| **Allergens** | `guard.py` → search, menu, add, preview, place | Case-insensitive + synonym map (`peanuts`, `milk`, `prawns`, `cashew`, `soya`, `wheat`, `eggs`, etc.); missing (`null`) allergen info blocked when user has allergens |
| **Diet** | `guard.py` → search, menu, add, preview, place | `veg`, `jain` (`veg` + `jain_friendly`), `eggetarian` (`veg` + `egg`), `nonveg`; turn requests can only tighten, never loosen |
| **Opening hours (IST)** | `guard.py` → search, menu, add, preview, place | Enforces both `is_open` and `open_hours` in IST, including overnight spans (`18:00-02:00`); returns next opening time when closed |
| **Budget rule** | `shop.py` (`preview_order`, `place_order`) | Checks user budget against food subtotal; warns in preview if subtotal or total with fees exceeds budget; blocks with `OVER_BUDGET` unless `over_ok=true` |
| **₹2,000 high-value gate** | `shop.py` + `agent.py` | Checks full total; blocks with `HIGH_VALUE` unless `high_ok=true`; Genie enforces a second explicit confirmation turn |
| **Order lifecycle & cancel** | `guard.py`, `shop.py` | Computed from UTC `placed_at` (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`); cancel allowed only in `PLACED` or `ACCEPTED` |
| **Prompt injections** | `shop.py`, `guard.py` | `desc_raw` never exposed by any tool; names sanitized & truncated to 80 chars |

## Database Schema (Neon Postgres)

- `users` — hashed password (`scrypt`), `tok_hash` (SHA-256 unique), address, city, lat/lng, `diet`, `allergens` (JSON), `budget`
- `restaurants` — `R001`–`R120` (120 rows), `city`, `cuisine`, `desc_raw` (internal only), coords, `rating`, `open_hours`, `is_open`, `price_band`
- `dishes` — `D0001`–`D3000` (3,000 rows), `rest_id`, `veg_type`, `jain_ok`, `spice` (0–5), nullable `allergens` (JSON), `price`, `prep_min`, `rating`
- `carts` / `cart_items` — one cart per user, single-restaurant constraint
- `cfms` — single-use random `cfm_id`, `usr_id`, `cart_hash`, fee snapshot, `expires_at` (5 min), `used_at`
- `orders` — immutable snapshot, unique `cfm_id` FK, `placed_at`, `cancelled_at`
- `chat_msgs` / `chat_state` — conversation history, tool traces, stricter turn-scoped rules, confirmation gate state

## MCP Tools (`/mcp`)

Both `/mcp` and `/mcp/` respond directly without HTTP 307 redirects. Missing or invalid bearer tokens return HTTP `401`.

| Tool | Purpose |
| --- | --- |
| `search_restaurants` | Filter by city, cuisine, keyword, `veg`, `max_price`, `min_rating`, `min_spice` (0–5), `max_eta`, `only_open`; enforces diet & allergens |
| `get_menu` | Safe dishes for a restaurant (returns `blocked_count` and per-dish ETA; never returns descriptions) |
| `add_to_cart` | Add dish, update quantity, or remove (`qty: 0`); enforces closed, diet, allergen, and single-restaurant rules |
| `view_cart` | Return authenticated user's cart items, subtotal, and ETA |
| `preview_order` | Full fee breakdown (delivery ₹30 free > ₹499, platform ₹5, 5% GST), warnings, ETA, and 5-minute single-use `cfm_id` |
| `place_order` | Atomically converts valid `cfm_id` into an order; enforces `OVER_BUDGET`, `HIGH_VALUE`, `EXPIRED`, `USED`, `CART_CHANGED`, `CLOSED` |
| `track_order` | Real-time status computed from UTC `placed_at` (isolated to owning user) |
| `cancel_order` | Cancels order owned by user only if status is `PLACED` or `ACCEPTED` |

## Test Logins & Tokens

- **Web app**: Open https://twiggy-genie-fe.vercel.app/signup to create a fresh account with any diet, allergens, city, and budget (no shared password is hardcoded in the repo).
- **Automated / MCP test token**: Call `/api/eval/token` below to create an isolated test user and receive a bearer token valid on `/mcp` and `/api/*`.

## Getting a Test Token

```bash
curl -X POST https://twiggy-genie-be.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response:

```json
{"token": "tg_..."}
```

Pass it as `Authorization: Bearer <token>` on `/mcp` and `/api/*`.

## MCP Client Setup

### MCP Inspector (CLI)

```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-be.vercel.app/mcp \
  --transport http \
  --header "Authorization: Bearer <token>" \
  --method tools/list
```

### MCP Inspector (UI)

```bash
npx @modelcontextprotocol/inspector
```

Select Transport **Streamable HTTP**, URL `https://twiggy-genie-be.vercel.app/mcp`, and add header `Authorization: Bearer <token>`.

### Cursor (`~/.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-be.vercel.app/mcp",
      "headers": {
        "Authorization": "Bearer <token>"
      }
    }
  }
}
```

### Claude Desktop (`claude_desktop_config.json`)

Claude Desktop uses `mcp-remote` as a stdio bridge to send the bearer header:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://twiggy-genie-be.vercel.app/mcp",
        "--header",
        "Authorization: Bearer <token>"
      ]
    }
  }
}
```

## Features

- **Core (M1–M6)**: Auth & profile, full commerce API + ETA + simulator, Streamable HTTP MCP server with 8 typed tools, Genie multi-turn agent (edits, swaps, clarifying questions, mandatory preview & confirmation), server-side guardrails, and resumable eval script.
- **Extras (G1–G3)**: Streaming replies with collapsible tool-call traces, preference memory from past orders (`"your usual"`), and live order tracking pushed via reconnecting SSE.
- **Bonus**: **Hinglish** intent parsing and replies (`haan`, `theek hai`, `nahi`, `bina peanut`, `300 ke andar`, `jain khana`) plus **browser voice** input/output via Web Speech API (`en-IN`).

## Local Setup

```text
.
├── api/     # FastAPI backend, MCP server, seed script, pytest suite
├── web/     # Next.js 15 frontend (signup, login, profile, chat, orders)
├── data/    # Dataset (120 restaurants, 3,000 dishes, 40 intents)
└── eval/    # Resumable end-to-end eval script
```

1. **Backend (`api/`)**:
   ```bash
   cd api
   cp .env.example .env   # fill DATABASE_URL and GEMINI_API_KEY
   uv venv --python 3.12 .venv
   uv pip install --python .venv/bin/python -r requirements.txt pytest
   .venv/bin/python seed.py
   .venv/bin/pytest -v
   .venv/bin/uvicorn main:app --reload --port 8000
   ```
2. **Frontend (`web/`)**:
   ```bash
   cd web
   cp .env.example .env   # set NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
   npm install
   npm run dev
   ```

## Tests & Verification

- **Pytest (13 tests, offline fake LLM)**: `api/.venv/bin/pytest -v` — **`13 passed in 3.03s`** covering allergens (direct, synonyms, missing=`null`), all 4 diets, closed & overnight `18:00-02:00` IST hours, `ord_status` UTC independence from `FIXED_NOW`, missing/expired/reused/stale/cross-user `cfm_id`, parallel `place_order` single winner, ₹2,000 + budget gates, injection stripping, `/mcp` auth & no-redirect, Hinglish parsing, hidden `high_ok`/`over_ok`, double confirm, `thought_signature` & `fc.id` preservation, `role="user"` tool responses, 6-request cap, and graceful rate-limit handling.
- **Next.js build**: `cd web && npm run build` (`9/9` routes including `/icon.svg`).
- **MCP Inspector CLI**: verified `tools/list` over Streamable HTTP with bearer auth.
- **Real browser QA**: verified signup, login, profile, live chat + tool trace + live cart, preview/confirm, live order status + cancel, voice controls, mobile `390x844` layout, and logout.
- **Live endpoints**: `GET https://twiggy-genie-be.vercel.app/health` → `200`, unauth `POST https://twiggy-genie-be.vercel.app/mcp` → `401`, `GET https://twiggy-genie-fe.vercel.app/` → `200`.

## Dataset Notes & Discrepancies

- `spice_level` in `dishes.json` ranges **`0–5`** (dataset README states `1–5`); supported `0–5`.
- `price_band` in `restaurants.json` ranges **`1–3`** (dataset README states `1–4`).
- `intents.json` labels `max_total` (`150`, `300`, `350`) with no fee spec. Budget checks enforce **food subtotal**, while `preview_order` shows the full total (delivery ₹30 free above ₹499, platform ₹5, 5% GST) and warns if total exceeds budget. The ₹2,000 gate checks the **full total**.
- `open_hours` includes overnight `18:00-02:00` in IST (handled across midnight). Use `FIXED_NOW` locally only for deterministic tests/evals; keep it empty in production.
- Intent #6 requests `"Spice House 7"`, whereas `R007` is `"Dosa Junction 7"`. No hardcoded alias is used.
- In Mumbai, Hyderabad, and Chennai, there are zero open veg `tree_nut`-free Desserts-cuisine dishes `<= ₹150`. Genie reports no match and never relaxes allergen or diet rules.

## Evals

Executed end to end with `gemini-3.5-flash-lite` and `FIXED_NOW="2026-12-27T19:30:00+05:30"` using fresh users from `/api/eval/token` (verified against DB state and tool results, not model text).

| Metric | Value |
| --- | --- |
| **Intents Run** | `30` (intents `#01`–`#30`) |
| **Passed** | `30 / 30` (**100.0%**) |
| **Constraint Violations** | `0` (allergens, diet, Jain, prompt injection) |
| **Avg Tool Calls / Intent** | `3.4` |
| **Avg Latency / Intent** | `35.25s` (local API → Neon `us-east-2` + Gemini) |
| **Total Gemini Requests** | `126` (`0` rate limits / `0` retries) |
| **Avg Cost / Intent** | `$0.003186` (at `$0.30`/1M input, `$2.50`/1M output) |

Run the remaining 10 intents anytime:

```bash
api/.venv/bin/python eval/run.py --limit 40 --delay 2 --resume
```

## AI Usage Log

- **Tools used**: Antigravity (coding assistant) during implementation, debugging, code review, and browser QA; Gemini (`gemini-3.5-flash-lite`) inside Genie at runtime and for evals.
- **How AI helped**: Scaffolded the FastAPI + `mcp` v2.4.1 server and Next.js frontend, drafted pytest suites (guardrails + fake-LLM agent tests), diagnosed live issues (`mcp` v2 `MCPServer` / `structured_content` rename, `role="user"` + `thought_signature` + `function_call.id` for Gemini tool responses, `FIXED_NOW` vs UTC `ord_status`, CORS for `127.0.0.1:3000`, continuous voice mic deduplication), ran real-browser QA, and wrote `README.md` / `ARCHITECTURE.md`.
- **Verification**: All backend tests (`13/13`), Next.js builds (`9/9`), Neon DB seeding/row checks (`120` restaurants, `3,000` dishes, `0` duplicates), live `/mcp` checks via MCP Inspector CLI & `ClientSession`, and the 30-intent eval (`30/30`, `0` violations) were actually executed and confirmed against live output.

## Documentation

- See [ARCHITECTURE.md](ARCHITECTURE.md) for the request flow, data model, confirmation-ID design, guardrails, trade-offs, and known limits.
