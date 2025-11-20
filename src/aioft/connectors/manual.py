"""Connector for user-supplied/manual data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

import yaml
from jinja2 import Environment

from .base import Connector, ConnectorConfig

JINJA_ENV = Environment(autoescape=False)


def _render(value: Any, context: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        template = JINJA_ENV.from_string(value)
        return template.render(**context)
    if isinstance(value, list):
        return [_render(item, context) for item in value]
    if isinstance(value, dict):
        return {key: _render(val, context) for key, val in value.items()}
    return value


def _lookup_path(payload: Mapping[str, Any], path: Sequence[str]) -> Optional[Any]:
    cursor: Any = payload
    for token in path:
        if isinstance(cursor, Mapping) and token in cursor:
            cursor = cursor[token]
        else:
            return None
    return cursor


class ManualConnector(Connector):
    """Allows injecting curated recommendations via files or case metadata."""

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.case_path = _split_path(metadata.get("case_key"))
        self.inline_value = metadata.get("value")
        self.file_template = metadata.get("file")
        self.default_confidence = float(metadata.get("default_confidence", 0.5))

        if not any([self.case_path, self.inline_value, self.file_template]):
            raise ValueError(
                f"ManualConnector '{self.config.id}' requires case_key, value, or file metadata."
            )

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        payload = None
        if self.case_path:
            payload = self._load_from_case(context)
        if payload is None and self.file_template:
            payload = self._load_from_file(context)
        if payload is None and self.inline_value is not None:
            payload = _render(self.inline_value, context)

        if not isinstance(payload, Mapping):
            raise ValueError(f"ManualConnector '{self.config.id}' did not resolve to a mapping payload.")

        detail = payload.get("detail")
        if detail is None:
            detail = {key: value for key, value in payload.items() if key not in {"source", "headline", "confidence"}}
        if not isinstance(detail, Mapping):
            detail = {"value": detail}

        return {
            "source": str(payload.get("source", self.config.name)),
            "headline": str(payload.get("headline", "Manual entry pending.")),
            "confidence": float(payload.get("confidence", self.default_confidence)),
            "detail": detail,
        }

    def _load_from_case(self, context: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        if not self.case_path:
            return None
        data = _lookup_path(context, self.case_path)
        if data is None:
            return None
        rendered = _render(data, context)
        if isinstance(rendered, Mapping):
            return rendered
        raise ValueError(
            f"ManualConnector '{self.config.id}' expected mapping data at case path "
            f"{'.'.join(self.case_path)}, got {type(rendered).__name__}"
        )

    def _load_from_file(self, context: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        if not self.file_template:
            return None
        rendered_path = _render(self.file_template, context)
        file_path = Path(rendered_path).expanduser()
        if not file_path.exists():
            raise FileNotFoundError(f"ManualConnector '{self.config.id}' data file not found: {file_path}")
        text = file_path.read_text(encoding="utf-8")
        rendered_text = _render(text, context)
        data = _parse_payload_text(file_path.suffix.lower(), rendered_text)
        if isinstance(data, Mapping):
            return data
        raise ValueError(f"ManualConnector '{self.config.id}' expected mapping data in {file_path}")


def _split_path(path_value: Optional[str]) -> Optional[Sequence[str]]:
    if not path_value:
        return None
    parts = [token.strip() for token in path_value.split(".") if token.strip()]
    return parts or None


def _parse_payload_text(suffix: str, text: str) -> Any:
    if suffix in {".yaml", ".yml"}:
        return yaml.safe_load(text)
    if suffix == ".json":
        return json.loads(text)
    # Default to YAML for unknown file types because it is more permissive for plain text.
    return yaml.safe_load(text)


__all__ = ["ManualConnector"]
