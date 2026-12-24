# Berlin Classics Newsletter

## Commands

```powershell
venv\Scripts\activate.ps1                            # activate venv
venv\Scripts\python.exe -m pytest tests/ -v           # 97 sync tests, no external deps
ruff check .                                          # lint (no config file = defaults)
```

## Run modes

All `.bat` files delegate to `scripts\run_timed.bat` which activates venv, runs `python main.py %*`, logs elapsed time.

| Command | Effect |
|---|---|
| `run_process.bat` | cache → scrape missing → TMDB → newsletter |
| `run_fresh.bat` | `--no-cache`: fresh scrape all sites |
| `run_cached.bat` | `--fast`: skip TMDB, re-apply title/year filters (instant) |
| `run_babylon.bat` | rescrape Babylon only, rest from cache |
| `run_zoo_palast.bat` | rescrape Zoo Palast only |
| `run_bestofcinema.bat` | rescrape Best of Cinema only |
| `run_openair.bat` | rescrape Open Air Kino only |
| `run_filmrausch.bat` | rescrape Filmrausch only, rest from cache |
| `deploy.bat` | copy `output/newsletter_*.html` → `docs/index.html`, commit, push to GitHub Pages |

**Auto-run rule**: after code changes, auto-generate the newsletter to verify output:

| Change type | Run |
|---|---|
| Template/design (CSS, layout, Jinja) | `run_cached.bat` |
| Year threshold, title filters | `run_cached.bat` |
| TMDB matching / `_clean_title` | `run_process.bat` (or `run_fresh.bat` if cache stale, then `--re-enrich`) |
| Single cinema scraper | Individual cinema bat, then `run_cached.bat` for full output |
| Multiple scrapers / new fields | `run_fresh.bat` |

**`--re-enrich`**: clears TMDB memory cache, re-runs TMDB on raw cache — use when `_clean_title` / matching logic changes.

**Cache staleness**: `--re-enrich` loads OLD raw cache (`cache/screenings.json`), does NOT re-scrape. If scraper was updated (new fields like `production_year`), run `run_fresh.bat` first, THEN `--re-enrich`.

## Pipeline

```
scrape → cache/screenings.json → title filters → TMDB enrich → filter_no_tmdb → cache/screenings_enriched.json → year filter → future filter (render) → new-flags → newsletter → snapshot
```

- **Raw cache** (`cache/screenings.json`): scraper output before TMDB.
- **Rich cache** (`cache/screenings_enriched.json`): after TMDB, before year/title filters.
- **Snapshot history** (`cache/snapshots/screenings_YYYY-MM-DD.json`, 14-day rotation): keys-light of the RENDERED classics set (`movie_title`, `venue`, `date`, `year`, `tmdb_url`). Written by `_render_newsletter` after every render (all modes incl. `--fast`). Baseline for `is_new` = union of snapshots from the last `newsletter.new_highlight_days` (default 7); no baseline → nothing flagged.
- **New detection**: `screening_key()` = `(movie_title, venue_name or cinema_name, date.isoformat())`. New screening date/venue of a known film counts as new. `Screening.is_new` renders as poster glow (`.is-new .poster`), no badge element. Highlight window via `newsletter.new_highlight_days` in `config.yaml` (default 7).
- **Footer sources** (`rendered_cinemas`): only cinemas present in the rendered set — computed in `_render_newsletter`, footer iterates that list, not `config.cinemas`.

## Architecture

