"""JSON-line structured logging with trace_id and sensitive-field redaction."""
import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

from app.core.settings import settings

# Sensitive field names to redact
REDACT_FIELDS = {"password", "password_hash", "api_key", "secret", "token",
                 "webhook_url", "encryption_key", "corp_secret"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "module": record.name,
            "trace_id": getattr(record, "trace_id", ""),
            "user_id": getattr(record, "user_id", ""),
            "msg": record.getMessage(),
        }

        if record.exc_info and record.exc_info[0]:
            log_entry["exc"] = self.formatException(record.exc_info)

        extra = getattr(record, "extra", None)
        if extra and isinstance(extra, dict):
            # Redact sensitive fields
            safe_extra = {}
            for k, v in extra.items():
                if k.lower() in REDACT_FIELDS or any(rf in k.lower() for rf in REDACT_FIELDS):
                    safe_extra[k] = "***REDACTED***"
                else:
                    safe_extra[k] = v
            log_entry["extra"] = safe_extra

        return json.dumps(log_entry, ensure_ascii=False, default=str)


def setup_logging() -> None:
    """Configure root logger with JSON line output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.log_level))

    # Console handler
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(JsonFormatter())
    root.addHandler(console)

    # File handler
    try:
        settings.log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(str(settings.log_path), encoding="utf-8")
        file_handler.setFormatter(JsonFormatter())
        root.addHandler(file_handler)
    except OSError:
        pass  # File logging is best-effort


def get_logger(name: str) -> logging.Logger:
    """Get a logger instance for the given module name."""
    return logging.getLogger(name)
