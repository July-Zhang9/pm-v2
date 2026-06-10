"""CSV file upload data source."""
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from app.datasources.base import DataSource
from app.core.logging import get_logger

logger = get_logger(__name__)


class CsvUploadSource(DataSource):
    type = "csv_upload"

    def __init__(self, config: Optional[dict] = None):
        super().__init__(config)
        self.delimiter: str = self.config.get("delimiter", ",")
        self.encoding: str = self.config.get("encoding", "utf-8")
        self.has_header: bool = self.config.get("has_header", True)
        self._file_path: Optional[Path] = None

    def _set_file(self, path: Path) -> None:
        self._file_path = path

    async def test(self) -> bool:
        if not self._file_path or not self._file_path.exists():
            return False
        try:
            pd.read_csv(self._file_path, sep=self.delimiter, encoding=self.encoding, nrows=1)
            return True
        except Exception:
            return False

    async def preview(self, limit: int = 10) -> List[Dict[str, Any]]:
        if not self._file_path:
            return []
        try:
            df = pd.read_csv(
                self._file_path,
                sep=self.delimiter,
                encoding=self.encoding,
                nrows=limit,
                header=0 if self.has_header else None,
            )
            rows = df.fillna("").to_dict(orient="records")
            return [self._standardize_row(r) for r in rows]
        except Exception as e:
            logger.error("csv_preview_failed", extra={"error": str(e)})
            return []

    async def run(self, file_path: Optional[Path] = None) -> List[Dict[str, Any]]:
        path = file_path or self._file_path
        if not path:
            raise ValueError("No file path provided")

        try:
            df = pd.read_csv(
                path,
                sep=self.delimiter,
                encoding=self.encoding,
                header=0 if self.has_header else None,
            )
            df = df.fillna("")
        except Exception as e:
            logger.error("csv_read_failed", extra={"error": str(e)})
            raise

        rows = []
        for _, row in df.iterrows():
            std_row = self._standardize_row(row.to_dict())
            rows.append(std_row)

        return rows
