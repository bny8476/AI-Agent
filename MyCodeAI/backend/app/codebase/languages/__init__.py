from functools import lru_cache

from backend.app.codebase.languages.html.adapter import HtmlAdapter
from backend.app.codebase.languages.javascript.adapter import JavaScriptAdapter
from backend.app.codebase.languages.python.adapter import PythonAdapter
from backend.app.codebase.languages.registry import LanguageRegistry
from backend.app.codebase.languages.typescript.adapter import TypeScriptAdapter


@lru_cache
def get_language_registry() -> LanguageRegistry:
    """Return the global LanguageRegistry with all implemented adapters registered."""
    registry = LanguageRegistry()
    registry.register(PythonAdapter())
    registry.register(TypeScriptAdapter())
    registry.register(JavaScriptAdapter())
    registry.register(HtmlAdapter())
    return registry