- `Screening` dataclass (`scrapers/base.py`): `cinema_name`, `movie_title`, `date`, `url`, `year`, `poster_url`, `tmdb_url`, `skip_year_filter`, `runtime`, `venue_name`, `production_year`, `original_title`, `is_new`
- TMDB enrichment groups by `(movie_title, production_year, original_title)`, queries TMDB once per group, mutates `Screening` in place.
- TMDB rate-limited: `asyncio.Semaphore(5)` + 3 retries with exponential backoff (2s/4s/8s) on 429.
- Year threshold: `datetime.now().year - 10`. Films ≤ threshold or with `skip_year_filter=True` pass.
- Template groups by `cinema_name` (grouping pre-built as `grouped_screenings` in `services/newsletter.py`, incl. `maps_url` per section). `venue_name` is only the GCal/`data-cinema` label (Open Air sets it per venue, section stays "Open Air Cinema").
- `locale.setlocale(locale.LC_TIME, "de_DE.UTF-8")` at module level in `services/newsletter.py` — breaks if locale unavailable.
- **Timezone pitfall**: Kinoheld dates (`datetime.fromisoformat`) are timezone-aware; other scrapers produce naive datetimes. Sort must use `.replace(tzinfo=None)` — see `main.py:446`.
- **Past-days filter**: `_filter_future()` (main.py) drops screenings with `date.date() < heute` (reiner Tag-Vergleich, keine Uhrzeit/Zeitzone) am Anfang von `_render_newsletter` — vor `rendered_names`, `apply_new_flags`, `generate` und `save_snapshot`, damit Footer + Snapshot konsistent bleiben. Zusätzlich blendet das Template-JS `hidePastScreenings()` beim Laden Karten mit `data-date < heute` aus und verbirgt Kinosektionen ohne sichtbare Karte — die nur wöchentlich neu deployed Seite bleibt so auch an Tagen ohne Lauf aktuell.

## Scraper gotchas

- **Babylon**: HTTP GET to `/programm`. Each `.mix` `<li>` has `cat-*` CSS class. `_strip_festival_prefix` auto-detects festival sections. Uses `.right-mix .mix-title`, `.mix-introtext` (year via `extract_production_year`, original via `[...]`), `.right-mix .runtime`. **Year pitfall**: `strip_title_from_intro` must remove the title from the intro BEFORE year extraction, else title-borne years win (e.g. "2001" from "2001: A Space Odyssey" → production_year 2001 instead of 1968); it normalizes `\xa0` (non-breaking space) because intro and title differ there. Date has no year → `resolve_screening_date` assumes current year, rolls to next year if in the past; unparseable dates log a warning and fall back to today 20:00.
- **Zoo Palast**: Playwright-based. Intercepts API JSON from `premiumkino.de/program` via network listener. Also scrapes `/specials/filmklassiker` to set `skip_year_filter=True`. Chromium only launches when a Zoo scrape is actually requested (`_needs_browser`); pure-HTTP runs skip it.
- **Best of Cinema**: Fetches each movie subpage. `Produktionsjahr:` and `Laufflänge` regex. **Date**: subpages show `DD.MM.YY` (site switched from YYYY, e.g. `01.06.27`) — `parse_boc_date` accepts 2–4-digit years (YY → 2000+YY) and unpadded day/month; unparseable → movie skipped with warning, **never** `datetime.now()` (a now()-fallback made every entry permanently "new": screening keys carry the scrape timestamp). `_is_movie_link` uses the exclusion list only — a `_`/digit heuristic once dropped plain slugs like `/drive`.
- **Open Air Kino**: No `production_year` or `runtime`. Date in `div.meta_kino` previous sibling of `<article>`, uses `[\w.]+` for abbreviated German months. Multi-cinema aggregator — sets `venue_name`. Missing year part → current year + same past-date rollover as Babylon (`resolve_openair_date`); unparseable dates are skipped with a warning, never `datetime.now()`.
- **Filmrausch**: HTTP-only (no Playwright). Parses embedded `<script id="programm-script-config-js-extra">` JSON (`filmrausch_php_vars.cached_data`). Strips `SPECIAL:`, `Klimareihe:`, `OPEN AIR:`, `OFFENE LEINWAND:`, `REEL LOVE:`, `MONDO VIDEO` prefixes via loop. Dates from `isoFull` are timezone-aware. Backend = Kinoheld.

