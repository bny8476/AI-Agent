"""Deterministic tests for RAG evaluation metadata, JSON reports, and comparison (Phase P.26.4.3)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from backend.app.llm.base import LLMResponse
from backend.tests.eval.ollama_judge import OllamaDeepEvalJudge
from backend.tests.eval.rag_eval import (
    EVALUATOR_VERSION,
    METRIC_DEFINITION_VERSION,
    REPORT_SCHEMA_VERSION,
    LocalRAGEvaluator,
    RAGEvalCase,
    RAGEvalDataset,
    compare_eval_reports,
    export_eval_report_json,
    load_eval_report_json,
)


def _make_dataset() -> RAGEvalDataset:
    return RAGEvalDataset(
        dataset_id="mycodeai-rag-eval",
        dataset_version="1.0.0",
        description="test",
        cases=[
            RAGEvalCase(
                case_id="c1",
                question="q1",
                actual_answer="a1",
                retrieval_context=["ctx1"],
            )
        ],
    )


@pytest.mark.asyncio
async def test_metadata_export_and_round_trip_validation() -> None:
    p = MagicMock()
    p.chat = AsyncMock(
        return_value=LLMResponse(content='{"score": 0.9, "explanation": "ok"}', model="qwen3:0.6b", provider="ollama")
    )
    ts = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)
    res = await LocalRAGEvaluator(OllamaDeepEvalJudge(provider=p)).evaluate_dataset(
        _make_dataset(),
        evaluated_at=ts,
    )
    assert res.dataset_id == "mycodeai-rag-eval"
    assert res.dataset_version == "1.0.0"
    assert res.evaluated_at == ts
    assert res.judge_model == "ollama/qwen3:0.6b"
    assert res.evaluator_version == EVALUATOR_VERSION
    assert res.metric_definition_version == METRIC_DEFINITION_VERSION

    raw = export_eval_report_json(res)
    loaded = load_eval_report_json(raw)
    assert loaded.dataset_id == "mycodeai-rag-eval"
    assert loaded.cases[0].faithfulness.result is not None
    assert loaded.cases[0].faithfulness.result.score == 0.9


def test_load_eval_report_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        load_eval_report_json("{bad-json")
    with pytest.raises(ValueError, match="Non-finite"):
        load_eval_report_json('{"report_schema_version": "1.0.0", "coverage_pct": NaN}')
    with pytest.raises(ValueError, match="Unsupported report_schema_version"):
        load_eval_report_json('{"report_schema_version": "9.9.9"}')


@pytest.mark.asyncio
async def test_compare_eval_reports_compatibility_and_deltas() -> None:
    p1 = MagicMock()
    p1.chat = AsyncMock(
        return_value=LLMResponse(content='{"score": 0.6, "explanation": "ok"}', model="qwen3:0.6b", provider="ollama")
    )
    p2 = MagicMock()
    p2.chat = AsyncMock(
        side_effect=[
            LLMResponse(content="not-json", model="qwen3:0.6b", provider="ollama"),
            LLMResponse(content='{"score": 0.9, "explanation": "ok"}', model="qwen3:0.6b", provider="ollama"),
            LLMResponse(content='{"score": 0.9, "explanation": "ok"}', model="qwen3:0.6b", provider="ollama"),
        ]
    )
    ds = _make_dataset()
    base = await LocalRAGEvaluator(OllamaDeepEvalJudge(provider=p1)).evaluate_dataset(ds)
    curr = await LocalRAGEvaluator(OllamaDeepEvalJudge(provider=p2)).evaluate_dataset(ds)

    cmp_ok = compare_eval_reports(base, curr)
    assert cmp_ok["comparable"] is True
    assert cmp_ok["metric_summaries"]["faithfulness"]["current_ok"] == 0
    assert cmp_ok["metric_summaries"]["faithfulness"]["current_failed"] == 1
    assert cmp_ok["metric_summaries"]["faithfulness"]["delta"] is None
    assert cmp_ok["metric_summaries"]["context_relevance"]["delta"] == 0.3

    # Mismatch
    curr_diff = curr.model_copy(update={"judge_model": "ollama/qwen3:1.7b-q4_K_M"})
    cmp_bad = compare_eval_reports(base, curr_diff)
    assert cmp_bad["comparable"] is False
    assert any("judge_model" in r for r in cmp_bad["incompatibility_reasons"])
