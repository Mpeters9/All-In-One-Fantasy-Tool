"""Generic HTTP + HTML scraping connector."""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional

import httpx
from bs4 import BeautifulSoup
from jinja2 import Environment
from urllib.parse import quote_plus

from .base import Connector, ConnectorConfig


JINJA_ENV = Environment(autoescape=False)
JINJA_ENV.filters["urlencode"] = lambda value: quote_plus(str(value))


def _render(template: str, context: Mapping[str, Any]) -> str:
    return JINJA_ENV.from_string(template).render(**context)


class HttpHtmlConnector(Connector):
    """Performs a templated HTTP request and extracts fields via CSS selectors."""

    def __init__(self, config: ConnectorConfig):
        super().__init__(config)
        metadata = self.config.metadata
        self.request_config = metadata.get("request", {})
        self.selectors = metadata.get("selectors", {})
        if "url" not in self.request_config:
            raise ValueError(f"Connector '{self.config.id}' is missing request.url")
        self.default_confidence = float(metadata.get("default_confidence", 0.5))

    async def fetch(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        response_text = await self._perform_request(context)

        soup = BeautifulSoup(response_text, "html.parser")
        extracted: Dict[str, Any] = {
            "source": self.config.name,
        }
        details: Dict[str, Any] = {}
        for key, selector_config in self.selectors.items():
            selector, attr = _parse_selector(selector_config)
            node = soup.select_one(selector) if selector else None
            value = _extract_value(node, attr)
            if key == "headline":
                extracted["headline"] = value or "No headline parsed."
            elif key == "confidence":
                extracted["confidence"] = _parse_confidence(value, self.default_confidence)
            else:
                details[key] = value

        extracted.setdefault("headline", "No headline parsed.")
        extracted.setdefault("confidence", self.default_confidence)
        extracted["detail"] = details
        return extracted

    async def _perform_request(self, context: Mapping[str, Any]) -> str:
        method = self.request_config.get("method", "GET").upper()
        url_template = self.request_config["url"]
        url = _render(url_template, context)
        headers = self.request_config.get("headers") or {}
        timeout = self.request_config.get("timeout", 15)
        data = None
        json_body = None

        if "data" in self.request_config:
            data_template = self.request_config["data"]
            if isinstance(data_template, str):
                data = _render(data_template, context)
            else:
                data = {k: _render(str(v), context) for k, v in data_template.items()}

        if "json" in self.request_config:
            json_template = self.request_config["json"]
            if isinstance(json_template, str):
                json_body = json.loads(_render(json_template, context))
            else:
                json_body = {k: _render(str(v), context) for k, v in json_template.items()}

        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            response = await client.request(method, url, data=data, json=json_body)
            response.raise_for_status()
            return response.text


def _parse_selector(selector_config: Any) -> tuple[Optional[str], str]:
    if isinstance(selector_config, str):
        return selector_config, "text"

    if isinstance(selector_config, dict):
        selector = selector_config.get("selector")
        attr = selector_config.get("attr", "text")
        return selector, attr

    raise ValueError(f"Unsupported selector config: {selector_config}")


def _extract_value(node, attr: str) -> Optional[str]:
    if node is None:
        return None
    if attr == "text":
        return node.get_text(strip=True)
    return node.get(attr)


def _parse_confidence(value: Optional[str], default: float) -> float:
    if not value:
        return default
    try:
        if value.endswith("%"):
            return float(value.rstrip("%")) / 100
        return float(value)
    except ValueError:
        return default