## TMDB matching (`services/tmdb.py`)

`get_movie_info` receives `expected_year`, `original_title`, and `scraped_runtime`.

If `original_title` + `expected_year` both provided: search TMDB by original title + exact year first. Skip fallback if found.

Fallback main search: BOTH `de-DE` + `en-US`, deduplicated by TMDB ID.

**With `expected_year` known:**
1. Exact title + exact year → `_pick_by_runtime` if multiple
2. Exact title ±3yr → same runtime tiebreaker
3. Exact year (any title)
4. ±3yr + similarity ≥ 0.8
5. ±2yr + similarity ≥ 0.5
6. Best similarity via `_pick_best_similarity_match` (≥0.7): title similarity wins, year diff only breaks ties (a same-title Doku with closer year must not beat the real film, e.g. TMDB 699744 vs 62 for "2001")

**Without `expected_year` (e.g. Open Air Kino):**
- Exact title matches → `_pick_by_runtime` if multiple + runtime > 0, else by TMDB `popularity`
- Fallback: fuzzy similarity

**Key helpers:**
- `_any_title_matches(movie, search_title)`: checks BOTH `title` and `original_title`. Critical for German-localized entries (TMDB 578: `title="Der weiße Hai"`, `original_title="Jaws"`).
- `_best_title_similarity(movie, search_title)`: max of title/original_title similarity.
- `_pick_by_runtime(candidates, scraped_runtime)`: fetches TMDB runtimes in parallel, picks closest.
- `_calculate_title_similarity(title1, title2)`: word-level (exact → 1.0, substring → 0.8, common-word ratio, else 0.0).
- `_clean_title`: NFD-normalizes, strips known series/festival prefixes. Add patterns here for obscure titles. Also handles multi-part titles ("trilogie"/"marathon"/"X-hour").
- Prefix patterns live in `DEFAULT_TITLE_PREFIX_PATTERNS` (`services/tmdb.py`), extendable via `tmdb.title_prefix_patterns` in `config.yaml` (no code change needed for new festivals). TMDB HTTP uses one shared `AsyncClient` per run (closed via `aclose()`); cache key includes `scraped_runtime`.

## Setup

