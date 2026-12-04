"""What users are told when a command fails because the database is down."""

import logging
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from db.outage import is_outage

logger = logging.getLogger(__name__)

MAINTENANCE = (
    "The database is under maintenance right now. Please try again in a few minutes."
)


async def tell_maintenance(itr: discord.Interaction[Any]) -> None:
    """Answer an interaction with the maintenance notice, only the user seeing it."""
    if itr.type is discord.InteractionType.autocomplete:
        return  # an autocomplete cannot be answered with a message
    try:
        if itr.response.is_done():
            await itr.followup.send(MAINTENANCE, ephemeral=True)
        else:
            await itr.response.send_message(MAINTENANCE, ephemeral=True)
    except discord.HTTPException:
        logger.debug("Could not send the maintenance notice.", exc_info=True)


async def tell_maintenance_in(context: commands.Context[Any]) -> None:
    """Answer a prefix command with the maintenance notice."""
    try:
        await context.reply(MAINTENANCE, mention_author=False)
    except discord.HTTPException:
        logger.debug("Could not send the maintenance notice.", exc_info=True)


class CommandTree(app_commands.CommandTree[Any]):
    """The slash-command tree: a command that fails because the database is down tells
    the user so, instead of leaving "The application did not respond".
    """

    async def on_error(
        self,
        interaction: discord.Interaction[Any],
        error: app_commands.AppCommandError,
        /,
    ) -> None:
        if is_outage(error):
            logger.warning(
                "The database is unreachable (%s): %s",
                interaction.command.qualified_name if interaction.command else "-",
                error.__cause__ or error,
            )
            await tell_maintenance(interaction)
            return
        await super().on_error(interaction, error)
