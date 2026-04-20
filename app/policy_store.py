from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import psycopg
from psycopg.rows import dict_row


@dataclass
class Policy:
    username: str
    action: str
    policy_level: int
    blocked_until: Optional[datetime]
    reason: Optional[str]

    def is_blocked(self) -> bool:
        if self.action not in ("hard_block", "quarantine"):
            return False
        if self.blocked_until is None:
            return True
        return self.blocked_until > datetime.now(timezone.utc)


class PolicyStore:
    def __init__(self, host: str, port: int, db: str, user: str, password: str):
        self.dsn = f"host={host} port={port} dbname={db} user={user} password={password}"

    def connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=8)

    def get_policy(self, username: str) -> Policy:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT username, action, policy_level, blocked_until, reason
                    FROM public.user_policy
                    WHERE username=%s
                    """,
                    (username,),
                )
                row = cur.fetchone()

        if not row:
            return Policy(username=username, action="allow", policy_level=0, blocked_until=None, reason=None)

        return Policy(
            username=row["username"],
            action=row["action"],
            policy_level=int(row["policy_level"] or 0),
            blocked_until=row["blocked_until"],
            reason=row.get("reason"),
        )