"""The start of every song embed."""

import discord

from games.charts.song_stats import SongStat
from games.data.decks import Deck, Song
from games.index import Index
from ui.text import escape, md


def note_counts(stat: SongStat | None) -> str:
    """A song's note counts as "100 / 200 / 300", fewest first (the harder the chart,
    the more notes), or "Unknown". The stored order is not the chart order, so the
    difficulty names are not relied on.
    """
    if not stat or not stat.notes:
        return "Unknown"
    return " / ".join(f"{n:,}" for n in sorted(stat.notes.values()))


def song_embed(
    index: Index,
    deck: Deck,
    song: Song,
    stat: SongStat | None,
    author: str,
    icon: str | None,
    thumbnail: str | None = None,
) -> discord.Embed:
    """The artist and song, the game as author, and the song's duration."""
    colour = index.album_color(song.code)  # black is a colour too
    embed = discord.Embed(
        title=escape(deck.display_name),
        description=md(t"**{song.display_label}**"),
        color=index.game.color if colour is None else colour,
    )
    embed.set_author(name=f"{index.game.name} - {author}", icon_url=icon)
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    embed.add_field(name="Duration", value=stat.duration if stat else "Unknown")
    return embed
