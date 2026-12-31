"""Unit tests for OllamaDeepEvalJudge (Phase P.26.1)."""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from backend.app.llm.base import LLMResponse
from backend.tests.eval.ollama_judge import OllamaDeepEvalJudge, OllamaJudgeError


class _ScoreSchema(BaseModel):
    score: float
    reason: str


def _mock_provider(content: str = "ok") -> MagicMock:
    p = MagicMock()
    p.chat = AsyncMock(return_value=LLMResponse(content=content, model="qwen3:0.6b", provider="ollama"))
    return p


def test_judge_construction_load_model_and_name() -> None:
    p = _mock_provider()
    judge = OllamaDeepEvalJudge(provider=p, model="qwen3:0.6b")
    assert judge.load_model() is p
    assert judge.get_model_name() == "ollama/qwen3:0.6b"


def test_plain_text_generation_and_think_disabled() -> None:
    p = _mock_provider("plain answer")
    judge = OllamaDeepEvalJudge(provider=p)
    out = judge.generate("Evaluate this.")
    assert out == "plain answer"
    assert p.chat.call_args.kwargs["think"] is False
    assert "format" not in p.chat.call_args.kwargs


def test_structured_pydantic_generation() -> None:
    p = _mock_provider('{"score": 0.9, "reason": "grounded"}')
    judge = OllamaDeepEvalJudge(provider=p)
    out = judge.generate("Score this.", schema=_ScoreSchema)
    assert isinstance(out, _ScoreSchema)
    assert out.score == 0.9
    assert out.reason == "grounded"
    assert p.chat.call_args.kwargs["format"] == "json"


def test_malformed_json_and_schema_validation_errors() -> None:
    judge_bad_json = OllamaDeepEvalJudge(provider=_mock_provider("not-json"))
    with pytest.raises(OllamaJudgeError, match="malformed JSON"):
        judge_bad_json.generate("Score.", schema=_ScoreSchema)

    judge_bad_schema = OllamaDeepEvalJudge(provider=_mock_provider('{"wrong": 1}'))
    with pytest.raises(OllamaJudgeError, match="schema validation"):
        judge_bad_schema.generate("Score.", schema=_ScoreSchema)


@pytest.mark.parametrize(
    "raw",
    [
        '```json\n{"score": 0.8, "reason": "ok"}\n```',
        '  ```JSON\n{"score": 0.8, "reason": "ok"}\n```  ',
        '```\n{"score": 0.8, "reason": "ok"}\n```',
    ],
)
def test_structured_generation_accepts_valid_outer_fences(raw: str) -> None:
    judge = OllamaDeepEvalJudge(provider=_mock_provider(raw))
    out = judge.generate("Score.", schema=_ScoreSchema)
    assert isinstance(out, _ScoreSchema)
    assert out.score == 0.8


@pytest.mark.parametrize(
    "bad_raw",
    [
        "",
        '```json\n{"score": 0.8, "reason": "ok"}',  # unclosed
        'Here is the JSON:\n```json\n{"score": 0.8, "reason": "ok"}\n```',  # prose before
        '```json\n{"score": 0.8, "reason": "ok"}\n```\nDone.',  # prose after
        '```python\n{"score": 0.8, "reason": "ok"}\n```',  # unsupported lang
    ],
)
def test_structured_generation_rejects_unclosed_prose_or_bad_fences(bad_raw: str) -> None:
    judge = OllamaDeepEvalJudge(provider=_mock_provider(bad_raw))
    with pytest.raises(OllamaJudgeError, match="malformed JSON"):
        judge.generate("Score.", schema=_ScoreSchema)


@pytest.mark.asyncio
async def test_async_generation_and_ollama_unavailable() -> None:
    p = _mock_provider('{"score": 1.0, "reason": "ok"}')
    judge = OllamaDeepEvalJudge(provider=p)
    res = await judge.a_generate("Score.", schema=_ScoreSchema)
    assert isinstance(res, _ScoreSchema)

    failing_p = MagicMock()
    failing_p.chat = AsyncMock(side_effect=ConnectionError("connection refused"))
    failing_judge = OllamaDeepEvalJudge(provider=failing_p)
    with pytest.raises(OllamaJudgeError, match="request failed"):
        await failing_judge.a_generate("Score.")


@pytest.mark.eval
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_OLLAMA_EVAL") != "1",
    reason="Set RUN_LIVE_OLLAMA_EVAL=1 to run live Ollama judge smoke test",
)
def test_live_ollama_judge_smoke() -> None:
    pytest.importorskip("deepeval")
    judge = OllamaDeepEvalJudge()
    out = judge.generate("Reply with the single word OK.")
    assert isinstance(out, str) and len(out) > 0
