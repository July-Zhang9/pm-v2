"""Data source type registry — maps type strings to DataSource classes."""
from typing import Dict, Type

from app.datasources.base import DataSource
from app.datasources.excel_upload import ExcelUploadSource, YsbExcelSource, YycExcelSource, YbmExcelSource
from app.datasources.csv_upload import CsvUploadSource

DATASOURCE_REGISTRY: Dict[str, Type[DataSource]] = {
    "excel_upload": ExcelUploadSource,
    "excel_ysb": YsbExcelSource,
    "excel_yyc": YycExcelSource,
    "excel_ybm": YbmExcelSource,
    "csv_upload": CsvUploadSource,
}


def get_source_class(type_name: str) -> Type[DataSource]:
    """Get the DataSource class for a given type name."""
    cls = DATASOURCE_REGISTRY.get(type_name)
    if not cls:
        raise ValueError(f"Unknown data source type: {type_name}")
    return cls


def get_source(type_name: str, config: dict = None, file_path: str = None) -> DataSource:
    """Create a DataSource instance from type and config."""
    cls = get_source_class(type_name)
    source = cls(config)

    # If the source supports file-based operations, set the file path
    if file_path and hasattr(source, '_set_file'):
        from pathlib import Path
        source._set_file(Path(file_path))

    return source
