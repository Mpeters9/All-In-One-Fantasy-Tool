"""Base connector definitions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Mapping

from pydantic import BaseModel, Field


class ConnectorConfig(BaseModel):
    """Configuration shared by all connectors."""

    id: str
    name: str
    enabled: bool = True
    weight: float = 1.0
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Connector(ABC):
    """Abstract base class describing a connector contract."""

    def __init__(self, config: ConnectorConfig):
        self.config = config

    @abstractmethod
    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        """Retrieve data for the provided case context."""
        raise NotImplementedError
