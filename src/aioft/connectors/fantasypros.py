"""FantasyPros specific connectors."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Mapping, MutableMapping, Optional

import httpx

from .base import Connector, ConnectorConfig

USER_AGENT = "aioft/0.1 (+https://example.com)"


def _slugify(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.lower())
    normalized = normalized.strip("-")
    if not normalized:
        raise ValueError(f"Unable to slugify player name '{value}'.")
    return normalized


def _extract_app_data(html: str) -> Dict[str, Any]:
    marker = "FP.appData"
    idx = html.find(marker)
    if idx == -1:
        raise ValueError("FantasyPros payload missing FP.appData block.")
    start = html.find("{", idx)
    if start == -1:
        raise ValueError("FantasyPros FP.appData block malformed.")

    depth = 0
    end = start
    for pos in range(start, len(html)):
        ch = html[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = pos
                break
    if depth != 0:
        raise ValueError("FantasyPros FP.appData block could not be parsed.")
    data = html[start : end + 1]
    return json.loads(data)


class FantasyProsStartSitConnector(Connector):
    """Scrapes the Who-Should-I-Start page and normalizes the vote share."""

    BASE_URL = "https://www.fantasypros.com/nfl/start/{player_a}-{player_b}.php"
    SCORING_MAP = {
        "ppr": "PPR",
        "half_ppr": "HALF",
        "half": "HALF",
        "standard": "STD",
    }

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.player_a_key = metadata.get("player_a_key") or "flex_a"
        self.player_b_key = metadata.get("player_b_key") or "flex_b"
        self.scoring_override = metadata.get("scoring")
        self.timeout = float(metadata.get("timeout", 20))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        players = context.get("players") or {}
        player_a = players.get(self.player_a_key)
        player_b = players.get(self.player_b_key)
        if not player_a or not player_b:
            raise ValueError(
                f"FantasyPros connector expected player keys '{self.player_a_key}' "
                f"and '{self.player_b_key}' to exist in the case file."
            )

        scoring = self._resolve_scoring(context)
        slug_a = _slugify(player_a["name"])
        slug_b = _slugify(player_b["name"])
        url = self.BASE_URL.format(player_a=slug_a, player_b=slug_b)
        params = {"scoring": scoring}

        async with httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": USER_AGENT}) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            html = response.text

        app_data = _extract_app_data(html)
        payload = self._build_payload(app_data, url, scoring)
        return payload

    def _build_payload(self, data: Mapping[str, Any], url: str, scoring: str) -> Dict[str, Any]:
        selected_players = data.get("selected_players", [])
        id_to_player: MutableMapping[int, Dict[str, Any]] = {}
        for entry in selected_players:
            id_to_player[int(entry["player_id"])] = entry

        voting: List[Dict[str, Any]] = data.get("player_combo", {}).get("voting", [])
        if not voting:
            raise ValueError("FantasyPros response missing voting breakdown.")
        ordered = sorted(voting, key=lambda item: item.get("percentage", 0), reverse=True)
        winner = ordered[0]
        loser = ordered[1] if len(ordered) > 1 else None
        winner_info = id_to_player.get(int(winner["player_id"]), {})

        detail_players = []
        for vote in ordered:
            player_info = id_to_player.get(int(vote["player_id"]), {})
            detail_players.append(
                {
                    "name": player_info.get("name"),
                    "team": player_info.get("team"),
                    "percentage": vote.get("percentage", 0) / 100,
                    "expert_sample": vote.get("expert_count"),
                }
            )

        headline = f"Start {winner_info.get('name', 'player')} ({winner.get('percentage', 0):.0f}% experts)"
        matchups = data.get("player_combo", {}).get("matchups", {})

        detail: Dict[str, Any] = {
            "scoring": scoring,
            "players": detail_players,
            "matchups": matchups,
            "source_url": url,
        }
        if loser:
            detail["loser_percentage"] = loser.get("percentage", 0) / 100
        return {
            "source": self.config.name,
            "headline": headline,
            "confidence": float(winner.get("percentage", 0)) / 100,
            "detail": detail,
        }

    def _resolve_scoring(self, context: Mapping[str, Any]) -> str:
        if self.scoring_override:
            scoring = self.scoring_override.lower()
        else:
            scoring = (context.get("scoring_format") or "ppr").lower()
        return self.SCORING_MAP.get(scoring, scoring.upper())


__all__ = ["FantasyProsStartSitConnector"]
