"""Simple CLI for the All-In-One Fantasy Tool."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import yaml

from .aggregator import Aggregator
from .config import load_config
from .models import AggregateReport, CaseContext


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Aggregate fantasy-football recommendations.")
    parser.add_argument("case_file", type=Path, help="Path to the YAML case description.")
    parser.add_argument(
        "--config-file",
        type=Path,
        default=Path("config/connectors.yaml"),
        help="Connector configuration file.",
    )
    parser.add_argument("--json", action="store_true", help="Emit the report as JSON for downstream tooling.")
    parser.add_argument(
        "--auto-push",
        action="store_true",
        help="Automatically run scripts/git-auto-push.ps1 after a successful run.",
    )
    parser.add_argument(
        "--git-message",
        type=str,
        help="Custom commit message used when --auto-push is enabled.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    raw_case = yaml.safe_load(args.case_file.read_text(encoding="utf-8"))
    case = CaseContext(**raw_case)

    config = load_config(args.config_file)
    aggregator = Aggregator(config)
    report = asyncio.run(aggregator.run(case))

    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        _print_report(report)
    if args.auto_push:
        _auto_push(args.git_message or f"aioft: {report.case.case_id}")


def _print_report(report: AggregateReport):
    print(f"Case [{report.case.case_id}]: {report.case.summary}")
    print(f"Scoring: {report.case.scoring_format.upper()} | Week: {report.case.week} | League size: {report.case.league_size}")
    top_recs = report.top_recommendations()
    if top_recs:
        print("\n=== SUMMARY ===")
        for category, rec in top_recs.items():
            print(f"- {category.upper()}: {rec.headline} via {rec.source} ({rec.confidence:.0%})")
    for category, recommendations in report.breakdown.items():
        print(f"\n=== {category.upper()} ({len(recommendations)} sources) ===")
        for rec in recommendations:
            print(f"- {rec.source}: {rec.headline} ({rec.confidence:.0%})")
            if rec.detail:
                print(f"  details: {json.dumps(rec.detail, indent=2)}")


def _auto_push(message: str):
    script = Path("scripts/git-auto-push.ps1")
    if not script.exists():
        print("auto-push requested but scripts/git-auto-push.ps1 is missing.", file=sys.stderr)
        return
    command = [
        "powershell.exe",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Message",
        message,
    ]
    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError as exc:
        print(f"auto-push failed: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
