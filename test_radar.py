from datetime import datetime, timezone

from radar import merge_topics, outliers


def test_merge_needs_two_shared_tags():
    items = [
        {"title_hu": "A", "sources_count": 10, "tags": ["fidesz", "avh-figyelo", "naih"]},
        {"title_hu": "B", "sources_count": 5, "tags": ["fidesz", "avh-figyelo"]},
        {"title_hu": "C", "sources_count": 8, "tags": ["fidesz", "kdnp"]},  # csak 1 közös címke
    ]
    topics = merge_topics(items)
    assert [(t["title"], t["sources"]) for t in topics] == [("A", 15), ("C", 8)]


def test_outlier_ratio():
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    vid = lambda i, day, views: {"id": str(i), "snippet": {"publishedAt": f"2026-12-{day:02d}T08:00:00Z", "title": f"v{i}"},
                                 "statistics": {"viewCount": str(views)}}
    videos = [vid(0, 13, 50000)] + [vid(i, 1 + i, 10000) for i in range(1, 7)]
    assert outliers("Csatorna", videos, now)[0]["ratio"] == 5.0
