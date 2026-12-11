"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Config:
    """Runtime configuration for the service."""

    host: str
    port: int
    database_url: str
    environment: str
    log_level: str
    service_name: str
    version: str

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables with safe defaults."""
        return cls(
            host=os.environ.get("APP_HOST", "0.0.0.0"),
            port=int(os.environ.get("APP_PORT", "8080")),
            database_url=os.environ.get("DATABASE_URL", "sqlite:///./data/app.db"),
            environment=os.environ.get("APP_ENV", "local"),
            log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
            service_name=os.environ.get("SERVICE_NAME", "ops-notes-api"),
            version=os.environ.get("APP_VERSION", "1.0.0"),
        )
