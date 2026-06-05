# Investor Tracker

A Python CLI that helps a founder build a research-grade list of Israeli
investors (angels, VCs, micro-VCs) and rank them against their own startup
profile. It searches the open web, parses ten different investor-adjacent
sources, deduplicates Hebrew/English variants of the same person, and scores
every result against six configurable criteria using an LLM (OpenAI or
Anthropic). The output is a browsable HTML report with LinkedIn links the
founder uses for manual outreach.

The tool deliberately stops at the research step — it does not send messages,
manage a CRM pipeline, or automate LinkedIn actions. Outreach happens by hand
from the report, which keeps the project out of LinkedIn's automation
crosshairs and keeps the founder in control of every first touch.

---

## What it does, end to end

```
            ┌──────────────────────────────────────────────────┐
            │  CLI menu (questionary + rich)                   │
            │   1. Search → 2. Enrich → 3. HTML → 4. Rescore   │
            └──────────────────────────────────────────────────┘
                                │
                                ▼
   ┌─────────────────────────────────────────────────────────────┐
   │  Single-pass search loop                                    │
   │                                                             │
   │   • Foreground:  DuckDuckGo, 7 pages per query              │
   │     500+ unique queries — used once, never repeated         │
   │     stops on (target reached) ∨ (queries exhausted) ∨       │
   │     (15 dry queries in a row)                               │
   │                                                             │
   │   • Background:  9 source scrapers as asyncio.create_task() │
   │     gated by Semaphore(3), 5-minute per-source timeout      │
   └─────────────────────────────────────────────────────────────┘
                                │
                                ▼
              ┌─────────────────────────────────────┐
              │  Fuzzy bilingual dedup              │
              │  thefuzz, Hebrew ↔ English, 95%     │
              │  threshold + org-context boost      │
              └─────────────────────────────────────┘
                                │
                                ▼
              ┌─────────────────────────────────────┐
              │  6-criterion LLM scorer (0–100)     │
              │  OpenAI or Anthropic, swappable     │
              └─────────────────────────────────────┘
                                │
                                ▼
              ┌─────────────────────────────────────┐
              │  Enrichment: web search + LLM       │
              │  fund size, check size, portfolio   │
              └─────────────────────────────────────┘
                                │
                                ▼
              ┌─────────────────────────────────────┐
              │  HTML report — LinkedIn links out   │
              └─────────────────────────────────────┘
```

The same SQLite database backs every step. Search appends new rows; enrich
fills gaps in existing rows; rescore touches only `fit_score`. You can
re-run any step idempotently.

---

## Architecture: six packages

```
investor-tracker/
├── core/           # config.yaml + .env loader, SQLite schema, path constants
├── linkedin/       # Playwright browser (2 modes), web search, rate limiter
├── discovery/      # 9 source scrapers + dedup + LinkedIn name→URL resolver
├── intelligence/   # LLM abstraction, 6-criterion scorer, enrichment
├── crm/            # HTML report generator
├── cli/            # questionary + rich menus, onboarding wizard, display
├── main.py         # entry point
├── monitor.py      # tail-style DB watcher you can run in a second terminal
├── batch_scrape.py # bulk profile re-scrape utility
└── test_google_search.py # quick smoke test for the web-search module
```

### `core/`
`config.py` merges `config.yaml` (founder profile, startup pitch, scoring
weights, source toggles) with `.env` (API keys). `database.py` defines the
SQLite schema and adds columns via `ALTER TABLE` inside `try/except` so old
databases keep working across schema bumps.

### `linkedin/`
Two distinct Playwright modes share a `browser.py` module:

- **Persistent context** (`get_browser_context()`) — used for any flow that
  needs a logged-in LinkedIn session. Uses a real user data directory under
  `~/.investor-tracker/browser-data/`. Auto-cleans Chromium's
  `SingletonLock` / `SingletonCookie` / `SingletonSocket` files on launch so
  stale locks from a crashed previous run don't prevent startup.
- **Standalone browser** (`get_browser()` in `web_search.py`) — disposable
  browser for anonymous web search. Closed via `close_search_browser()`
  after the search loop completes.

`rate_limiter.py` enforces daily caps (connections, messages) backed by the
DB activity log so limits survive restarts.

### `discovery/`
The expensive part. `orchestrator.py` runs ten investor-discovery sources in
parallel, each implemented as a subclass of `BaseScraper`:

