from __future__ import annotations

from .config import settings
from .policy_service import PolicyStore

policy_store = PolicyStore(
    host=settings.pg_host,
    port=settings.pg_port,
    db=settings.pg_db,
    user=settings.pg_user,
    password=settings.pg_pass,
)