import warnings
from pathlib import Path

from fastapi.routing import APIRoute

from backend.app.api.routes.conversations import router as conversations_router
from backend.app.main import app


def test_select_codex_message_branch_registered_once_and_no_openapi_warning() -> None:
    matching = [
        r for r in conversations_router.routes
        if isinstance(r, APIRoute) and r.name == "select_codex_message_branch" and "POST" in (r.methods or set())
    ]
    assert len(matching) == 1
    target_path = matching[0].path

    conv_src = Path("backend/app/api/routes/conversations.py").read_text(encoding="utf-8")
    assert conv_src.count("def select_codex_message_branch(") == 1

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        schema = app.openapi()
    assert target_path in schema.get("paths", {})
    dup_warnings = [
        w for w in caught
        if "Duplicate Operation ID" in str(w.message) and "select_codex_message_branch" in str(w.message)
    ]
    assert dup_warnings == []
