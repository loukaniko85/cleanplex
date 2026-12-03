"""Queue ordering must not assume every Plex rating key is numeric."""

from cleanplex import scanner


def test_priority_order_tolerates_non_numeric_rating_keys():
    jobs = [
        {"plex_guid": "a", "media_type": "movie", "rating_key": "not-a-number", "title": "A"},
        {"plex_guid": "b", "media_type": "movie", "rating_key": "20", "title": "B"},
        {"plex_guid": "c", "media_type": "episode", "rating_key": "x",
         "show_guid": "show", "show_title": "Show", "title": "Show – Ep"},
    ]

    ordered = scanner._priority_order(jobs)

    assert [j["plex_guid"] for j in ordered] == ["b", "a", "c"]


def test_priority_order_keeps_a_shows_episodes_together():
    jobs = [
        {"plex_guid": "m", "media_type": "movie", "rating_key": "100"},
        {"plex_guid": "e1", "media_type": "episode", "rating_key": "1", "show_guid": "show-a"},
        {"plex_guid": "e2", "media_type": "episode", "rating_key": "3", "show_guid": "show-a"},
        {"plex_guid": "e3", "media_type": "episode", "rating_key": "2", "show_guid": "show-b"},
    ]

    ordered = scanner._priority_order(jobs)

    # Movies first, then shows by their newest episode; each show in episode order.
    assert [j["plex_guid"] for j in ordered] == ["m", "e1", "e2", "e3"]
