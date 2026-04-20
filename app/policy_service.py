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
    quarantine_until: Optional[datetime]
    strike_count: int
    first_strike_at: Optional[datetime]
    reason: Optional[str]

    def is_blocked(self) -> bool:
        """
        Retourne True si la policy active bloque encore l'utilisateur.
        """
        if self.action not in ("hard_block", "quarantine"):
            return False

        now = datetime.now(timezone.utc)

        if self.action == "quarantine":
            if self.quarantine_until is None:
                return True
            return self.quarantine_until > now

        if self.blocked_until is None:
            return True

        return self.blocked_until > now


class PolicyStore:
    def __init__(self, host: str, port: int, db: str, user: str, password: str):
        self.dsn = f"host={host} port={port} dbname={db} user={user} password={password}"

    def connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=8)

    def clear_expired_policy(self, username: str) -> bool:
        """
        Si la policy active (hard_block/quarantine) est expirée,
        remet l'état courant à zéro :
          - action = allow
          - policy_level = 0
          - blocked_until = NULL
          - quarantine_until = NULL
          - strike_count = 0
          - first_strike_at = NULL
          - reason = NULL
        Retourne True si une ligne a été mise à jour.
        """
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.user_policy
                    SET action='allow',
                        policy_level=0,
                        blocked_until=NULL,
                        quarantine_until=NULL,
                        strike_count=0,
                        first_strike_at=NULL,
                        reason=NULL,
                        updated_at=NOW()
                    WHERE username=%s
                      AND (
                            (blocked_until IS NOT NULL AND blocked_until <= NOW())
                         OR (quarantine_until IS NOT NULL AND quarantine_until <= NOW())
                      )
                      AND action IN ('hard_block', 'quarantine')
                    """,
                    (username,),
                )
                updated = cur.rowcount > 0
            conn.commit()
        return updated

    def get_policy(self, username: str) -> Policy:
        """
        Retourne la policy actuelle de l'utilisateur.
        Avant de lire, on nettoie automatiquement une policy expirée.
        """
        self.clear_expired_policy(username)

        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        username,
                        action,
                        policy_level,
                        blocked_until,
                        quarantine_until,
                        strike_count,
                        first_strike_at,
                        reason
                    FROM public.user_policy
                    WHERE username=%s
                    """,
                    (username,),
                )
                row = cur.fetchone()

        if not row:
            return Policy(
                username=username,
                action="allow",
                policy_level=0,
                blocked_until=None,
                quarantine_until=None,
                strike_count=0,
                first_strike_at=None,
                reason=None,
            )

        return Policy(
            username=row["username"],
            action=row["action"],
            policy_level=int(row["policy_level"] or 0),
            blocked_until=row["blocked_until"],
            quarantine_until=row["quarantine_until"],
            strike_count=int(row["strike_count"] or 0),
            first_strike_at=row["first_strike_at"],
            reason=row.get("reason"),
        )