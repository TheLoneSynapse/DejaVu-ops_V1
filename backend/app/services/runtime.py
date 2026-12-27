"""Shared lazy runtime singletons for DejaVu Ops routers.

Previously each router module instantiated its own IncidentMemory, GeminiService,
EventPipeline, and CascadePredictionService at import time, causing split-brain
in-memory warning/co-responder/prediction state across HTTP routes.
"""

from __future__ import annotations

from typing import Optional

from .cascade_prediction import CascadePredictionService
from .event_pipeline import EventPipeline
from .gemini_service import GeminiService
from .incident_memory import IncidentMemory
from .postmortem_engine import PostMortemEngine

_memory: Optional[IncidentMemory] = None
_gemini: Optional[GeminiService] = None
_pipeline: Optional[EventPipeline] = None
_prediction_service: Optional[CascadePredictionService] = None
_postmortem_engine: Optional[PostMortemEngine] = None


def get_memory() -> IncidentMemory:
    global _memory
    if _memory is None:
        _memory = IncidentMemory()
    return _memory


def get_gemini() -> GeminiService:
    global _gemini
    if _gemini is None:
        _gemini = GeminiService()
    return _gemini


def get_pipeline() -> EventPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = EventPipeline()
    return _pipeline


def get_prediction_service() -> CascadePredictionService:
    global _prediction_service
    if _prediction_service is None:
        _prediction_service = get_pipeline().prediction_service
    return _prediction_service


def get_postmortem_engine() -> PostMortemEngine:
    global _postmortem_engine
    if _postmortem_engine is None:
        _postmortem_engine = PostMortemEngine(get_memory(), get_gemini())
    return _postmortem_engine
