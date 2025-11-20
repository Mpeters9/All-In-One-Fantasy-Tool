"""Generic HTTP + JSON connector."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Mapping, Optional, Sequence

import httpx
from jinja2 import Environment

from .base import Connector, ConnectorConfig

JINJA_ENV = Environment(autoescape=False)
TOKEN_PATTERN = re.compile(r"[^[\].]+|\[\d+\]")


def _render_template(template: str, context: Mapping[str, Any]) -> str:
    return JINJA_ENV.from_string(template).render(**context)


def _tokenize(path: str) -> Sequence[str]:
    return TOKEN_PATTERN.findall(path)


def _pluck(payload: Any, path: Optional[str]) -> Any:
    if not path:
        return payload
    tokens = _tokenize(path)
    current: Any = payload
    for token in tokens:
        if token.startswith("[") and token.endswith("]"):
            index = int(token[1:-1])
            if isinstance(current, (list, tuple)):
                try:
                    current = current[index]
                except IndexError:
                    return None
            else:
                return None
        else:
            if isinstance(current, Mapping):
                current = current.get(token)
            else:
                return None
        if current is None:
            return None
    return current


def _resolve_field(
    field_config: Any, response_payload: Any, context: Mapping[str, Any]
) -> Any:
    if isinstance(field_config, str):
        return _pluck(response_payload, field_config)
    if isinstance(field_config, Mapping):
        path = field_config.get("path")
        value = _pluck(response_payload, path)
        if "template" in field_config:
            template_ctx = {
                "value": value,
                "payload": response_payload,
                "context": context,
            }
            template = field_config["template"]
            return _render_template(template, template_ctx)
        if value is None:
            return field_config.get("default")
        return value
    return field_config


class HttpJsonConnector(Connector):
    """Performs a templated HTTP request and extracts JSON fields."""

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.request_config = metadata.get("request", {})
        if "url" not in self.request_config:
            raise ValueError(f"Connector '{self.config.id}' is missing request.url")
        self.fields = metadata.get("fields", {})
        self.detail_fields = metadata.get("detail_fields", {})
        self.context_fields = metadata.get("context_fields", {})
        self.default_confidence = float(metadata.get("default_confidence", 0.5))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        payload = await self._perform_request(context)
        details: Dict[str, Any] = {}
        extracted: Dict[str, Any] = {
            "source": self.config.name,
        }

        combined_context = dict(context)
        for alias, path in self.context_fields.items():
            combined_context[alias] = _pluck(payload, path)

        for key, field_config in self.fields.items():
            value = _resolve_field(field_config, payload, combined_context)
            if key == "confidence":
                extracted["confidence"] = _as_confidence(value, self.default_confidence)
            elif key == "headline":
                extracted["headline"] = value or "No headline parsed."
            else:
                details[key] = value

        for key, field_config in self.detail_fields.items():
            details[key] = _resolve_field(field_config, payload, combined_context)

        extracted.setdefault("headline", "No headline parsed.")
        extracted.setdefault("confidence", self.default_confidence)
        extracted["detail"] = details or payload
        return extracted

    async def _perform_request(self, context: Mapping[str, Any]) -> Any:
        method = self.request_config.get("method", "GET").upper()
        url_template = self.request_config["url"]
        url = _render_template(url_template, context)
        headers = self.request_config.get("headers") or {}
        timeout = self.request_config.get("timeout", 15)
        params = self._render_mapping(self.request_config.get("params"), context)
        data = self._render_body(self.request_config.get("data"), context)
        json_body = self._render_body(self.request_config.get("json"), context, as_json=True)

        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            response = await client.request(method, url, params=params, data=data, json=json_body)
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if "application/json" in content_type or response.text.strip().startswith("{"):
                return response.json()
            return json.loads(response.text)

    def _render_mapping(
        self, value: Optional[Mapping[str, Any]], context: Mapping[str, Any]
    ) -> Optional[Dict[str, Any]]:
        if not value:
            return None
        rendered: Dict[str, Any] = {}
        for key, template in value.items():
            rendered[key] = _render_template(str(template), context)
        return rendered

    def _render_body(
        self, value: Any, context: Mapping[str, Any], as_json: bool = False
    ) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            rendered = _render_template(value, context)
            return json.loads(rendered) if as_json else rendered
        if isinstance(value, Mapping):
            rendered = {key: self._render_body(val, context, as_json=False) for key, val in value.items()}
            return rendered
        return value


def _as_confidence(value: Any, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        if value > 1:
            return min(max(value / 100, 0.0), 1.0)
        return float(value)
    if isinstance(value, str):
        if value.endswith("%"):
            try:
                return float(value.rstrip("%")) / 100
            except ValueError:
                return default
        try:
            return float(value)
        except ValueError:
            return default
    return default


__all__ = ["HttpJsonConnector"]
