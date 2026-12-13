from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./burgerhub.db"
    cors_origins: str = "http://localhost:5173"
    order_tax_rate: float = Field(default=0, ge=0, le=1)
    delivery_enabled: bool = False
    admin_api_key: str | None = None
    restaurant_timezone: str = "Asia/Kolkata"
    auth_secret: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_from_number: str | None = None
    owner_order_email: str = "srujanvn14@gmail.com"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
