# All-In-One Fantasy Tool

This repository is a proof-of-concept for aggregating fantasy-football advice across external tools (start/sit, trade analyzers, waiver recommendations, etc.). The implementation is intentionally modular so you can plug any site/API connector and blend their outputs into a single actionable report for a given case.

## Project layout

```
.
├── cases/                 # YAML files describing the situation you want evaluated
├── config/                # Connector configuration (what tools to hit, with what settings)
├── sample_data/           # Offline responses used by the mock connectors
├── src/aioft/             # Python package with connectors, orchestration and CLI
└── pyproject.toml         # Dependencies + CLI entry point (aioft)
```

## How it works

1. A `CaseContext` describes the roster decision or trade under review (`cases/sample_case.yaml` for dynasty, `cases/redraft_case.yaml` for seasonal leagues). Each case now specifies its `league_format` (`redraft`, `dynasty`, `keeper`, `best_ball`) and scoring style.
2. `config/connectors.yaml` lists the sites/tools to run. Each connector entry includes metadata about how to execute it (type = `fantasypros_start_sit`, `fantasypros_ecr_trade`, `dynastyprocess_trade`, `mock`, etc.) and can declare `formats` / `scoring_formats` filters so the aggregator only runs the connectors that apply to the active case.
3. `aioft` CLI loads the case + connectors, executes them (concurrently) and prints an aggregated report grouped by category.

The sample config ships with real, publicly available data sources so you get meaningful output immediately. Mock connectors remain in the repo (disabled by default) so you can still run everything offline or while stubbing additional tools. Because the plumbing is config-driven, you can blend mocks, scrapers, public APIs, or browser automations as long as each connector implements the simple `Connector` interface.

## Included connectors

| Connector | Type | Description |
| --- | --- | --- |
| `fantasypros_start_sit` | Scraper | Pulls the FantasyPros Who-Should-I-Start vote share for the two players defined in your case file and converts it into a normalized recommendation. |
| `fantasypros_ecr_trade` | Public CSV | Uses the FantasyPros Expert Consensus Rankings CSVs (PPR, Half-PPR, Standard) to compute approximate trade values for redraft, best-ball, and keeper leagues. |
| `dynastyprocess_trade` | Public CSV | Downloads the latest DynastyProcess crowd-sourced trade values and grades Team A vs Team B (with optional pick templates rendered via Jinja). |
| `sleeper_trending` | REST API | Calls Sleeper's trending adds/drops endpoint and surfaces the hottest waiver names for the positions you care about. |
| `mock` | File | Loads canned JSON from `sample_data/` for offline/local development. |

## Getting started

```bash
python -m pip install -e .

# Dynasty example
aioft cases/sample_case.yaml

# Redraft example (Half-PPR) with automatic git push afterwards
aioft cases/redraft_case.yaml --auto-push --git-message "run half-ppr report"
```

Expected output (trimmed):

```
Case [week12_decision]: Decide FLEX between Deebo Samuel and Christian Watson plus trade and waiver checks.
Scoring: PPR | Week: 12 | League size: 12

=== START_SIT (1 sources) ===
- FantasyPros Start/Sit: Start Deebo Samuel (78%)
  details: {"start_percentage": 0.78, ...}
```

## Implementing real connectors

1. Create a new class under `src/aioft/connectors/` inheriting from `Connector`.
2. Wire up authentication/scraping for the target site (requests + BeautifulSoup, Playwright, etc.).
3. Normalize the tool output into the structure returned by `Connector.fetch`.
4. Register the class in `DEFAULT_REGISTRY` (see `aggregator.py`) with a unique type name.
5. Update `config/connectors.yaml` so the connector’s `metadata.type` matches your registration and include any other arguments (URLs, credentials, CSS selectors, request templates, etc.).

Because everything is config-driven, you can mix mock, HTTP, and headless-browser connectors simultaneously. You can also run different subsets per category or spin up nightly jobs to refresh waivers while running start/sit on Sundays.

### Connector configuration anatomy

```yaml
connector_groups:
  - category: start_sit
    connectors:
      - id: fantasypros_start_sit_live
        name: FantasyPros Start/Sit (Live)
        metadata:
          type: fantasypros_start_sit
          player_a_key: flex_a
          player_b_key: flex_b
          formats: [redraft, dynasty, keeper, best_ball]
```

- `category` drives how the CLI groups the recommendations (`start_sit`, `trade`, `waiver`, …).
- `metadata.type` must match an entry in `DEFAULT_REGISTRY`.
- Additional metadata is connector-specific. The built-in trade connectors, for example, understand `team_a_keys`, `team_b_keys`, `formats` filters, and Jinja-templated `team_a_extra_assets` so you can pull pick strings straight from the case file. The generic `http_html` connector still uses `metadata.request` + `metadata.selectors` for arbitrary scrapes.

### Case file anatomy

```yaml
case_id: week12_decision
summary: "short human summary"
league_format: dynasty   # redraft | dynasty | keeper | best_ball
scoring_format: ppr  # standard | half_ppr | ppr | custom
week: 12
league_size: 12
players:
  flex_a:
    name: Deebo Samuel
    position: WR
```

Anything you add under `players` or `metadata` becomes available to connector templates (e.g., `{{ players.flex_a.name }}`).

## Automatic GitHub pushes

Want the tool to stay truly “all in one”? Pass `--auto-push` (optionally `--git-message`) and the CLI will run `scripts/git-auto-push.ps1` right after the report finishes. The helper script stages all changes, commits with your message (or a timestamp if omitted), and pushes to the repo.

```powershell
aioft cases/sample_case.yaml --auto-push --git-message "Update dynasty report"
```

You can still invoke the script manually:

```powershell
.\scripts\git-auto-push.ps1 -Message "describe your update"
```

Either path skips the commit if nothing is staged, so it remains safe to run repeatedly or wire into higher-level automations.

## Next steps

- Build HTTP/HTML connectors for actual tool endpoints (e.g., FantasyPros, FantasyLife, KeepTradeCut). Use template strings to inject player/team context dynamically.
- Add persistence/caching (Redis/local cache) so repeated lookups reuse responses and respect rate limits.
- Layer scoring logic on top of the raw responses (e.g., weighted consensus, confidence heuristics).
- Surface the report via a simple FastAPI endpoint or React front-end for easier consumption.
