"""
RSS feed ingestion for news signals.
PRD 1 §3.1 (SI-001)

Polls configured RSS feeds every 2 minutes.
Assigns signal_type and source_reliability per feed.
Deduplicates via SignalQueue before enqueuing.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import feedparser
from dateutil import parser as dateparser

from oracle.logging import get_logger
from oracle.signals.queue import RawSignal, SignalQueue

log = get_logger(__name__)

# (name, url, signal_type, poll_interval_seconds)
RSS_FEEDS: list[tuple[str, str, str, int]] = [
    ("reuters", "https://feeds.reuters.com/reuters/topNews", "breaking_news", 120),
    ("reuters_business", "https://feeds.reuters.com/reuters/businessNews", "breaking_news", 120),
    ("reuters_tech", "https://feeds.reuters.com/reuters/technologyNews", "breaking_news", 120),
    ("ap_top", "https://rsshub.app/apnews/topics/apf-topnews", "breaking_news", 120),
    ("techcrunch", "https://techcrunch.com/feed/", "breaking_news", 180),
    ("theverge", "https://www.theverge.com/rss/index.xml", "breaking_news", 180),
    ("ft", "https://www.ft.com/rss/home/uk", "breaking_news", 120),
]


class RSSFetcher:
    """
    Async RSS poller. Runs as a long-running background task.
    Parses entries, constructs RawSignal objects, and enqueues via SignalQueue.
    """

    def __init__(self, queue: SignalQueue) -> None:
        self._queue = queue
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self._seen_entry_ids: set[str] = set()

    async def start(self) -> None:
        """Spawn one polling task per feed and return."""
        self._running = True
        self._tasks = [
            asyncio.create_task(
                self._poll_feed(name, url, signal_type, interval),
                name=f"rss-{name}",
            )
            for name, url, signal_type, interval in RSS_FEEDS
        ]
        log.info("rss_fetcher_started", feeds=len(RSS_FEEDS))

    async def stop(self) -> None:
        self._running = False
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _poll_feed(
        self,
        name: str,
        url: str,
        signal_type: str,
        interval: int,
    ) -> None:
        """Poll a single feed on a fixed interval."""
        while self._running:
            try:
                await self._fetch_and_enqueue(name, url, signal_type)
            except Exception as exc:
                log.warning(
                    "rss_poll_error", feed=name, error=str(exc)
                )
            await asyncio.sleep(interval)

    async def _fetch_and_enqueue(
        self,
        name: str,
        url: str,
        signal_type: str,
    ) -> None:
        """Fetch feed in thread pool (feedparser is sync) and enqueue new entries."""
        loop = asyncio.get_event_loop()

        feed = await loop.run_in_executor(None, feedparser.parse, url)

        if feed.bozo and not feed.entries:
            log.debug("rss_feed_error", feed=name, error=str(feed.bozo_exception))
            return

        new_count = 0
        for entry in feed.entries:
            entry_id = entry.get("id") or entry.get("link")
            if not entry_id or entry_id in self._seen_entry_ids:
                continue

            self._seen_entry_ids.add(entry_id)

            # Cap seen set size
            if len(self._seen_entry_ids) > 10_000:
                self._seen_entry_ids = set(list(self._seen_entry_ids)[-5_000:])

            content = self._extract_content(entry)
            if len(content) < 20:
                continue

            published_at = self._parse_date(entry)

            signal = RawSignal(
                source=name,
                signal_type=signal_type,
                raw_content=content,
                url=entry.get("link"),
                published_at=published_at,
            )

            enqueued = await self._queue.enqueue(signal)
            if enqueued:
                new_count += 1

        if new_count:
            log.debug("rss_new_signals", feed=name, count=new_count)

    @staticmethod
    def _extract_content(entry: dict) -> str:
        """Extract best available text content from a feed entry."""
        parts = []
        if title := entry.get("title"):
            parts.append(title)
        if summary := entry.get("summary"):
            parts.append(summary)
        elif isinstance(content := entry.get("content"), list) and content:
            parts.append(content[0].get("value", ""))
        return " ".join(parts)[:2000]

    @staticmethod
    def _parse_date(entry: dict) -> datetime | None:
        for key in ("published_parsed", "updated_parsed"):
            t = entry.get(key)
            if t:
                try:
                    import calendar
                    return datetime.fromtimestamp(calendar.timegm(t), tz=UTC)
                except Exception:
                    pass
        for key in ("published", "updated"):
            s = entry.get(key)
            if s:
                try:
                    return dateparser.parse(s).astimezone(UTC)
                except Exception:
                    pass
        return None
