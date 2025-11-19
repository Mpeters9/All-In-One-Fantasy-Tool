"""Mock connectors for working offline or during development."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping

from .base import Connector, ConnectorConfig


class MockConnector(Connector):
    """Reads canned responses from a JSON file for deterministic runs."""

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        file_path = self.config.metadata.get("file")
        if not file_path:
            raise ValueError(f"MockConnector '{self.config.id}' is missing a 'file' entry.")
        self.file_path = Path(file_path)
        if not self.file_path.exists():
            raise FileNotFoundError(f"MockConnector data file not found: {self.file_path}")

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        with self.file_path.open("r", encoding="utf-8") as source:
            payload = json.load(source)
        payload["context"] = dict(context)
        payload.setdefault("source", self.config.name)
        return payload
