from __future__ import annotations

from pathlib import Path
from typing import Dict

from passlib.context import CryptContext
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OCL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # JWT
    jwt_secret: str = Field(default="CHANGE_ME_SUPER_SECRET_LONG_RANDOM", min_length=24)
    jwt_algorithm: str = "HS256"
    jwt_exp_minutes: int = Field(default=8 * 60, ge=5, le=7 * 24 * 60)

    # Ollama — chat model
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "gemma3:4b"

    # Server
    allowed_origins: str = "*"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    # Logging
    # CHEMIN CORRIGE : backend_output\logs\ — dossier existant sur la machine
    # Backend écrit ici, DTA lit ici — les deux sont synchronisés
    log_dir: Path = Path(r"C:\Users\Amadou\OneDrive\Bureau\REDD-TESTE\Backend\backend_output\logs")
    log_file: str = "chat_input.jsonl"
    media_log_file: str = "media_uploads.jsonl"
    assistant_log_file: str = "assistant_output.jsonl"
    flush_every: int = Field(default=1, ge=1, le=100)
    log_assistant_output: bool = True

    # PostgreSQL
    pg_host: str = Field(default="10.22.1.69")
    pg_port: int = Field(default=5432)
    pg_db: str = Field(default="postgres")
    pg_user: str = Field(default="dta_user")
    pg_pass: str = Field(default="admin@2026")

    def log_path(self) -> Path:
        return self.log_dir / self.log_file

    def media_log_path(self) -> Path:
        return self.log_dir / self.media_log_file

    def assistant_log_path(self) -> Path:
        return self.log_dir / self.assistant_log_file


settings = Settings()

# Utilisateurs demo
_predefined_plain = {
    "amadou": "Amadou@2026!",
    "alice":  "Alice@2026!",
    "bob":    "Bob@2026!",
}

PREDEFINED_USERS: Dict[str, Dict[str, str]] = {
    u: {"username": u, "password_plain": p, "role": "user"}
    for u, p in _predefined_plain.items()
}
