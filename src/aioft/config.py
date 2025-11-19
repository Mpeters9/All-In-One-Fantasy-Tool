"""Configuration loader for the aggregator."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence

import yaml
from pydantic import BaseModel, Field

from .connectors.base import ConnectorConfig


class ConnectorGroup(BaseModel):
    """Logical grouping of connectors sharing a category."""

    category: str
    connectors: List[ConnectorConfig] = Field(default_factory=list)


class AppConfig(BaseModel):
    """Root configuration object."""

    connector_groups: List[ConnectorGroup] = Field(default_factory=list)

    def all_connectors(self) -> Sequence[ConnectorConfig]:
        for group in self.connector_groups:
            for connector in group.connectors:
                yield connector


def load_config(path: Path) -> AppConfig:
    """Load YAML configuration from disk."""
    with path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}

    groups: List[ConnectorGroup] = []
    for group in payload.get("connector_groups", []):
        connectors = [ConnectorConfig(**item) for item in group.get("connectors", [])]
        groups.append(ConnectorGroup(category=group["category"], connectors=connectors))

    return AppConfig(connector_groups=groups)
