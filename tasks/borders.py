"""Announces new borders: uploads each to Google Drive and posts its link.

Only the preferred instance does this (and downloads the border bundles)."""

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import discord

from channels import find_channel
from discord_ids import BORDER_CHANNEL_ID
from games.media.borders import border_files, old_name
from games.media.bundles import BuiltInBundle, BundleError
from games.media.drive import BorderFolder, Drive, fingerprint
from games.service import State
from tasks.hourly import HourlyTask
from ui.text import md

if TYPE_CHECKING:
    from bot import dBot

logger = logging.getLogger(__name__)

# After each border the task rests as long as the process spent on it (at most this
# many seconds). Decoding and uploading hundreds of borders back to back uses the
# host's whole CPU allowance, and the host then freezes every thread, the event loop
# and its commands too, for a second or more at a time.
REST_AFTER_WORK = 1.0
MAX_REST = 5.0


class Borders(HourlyTask):
    # After the catalogs (:05), tables (:10) and song stats (:15).
    """Announces the new borders of every game: uploads each to the Drive folder and
    posts it in the borders channel. A border the game republished under the same
    name replaces the old file, which is renamed.
    """

    minute = 40
    only_preferred = True  # only the preferred instance downloads and uploads
    failure = "Announcing borders failed."

    def __init__(self, bot: dBot, drive: BorderFolder | None = None) -> None:
        super().__init__(bot)
        self._drive = drive

    async def _folder(self) -> BorderFolder | None:
        if self._drive is None:
            google = self.bot.settings.google
            if not google.credentials_file.is_file():
                logger.warning(
                    "No Google credentials at %s: borders are not announced.",
                    google.credentials_file,
                )
                return None
            # Building the client reads Google's whole API description.
            self._drive = await asyncio.to_thread(
                Drive.from_service_account,
                google.border_folder_id,
                google.credentials_file,
            )
        return self._drive

    async def run_game(self, data: State) -> int:
        """Upload and announce the borders the game's folder does not have yet."""
        game = data.game
        if data.catalog is None:
            return 0
        catalog = data.catalog.catalog
        # Reads thousands of entries: not on the loop.
        wanted = await asyncio.to_thread(
            border_files, game, data.tables, catalog, data.strings
        )
        if not wanted:
            return 0
        sources = {name: _source(catalog, key) for name, key in wanted.items()}
        # The bundles are kept like the others, whatever Drive has.
        await self._keep_bundles(game.key, catalog, wanted.values())
        folder = await self._folder()
        if folder is None:
            return 0
        folder_id = await folder.game_folder(game.name)
        have = await folder.files(folder_id)
        # New ones, and ones the game has republished under the same name (what the
        # file records as its source is not what the catalog says now).
        todo = {
            name: key
            for name, key in wanted.items()
            if name not in have or have[name].source != fingerprint(sources[name])
        }
        if not todo:
            return 0
        channel = await find_channel(self.bot, BORDER_CHANNEL_ID, discord.TextChannel)
        if channel is None:
            return 0
        logger.info("%s: Uploading %d borders.", game.key, len(todo))
        announced = 0
        for name, key in todo.items():
            started = time.process_time()
            picture = await self.bot.images.from_catalog(game.key, key)
            if picture is None or picture.data is None:
                continue
            image = picture.data
            note = ""
            if name in have:
                old = old_name(name, have)
                await folder.rename(have[name].id, old)
                note = " (updated)"
            link = await folder.upload(
                folder_id, name, image, fingerprint(sources[name])
            )
            await channel.send(md(t"{game.name}: {name}{note}\n<{link}>"))
            announced += 1
            spent = time.process_time() - started
            await asyncio.sleep(min(spent * REST_AFTER_WORK, MAX_REST))
        return announced

    async def _keep_bundles(self, game_key: str, catalog: Any, keys: Any) -> None:
        """Download the bundles the borders are in (they are not unpacked)."""
        urls = {
            url
            for key in keys
            for url in catalog.bundle_urls(key)
            if url and url.startswith(("http://", "https://"))
        }
        for url in sorted(urls):
            try:
                await self.bot.bundles.fetch(game_key, url)
            except (BundleError, BuiltInBundle) as exc:
                logger.warning("%s: Border bundle %s: %s", game_key, url, exc)


def _source(catalog: Any, key: str) -> str:
    """Where a border came from: its catalog key and the id the catalog gives it."""
    ids = [i for i in catalog.internal_ids(key) if i]
    return f"{key}#{ids[0] if ids else ''}"


async def setup(bot: dBot) -> None:
    await bot.add_cog(Borders(bot))