| Source             | File                          | Notes                                       |
| ------------------ | ----------------------------- | ------------------------------------------- |
| VC team pages      | `vc_firms.py`                 | Curated firm registry + team-page scraper   |
| SNC                | `sources/snc.py`              | Start-up Nation Central directory           |
| Crunchbase         | `sources/crunchbase.py`       | Public profile fragments                    |
| AngelList          | `sources/angellist.py`        | Public profile fragments                    |
| English news       | `sources/news_en.py`          | TechCrunch / Calcalist-en / NoCamels        |
| Hebrew news        | `sources/news_he.py`          | Calcalist, Geektime, Globes, TheMarker      |
| Accelerators       | `sources/accelerators.py`     | Y Combinator IL, Techstars TLV, MassChall.  |
| Events             | `sources/events.py`           | DLD, OurCrowd Summit, Calcalist Capital     |
| Curated lists      | `sources/curated_lists.py`    | Medium "Top X Israeli VCs" posts            |

`base.py` enforces the patterns that make the pipeline survive in the wild:

- **DNS fail-fast** — `[Errno -2]` and `httpx.ConnectError` return immediately
  instead of burning the default 3 retries. HTTP timeout dropped from 30 s
  to 10 s for the same reason.
- **Quality gate** — `_is_likely_investor()` rejects profiles without an
  explicit investor signal. Ambiguous = reject, by design. Better to miss a
  few than to poison the DB.
- **Shared resources** — all scrapers share one headless `_shared_browser`
  and one `_shared_http_client` instead of constructing per-request. The
  orchestrator calls `BaseScraper.cleanup()` once at the end.

`dedup.py` is where the bilingual matching lives. `thefuzz` (with the
C-speed extension) scores name pairs, then names get a boost when the
organization context also matches. Hebrew ↔ English is handled by
normalizing both sides through a transliteration pass before scoring.
Threshold is held strict at **95%** — false merges destroy the DB faster
than false splits, since splits can be re-merged later but merges silently
lose data.

`linkedin_lookup.py` takes a `(name, organization)` pair from a discovery
source and resolves it to a LinkedIn URL via a constrained search. Country
subdomains (`il.linkedin.com`, `uk.linkedin.com`, etc.) are normalized to
`www.linkedin.com` so the same person never gets two rows.

### `intelligence/`
`llm.py` is a tiny abstraction: `get_llm(config)` returns an
`OpenAIProvider` or `AnthropicProvider`. Both expose the same
`.complete(messages, json=False)` shape. Everything else in the package
(`enrichment.py`, `scorer.py`) talks only to this interface so swapping
providers is a config change, not a code change.

`scorer.py` implements the 0–100 fit score:

| Criterion           | Default weight |
| ------------------- | -------------- |
| Stage alignment     | 0.20           |
| Industry alignment  | 0.20           |
| Geography           | 0.15           |
| Portfolio overlap   | 0.15           |
| Past investments    | 0.15           |
| Activity level      | 0.15           |

Weights and target industries are loaded from `config.yaml`. The scorer
hard-filters clear non-investors (engineers, recruiters, designers) by
headline keyword but never drops actual investors regardless of score.
`rescore_all_investors()` is a separate function that updates `fit_score`
only — never deletes — so it's safe to re-run after every weight tweak.

`enrichment.py` does the post-discovery fill: takes an investor row,
issues a few targeted web searches, feeds the top results into the LLM,
and patches missing fields (fund size, typical check size, portfolio
companies). Every attempt is written to `activity_log` — even attempts
where the LLM returned nothing — so the next run doesn't re-enrich the
same row. The single exception is a CAPTCHA bounce, which is intentionally
*not* logged so it gets retried later.

### `crm/`
A single-file HTML report. Sorted by `fit_score`, filterable by status,
LinkedIn links open in new tabs. No JS framework — just a self-contained
HTML document you can open from disk or email to yourself.

### `cli/`
`questionary` for the menus, `rich` for the rendering. `setup.py` runs the
onboarding wizard on first launch: founder profile → startup pitch →
investor preferences → optional pitch deck path → LLM provider →
optional LinkedIn login. The wizard writes back into `config.yaml`.

---

## The search loop

The whole pipeline is one async function — `_run_unified_search()` in
`linkedin/web_search.py` — that does roughly this:

1. Build a query pool of 500+ unique DuckDuckGo queries from
   `generate_web_queries()`. Queries are the cartesian product of
   `~24 role terms × 9 geography variants × industries × stages × fund
   types × named Israeli funds × ecosystem terms`. Compound industries
   like `"AI/ML"` are split into separate queries.
2. Launch all 9 discovery scrapers as `asyncio.create_task(...)` with a
   `Semaphore(3)` cap. Each task gets a 5-minute `asyncio.wait_for`
   timeout so a hung source can't block the run.
3. In the foreground, walk the query pool sequentially. For each query,
   click DuckDuckGo's "More Results" button until DDG runs out — no
   page cap, no round-robin. Each query is used exactly once.
