"""Settings, read from environment variables or a local .env file."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CONTROL_ROOM_", extra="ignore")

    database_url: str = "sqlite:///control_room_v2.db"
    operator_password: SecretStr
    secure_cookies: bool = False  # turn on when served over HTTPS
