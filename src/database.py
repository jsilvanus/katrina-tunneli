import os
import json
import logging
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Tuple
from zoneinfo import ZoneInfo

from .models import (
    EventDetail,
    KatrinaRawEvent,
    SlideSnippets,
    RoomReservation,
)

logger = logging.getLogger("katrina-tunneli.database")
HELSINKI_TZ = ZoneInfo("Europe/Helsinki")

# Try to import asyncpg
try:
    import asyncpg
    HAS_ASYNCPG = True
except ImportError:
    HAS_ASYNCPG = False
    logger.warning("asyncpg is not installed. Database caching will operate in memory-only mode.")


class DatabaseManager:
    def __init__(self):
        self.pool: Optional[Any] = None
        self.is_connected: bool = False
        self.last_error: Optional[str] = None
        self._memory_fallback: Dict[str, EventDetail] = {}
        self._memory_sync_time: Optional[datetime] = None

    def _resolve_dsn(self) -> Optional[str]:
        database_url = os.getenv("DATABASE_URL", "").strip()
        if database_url:
            # Handle postgres:// vs postgresql://
            if database_url.startswith("postgres://"):
                database_url = "postgresql://" + database_url[len("postgres://"):]
            return database_url

        host = os.getenv("DB_HOST", "pg.shared.local").strip()
        port = os.getenv("DB_PORT", "5432").strip()
        user = os.getenv("DB_USER", "katrina_tunneli_user").strip()
        password = os.getenv("DB_PASSWORD", "").strip()
        dbname = os.getenv("DB_NAME", "katrina_tunneli_prod").strip()

        if not password and host in ("pg.shared.local", "localhost", "127.0.0.1"):
            # Check if local credentials exist
            pass

        if password:
            return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"
        return None

    async def connect(self):
        """Initializes database pool and creates necessary tables."""
        if not HAS_ASYNCPG:
            self.is_connected = False
            return

        dsn = self._resolve_dsn()
        if not dsn:
            logger.info("No DATABASE_URL or DB_PASSWORD configured. Using in-memory store.")
            self.is_connected = False
            return

        try:
            self.pool = await asyncpg.create_pool(
                dsn,
                min_size=1,
                max_size=10,
                command_timeout=10,
                timeout=5,
            )
            self.is_connected = True
            self.last_error = None
            logger.info("Connected to PostgreSQL database successfully.")
            await self._create_tables()
        except Exception as exc:
            self.is_connected = False
            self.last_error = str(exc)
            logger.warning(
                "Could not connect to PostgreSQL (%s). Falling back to in-memory store: %s",
                dsn.split("@")[-1] if "@" in dsn else dsn,
                exc,
            )

    async def disconnect(self):
        if self.pool:
            await self.pool.close()
            self.is_connected = False

    async def _create_tables(self):
        if not self.pool:
            return
        query = """
        CREATE TABLE IF NOT EXISTS katrina_events_cache (
            id VARCHAR(64) PRIMARY KEY,
            series_id VARCHAR(64),
            title TEXT NOT NULL,
            start_time TIMESTAMPTZ NOT NULL,
            end_time TIMESTAMPTZ,
            date_display TEXT NOT NULL,
            time_display TEXT NOT NULL,
            venue TEXT NOT NULL,
            venue_address TEXT,
            category TEXT NOT NULL,
            categories JSONB NOT NULL DEFAULT '[]',
            link_url TEXT,
            description_raw_html TEXT,
            description_clean TEXT,
            slide_snippets JSONB NOT NULL,
            rooms JSONB NOT NULL DEFAULT '[]',
            raw_json JSONB,
            synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            modified_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_katrina_events_start ON katrina_events_cache (start_time);
        CREATE INDEX IF NOT EXISTS idx_katrina_events_cat ON katrina_events_cache (category);
        CREATE INDEX IF NOT EXISTS idx_katrina_events_venue ON katrina_events_cache (venue);

        CREATE TABLE IF NOT EXISTS katrina_sync_state (
            key VARCHAR(64) PRIMARY KEY,
            last_sync TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            status VARCHAR(32) NOT NULL,
            item_count INT NOT NULL DEFAULT 0,
            error_message TEXT
        );
        """
        async with self.pool.acquire() as conn:
            await conn.execute(query)

    async def save_events(self, events: List[EventDetail], raw_events: Optional[List[KatrinaRawEvent]] = None):
        """Saves or updates normalized events into PostgreSQL or memory."""
        now = datetime.now(timezone.utc)
        self._memory_sync_time = now
        for ev in events:
            self._memory_fallback[ev.id] = ev

        if not self.is_connected or not self.pool:
            return

        raw_by_id = {}
        if raw_events:
            for r in raw_events:
                raw_by_id[r.id] = r.model_dump()

        upsert_query = """
        INSERT INTO katrina_events_cache (
            id, series_id, title, start_time, end_time,
            date_display, time_display, venue, venue_address,
            category, categories, link_url, description_raw_html,
            description_clean, slide_snippets, rooms, raw_json,
            synced_at, modified_at
        ) VALUES (
            $1, $2, $3, $4, $5,
            $6, $7, $8, $9,
            $10, $11::jsonb, $12, $13,
            $14, $15::jsonb, $16::jsonb, $17::jsonb,
            $18, $19
        )
        ON CONFLICT (id) DO UPDATE SET
            series_id = EXCLUDED.series_id,
            title = EXCLUDED.title,
            start_time = EXCLUDED.start_time,
            end_time = EXCLUDED.end_time,
            date_display = EXCLUDED.date_display,
            time_display = EXCLUDED.time_display,
            venue = EXCLUDED.venue,
            venue_address = EXCLUDED.venue_address,
            category = EXCLUDED.category,
            categories = EXCLUDED.categories,
            link_url = EXCLUDED.link_url,
            description_raw_html = EXCLUDED.description_raw_html,
            description_clean = EXCLUDED.description_clean,
            slide_snippets = EXCLUDED.slide_snippets,
            rooms = EXCLUDED.rooms,
            raw_json = EXCLUDED.raw_json,
            synced_at = EXCLUDED.synced_at,
            modified_at = EXCLUDED.modified_at;
        """

        sync_state_query = """
        INSERT INTO katrina_sync_state (key, last_sync, status, item_count, error_message)
        VALUES ('events', $1, 'success', $2, NULL)
        ON CONFLICT (key) DO UPDATE SET
            last_sync = EXCLUDED.last_sync,
            status = 'success',
            item_count = EXCLUDED.item_count,
            error_message = NULL;
        """

        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    for ev in events:
                        start_dt = datetime.fromisoformat(ev.start_time)
                        end_dt = datetime.fromisoformat(ev.end_time) if ev.end_time else None
                        raw_data = raw_by_id.get(ev.id)

                        await conn.execute(
                            upsert_query,
                            ev.id,
                            ev.series_id,
                            ev.title,
                            start_dt,
                            end_dt,
                            ev.date_display,
                            ev.time_display,
                            ev.venue,
                            ev.venue_address,
                            ev.category,
                            json.dumps(ev.categories),
                            ev.link_url,
                            ev.description_raw_html,
                            ev.description_clean,
                            json.dumps(ev.slide_snippets.model_dump()),
                            json.dumps([r.model_dump() for r in ev.rooms]),
                            json.dumps(raw_data) if raw_data else None,
                            now,
                            ev.modified_at,
                        )
                    await conn.execute(sync_state_query, now, len(events))
            logger.info("Saved %d events to PostgreSQL cache.", len(events))
        except Exception as exc:
            self.last_error = str(exc)
            logger.error("Failed to save events to PostgreSQL: %s", exc)

    async def get_all_events(self) -> List[EventDetail]:
        """Returns all events sorted by start_time."""
        if self.is_connected and self.pool:
            try:
                query = """
                SELECT id, series_id, title, start_time, end_time,
                       date_display, time_display, venue, venue_address,
                       category, categories, link_url, description_raw_html,
                       description_clean, slide_snippets, rooms, modified_at
                FROM katrina_events_cache
                ORDER BY start_time ASC;
                """
                async with self.pool.acquire() as conn:
                    rows = await conn.fetch(query)
                    if rows:
                        events: List[EventDetail] = []
                        for r in rows:
                            snippets_data = json.loads(r["slide_snippets"]) if isinstance(r["slide_snippets"], str) else r["slide_snippets"]
                            rooms_data = json.loads(r["rooms"]) if isinstance(r["rooms"], str) else r["rooms"]
                            cats_data = json.loads(r["categories"]) if isinstance(r["categories"], str) else r["categories"]

                            events.append(
                                EventDetail(
                                    id=r["id"],
                                    series_id=r["series_id"],
                                    title=r["title"],
                                    start_time=r["start_time"].isoformat(),
                                    end_time=r["end_time"].isoformat() if r["end_time"] else None,
                                    date_display=r["date_display"],
                                    time_display=r["time_display"],
                                    venue=r["venue"],
                                    venue_address=r["venue_address"],
                                    category=r["category"],
                                    categories=cats_data or [],
                                    link_url=r["link_url"],
                                    description_raw_html=r["description_raw_html"],
                                    description_clean=r["description_clean"] or "",
                                    slide_snippets=SlideSnippets.model_validate(snippets_data),
                                    rooms=[RoomReservation.model_validate(rm) for rm in (rooms_data or [])],
                                    modified_at=r["modified_at"],
                                )
                            )
                        return events
            except Exception as exc:
                self.last_error = str(exc)
                logger.error("Error reading events from PostgreSQL: %s. Using memory fallback.", exc)

        # Fallback to in-memory store
        items = list(self._memory_fallback.values())
        items.sort(key=lambda x: x.start_time)
        return items

    async def get_sync_status(self) -> Dict[str, Any]:
        """Returns metadata about database cache status."""
        if self.is_connected and self.pool:
            try:
                async with self.pool.acquire() as conn:
                    row = await conn.fetchrow("SELECT last_sync, status, item_count, error_message FROM katrina_sync_state WHERE key = 'events';")
                    count_row = await conn.fetchrow("SELECT COUNT(*) as cnt FROM katrina_events_cache;")
                    cnt = count_row["cnt"] if count_row else 0
                    if row:
                        return {
                            "backend": "postgresql",
                            "connected": True,
                            "last_sync": row["last_sync"].isoformat() if row["last_sync"] else None,
                            "status": row["status"],
                            "item_count": cnt,
                            "error": row["error_message"],
                        }
                    return {
                        "backend": "postgresql",
                        "connected": True,
                        "last_sync": None,
                        "status": "idle",
                        "item_count": cnt,
                        "error": None,
                    }
            except Exception as exc:
                return {
                    "backend": "postgresql",
                    "connected": False,
                    "last_sync": self._memory_sync_time.isoformat() if self._memory_sync_time else None,
                    "status": "degraded",
                    "item_count": len(self._memory_fallback),
                    "error": str(exc),
                }

        return {
            "backend": "in-memory",
            "connected": False,
            "last_sync": self._memory_sync_time.isoformat() if self._memory_sync_time else None,
            "status": "healthy",
            "item_count": len(self._memory_fallback),
            "error": self.last_error,
        }


db_manager = DatabaseManager()