- `TMDB_API_KEY` in `.env` (create from scratch, no template file)
- Python 3.13+, `pip install -r requirements.txt` → `playwright install chromium`
- `cache/`, `output/`, `venv/`, `logs/`, `.pytest_cache/`, `docs/index-*.html` (OneDrive conflict copies) in `.gitignore`; `.env` never committed
- Scheduled Task (Windows): `NewsletterDaily`, runs `scripts\run_daily.bat`
  - **Primary/failover across machines** (same OneDrive-synced folder): `WORKSTATIONDELL` WEEKLY, Tue 14:00 (primary; switched from daily 2026-12-14 — snapshot diffs show new program entries land Sun/Mon: Babylon batch Sun, Zoo Palast batch Mon; Tuesday catches both). `FORGE1` failover (16:00) is DISABLED since 2026-10-12: task deleted on FORGE1 via `scripts\disable_forge_task.bat` (run once there; tasks are per-machine, not OneDrive-synced) and `run_daily.bat` hard-skips on FORGE1 (`goto :forge_disabled`). Re-enable: remove the guard in `run_daily.bat` + re-run `scripts\setup_failover_forge1.bat` on that machine. Whoever runs second skips via markers.
  - **Three markers** in `cache/`: `run_<yyyy-MM-dd>.txt` (run started, contains `%COMPUTERNAME%` + timestamp), `scraped_<yyyy-MM-dd>.txt` (fresh `--no-cache` scrape succeeded, written by `run_daily.bat`), and `deployed_<yyyy-MM-dd>.txt` (deploy succeeded, written by `deploy_quiet.bat`). Logic: scraped + deployed exist → skip (fresh run done today); deployed alone does NOT skip (manual deploy without fresh scrape → scheduled run still scrapes fresh); fresh run marker (<30 min, other run may still go) → skip; stale run marker without deploy → skip scrape, retry deploy (failover); no marker → full run. Run marker deleted on pipeline failure (allows retry). Markers >14 days cleaned up automatically.
  - **Batch exit-code rule**: NEVER `exit /b <nonzero>` from inside a parenthesized `(...)` block — cmd silently turns it into exit 0 (killed a whole debug session on this). All failure exits live at flat `:labels`, reached via `goto`. Same for `for /f ('...')` commands: no unprotected inner single quotes (wrap the `-Command` in double quotes, keep pipes inside them).
  - **Exit codes**: `main.py` returns 0 ok / 1 fatal (no data) / 2 no API key (via `SystemExit`); `run_timed.bat` propagates Python's code (captured before time math). So a failed scrape/deploys surfaces as non-zero to Task Scheduler instead of a fake success.
  - Full fresh scrape (`--no-cache`) + deploy via `scripts\deploy_quiet.bat` (no `pause`, so it won't hang when run headless). Deploy is concurrency-safe: `git -c gc.auto=0` (no interactive gc cleanup), `GIT_TERMINAL_PROMPT=0`, `pull --rebase` before push + one push retry. Logs to `logs\scheduler.log` with `%COMPUTERNAME%`.
  - Task registered via XML (path contains ` - ` which breaks schtasks quoting): `schtasks /create /tn NewsletterDaily /xml <file> /f`, runs as current user (`InteractiveToken`), `MultipleInstancesPolicy=IgnoreNew`. Weekly schedule source: `scripts\task_weekly_tue.xml` — must be saved UTF-16 (schtasks fails with "unable to switch the encoding" if file bytes and XML encoding declaration differ). Failover import (currently disabled on FORGE1): `scripts\setup_failover_forge1.bat` (imports `scripts\task_failover_16h00.xml`, deletes legacy task); counterpart for removal: `scripts\disable_forge_task.bat` (warns if `%COMPUTERNAME%` is not FORGE1).
  - Legacy (DEPRECATED): `NewsletterGenerator` (every 3 days at 13:00, `scripts\run_scheduled.bat` + `setup_scheduler.bat`) — no marker guard, breaks the primary/failover scheme. Do not re-register.

## Test quirks

- All 97 tests synchronous, no external dependencies.
- `conftest.py` provides `tmdb_service` (fake API key), `sample_screenings` (3 fixtures), `config_file` (tmp_path YAML), `filmrausch_embedded_json` fixture.
- No tests exercise the actual TMDB API — mocking needed for integration tests.

## Key files

| File | Purpose |
|---|---|
| `main.py` | Entrypoint: CLI arg parsing, orchestrates scrape → cache → enrich → filter → render |
| `scrapers/base.py` | `Screening` dataclass, `BaseScraper` with `fetch_page`/`fetch_page_js` helpers |
| `services/tmdb.py` | TMDB enrichment with retry, semaphore, title cleaning, runtime disambiguation |
| `services/newsletter.py` | Jinja2 rendering with `de_DE` locale |
| `templates/newsletter.html` | Single Jinja2 template with inline CSS/JS |
| `config.yaml` | Cinema configs, title filters, output format |

## Git workflow ("Commit all")

- Trigger phrase `Commit all` = run `git add -A`, review `git diff --cached --stat` + `git diff --cached`, commit with conventional message (`feat:`/`fix:`/`refactor:`).
- Before committing, intervene (stop + ask) on: secrets in diff (`.env`, keys), unexpected huge files, `cache/`/`output/` data or OneDrive conflict copies staged, branch `behind origin`, unclear diffs.
- `Commit all` never pushes/deploys. Push/deploy only on explicit `push`/`deploy` instruction. Manual `docs/`-only deploys by the user are always safe (idempotent live-site update); source commits are coordinated.
