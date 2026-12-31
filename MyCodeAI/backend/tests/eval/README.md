# Local RAG Evaluation Framework (`backend/tests/eval/`)

## Overview

This directory contains MyCodeAI's lightweight, local-only RAG evaluation framework. It uses `LocalLLMProvider` (local Ollama at `127.0.0.1:11434`, default `qwen3:0.6b`) via `OllamaDeepEvalJudge` (`ollama_judge.py`) and `LocalRAGEvaluator` (`rag_eval.py`) against a versioned synthetic dataset (`datasets/rag_eval_v1.json`).

- **Deterministic tests** use mocked provider responses and run without Ollama, DeepEval, or network access.
- **Semantic LLM evaluation** is opt-in, experimental, and **not** a production quality gate.

## Prerequisites

- **Python:** 3.13 (`backend\.venv313`)
- **Dependencies:** `pytest`, `pytest-asyncio`, `pydantic` (from `backend/requirements-dev.txt`). `deepeval` is optional; the adapter imports and runs deterministic tests without it.
- **Live evaluation only:** Local Ollama running at `http://127.0.0.1:11434` with `qwen3:0.6b` installed.

## Running Deterministic Tests

Existing GitHub Actions CI (`python -m pytest backend/tests -q`) already discovers and runs these tests:

**Windows PowerShell:**
```powershell
backend\.venv313\Scripts\python.exe -m pytest backend/tests/eval/ -q
```

**POSIX:**
```bash
python -m pytest backend/tests/eval/ -q
```

Expected baseline: **24 passed, 2 skipped** (no Ollama or cloud LLM calls).

## Optional Live Ollama Evaluation

Live tests are marked `@pytest.mark.eval` and skipped unless `RUN_LIVE_OLLAMA_EVAL=1`. They run sequentially on CPU and take ~1–3 minutes.

**Windows PowerShell:**
```powershell
$env:RUN_LIVE_OLLAMA_EVAL="1"
backend\.venv313\Scripts\python.exe -m pytest backend/tests/eval/ -q -m eval
Remove-Item Env:RUN_LIVE_OLLAMA_EVAL -ErrorAction SilentlyContinue
```

**POSIX:**
```bash
RUN_LIVE_OLLAMA_EVAL=1 python -m pytest backend/tests/eval/ -q -m eval
```

## Evaluation Metrics

1. **`context_relevance`**: Whether `retrieval_context` is relevant to `question`.
2. **`faithfulness`**: Whether claims in `actual_answer` are supported by `retrieval_context`.
3. **`answer_relevance`**: Whether `actual_answer` addresses `question`.

Observed 5-case `qwen3:0.6b` agreement: **11/15** (`context_relevance` 5/5, `faithfulness` 3/5, `answer_relevance` 3/5). `qwen3:1.7b-q4_K_M` was slower and did not improve agreement. No metric is approved for numeric CI quality gates.

## Dataset (`datasets/rag_eval_v1.json`)

- **Metadata:** `dataset_id="mycodeai-rag-eval"`, `dataset_version="1.0.0"`.
- **Schema (`RAGEvalCase`):** `case_id`, `question`, `actual_answer`, `retrieval_context` (non-empty list of non-whitespace strings), optional `expected_answer`. Duplicate `case_id`s are rejected.
- **Cases (9):** `answerable`, `irrelevant-context`, `unsupported-claims`, `incomplete-answer`, `off-topic-answer`, `multi-chunk-relevant`, `partial-context`, `conflicting-context`, `no-evidence`.
- **Note on `no-evidence`:** Uses the explicit sentinel `["No matching local documents were found."]` because `RAGEvalCase` rejects empty `retrieval_context`.

## Reports and Comparison

```python
from backend.tests.eval.rag_eval import (
    export_eval_report_json,
    load_eval_report_json,
    compare_eval_reports,
    format_dataset_result,
)

text = format_dataset_result(ds_result)
raw_json = export_eval_report_json(ds_result)
loaded = load_eval_report_json(raw_json)
diff = compare_eval_reports(baseline_report, current_report)
```

- Reports include `report_schema_version`, `dataset_id`, `dataset_version`, `evaluated_at` (UTC), `judge_model`, `evaluator_version`, `metric_definition_version`, and `coverage_pct` (`None` / `N/A` for empty datasets).
- Failed metrics have `success=False`, `result=None` (never `0.0`), and sanitized `error_category`/`error_message`.
- `compare_eval_reports()` requires matching `dataset_id`, `dataset_version`, `judge_model`, `evaluator_version`, and `metric_definition_version`.

## Security, Privacy, and Limitations

- **Local-only:** No cloud LLM providers, no API keys, and no raw prompts/responses in saved reports. Never add credentials or private user data to synthetic datasets.
- **Limitations:** Small synthetic dataset; `qwen3:0.6b` judge scores can vary and are not suitable for CI gating or production RAG verification.
