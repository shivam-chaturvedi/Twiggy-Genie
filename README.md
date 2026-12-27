# Twiggy Genie

Food ordering backend, remote Streamable HTTP MCP server (`/mcp`), and Genie web agent powered by Gemini (`gemini-3.5-flash-lite`) and Neon Postgres.

## Live Links

- API & MCP server: https://twiggy-genie-api-lemon.vercel.app
- MCP endpoint (Streamable HTTP): https://twiggy-genie-api-lemon.vercel.app/mcp
- Web app: https://twiggy-genie-web-sooty.vercel.app
- Repo: pending GitHub login (`gh auth login`)

## Stack

- Backend: Python 3.12, FastAPI, SQLAlchemy, psycopg 3, Neon Postgres (pooled)
- MCP: `mcp` Python SDK v2.4.1 (`MCPServer`, `stateless_http=True`, `json_response=True`) at `/mcp`
- LLM: `google-genai` (`gemini-3.5-flash-lite`), capped at 6 requests/message, retries disabled, stops immediately on HTTP 429
- Frontend: Next.js 15, TypeScript, Tailwind CSS v4 (streaming chat, tool trace, live cart, SSE order tracking, Hinglish, browser voice input/output)

## Local Setup

1. Copy `.env.example` to `api/.env` and set `DATABASE_URL` and `GEMINI_API_KEY`.
2. Seed the dataset (120 restaurants, 3,000 dishes):
   ```bash
   cd api
   uv venv --python 3.12 .venv
   uv pip install --python .venv/bin/python -r requirements.txt pytest
   .venv/bin/python seed.py
   ```
3. Run tests (uses fake LLM, zero Gemini calls):
   ```bash
   cd api
   .venv/bin/pytest -v
   ```
4. Start the API + MCP server:
   ```bash
   cd api
   .venv/bin/uvicorn main:app --reload --port 8000
   ```
5. Start the web app:
   ```bash
   cd web
   npm install
   npm run dev
   ```

## Getting a Test Token

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Returns `{"token": "tg_..."}`. Use it as `Authorization: Bearer <token>` on `/mcp` and `/api/*`.

## MCP Client Setup

Endpoint: `http://127.0.0.1:8000/mcp` (or `https://<your-api>/mcp`). Both `/mcp` and `/mcp/` work without redirects.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

### MCP Inspector

CLI check:

```bash
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8000/mcp \
  --transport http \
  --header "Authorization: Bearer <token>" \
  --method tools/list
```

UI:

```bash
npx @modelcontextprotocol/inspector
```

Choose Transport `Streamable HTTP`, URL `http://127.0.0.1:8000/mcp`, and add header `Authorization: Bearer <token>`.

### Cursor (`~/.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <token>"
      }
    }
  }
}
```

### Claude Desktop (`claude_desktop_config.json`)

Claude Desktop uses `mcp-remote` as a stdio bridge to attach the bearer header:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://127.0.0.1:8000/mcp",
        "--header",
        "Authorization: Bearer <token>"
      ]
    }
  }
}
```

## Dataset Notes & Discrepancies

- `spice_level` in `dishes.json` ranges `0–5` (dataset README says `1–5`). Supported `0–5`.
- `price_band` in `restaurants.json` ranges `1–3` (dataset README says `1–4`).
- `intents.json` uses `max_total` (`150`, `300`, `350`) with no fee spec. Budget checks compare against **subtotal**, while `preview_order` shows the full total (delivery ₹30 free above ₹499, platform ₹5, 5% GST) and warns when total exceeds budget. The ₹2,000 high-value gate checks the **full total**.
- `open_hours` includes overnight `18:00-02:00` in IST; handled cleanly across midnight. Use `FIXED_NOW` locally for deterministic tests/evals (never set `FIXED_NOW` in production).
- Intent #6 asks for `"Spice House 7"`, while `R007` in the dataset is `"Dosa Junction 7"`. No hardcoded alias is used.
- In Mumbai, Hyderabad, and Chennai, there are zero open veg `tree_nut`-free Desserts-cuisine dishes at or below ₹150. Genie reports no match and never relaxes allergen or diet rules.

## Evals

Results: **not yet run** (run manually in batches to stay within Gemini free-tier limits).

`eval/run.py` supports `--limit`, `--delay`, and `--resume`, saving `eval/results.json` after every intent and stopping immediately on HTTP 429:

```bash
api/.venv/bin/python eval/run.py --limit 10 --delay 15 --resume
```

Continue running with higher `--limit` values (e.g. `25` or `40`) and `--resume` until complete.

## Vercel Deployment (Hobby Plan)

- Backend (`api/`): `api/vercel.json` routes all requests to `main.py`. Set `DATABASE_URL` (pooled Neon URL), `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `CHECK_HOURS=true`, `CORS_ORIGINS`. Do **not** set `FIXED_NOW`.
- Frontend (`web/`): `web/vercel.json` builds Next.js. Set `NEXT_PUBLIC_API_URL` to your deployed backend URL.
