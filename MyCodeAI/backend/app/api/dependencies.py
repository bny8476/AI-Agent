from functools import lru_cache

from fastapi import Depends

from backend.app.config.settings import Settings, get_settings
from backend.app.llm.base import LLMProvider
from backend.app.llm.provider import create_llm_provider
from backend.app.projects.manager import ProjectManager


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider:
    """Provide the configured LLMProvider instance."""
    return create_llm_provider(settings)


@lru_cache
def get_project_manager() -> ProjectManager:
    """Provide the singleton ProjectManager instance."""
    settings = get_settings()
    return ProjectManager(allowed_roots=settings.approved_root_list)
