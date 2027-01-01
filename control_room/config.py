"""Settings, read from environment variables or a local .env file."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CONTROL_ROOM_", extra="ignore")

    database_url: str = "sqlite:///control_room_v2.db"
    operator_password: SecretStr

    gemini_api_key: SecretStr = SecretStr("")
    model_name: str = "gemini-3.5-flash-lite"
    model_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    daily_model_calls: int = 200  # our own brake, on top of the provider's limit

    secure_cookies: bool = False  # turn on when served over HTTPS
