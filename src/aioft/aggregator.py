"""Aggregation orchestration."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, List, Mapping, MutableMapping, Type

from .config import AppConfig
from .connectors.base import Connector, ConnectorConfig
from .connectors.dynastyprocess import DynastyProcessTradeConnector
from .connectors.fantasypros import FantasyProsStartSitConnector
from .connectors.fantasypros_ecr import FantasyProsEcrTradeConnector
from .connectors.http_html import HttpHtmlConnector
from .connectors.http_json import HttpJsonConnector
from .connectors.manual import ManualConnector
from .connectors.sleeper import SleeperPlayerStatusConnector, SleeperTrendingConnector
from .models import AggregateReport, CaseContext, ToolRecommendation


logger = logging.getLogger(__name__)

@dataclass
class ConnectorRegistry:
    """Registry for mapping connector types to concrete classes."""

    registry: MutableMapping[str, Type[Connector]]

    def get(self, type_name: str) -> Type[Connector]:
        try:
            return self.registry[type_name]
        except KeyError as exc:
            raise KeyError(f"Connector type '{type_name}' is not registered.") from exc


DEFAULT_REGISTRY = ConnectorRegistry(
    registry={
        "manual": ManualConnector,
        "http_html": HttpHtmlConnector,
        "http_json": HttpJsonConnector,
        "fantasypros_start_sit": FantasyProsStartSitConnector,
        "fantasypros_ecr_trade": FantasyProsEcrTradeConnector,
        "dynastyprocess_trade": DynastyProcessTradeConnector,
        "sleeper_trending": SleeperTrendingConnector,
        "sleeper_player_status": SleeperPlayerStatusConnector,
        # Additional connector types (http_json, playwright, etc.) can be registered here.
    }
)


@dataclass
class ScheduledConnector:
    connector: Connector
    category: str
    task: asyncio.Task[ToolRecommendation]


class Aggregator:
    """Coordinates execution of multiple connectors."""

    def __init__(self, config: AppConfig, registry: ConnectorRegistry = DEFAULT_REGISTRY):
        self.config = config
        self.registry = registry

    def _instantiate(self, metadata: Mapping[str, Any], connector_config: ConnectorConfig) -> Connector:
        type_name = metadata.get("type")
        if not type_name:
            raise ValueError(f"Connector '{connector_config.id}' is missing a metadata.type entry.")
        connector_type = self.registry.get(type_name)
        return connector_type(connector_config)

    async def _run_connector(
        self, connector: Connector, context: Mapping[str, Any], category: str
    ) -> ToolRecommendation:
        payload = await connector.fetch(context)
        return ToolRecommendation(
            category=category,
            source=payload.get("source", connector.config.name),
            headline=payload.get("headline", "No headline provided."),
            confidence=float(payload.get("confidence", 0.5)),
            detail=payload.get("detail", payload),
        )

    async def run(self, case: CaseContext) -> AggregateReport:
        """Execute all enabled connectors for a given case."""
        scheduled: List[ScheduledConnector] = []
        context_payload = case.model_dump()

        for group in self.config.connector_groups:
            for connector_cfg in group.connectors:
                if not connector_cfg.enabled:
                    continue
                if not self._is_supported(connector_cfg, case):
                    continue
                connector = self._instantiate(connector_cfg.metadata, connector_cfg)
                task = asyncio.create_task(self._run_connector(connector, context_payload, group.category))
                scheduled.append(ScheduledConnector(connector=connector, category=group.category, task=task))

        if not scheduled:
            return AggregateReport(case=case, recommendations=[])

        raw_results = await asyncio.gather(*(item.task for item in scheduled), return_exceptions=True)
        recommendations: List[ToolRecommendation] = []
        for scheduled_connector, result in zip(scheduled, raw_results):
            if isinstance(result, Exception):
                logger.error(
                    "Connector '%s' failed in category '%s': %s",
                    scheduled_connector.connector.config.id,
                    scheduled_connector.category,
                    result,
                    exc_info=result,
                )
                recommendations.append(self._error_recommendation(scheduled_connector, result))
            else:
                recommendations.append(result)
        return AggregateReport(case=case, recommendations=recommendations)

    @staticmethod
    def _is_supported(connector_cfg: ConnectorConfig, case: CaseContext) -> bool:
        metadata = connector_cfg.metadata or {}
        formats = metadata.get("formats")
        if formats and case.league_format not in formats:
            return False
        scoring_formats = metadata.get("scoring_formats")
        if scoring_formats and case.scoring_format not in scoring_formats:
            return False
        return True

    @staticmethod
    def _error_recommendation(scheduled: ScheduledConnector, error: Exception) -> ToolRecommendation:
        return ToolRecommendation(
            category=scheduled.category,
            source=f"{scheduled.connector.config.name} (error)",
            headline="Unable to fetch data from connector.",
            confidence=0.0,
            detail={
                "connector_id": scheduled.connector.config.id,
                "error": str(error),
                "exception_type": error.__class__.__name__,
            },
        )
