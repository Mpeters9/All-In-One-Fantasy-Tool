"""Simple FastAPI server for browser-based usage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

import fastapi
from fastapi import Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .aggregator import Aggregator
from .config import load_config
from .models import CaseContext, PlayerContext

BASE_DIR = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = BASE_DIR / "templates"

if not TEMPLATE_DIR.exists():
    TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)

jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)
jinja_env.filters["jsonify"] = lambda value: json.dumps(value, indent=2, default=str)

config = load_config(Path("config/connectors.yaml"))
aggregator = Aggregator(config)
app = fastapi.FastAPI(title="All-In-One Fantasy Tool")


def render(template: str, **context):
    tpl = jinja_env.get_template(template)
    return HTMLResponse(tpl.render(**context))


@app.get("/", response_class=HTMLResponse)
async def index():
    return render(
        "index.html",
        summary=None,
        form_data={
            "case_id": "custom_case",
            "summary": "Describe your scenario...",
            "league_format": "redraft",
            "scoring_format": "ppr",
            "week": 12,
            "league_size": 12,
            "flex_a_name": "",
            "flex_a_team": "",
            "flex_b_name": "",
            "flex_b_team": "",
            "trade_in_name": "",
            "trade_in_team": "",
            "trade_out_name": "",
            "trade_out_team": "",
        },
    )


@app.post("/run", response_class=HTMLResponse)
async def run_case(
    request: Request,
    case_id: str = Form(...),
    summary: str = Form(...),
    league_format: str = Form("redraft"),
    scoring_format: str = Form("ppr"),
    week: Optional[int] = Form(None),
    league_size: Optional[int] = Form(None),
    flex_a_name: str = Form(...),
    flex_a_team: str = Form(""),
    flex_b_name: str = Form(...),
    flex_b_team: str = Form(""),
    trade_in_name: str = Form(...),
    trade_in_team: str = Form(""),
    trade_out_name: str = Form(...),
    trade_out_team: str = Form(""),
):
    players: Dict[str, PlayerContext] = {
        "flex_a": PlayerContext(name=flex_a_name.strip(), team=flex_a_team.strip() or None),
        "flex_b": PlayerContext(name=flex_b_name.strip(), team=flex_b_team.strip() or None),
        "trade_in": PlayerContext(name=trade_in_name.strip(), team=trade_in_team.strip() or None),
        "trade_out": PlayerContext(name=trade_out_name.strip(), team=trade_out_team.strip() or None),
    }
    case = CaseContext(
        case_id=case_id.strip() or "browser_case",
        summary=summary.strip() or "Custom scenario",
        league_format=league_format,
        scoring_format=scoring_format,
        week=week,
        league_size=league_size,
        players=players,
    )

    report = await aggregator.run(case)

    return render(
        "index.html",
        summary=report,
        form_data={
            "case_id": case.case_id,
            "summary": case.summary,
            "league_format": case.league_format,
            "scoring_format": case.scoring_format,
            "week": case.week or "",
            "league_size": case.league_size or "",
            "flex_a_name": players["flex_a"].name,
            "flex_a_team": players["flex_a"].team or "",
            "flex_b_name": players["flex_b"].name,
            "flex_b_team": players["flex_b"].team or "",
            "trade_in_name": players["trade_in"].name,
            "trade_in_team": players["trade_in"].team or "",
            "trade_out_name": players["trade_out"].name,
            "trade_out_team": players["trade_out"].team or "",
        },
    )


@app.get("/health")
async def health():
    return {"status": "ok"}


def main():
    import uvicorn

    uvicorn.run("aioft.web:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
