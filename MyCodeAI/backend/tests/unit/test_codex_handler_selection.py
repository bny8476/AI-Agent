"""Unit tests for Codex handler-selection precedence in backend/app/api/routes/codex.py."""

from __future__ import annotations

from backend.app.api.routes.codex import _select_handler_line


def test_theme_toggle_before_submit_selects_submit():
    lines = [
        "app.js:10: themeBtn.addEventListener('click', () => toggleTheme());",
        "app.js:42: form.addEventListener('submit', (e) => handleAdd(e));",
    ]
    assert _select_handler_line(lines, "how does adding a task work?") == lines[1]


def test_unrelated_arrow_before_event_listener_prefers_listener():
    lines = [
        "utils.js:3: const formatDate = (d) => d.toISOString();",
        "app.js:25: btn.addEventListener('click', () => removeItem());",
    ]
    assert _select_handler_line(lines, "explain how this works") == lines[1]


def test_multiple_event_types_selects_action_relevant_event():
    lines = [
        "app.js:5: input.addEventListener('change', () => validate());",
        "app.js:12: form.addEventListener('submit', () => createItem());",
        "app.js:30: delBtn.addEventListener('click', () => deleteTask());",
    ]
    assert _select_handler_line(lines, "how does delete work?") == lines[2]
    assert _select_handler_line(lines, "how does submit work?") == lines[1]


def test_no_matching_candidate_returns_none():
    lines = [
        "app.js:1: const x = 1;",
        "app.js:2: console.log(x);",
    ]
    assert _select_handler_line(lines, "add item") is None


def test_no_event_listener_falls_back_to_first_arrow():
    lines = [
        "app.js:1: const x = 1;",
        "app.js:5: const onSave = () => save();",
        "app.js:9: const onCancel = () => cancel();",
    ]
    assert _select_handler_line(lines, "explain") == lines[1]


def test_single_double_quotes_and_whitespace_variations():
    lines = [
        'app.js:4: theme.addEventListener("click", () => {});',
        'app.js:18: form.addEventListener( "submit" , (e) => {});',
    ]
    assert _select_handler_line(lines, "create new task") == lines[1]


def test_input_lines_are_not_mutated():
    lines = [
        "app.js:1: a.addEventListener('click', () => {});",
        "app.js:2: b.addEventListener('submit', () => {});",
    ]
    snapshot = list(lines)
    _select_handler_line(lines, "submit form")
    assert lines == snapshot
