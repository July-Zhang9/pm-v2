"""Abstract base class for all data source types."""
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional


class DataSource(ABC):
    """All data sources produce List[Dict[str, Any]] with snake_case keys."""

    type: str = "unknown"

    def __init__(self, config: Optional[dict] = None):
        self.config = config or {}

    @abstractmethod
    async def test(self) -> bool:
        """Test connectivity / validity. Returns True if OK."""
        ...

    @abstractmethod
    async def preview(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Return up to `limit` rows without persisting."""
        ...

    @abstractmethod
    async def run(self, file_path: Optional[Path] = None) -> List[Dict[str, Any]]:
        """Execute full data extraction and return standardized rows."""
        ...

    def _normalize_key(self, key: str) -> str:
        """Convert column name to snake_case."""
        return key.strip().lower().replace(" ", "_").replace("(", "").replace(")", "").replace("（", "").replace("）", "")

    def _standardize_row(self, row: dict) -> Dict[str, Any]:
        """Normalize all keys in a row."""
        return {self._normalize_key(k): v for k, v in row.items()}
