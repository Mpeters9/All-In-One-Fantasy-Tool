"""Domain models for the aggregator."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


LeagueFormat = Literal["redraft", "dynasty", "keeper", "best_ball"]


class PlayerContext(BaseModel):
    """Minimal information about a player involved in the case."""

    name: str
    position: Optional[str] = None
    team: Optional[str] = None


class CaseContext(BaseModel):
    """Information describing the scenario to be evaluated."""

    case_id: str
    summary: str
    league_format: LeagueFormat = "redraft"
    scoring_format: Literal["standard", "half_ppr", "ppr", "custom"] = "ppr"
    week: Optional[int] = None
    league_size: Optional[int] = None
    roster_moves_available: Optional[int] = None
    players: Dict[str, PlayerContext] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ToolRecommendation(BaseModel):
    """Normalized recommendation returned by a connector."""

    category: Literal["start_sit", "trade", "waiver", "other"]
    source: str
    headline: str
    confidence: float = Field(ge=0.0, le=1.0)
    detail: Dict[str, Any] = Field(default_factory=dict)
    captured_at: datetime = Field(default_factory=datetime.utcnow)


class AggregateReport(BaseModel):
    """Aggregated report composed of multiple tool outputs."""

    case: CaseContext
    recommendations: List[ToolRecommendation]

    @property
    def breakdown(self) -> Dict[str, List[ToolRecommendation]]:
        payload: Dict[str, List[ToolRecommendation]] = {}
        for rec in self.recommendations:
            payload.setdefault(rec.category, []).append(rec)
        return payload

    def top_recommendations(self) -> Dict[str, ToolRecommendation]:
        summary: Dict[str, ToolRecommendation] = {}
        for category, recs in self.breakdown.items():
            if recs:
                summary[category] = max(recs, key=lambda entry: entry.confidence)
        return summary
