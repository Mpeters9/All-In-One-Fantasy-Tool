"""FantasyPros ECR based trade valuation for redraft/best-ball contexts."""

from __future__ import annotations

import asyncio
import csv
import io
from typing import Any, Dict, Mapping, MutableMapping, Optional, Sequence

import httpx

from .base import Connector, ConnectorConfig

ECR_URLS = {
    "ppr": "https://raw.githubusercontent.com/bendominguez0111/fantasy-csv-data/master/fantasypros/ecr/PPR_ECR.csv",
    "half_ppr": "https://raw.githubusercontent.com/bendominguez0111/fantasy-csv-data/master/fantasypros/ecr/HALF_PPR_ECR.csv",
    "standard": "https://raw.githubusercontent.com/bendominguez0111/fantasy-csv-data/master/fantasypros/ecr/STANDARD_ECR.csv",
}


def _normalize_name(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


class FantasyProsEcrTradeConnector(Connector):
    """Uses public consensus rankings to approximate redraft trade value."""

    _cache: MutableMapping[str, tuple[float, MutableMapping[str, Sequence[Dict[str, Any]]]]] = {}
    _locks: MutableMapping[str, asyncio.Lock] = {}
    _cache_ttl = 12 * 60 * 60

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.team_a_keys = metadata.get("team_a_keys") or ["trade_in"]
        self.team_b_keys = metadata.get("team_b_keys") or ["trade_out"]
        self.team_a_label = metadata.get("team_a_label", "Team A")
        self.team_b_label = metadata.get("team_b_label", "Team B")
        self.scoring_override = metadata.get("scoring")
        self.timeout = float(metadata.get("timeout", 20))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        scoring = (self.scoring_override or context.get("scoring_format") or "ppr").lower()
        csv_url = ECR_URLS.get(scoring, ECR_URLS["ppr"])
        rankings = await self._load_rankings(csv_url)
        players = context.get("players") or {}

        team_a_assets = self._collect_assets(players, self.team_a_keys, rankings)
        team_b_assets = self._collect_assets(players, self.team_b_keys, rankings)

        team_a_total = sum(asset["value"] for asset in team_a_assets)
        team_b_total = sum(asset["value"] for asset in team_b_assets)
        total = team_a_total + team_b_total or 1.0
        advantage = abs(team_a_total - team_b_total) / total
        winner = self.team_a_label if team_a_total >= team_b_total else self.team_b_label
        headline = f"{winner} has {advantage:.0%} edge via FantasyPros ECR"
        confidence = 0.55 + (advantage / 2)

        detail = {
            "scoring": scoring,
            "team_a": {
                "label": self.team_a_label,
                "total_value": team_a_total,
                "assets": team_a_assets,
            },
            "team_b": {
                "label": self.team_b_label,
                "total_value": team_b_total,
                "assets": team_b_assets,
            },
            "source_url": csv_url,
        }

        return {
            "source": self.config.name,
            "headline": headline,
            "confidence": min(confidence, 0.99),
            "detail": detail,
        }

    async def _load_rankings(
        self, url: str
    ) -> MutableMapping[str, Sequence[Dict[str, Any]]]:
        record = self.__class__._cache.get(url)
        now = asyncio.get_event_loop().time()
        if record and now - record[0] < self._cache_ttl:
            return record[1]

        lock = self._locks.setdefault(url, asyncio.Lock())
        async with lock:
            record = self.__class__._cache.get(url)
            if record and now - record[0] < self._cache_ttl:
                return record[1]
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(url)
                response.raise_for_status()
                buffer = io.StringIO(response.text)
            reader = csv.DictReader(buffer)
            mapping: MutableMapping[str, list[Dict[str, Any]]] = {}
            for row in reader:
                player_name = row.get("Player")
                if not player_name:
                    continue
                slug = _normalize_name(player_name)
                mapping.setdefault(slug, []).append(row)

            self.__class__._cache[url] = (now, mapping)
            return mapping

    def _collect_assets(
        self,
        players: Mapping[str, Mapping[str, Any]],
        keys: Sequence[str],
        rankings: Mapping[str, Sequence[Dict[str, Any]]],
    ) -> list[Dict[str, Any]]:
        assets: list[Dict[str, Any]] = []
        for key in keys:
            player = players.get(key)
            if not player:
                raise ValueError(f"Case is missing player entry '{key}' required by {self.config.id}.")
            lookup = self._match_player(player["name"], player, rankings)
            value = self._score_value(lookup)
            assets.append(
                {
                    "name": player["name"],
                    "value": value,
                    "rank": float(lookup["Rank"]) if lookup else None,
                    "position": lookup.get("Pos") if lookup else player.get("position"),
                    "adp": float(lookup["ADP"]) if lookup and lookup.get("ADP") else None,
                    "not_found": lookup is None,
                }
            )
        return assets

    @staticmethod
    def _score_value(entry: Optional[Mapping[str, Any]]) -> float:
        if not entry:
            return 0.0
        try:
            rank = float(entry.get("Rank", 250))
        except (TypeError, ValueError):
            rank = 250.0
        return max(0.0, 400.0 - rank * 3.0)

    @staticmethod
    def _match_player(
        player_name: str,
        context: Mapping[str, Any],
        rankings: Mapping[str, Sequence[Dict[str, Any]]],
    ) -> Optional[Mapping[str, Any]]:
        slug = _normalize_name(player_name)
        matches = rankings.get(slug)
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0]
        position = (context.get("position") or "").upper()
        for candidate in matches:
            if position and (candidate.get("Pos") or "").upper() == position:
                return candidate
        return matches[0]


__all__ = ["FantasyProsEcrTradeConnector"]
