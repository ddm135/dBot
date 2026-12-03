import asyncpg
import pytest
from discord import app_commands

from db.outage import is_outage


def wrapped(error):
    try:
        try:
            raise error
        except Exception as exc:
            raise app_commands.CommandInvokeError(
                type("Command", (), {"name": "x"})(), exc
            ) from exc
    except app_commands.CommandInvokeError as outer:
        return outer


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.CannotConnectNowError("the database system is shutting down"),
        asyncpg.AdminShutdownError("terminating connection due to administrator"),
        asyncpg.CrashShutdownError("crash"),
        asyncpg.ConnectionDoesNotExistError("connection was closed"),
        ConnectionRefusedError(111, "Connect call failed"),
        ConnectionResetError(),
    ],
)
def test_outage_errors(error):
    assert is_outage(error)
    assert is_outage(wrapped(error))


@pytest.mark.parametrize(
    "error",
    [
        ValueError("bad input"),
        KeyError("x"),
        asyncpg.QueryCanceledError("statement timeout"),
        asyncpg.UniqueViolationError("duplicate"),
        asyncpg.TooManyConnectionsError("too many"),
        FileNotFoundError("missing"),
    ],
)
def test_other_errors_are_not_outages(error):
    assert not is_outage(error)
    assert not is_outage(wrapped(error))
