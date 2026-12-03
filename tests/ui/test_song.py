from games.charts.song_stats import SongStat
from ui.song import note_counts


def test_note_counts_are_fewest_first_whatever_order_they_are_stored_in():
    # The database hands the difficulties back as Easy, Hard, Normal.
    stat = SongStat(190, {"Easy": 113, "Hard": 378, "Normal": 223})
    assert note_counts(stat) == "113 / 223 / 378"


def test_note_counts_have_thousands_separators():
    assert note_counts(SongStat(190, {"Easy": 900, "Hard": 1234})) == "900 / 1,234"


def test_note_counts_unknown():
    assert note_counts(None) == "Unknown"
    assert note_counts(SongStat(190)) == "Unknown"
