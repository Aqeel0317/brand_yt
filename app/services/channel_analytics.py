import datetime as dt
import statistics as stats


def compute_channel_analytics(recent_videos: list[dict]) -> dict:
    """Turns the raw per-video RSS stats (views, rating, published date)
    into a structured analytics summary: view trend, upload cadence,
    best/worst performing videos, and consistency. Pure computation — no
    AI call — so it's fast, free, and deterministic; the AI layer then
    interprets these numbers into advice.

    recent_videos: list of {video_id, title, published (iso str), views,
    rating_avg, rating_count}, newest first (as returned by the RSS feed).
    """
    videos = [v for v in recent_videos if v.get("views") is not None]

    if not videos:
        return {
            "videos_analyzed": 0,
            "has_view_data": False,
            "note": "No public view-count data was available for this channel's recent uploads.",
        }

    view_counts = [v["views"] for v in videos]
    avg_views = round(stats.mean(view_counts), 1)
    median_views = round(stats.median(view_counts), 1)

    best = max(videos, key=lambda v: v["views"])
    worst = min(videos, key=lambda v: v["views"])

    # View trend: compare the newer half of uploads to the older half.
    # Feed is newest-first, so "first half" = most recent uploads.
    view_trend = "insufficient_data"
    trend_pct = None
    if len(view_counts) >= 4:
        midpoint = len(view_counts) // 2
        newer_avg = stats.mean(view_counts[:midpoint])
        older_avg = stats.mean(view_counts[midpoint:])
        if older_avg > 0:
            trend_pct = round(((newer_avg - older_avg) / older_avg) * 100, 1)
            if trend_pct > 10:
                view_trend = "rising"
            elif trend_pct < -10:
                view_trend = "declining"
            else:
                view_trend = "stable"

    # Upload cadence: average days between consecutive uploads.
    published_dates = []
    for v in videos:
        if v.get("published"):
            try:
                published_dates.append(dt.datetime.fromisoformat(v["published"]))
            except ValueError:
                continue
    published_dates.sort(reverse=True)

    avg_gap_days = None
    cadence_consistency = "unknown"
    if len(published_dates) >= 2:
        gaps = [
            (published_dates[i] - published_dates[i + 1]).days
            for i in range(len(published_dates) - 1)
        ]
        avg_gap_days = round(stats.mean(gaps), 1)
        if len(gaps) >= 2:
            gap_stdev = round(stats.pstdev(gaps), 1)
            # Large spread relative to the average gap = inconsistent schedule.
            cadence_consistency = "consistent" if gap_stdev <= max(avg_gap_days * 0.6, 2) else "inconsistent"

    days_since_last_upload = None
    if published_dates:
        days_since_last_upload = (dt.datetime.now(dt.timezone.utc) - published_dates[0]).days

    # Engagement proxy from star-rating counts (RSS doesn't expose true
    # like counts, so rating_count is used as a relative engagement signal
    # across this channel's own videos, not an absolute like count).
    rated = [v for v in videos if v.get("rating_count")]
    avg_engagement = round(stats.mean([v["rating_count"] for v in rated]), 1) if rated else None

    return {
        "videos_analyzed": len(videos),
        "has_view_data": True,
        "avg_views": avg_views,
        "median_views": median_views,
        "best_performing_video": {"title": best["title"], "views": best["views"]},
        "worst_performing_video": {"title": worst["title"], "views": worst["views"]},
        "view_trend": view_trend,  # rising | declining | stable | insufficient_data
        "view_trend_pct_change": trend_pct,
        "avg_days_between_uploads": avg_gap_days,
        "upload_cadence": cadence_consistency,  # consistent | inconsistent | unknown
        "days_since_last_upload": days_since_last_upload,
        "avg_engagement_signal": avg_engagement,
    }
