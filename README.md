# All-In-One Fantasy Tool

This repository aggregates fantasy-football advice across multiple public sources (start/sit, trade analyzers, waiver recommendations, etc.). Connectors are modular, so you can plug in any site/API and blend their outputs into a single actionable report for a given case file.

## Project layout

```text
.
|- cases/          # YAML files describing each scenario you want evaluated
|- config/         # Connector configuration (which tools to call and how)
|- scripts/        # Utility helpers (git auto-push, etc.)
|- src/aioft/      # Python package with connectors, orchestration and CLI
`- pyproject.toml  # Dependencies + CLI entry point (aioft)
```

## How it works

1. A `CaseContext` describes the roster decision or trade under review (`cases/sample_case.yaml` for dynasty, `cases/redraft_case.yaml` for seasonal leagues). Each case specifies `league_format`, `scoring_format`, and any metadata you want exposed to connectors.
2. `config/connectors.yaml` lists the sites/tools to run. Each entry defines `metadata.type` (e.g., `fantasypros_start_sit`, `fantasypros_ecr_trade`, `dynastyprocess_trade`, `sleeper_trending`, `manual`, `http_html`, `http_json`, etc.), plus connector-specific options and optional `formats` / `scoring_formats` filters.
3. The `aioft` CLI loads the case + connectors, executes them concurrently, and prints an aggregated report grouped by category. The CLI now emits a summary section that surfaces the highest-confidence recommendation per category before printing the detailed breakdown.

If automation is impossible for a given source, inject your own research via the `manual` connector (see below). Every external connector runs inside its own asyncio task; failures are downgraded into structured error recommendations so that one flaky integration can no longer crash the report.

## Included connectors

| Connector | Type | Description |
| --- | --- | --- |
| `fantasypros_start_sit` | Scraper | Pulls the FantasyPros Who-Should-I-Start vote share for the two players defined in your case file and converts it into a normalized recommendation. |
| `fantasypros_ecr_trade` | Public CSV | Uses the FantasyPros Expert Consensus Rankings CSVs (PPR, Half-PPR, Standard) to compute approximate trade values for redraft, best-ball, and keeper leagues. |
| `dynastyprocess_trade` | Public CSV | Downloads the latest DynastyProcess crowd-sourced trade values and grades Team A vs Team B (with optional pick templates rendered via Jinja). |
| `sleeper_trending` | REST API | Calls Sleeper's trending adds/drops endpoint and surfaces the hottest waiver names for the positions you care about. |
| `manual` | Case/File | Injects user-supplied recommendations from the case file (or a JSON/YAML file) whenever external automation is unavailable. |
| `http_html` | Configurable | Performs a templated HTTP request and extracts page data with CSS selectors. Useful for simple scrapes without writing code. |
| `http_json` | Configurable | Performs a templated HTTP request, parses JSON, and maps specific fields into a recommendation - ideal for REST APIs. |
| `sleeper_player_status` | REST API | Looks up case players inside Sleeper's player index and surfaces live injury/status notes. |

## Manual inputs (no filler data)

When you need to include local scouting notes or the output of a site without an accessible API, add a manual connector. Populate the case file with real data and wire a connector to that location:

```yaml
# cases/sample_case.yaml
metadata:
  manual:
    waiver_notes:
      source: "League notebook"
      headline: "Prioritize Emanuel Wilson on waiver claims"
      confidence: 0.6
      detail:
        faab_percent: 22
        notes:
          - "Aaron Jones knee injury keeps snaps open"
          - "Need RB depth with Christian Kirk on bye"
```

```yaml
# config/connectors.yaml
  - category: waiver
    connectors:
      - id: local_waiver_notes
        name: Local Waiver Notes
        enabled: false
        metadata:
          type: manual
          case_key: metadata.manual.waiver_notes
```

Manual connectors can also render external files:

```yaml
metadata:
  type: manual
  file: "manual_inputs/{{ case_id }}_waiver.yaml"
```

The file can be JSON or YAML and supports Jinja templating, so you can keep a living notebook (`manual_inputs/week12_notes.yaml`) and the tool will merge it alongside the automated sources. No canned/mock payloads are shipped - any manual insight that shows up in a report is something you provided.

## Automated status and waiver coverage

Out of the box the config hits multiple live sources so you can install and run without touching YAML:

- `Sleeper Trending Adds` and `Sleeper Trending Drops` fetch the hottest transactions across RB/WR/TE so you know which players are rising or falling.
- `Sleeper Player Status` automatically looks up every player referenced in your case (start/sit, trade assets, etc.) and reports their latest injury tag, team, practice notes, and depth chart data from Sleeper's player index.

Because these connectors only rely on public data, the sample case works immediately after `pip install -e .`.

## Pluggable HTTP connectors

You can integrate almost any public endpoint without writing new Python:

```yaml
- id: fantasy_api_json
  name: Example JSON API
  enabled: true
  metadata:
    type: http_json
    request:
      url: "https://api.example.com/report?player={{ players.flex_a.name | urlencode }}"
      headers:
        Authorization: "Bearer {{ metadata.api_token }}"
    context_fields:
      opponent: "data.matchup.opponent"
    fields:
      headline:
        template: "{{ value }} vs {{ context.opponent }}"
        path: "data.summary"
      confidence: "data.confidence"
    detail_fields:
      raw: "data"
