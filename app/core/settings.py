"""Configuration center — three-layer: defaults < .env < environment variables."""
import os
from pathlib import Path
from pydantic_settings import BaseSettings

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    # App
    app_name: str = "pm-v2"
    debug: bool = False
    secret_key: str = "change-me"

    # Paths
    data_dir: Path = BASE_DIR / "data"
    log_path: Path = BASE_DIR / "data" / "logs" / "pm-v2.log"

    # Database
    database_url: str = "sqlite+aiosqlite:///data/pm_v2.db"

    # Encryption
    encryption_key: str = ""

    # LLM
    llm_provider: str = "deepseek"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_rate_limit_per_min: int = 60

    # WeChat Work
    wecom_corp_id: str = ""
    wecom_corp_secret: str = ""
    bot_default_rate_limit: int = 20

    # Limits
    upload_max_mb: int = 50
    tz: str = "Asia/Shanghai"

    model_config = {
        "env_file": str(BASE_DIR / ".env"),
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }

    @property
    def is_dev(self) -> bool:
        return self.debug

    @property
    def log_level(self) -> str:
        return "DEBUG" if self.debug else "INFO"

    @property
    def db_path(self) -> Path:
        """Extract SQLite file path from database_url for backup purposes."""
        url = self.database_url
        if "sqlite" in url:
            # sqlite+aiosqlite:///data/pm_v2.db → data/pm_v2.db
            path_str = url.split(":///")[-1]
            return BASE_DIR / path_str
        return BASE_DIR / "data" / "pm_v2.db"

    @property
    def db_url_resolved(self) -> str:
        """Resolve relative path to absolute for SQLite URL."""
        url = self.database_url
        if "sqlite" in url and ":///" in url:
            prefix, rel_path = url.split(":///")
            abs_path = str(BASE_DIR / rel_path)
            return f"{prefix}:///{abs_path}"
        return url


settings = Settings()
