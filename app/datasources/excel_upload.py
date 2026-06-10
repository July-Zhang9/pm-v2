"""Excel file upload data source."""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from app.datasources.base import DataSource
from app.core.logging import get_logger

logger = get_logger(__name__)


class ExcelUploadSource(DataSource):
    type = "excel_upload"

    def __init__(self, config: Optional[dict] = None):
        super().__init__(config)
        # required_columns are the snake_case normalized expected columns
        self.required_columns: List[str] = self.config.get("required_columns", [])
        self.sheet_name: Optional[str] = self.config.get("sheet_name", None)
        self.skip_rows: int = self.config.get("skip_rows", 0)
        self._file_path: Optional[Path] = None

    def _set_file(self, path: Path) -> None:
        self._file_path = path

    async def test(self) -> bool:
        if not self._file_path or not self._file_path.exists():
            return False
        try:
            pd.read_excel(self._file_path, sheet_name=self.sheet_name or 0, nrows=1)
            return True
        except Exception as e:
            logger.warning("excel_test_failed", extra={"path": str(self._file_path), "error": str(e)})
            return False

    async def preview(self, limit: int = 10) -> List[Dict[str, Any]]:
        if not self._file_path:
            return []
        try:
            df = pd.read_excel(
                self._file_path,
                sheet_name=self.sheet_name or 0,
                nrows=limit,
                skiprows=self.skip_rows,
            )
            rows = df.fillna("").to_dict(orient="records")
            return [self._standardize_row(r) for r in rows]
        except Exception as e:
            logger.error("excel_preview_failed", extra={"error": str(e)})
            return []

    async def run(self, file_path: Optional[Path] = None) -> List[Dict[str, Any]]:
        path = file_path or self._file_path
        if not path:
            raise ValueError("No file path provided")

        errors = []
        try:
            df = pd.read_excel(
                path,
                sheet_name=self.sheet_name or 0,
                skiprows=self.skip_rows,
            )
            df = df.fillna("")
        except Exception as e:
            logger.error("excel_read_failed", extra={"path": str(path), "error": str(e)})
            raise

        # Check required columns (compare normalized)
        actual_cols = [self._normalize_key(c) for c in df.columns]
        missing = [c for c in self.required_columns if c not in actual_cols]
        if missing:
            raise ValueError(f"Missing required columns: {missing}")

        rows = []
        for idx, row in df.iterrows():
            try:
                std_row = self._standardize_row(row.to_dict())
                rows.append(std_row)
            except Exception as e:
                errors.append({"row": idx, "error": str(e)})

        if errors:
            logger.warning("excel_row_errors", extra={"count": len(errors), "errors": json.dumps(errors[:10], ensure_ascii=False)})

        return rows


# ── Legacy V1 parser wrappers ─────────────────────────────────────

class YsbExcelSource(ExcelUploadSource):
    """药师帮 Excel parser — wraps V1 legacy parser if available."""
    type = "excel_ysb"

    DEFAULT_COLUMNS = [
        "商品名称", "规格", "售价", "销量", "库存", "退货数",
        "平台", "日期",
    ]

    def __init__(self, config: Optional[dict] = None):
        cfg = config or {}
        cfg.setdefault("required_columns", self.DEFAULT_COLUMNS)
        cfg.setdefault("sheet_name", 0)
        super().__init__(cfg)


class YycExcelSource(ExcelUploadSource):
    """药采采 Excel parser."""
    type = "excel_yyc"

    DEFAULT_COLUMNS = [
        "商品名称", "规格", "售价", "销量", "库存",
        "平台", "日期",
    ]

    def __init__(self, config: Optional[dict] = None):
        cfg = config or {}
        cfg.setdefault("required_columns", self.DEFAULT_COLUMNS)
        super().__init__(cfg)


class YbmExcelSource(ExcelUploadSource):
    """药帮忙 Excel parser."""
    type = "excel_ybm"

    DEFAULT_COLUMNS = [
        "商品名称", "规格", "售价", "销量", "库存",
        "平台", "日期",
    ]

    def __init__(self, config: Optional[dict] = None):
        cfg = config or {}
        cfg.setdefault("required_columns", self.DEFAULT_COLUMNS)
        super().__init__(cfg)