4. Stop when **any** of:
   - target number of new investors reached
   - query pool exhausted
   - 15 consecutive queries returned 0 new investors (dry streak)
5. On exit, cancel all still-running background tasks and call
   `close_search_browser()` + `BaseScraper.cleanup()`.

Google and Bing are intentionally disabled — both hit CAPTCHA on
investor-related queries almost immediately. DuckDuckGo is the only
reliable engine for this workload.

---

## CLI workflow

```
$ python3 main.py

  Investor Tracker

  ? What would you like to do?
  ❯ 1. Search for investors
    2. Enrich investor data
    3. Generate HTML report
    4. Rescore all investors
    5. Settings
```

| #     | Step                  | Side effects                                   |
| ----- | --------------------- | ---------------------------------------------- |
| **1** | Search                | Appends to `investors` + `discovered_investors`|
| **2** | Enrich                | Patches missing fields, logs every attempt     |
| **3** | HTML report           | Writes `report.html`                           |
| **4** | Rescore               | Updates `fit_score` only — never deletes       |
| **5** | Settings              | Edits `config.yaml`                            |

Re-running step 1 is cheap because DDG queries are deduplicated against
already-used queries in the DB and discovery rows are deduplicated by
`UNIQUE(name, organization)`. Re-running step 4 after editing weights
is the recommended way to tune the scoring model.

---

## Anti-detection

The crawlers are polite but not naive:

- **Randomized viewport** per browser launch
- `--disable-blink-features=AutomationControlled` Chromium flag
- Human-like delays: `random.uniform(2, 5)` between pages,
  `random.uniform(5, 15)` between sources, configurable in `config.yaml`
- Daily caps on LinkedIn actions, enforced from the DB activity log so
  restarts don't reset the counter
- **DNS fail-fast** — a dead source kills its own attempt in under a
  second instead of holding the orchestrator for 90 s

None of this matters for DuckDuckGo, which is robots-friendly. It matters
for the discovery scrapers, where individual sites range from "no rate
limit" to "Cloudflare with strict bot detection". The polite defaults
keep most sources working without per-site customization.

---

## Setup

```bash
# 1. Dependencies
pip install -r requirements.txt
pip install "questionary==2.0.1"   # 2.1.0 crashes with prompt_toolkit 3.0.52
playwright install chromium

# 2. Environment
cp .env.example .env
# Edit .env, set OPENAI_API_KEY
# Leave ANTHROPIC_API_KEY and SERPAPI_KEY empty unless you have keys for them.
# (Any non-empty value selects that path — "..." is treated as a real key.)

# 3. Run
python3 main.py
```

First launch triggers the onboarding wizard. Subsequent launches drop
straight into the main menu.

### Gotchas

- **questionary 2.0.1, not 2.1.0** — 2.1.0 raises
  `AttributeError: 'VSplit' object has no attribute 'content'` against
  `prompt_toolkit 3.0.52`. Pinned in `requirements.txt`.
- **questionary needs a real TTY** — launch from a real terminal
  (`gnome-terminal`, `iTerm`, etc.), not from a non-interactive shell.
- **`python3 not python`** — on most Linux distros, `python` is not
  installed by default. Use `python3 main.py`.
- **Stale browser locks** — Chromium occasionally leaves
  `SingletonLock` / `SingletonCookie` / `SingletonSocket` in
  `~/.investor-tracker/browser-data/`. `browser.py` cleans these
  automatically on launch; if the browser still refuses to start,
  delete them manually.
- **Empty .env values, not placeholders** — `SERPAPI_KEY=...` is truthy
  and routes searches to SerpAPI (which then fails silently). Use
  `SERPAPI_KEY=` (empty) when not configured.

---

## Database

SQLite, file is `investor_tracker.db` in the working directory
(git-ignored). Schema is created by `core/database.py:init_db()` on first
launch and migrated in place with `ALTER TABLE` for forward
compatibility.

| Table                  | Purpose                                                |
| ---------------------- | ------------------------------------------------------ |
| `investors`            | Confirmed people, one row per LinkedIn URL             |
| `discovered_investors` | Raw hits before LinkedIn resolution, name + org unique |
| `vc_firms`             | Firm registry feeding the team-page scraper            |
| `activity_log`         | Per-investor action log (enrichment, scoring, etc.)    |
| `messages`             | Draft messages (legacy; no longer auto-sent)           |
| `action_queue`         | Recovery queue for in-progress actions                 |

`monitor.py` is a 30-line script you can run in a second terminal to
watch new rows arrive during a long search.

---

## License

MIT — see [`LICENSE`](./LICENSE).

## Author

Gal Cohen — [github.com/outlast85](https://github.com/outlast85)
