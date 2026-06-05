# Architecture Notes

Detailed architecture reference for the Investor Tracker CLI — written as a deep-dive companion to the README.

## Build & Run

```bash
pip install -r requirements.txt
pip install "questionary==2.0.1"   # v2.1.0 has a bug with prompt_toolkit 3.0.52
playwright install chromium
python3 main.py                    # Interactive CLI — onboarding wizard on first run
```

**Environment:** Copy `.env.example` to `.env` and set `OPENAI_API_KEY`. Leave `SERPAPI_KEY=` and `ANTHROPIC_API_KEY=` empty (not `...`) if unused — any non-empty value routes searches to SerpAPI or selects Anthropic.

**Test web search:** `python test_google_search.py` (runs 3 DuckDuckGo queries, saves investors to DB)

## User Workflow

The app has 5 menu options matching the user's actual workflow:

1. **Search for investors** — single-pass search using 500+ unique DuckDuckGo queries (7 pages each) + 9 background discovery scrapers. Each query is used once and never repeated. User sets a target number of new investors; search stops when target reached, queries exhausted, or 15 consecutive queries find nothing new.
2. **Enrich investor data** — web search enrichment (DuckDuckGo/Bing) to fill in fund details, check sizes, portfolio companies
3. **HTML report** — generates a browsable HTML report with all investors and LinkedIn links for manual outreach
4. **Rescore all investors** — re-runs the 6-criterion scorer on all investors with current config/weights. Safe: only updates scores, never deletes investors
5. **Settings** — founder profile, startup info, investor preferences, pitch deck, LLM provider, LinkedIn login

The user contacts investors manually via LinkedIn links from the HTML report — the app does not send messages or manage a CRM pipeline.

## Architecture

Six packages:

- **`core/`** — Config (`config.yaml` + `.env` loading), SQLite database, path constants
- **`linkedin/`** — Playwright browser automation. Two browser modes: persistent context (`get_browser_context()` for LinkedIn login) and standalone (`get_browser()` for web search). Includes search, profile scraping, rate limiting
- **`intelligence/`** — LLM abstraction (`llm.py` with OpenAI/Anthropic providers), 6-criterion investor scoring (0-100), profile enrichment (web search + LLM)
- **`crm/`** — HTML report generation
- **`cli/`** — Interactive menus via questionary + rich. Onboarding wizard, display formatting
- **`discovery/`** — Multi-source investor discovery pipeline. 9 source scrapers (VC team pages [background lane], SNC, Crunchbase, AngelList, English/Hebrew news, accelerators, events, curated lists), fuzzy dedup engine, LinkedIn name→profile resolver, orchestrator

**Data flow:** Search (DDG 7-page queries, all discovery sources in background) → Dedup → Score → Enrich → HTML Report → Manual outreach

## Key Patterns

