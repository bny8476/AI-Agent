from abc import ABC, abstractmethod
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class SymbolInfo(BaseModel):
    name: str
    kind: str  # class, function, method, interface, type, struct, enum, etc.
    line: int
    end_line: Optional[int] = None


class ImportInfo(BaseModel):
    module: str
    line: int


class ParsedFile(BaseModel):
    language: str
    file_path: str
    symbols: List[SymbolInfo] = Field(default_factory=list)
    imports: List[ImportInfo] = Field(default_factory=list)


class LanguageStats(BaseModel):
    language_id: str
    display_name: str
    file_count: int
    percentage: float
    test_command: Optional[str] = None
    build_command: Optional[str] = None
    lint_command: Optional[str] = None


class ProjectLanguageReport(BaseModel):
    project_id: str
    total_files: int
    languages: List[LanguageStats] = Field(default_factory=list)


class LanguageAdapter(ABC):
    """Common interface for all language adapters."""

    @property
    @abstractmethod
    def language_id(self) -> str:
        """Short identifier, e.g. 'python', 'typescript'."""

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Human-readable name, e.g. 'Python', 'TypeScript'."""

    @property
    @abstractmethod
    def file_extensions(self) -> List[str]:
        """Supported file extensions including leading dot, e.g. ['.py']."""

    def detect(self, file_path: Path, first_line: str = "") -> bool:
        """Return True if this adapter handles the given file."""
        return file_path.suffix.lower() in self.file_extensions

    @abstractmethod
    def parse(self, source_code: str, file_path: str = "") -> ParsedFile:
        """Parse source code and return symbols and imports."""

    def extract_symbols(self, source_code: str, file_path: str = "") -> List[SymbolInfo]:
        return self.parse(source_code, file_path).symbols

    def extract_imports(self, source_code: str, file_path: str = "") -> List[ImportInfo]:
        return self.parse(source_code, file_path).imports

    def extract_dependencies(self, project_path: Path) -> List[str]:
        return []

    def get_test_command(self, project_path: Path) -> Optional[str]:
        return None

    def get_build_command(self, project_path: Path) -> Optional[str]:
        return None

    def get_lint_command(self, project_path: Path) -> Optional[str]:
        return None
