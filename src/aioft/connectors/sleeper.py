"""Sleeper API connectors."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple

import httpx

from .base import Connector, ConnectorConfig

TRENDING_URL = "https://api.sleeper.app/v1/players/nfl/trending/{trend_type}"
PLAYERS_URL = "https://api.sleeper.app/v1/players/nfl"
USER_AGENT = "aioft/0.1 (+https://example.com)"

_PLAYERS_CACHE: Optional[Dict[str, Any]] = None
_PLAYERS_LOCK: asyncio.Lock = asyncio.Lock()


async def _load_players(timeout: float) -> Dict[str, Any]:
    global _PLAYERS_CACHE
    if _PLAYERS_CACHE is not None:
        return _PLAYERS_CACHE
    async with _PLAYERS_LOCK:
        if _PLAYERS_CACHE is None:
            async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}) as client:
                response = await client.get(PLAYERS_URL)
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Unexpected payload returned from Sleeper players endpoint.")
                _PLAYERS_CACHE = {str(key): value for key, value in payload.items()}
    return _PLAYERS_CACHE  # type: ignore[return-value]


def _normalize_name(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


class SleeperTrendingConnector(Connector):
    """Uses Sleeper's public trending adds/drops endpoint for waiver context."""

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        trend_type = (metadata.get("trend_type") or "add").lower()
        if trend_type not in {"add", "drop"}:
            raise ValueError("Sleeper trend_type must be 'add' or 'drop'.")
        self.trend_type = trend_type
        self.limit = int(metadata.get("limit", 10))
        fetch_limit_default = max(self.limit * 2, self.limit + 5)
        self.fetch_limit = int(metadata.get("fetch_limit", fetch_limit_default))
        self.positions = {pos.upper() for pos in metadata.get("positions", []) if pos}
        self.timeout = float(metadata.get("timeout", 15))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        trending = await self._download_trending()
        players = await _load_players(self.timeout)

        enriched = []
        for entry in trending:
            player_id = str(entry.get("player_id"))
            player = players.get(player_id)
            if not player:
                continue
            position = (player.get("position") or player.get("fantasy_positions", [None])[0] or "").upper()
            if self.positions and position not in self.positions:
                continue
            team = (player.get("team") or (player.get("fantasy_positions") or [None])[0])
            name = player.get("full_name") or " ".join(filter(None, [player.get("first_name"), player.get("last_name")]))
            if not name:
                name = player_id

            enriched.append(
                {
                    "name": name,
                    "player_id": player_id,
                    "team": team,
                    "position": position,
                    "trending_count": entry.get("count", 0),
                }
            )
            if len(enriched) >= self.limit:
                break

        if not enriched:
            raise ValueError("Sleeper trending endpoint returned no players that matched the filters.")

        counts = [player["trending_count"] for player in enriched]
        total = sum(counts) or 1
        top = enriched[0]
        confidence = counts[0] / total

        headline = f"{top['name']} leads Sleeper {self.trend_type} trends ({self._format_count(top['trending_count'])})"
        detail = {
            "trend_type": self.trend_type,
            "players": [
                {
                    "name": item["name"],
                    "team": item["team"],
                    "position": item["position"],
                    "count": item["trending_count"],
                    "count_display": self._format_count(item["trending_count"]),
                }
                for item in enriched
            ],
            "source_url": f"https://sleeper.com/trending/{self.trend_type}",
        }

        return {
            "source": self.config.name,
            "headline": headline,
            "confidence": confidence,
            "detail": detail,
        }

    async def _download_trending(self) -> List[Dict[str, Any]]:
        url = TRENDING_URL.format(trend_type=self.trend_type)
        params = {"limit": self.fetch_limit}
        async with httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": USER_AGENT}) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                raise ValueError("Unexpected payload returned from Sleeper trending endpoint.")
            return data

    @staticmethod
    def _format_count(value: int) -> str:
        if value >= 1_000_000:
            return f"{value / 1_000_000:.1f}M"
        if value >= 1_000:
            return f"{value / 1_000:.1f}K"
        return str(value)


class SleeperPlayerStatusConnector(Connector):
    """Summarizes player availability/injury data directly from Sleeper."""

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.player_keys: Optional[List[str]] = metadata.get("player_keys")
        self.timeout = float(metadata.get("timeout", 15))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        players_section = context.get("players") or {}
        if not players_section:
            raise ValueError("Sleeper player status connector requires players in the case file.")
        selected_keys = self.player_keys or list(players_section.keys())

        sleeper_players = await _load_players(self.timeout)
        normalized_map = self._build_name_index(sleeper_players)

        roster_insights = []
        missing: List[str] = []

        for key in selected_keys:
            player = players_section.get(key)
            if not player:
                continue
            name = player.get("name")
            if not name:
                continue
            sleeper_entry = self._match_player(normalized_map, name)
            if not sleeper_entry:
                missing.append(name)
                continue
            player_payload = sleeper_entry[1]
            roster_insights.append(self._build_player_payload(name, player_payload))

        impactful = [
            item
            for item in roster_insights
            if item.get("injury_status") not in {None, "", "healthy", "Healthy"} or item.get("status", "").lower() != "active"
        ]

        if impactful:
            headline = f"Injury alerts for {len(impactful)} tracked players per Sleeper"
            confidence = min(0.5 + 0.1 * len(impactful), 0.95)
        else:
            headline = "All tracked players are healthy per Sleeper"
            confidence = 0.4

        detail = {
            "players": roster_insights,
            "missing_players": missing,
            "source_url": "https://sleeper.com",
        }

        return {
            "source": self.config.name,
            "headline": headline,
            "confidence": confidence,
            "detail": detail,
        }

    @staticmethod
    def _build_name_index(players: Mapping[str, Any]) -> Dict[str, Tuple[str, Mapping[str, Any]]]:
        index: Dict[str, Tuple[str, Mapping[str, Any]]] = {}
        for player_id, payload in players.items():
            name = payload.get("full_name") or " ".join(filter(None, [payload.get("first_name"), payload.get("last_name")]))
            if not name:
                continue
            index[_normalize_name(name)] = (player_id, payload)
        return index

    @staticmethod
    def _match_player(
        index: Mapping[str, Tuple[str, Mapping[str, Any]]], target_name: str
    ) -> Optional[Tuple[str, Mapping[str, Any]]]:
        slug = _normalize_name(target_name)
        hit = index.get(slug)
        if hit:
            return hit
        # Try without suffixes like Jr./Sr.
        trimmed = slug.replace("jr", "").replace("sr", "")
        return index.get(trimmed)

    @staticmethod
    def _build_player_payload(name: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        timestamp = payload.get("news_updated")
        if timestamp:
            try:
                last_update = datetime.utcfromtimestamp(int(timestamp)).isoformat() + "Z"
            except (OSError, ValueError, TypeError):
                last_update = str(timestamp)
        else:
            last_update = None
        return {
            "name": name,
            "team": payload.get("team"),
            "status": payload.get("status"),
            "injury_status": payload.get("injury_status"),
            "injury_notes": payload.get("injury_notes"),
            "practice_participation": payload.get("practice_participation"),
            "fantasy_positions": payload.get("fantasy_positions"),
            "depth_chart_order": payload.get("depth_chart_order"),
            "last_update": last_update,
        }


__all__ = ["SleeperTrendingConnector", "SleeperPlayerStatusConnector"]