```

`http_html` works the same way but uses CSS selectors instead of JSON paths. Both connectors understand templated URLs/bodies plus optional headers.

## Getting started

```bash
python -m pip install -e .

# Dynasty example
aioft cases/sample_case.yaml
# or: python -m aioft cases/sample_case.yaml

# Redraft example (Half-PPR) with automatic git push afterwards
aioft cases/redraft_case.yaml --auto-push --git-message "run half-ppr report"
```

Expected output (trimmed):

```text
Case [week12_decision]: Decide FLEX between Deebo Samuel and Christian Watson plus trade and waiver checks.
Scoring: PPR | Week: 12 | League size: 12

=== SUMMARY ===
- START_SIT: Start Christian Watson (100% experts) via FantasyPros Start/Sit (Live)
- TRADE: Your Side has 35% edge via DynastyProcess values via DynastyProcess Trade Values
- WAIVER: Emanuel Wilson leads Sleeper add trends (2.0M) via Sleeper Trending Adds
- OTHER: All tracked players are healthy per Sleeper via Sleeper Player Status

=== START_SIT (1 sources) ===
- FantasyPros Start/Sit (Live): Start Christian Watson (100% experts) (100%)
  details: {...}

=== OTHER (1 sources) ===
- Sleeper Player Status: All tracked players are healthy per Sleeper (40%)
  details: {...}
```

## Browser-based workflow

Prefer a UI instead of editing YAML? Launch the FastAPI server and open your browser:

```bash
python -m aioft.web
# or: uvicorn aioft.web:app --reload
```

Navigate to `http://localhost:8000` and fill out the form (case summary, league/scoring format, week/size, player names/teams). Submitting the form runs all live connectors and shows both a summary and the full detail per source directly in the browser.

## Implementing new connectors

1. Create a new class under `src/aioft/connectors/` inheriting from `Connector` (only needed when `manual`, `http_html`, or `http_json` cannot cover the site).
2. Wire up authentication/scraping for the target site (requests + BeautifulSoup/httpx, Playwright, etc.).
3. Normalize the tool output into the structure returned by `Connector.fetch`.
4. Register the class in `DEFAULT_REGISTRY` (see `src/aioft/aggregator.py`) with a unique type name.
5. Update `config/connectors.yaml` so the connector's `metadata.type` matches your registration and include any other arguments.

Because everything is config-driven, you can mix manual inputs, HTTP scrapers, public APIs, or headless-browser automation simultaneously. Enable or disable connectors per case via the `formats` filters or the case metadata you supply.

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

- `category` controls how the CLI groups the recommendations (`start_sit`, `trade`, `waiver`, `other`, ...).
- `metadata.type` must match an entry in `DEFAULT_REGISTRY`.
- Additional metadata is connector-specific. Trade connectors, for example, understand `team_a_keys`, `team_b_keys`, and templated extra assets. The generic HTTP connectors use `metadata.request` + selectors/paths for arbitrary scrapes.

### Case file anatomy

```yaml
case_id: week12_decision
summary: "short human summary"
league_format: dynasty   # redraft | dynasty | keeper | best_ball
scoring_format: ppr      # standard | half_ppr | ppr | custom
week: 12
league_size: 12
players:
  flex_a:
    name: Deebo Samuel
    position: WR
metadata:
  manual:
    waiver_notes:
      source: "League notebook"
      headline: "Prioritize Emanuel Wilson"
      confidence: 0.6
      detail:
        faab_percent: 22
```

Anything you add under `players` or `metadata` becomes available to connector templates (e.g., `{{ players.flex_a.name }}`).

## Automatic GitHub pushes

Want the tool to stay truly "all in one"? Pass `--auto-push` (optionally `--git-message`) and the CLI will run `scripts/git-auto-push.ps1` right after the report finishes. The helper script stages all changes, commits with your message (or a timestamp if omitted), and pushes to the repo.

```powershell
aioft cases/sample_case.yaml --auto-push --git-message "Update dynasty report"
```

You can still invoke the script manually:

```powershell
.\scripts\git-auto-push.ps1 -Message "describe your update"
```

Either path skips the commit if nothing is staged, so it remains safe to run repeatedly or wire into higher-level automations.

## Next steps

- Build additional HTTP/HTML or bespoke connectors for the sites you rely on most (FantasyPros trade finder, FantasyLife, KeepTradeCut, etc.).
- Add persistence/caching (Redis/local cache) so repeated lookups reuse responses and respect rate limits.
- Layer scoring logic on top of the raw responses (weighted consensus, custom heuristics, league-history adjustments).
- Surface the report via a simple FastAPI endpoint or React front-end for easier consumption.

