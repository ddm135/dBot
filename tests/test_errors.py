import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import asyncpg
import discord
import pytest
from discord import app_commands
from discord.ext import commands

from bot import dBot
from config import Settings
from errors import MAINTENANCE, CommandTree


def interaction(*, done=False, kind=discord.InteractionType.application_command):
    return SimpleNamespace(
        type=kind,
        command=SimpleNamespace(qualified_name="bonus top"),
        response=SimpleNamespace(is_done=lambda: done, send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


def invoke_error(original):
    try:
        try:
            raise original
        except Exception as exc:
            raise app_commands.CommandInvokeError(
                SimpleNamespace(name="x"),  # type: ignore[arg-type]
                exc,
            ) from exc
    except app_commands.CommandInvokeError as outer:
        return outer


DOWN = asyncpg.CannotConnectNowError("the database system is shutting down")


@pytest.fixture
def tree():
    return CommandTree(
        SimpleNamespace(http=Mock(), _connection=SimpleNamespace(_command_tree=None))
    )  # type: ignore[arg-type]


async def test_command_before_a_reply_gets_the_notice(tree):
    itr = interaction()
    await tree.on_error(itr, invoke_error(DOWN))
    itr.response.send_message.assert_awaited_once_with(MAINTENANCE, ephemeral=True)
    itr.followup.send.assert_not_called()


async def test_deferred_command_gets_it_as_a_followup(tree):
    itr = interaction(done=True)
    await tree.on_error(itr, invoke_error(ConnectionRefusedError(111, "refused")))
    itr.followup.send.assert_awaited_once_with(MAINTENANCE, ephemeral=True)
    itr.response.send_message.assert_not_called()


async def test_autocomplete_is_not_answered(tree):
    itr = interaction(kind=discord.InteractionType.autocomplete)
    await tree.on_error(itr, invoke_error(DOWN))
    itr.response.send_message.assert_not_called()
    itr.followup.send.assert_not_called()


async def test_a_failed_notice_is_swallowed(tree):
    itr = interaction()
    itr.response.send_message.side_effect = discord.HTTPException(
        SimpleNamespace(status=500, reason="x"),  # type: ignore[arg-type]
        "boom",
    )
    await tree.on_error(itr, invoke_error(DOWN))


async def test_the_outage_is_logged_without_a_traceback(tree, caplog):
    with caplog.at_level(logging.WARNING, logger="errors"):
        await tree.on_error(interaction(), invoke_error(DOWN))
    (record,) = caplog.records
    assert "bonus top" in record.getMessage()
    assert record.exc_info is None


async def test_other_errors_keep_the_default_handling(tree, monkeypatch):
    default = AsyncMock()
    monkeypatch.setattr(app_commands.CommandTree, "on_error", default)
    itr = interaction()
    error = invoke_error(ValueError("bug"))
    await tree.on_error(itr, error)
    default.assert_awaited_once_with(itr, error)
    itr.response.send_message.assert_not_called()


@pytest.fixture
async def bot():
    bot = dBot(
        Settings.from_env(
            {"DISCORD_TOKEN": "x", "AES_KEY": "k" * 16, "VALKEY_HOST": "localhost"}
        )
    )
    yield bot
    await bot.web.aclose()


def context():
    return SimpleNamespace(command="top", reply=AsyncMock())


async def test_the_bot_uses_the_maintenance_tree(bot):
    assert isinstance(bot.tree, CommandTree)


async def test_prefix_command_gets_the_notice(bot):
    ctx = context()
    error = commands.CommandInvokeError(SimpleNamespace(name="x"))  # type: ignore[arg-type]
    error.__cause__ = DOWN
    await bot.on_command_error(ctx, error)
    ctx.reply.assert_awaited_once_with(MAINTENANCE, mention_author=False)


async def test_prefix_command_bugs_still_raise(bot):
    error = commands.CommandInvokeError(SimpleNamespace(name="x"))  # type: ignore[arg-type]
    error.__cause__ = ValueError("bug")
    with pytest.raises(commands.CommandInvokeError):
        await bot.on_command_error(context(), error)
