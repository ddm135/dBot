"""Telling "Postgres cannot be reached" apart from every other error."""

import asyncpg

# What a restart or an upgrade looks like: Postgres's own answers while it goes down or
# comes up, or the connection being refused or reset before it can answer.
# QueryCanceledError is also an "operator intervention" error, but it is a statement
# that ran too long, not an outage, so the class is not matched as a whole.
_DOWN = (
    asyncpg.PostgresConnectionError,
    asyncpg.CannotConnectNowError,
    asyncpg.AdminShutdownError,
    asyncpg.CrashShutdownError,
    ConnectionError,
)


def is_outage(error: BaseException) -> bool:
    """Whether ``error`` (or what it was raised from) means the database is not
    reachable right now: Postgres refusing or dropping connections while it restarts,
    or the connection itself being refused or reset.

    discord.py wraps what a command raises, so the cause chain is followed.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if isinstance(current, _DOWN):
            return True
        seen.add(id(current))
        current = current.__cause__ or getattr(current, "original", None)
    return False
