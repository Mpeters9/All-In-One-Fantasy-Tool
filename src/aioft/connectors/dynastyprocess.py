"""Connectors that leverage DynastyProcess public data dumps."""

from __future__ import annotations

import asyncio
import csv
import io
import time
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence

import httpx
from jinja2 import Environment

from .base import Connector, ConnectorConfig

VALUES_URL = "https://raw.githubusercontent.com/dynastyprocess/data/master/files/values.csv"
CACHE_TTL_SECONDS = 12 * 60 * 60  # refresh twice per day
USER_AGENT = "aioft/0.1 (+https://example.com)"
JINJA_ENV = Environment(autoescape=False)


def _normalize(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


class DynastyProcessTradeConnector(Connector):
    """Uses DynastyProcess crowd-sourced trade values to grade a deal."""

    _values_cache: Optional[tuple[float, MutableMapping[str, List[Dict[str, Any]]]]] = None
    _cache_lock: asyncio.Lock = asyncio.Lock()

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.format = (metadata.get("format") or "1qb").lower()
        if self.format not in {"1qb", "2qb", "superflex"}:
            raise ValueError("DynastyProcess connector format must be one of '1qb', '2qb', 'superflex'.")
        if self.format == "superflex":
            self.format = "2qb"

        self.value_field = "value_1qb" if self.format == "1qb" else "value_2qb"
        self.team_a_keys = metadata.get("team_a_keys") or ["trade_in"]
        self.team_b_keys = metadata.get("team_b_keys") or ["trade_out"]
        if not self.team_a_keys or not self.team_b_keys:
            raise ValueError("DynastyProcess connector requires team_a_keys and team_b_keys metadata entries.")

        self.team_a_label = metadata.get("team_a_label", "Team A")
        self.team_b_label = metadata.get("team_b_label", "Team B")
        self.team_a_extra_assets = metadata.get("team_a_extra_assets", [])
        self.team_b_extra_assets = metadata.get("team_b_extra_assets", [])
        self.timeout = float(metadata.get("timeout", 20))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        values_map = await self._get_values()
        players: Mapping[str, Mapping[str, Any]] = context.get("players") or {}

        team_a_assets = self._collect_assets(players, self.team_a_keys, self.team_a_extra_assets, context, values_map)
        team_b_assets = self._collect_assets(players, self.team_b_keys, self.team_b_extra_assets, context, values_map)

        team_a_total = sum(asset["value"] for asset in team_a_assets if asset["value"] is not None)
        team_b_total = sum(asset["value"] for asset in team_b_assets if asset["value"] is not None)

        total = team_a_total + team_b_total
        advantage = (abs(team_a_total - team_b_total) / total) if total else 0
        winner = self.team_a_label if team_a_total >= team_b_total else self.team_b_label
        headline = f"{winner} has {advantage:.0%} edge via DynastyProcess values"
        confidence = 0.5 + (advantage / 2)

        detail = {
            "format": self.format,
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
            "source_url": VALUES_URL,
        }

        return {
            "source": self.config.name,
            "headline": headline,
            "confidence": confidence,
            "detail": detail,
        }

    async def _get_values(self) -> MutableMapping[str, List[Dict[str, Any]]]:
        cached = self.__class__._values_cache
        now = time.time()
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]
        async with self._cache_lock:
            cached = self.__class__._values_cache
            if cached and now - cached[0] < CACHE_TTL_SECONDS:
                return cached[1]
            async with httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": USER_AGENT}) as client:
                response = await client.get(VALUES_URL)
                response.raise_for_status()
                text = response.text

            buffer = io.StringIO(text)
            reader = csv.DictReader(buffer)
            mapping: MutableMapping[str, List[Dict[str, Any]]] = {}
            for row in reader:
                name = row.get("player")
                if not name:
                    continue
                slug = _normalize(name)
                mapping.setdefault(slug, []).append(row)

            self.__class__._values_cache = (now, mapping)
            return mapping

    def _collect_assets(
        self,
        players: Mapping[str, Mapping[str, Any]],
        player_keys: Sequence[str],
        extra_assets: Sequence[str],
        context: Mapping[str, Any],
        values_map: Mapping[str, List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        assets: List[Dict[str, Any]] = []
        for key in player_keys:
            player = players.get(key)
            if not player:
                raise ValueError(f"Case is missing player entry '{key}' required by {self.config.id}.")
            assets.append(self._resolve_asset(player["name"], player, values_map))

        for template in extra_assets:
            rendered = self._render_template(template, context)
            if not rendered:
                continue
            assets.append(self._resolve_asset(rendered, None, values_map))
        return assets

    def _resolve_asset(
        self,
        name: str,
        player_context: Optional[Mapping[str, Any]],
        values_map: Mapping[str, List[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        slug = _normalize(name)
        matches = values_map.get(slug, [])
        best = self._match_entry(matches, player_context)
        value = float(best[self.value_field]) if best and best.get(self.value_field) else None

        return {
            "name": name,
            "value": value,
            "pos": best.get("pos") if best else None,
            "team": best.get("team") if best else None,
            "scrape_date": best.get("scrape_date") if best else None,
            "not_found": best is None,
        }

    @staticmethod
    def _match_entry(
        candidates: Sequence[Mapping[str, Any]],
        player_context: Optional[Mapping[str, Any]],
    ) -> Optional[Mapping[str, Any]]:
        if not candidates:
            return None
        if len(candidates) == 1 or not player_context:
            return candidates[0]

        target_pos = (player_context.get("position") or "").upper()
        target_team = (player_context.get("team") or "").upper()
        for candidate in candidates:
            pos = (candidate.get("pos") or "").upper()
            team = (candidate.get("team") or "").upper()
            if target_pos and target_pos == pos:
                if target_team and team and target_team == team:
                    return candidate
                return candidate
        return candidates[0]

    @staticmethod
    def _render_template(template: Any, context: Mapping[str, Any]) -> str:
        if not template:
            return ""
        if not isinstance(template, str):
            return str(template)
        rendered = JINJA_ENV.from_string(template).render(**context)
        return rendered.strip()


__all__ = ["DynastyProcessTradeConnector"]