- **Config-driven:** `load_config()` merges `config.yaml` defaults with `.env` keys. Search queries are built from `investor_preferences` (types, stage_focus, industries, geography) and `startup` (industry, funding_stage). Scoring weights and LLM selection also come from config
- **Large query pool:** `generate_web_queries()` in `web_search.py` builds 500+ unique queries by combining 24 role terms × 9 geography variants × industries × stages × fund types × named Israeli funds × ecosystem terms. Each query is used once and never repeated — no rounds or reshuffling. Compound industries (e.g. "AI/ML") are split into separate queries
- **DDG unlimited pagination:** `web_search()` runs DuckDuckGo and clicks "More Results" until DDG runs out (no page cap). Google/Bing disabled (always hit CAPTCHA)
- **Enrichment always logged:** `enrich_via_web_search()` logs `enriched_via_web_search` to `activity_log` on every attempt — even when no pages found, LLM returned no data, or no new fields to update. Only CAPTCHA is not logged (so it retries). This prevents re-enriching the same investor on every run
- **Single-pass search with dry-streak detection:** `_run_unified_search()` runs queries back-to-back. Stops when: target reached, all queries used, or 15 consecutive queries find 0 new investors (dry streak). No rounds, no reshuffling
- **All discovery sources in background:** `_run_unified_search()` launches all 9 discovery sources as `asyncio.create_task()` so they never block browser search queries. Capped at 3 concurrent via `asyncio.Semaphore(3)` to prevent memory/CPU spikes. Background tasks are cancelled when target is met
- **Per-source timeout:** Each background source is capped at 5 minutes (`asyncio.wait_for(timeout=300)`)
- **Resource management:** `BaseScraper` reuses a shared headless browser (`_shared_browser`) and shared httpx client (`_shared_http_client`) across all discovery scrapers instead of creating new ones per request. `close_search_browser()` in `web_search.py` and `BaseScraper.cleanup()` free all resources after search completes
- **DNS fail-fast:** `base.py` returns immediately on DNS/connection errors (`[Errno -2]`, `ConnectError`) instead of retrying 3x. HTTP timeout reduced from 30s to 10s
- **LLM abstraction:** `intelligence/llm.py` — `get_llm(config)` returns an `OpenAIProvider` or `AnthropicProvider`. All LLM calls use this (enrichment, scoring)
- **Anti-detection:** Randomized viewport, `--disable-blink-features=AutomationControlled`, human-like delays, rate limiting
- **DB migration:** `database.py` uses `ALTER TABLE` with try/except to add columns safely on existing DBs
- **Fuzzy dedup:** `discovery/dedup.py` uses thefuzz library with Hebrew ↔ English cross-matching, org-context boosting, and strict thresholds (95%) to prevent false merges
- **LinkedIn URL normalization:** Country subdomains (il.linkedin.com, uk.linkedin.com) normalized to www.linkedin.com to prevent duplicate records
- **Quality gates:** `_is_likely_investor()` in `discovery/base.py` rejects profiles without a positive investor signal (ambiguous = reject). Scorer in `intelligence/scorer.py` removes clear non-investor headlines (engineers, HR, designers, etc.) but keeps all actual investors regardless of score. `rescore_all_investors()` is a safe score-only function that never deletes

## Important Gotchas

- **questionary version** — Must use 2.0.1, not 2.1.0 (crashes with `AttributeError: 'VSplit' object has no attribute 'content'`)
- **questionary needs a real TTY** — Cannot run from non-interactive shells. Launch via `gnome-terminal` or similar
- **Stale browser locks** — Chromium leaves `SingletonLock`/`SingletonCookie`/`SingletonSocket` in `~/.investor-tracker/browser-data/`. `browser.py` auto-cleans these, but if browser won't launch, delete them manually
- **Empty .env values** — `SERPAPI_KEY=...` is truthy and routes all searches to SerpAPI (which fails silently). Use `SERPAPI_KEY=` (empty) when not configured
- **Backward-compat aliases** — `web_search.py` exports `generate_google_queries` and `search_google` as aliases for `generate_web_queries` and `web_search`
- **python3 not python** — System uses `python3`; `python` is not available. Launch with `python3 main.py`

## Database Schema

SQLite file: `investor_tracker.db` (git-ignored)

- **investors** — id, linkedin_url (unique), full_name, headline, company, location, about, investment_focus, portfolio (JSON), fit_score, status, fund_size, check_size, past_investments_count, experience (JSON), email, website
- **discovered_investors** — id, name, name_hebrew, organization, title, bio, source, source_url, linkedin_url, email, matched_investor_id (FK), status (pending/linkedin_found/merged/failed), UNIQUE(name, organization)
- **vc_firms** — id, name (unique), website, team_page_url, type, location, focus, source, last_scraped
- **activity_log** — id, investor_id (FK), action, details (JSON), timestamp
- **messages** — id, investor_id (FK), type, content, status, scheduled_at, sent_at
- **action_queue** — id, investor_id (FK), action_type, payload (JSON), status, created_at, executed_at
