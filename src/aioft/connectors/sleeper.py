"""Sleeper API connectors."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Mapping, Optional

import httpx

from .base import Connector, ConnectorConfig

TRENDING_URL = "https://api.sleeper.app/v1/players/nfl/trending/{trend_type}"
PLAYERS_URL = "https://api.sleeper.app/v1/players/nfl"
USER_AGENT = "aioft/0.1 (+https://example.com)"


class SleeperTrendingConnector(Connector):
    """Uses Sleeper's public trending adds/drops endpoint for waiver context."""

    _players_cache: Optional[Dict[str, Any]] = None
    _players_lock: asyncio.Lock = asyncio.Lock()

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
        players = await self._get_players()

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

    async def _get_players(self) -> Dict[str, Any]:
        if self.__class__._players_cache is not None:
            return self.__class__._players_cache
        async with self._players_lock:
            if self.__class__._players_cache is None:
                async with httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": USER_AGENT}) as client:
                    response = await client.get(PLAYERS_URL)
                    response.raise_for_status()
                    payload = response.json()
                    if not isinstance(payload, dict):
                        raise ValueError("Unexpected payload returned from Sleeper players endpoint.")
                    # Player IDs sometimes come back as ints; convert to str for consistency.
                    normalized = {str(key): value for key, value in payload.items()}
                    self.__class__._players_cache = normalized
        return self.__class__._players_cache  # type: ignore[return-value]

    @staticmethod
    def _format_count(value: int) -> str:
        if value >= 1_000_000:
            return f"{value / 1_000_000:.1f}M"
        if value >= 1_000:
            return f"{value / 1_000:.1f}K"
        return str(value)


__all__ = ["SleeperTrendingConnector"]
