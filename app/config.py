from functools import lru_cache
from typing import Literal

from fastapi import APIRouter
from fastapi.templating import Jinja2Templates
from pydantic import SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

router = APIRouter()
templates = Jinja2Templates(directory="templates")

DEFAULT_PORTS: dict[str, int] = {
    "mysql": 3306,
    "postgresql": 5432,
}

DEFAULT_DRIVERS: dict[str, str] = {
    "mysql": "pymysql",
    "postgresql": "psycopg",
}


class Settings(BaseSettings):
    APP_NAME: str = "Folderol"
    # Fail-closed defaults for production safety; copy .env.example -> .env for local dev.
    APP_ENV: str = "production"
    DEBUG: bool = False

    # Database configuration (defaults to local SQLite; configure MySQL or PostgreSQL in .env)
    DATABASE_URL: SecretStr | None = None
    DB_CONNECTION: Literal["sqlite", "mysql", "postgresql", "postgres"] = "sqlite"
    DB_DRIVER: str | None = None
    DB_HOST: str = "localhost"
    DB_PORT: int | None = None
    DB_USER: str = ""
    DB_PASSWORD: SecretStr = SecretStr("")
    DB_DATABASE: str = "folderol"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @computed_field
    @property
    def database_url(self) -> str:
        """Build the SQLAlchemy connection URL from DATABASE_URL or DB_* settings."""
        if self.DATABASE_URL is not None:
            raw_url = self.DATABASE_URL.get_secret_value()
            if raw_url:
                return raw_url

        conn = "postgresql" if self.DB_CONNECTION == "postgres" else self.DB_CONNECTION

        if conn == "sqlite":
            return f"sqlite:///./{self.DB_DATABASE}.db"

        driver = self.DB_DRIVER or DEFAULT_DRIVERS[conn]
        port = self.DB_PORT or DEFAULT_PORTS[conn]
        password = self.DB_PASSWORD.get_secret_value() or None

        return URL.create(
            drivername=f"{conn}+{driver}",
            username=self.DB_USER or None,
            password=password,
            host=self.DB_HOST,
            port=port,
            database=self.DB_DATABASE,
        ).render_as_string(hide_password=False)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached `Settings` lazily (avoids import-time `.env` side effects)."""
    return Settings()
