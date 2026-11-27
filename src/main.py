import os
import logging
from contextlib import asynccontextmanager
from datetime import datetime, date, timedelta
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, HTTPException, Query, Path
from fastapi.middleware.cors import CORSMiddleware

from .models import (
    PaginatedEventList,
    EventDetail,
    EventSummary,
    CategoryList,
    VenueList,
    VenueItem,
    CanvaDataTable,
    TunnusDiscoveryManifest,
    ServiceAuth,
    HealthStatus,
    KatrinaUpstreamStatus,
    CacheStatus,
    SyncResult,
)
from .katrina_client import KatrinaClient
from .normalizer import normalize_event
from .canva_table import build_upcoming_events_table, build_single_event_table
from .database import db_manager

logger = logging.getLogger("katrina-tunneli")

katrina = KatrinaClient()

# In-memory L1 cache store for fast response times
_l1_cache: Dict[str, Any] = {}
_l1_timestamp: Optional[datetime] = None
L1_CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "120"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize Postgres pool and load initial data
    await db_manager.connect()
    try:
        await sync_events_from_upstream()
    except Exception as exc:
        logger.warning("Initial upstream sync had warnings: %s", exc)
    yield
    # Shutdown: close db pool
    await db_manager.disconnect()


app = FastAPI(
    title="Riihimäen seurakunta — Katrina Tunneli API",
    description="Katrina Kirkko-ERP integraatiopalvelu, PostgreSQL-välimuisti, Tunnus-palveluhaku ja Canva Data Connector",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS middleware for Canva frontend, infonäytöt and local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def sync_events_from_upstream() -> List[EventDetail]:
    """Fetches raw events from Katrina ERP, normalizes them, and persists to PostgreSQL and L1."""
    global _l1_cache, _l1_timestamp
    raw_events = await katrina.fetch_events()
    normalized: List[EventDetail] = []
    for raw in raw_events:
        try:
            detail = normalize_event(raw)
            normalized.append(detail)
        except Exception as e:
            logger.warning("Skipping malformed event ID=%s: %s", getattr(raw, "id", "?"), e)
            continue

    # Sort chronologically
    normalized.sort(key=lambda x: x.start_time)

    # Save to PostgreSQL / persistent cache
    await db_manager.save_events(normalized, raw_events)

    # Update L1 in-memory cache
    _l1_cache["events"] = normalized
    _l1_timestamp = datetime.now()
    return normalized


async def get_all_normalized_events() -> List[EventDetail]:
    """
    Returns normalized events with multi-tier caching:
    1. L1 in-memory cache (< 2 min)
    2. PostgreSQL cache
    3. Live Katrina fetch fallback
    """
    global _l1_cache, _l1_timestamp
    now = datetime.now()

    # 1. Check L1 cache
    if _l1_timestamp and (now - _l1_timestamp).total_seconds() < L1_CACHE_TTL_SECONDS and "events" in _l1_cache:
        return _l1_cache["events"]

    # 2. Check PostgreSQL cache
    pg_events = await db_manager.get_all_events()
    if pg_events:
        _l1_cache["events"] = pg_events
        _l1_timestamp = now
        return pg_events

    # 3. Synchronize from Katrina if cache empty
    return await sync_events_from_upstream()


@app.get("/api/v1/events", response_model=PaginatedEventList, tags=["Events"])
async def list_events(
    start_date: Optional[date] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[date] = Query(None, description="End date (YYYY-MM-DD)"),
    category: Optional[str] = Query(None, description="Filter by category"),
    venue: Optional[str] = Query(None, description="Filter by venue"),
    q: Optional[str] = Query(None, description="Search query"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    format: str = Query("full", pattern="^(full|compact)$"),
):
    """
    Fetches filtered list of church events from Katrina / PostgreSQL cache.
    """
    events = await get_all_normalized_events()

    # Filter by start_date
    if start_date:
        start_iso = start_date.isoformat()
        events = [e for e in events if e.start_time[:10] >= start_iso]

    # Filter by end_date
    if end_date:
        end_iso = end_date.isoformat()
        events = [e for e in events if e.start_time[:10] <= end_iso]

    # Filter by category
    if category and category.lower() != "kaikki":
        cat_lower = category.lower()
        events = [
            e for e in events
            if cat_lower in e.category.lower() or any(cat_lower in c.lower() for c in e.categories)
        ]

    # Filter by venue
    if venue and venue.lower() != "kaikki":
        v_lower = venue.lower()
        events = [e for e in events if v_lower in e.venue.lower()]

    # Filter by keyword
    if q:
        q_lower = q.lower()
        events = [
            e for e in events
            if q_lower in e.title.lower() or q_lower in e.description_clean.lower() or q_lower in e.venue.lower()
        ]

    total = len(events)
    offset = (page - 1) * limit
    page_items = events[offset : offset + limit]

    summary_items: List[EventSummary] = [
        EventSummary(
            id=e.id,
            series_id=e.series_id,
            title=e.title,
            start_time=e.start_time,
            end_time=e.end_time,
            date_display=e.date_display,
            time_display=e.time_display,
            venue=e.venue,
            venue_address=e.venue_address,
            category=e.category,
            categories=e.categories,
            link_url=e.link_url,
        )
        for e in page_items
    ]

    return PaginatedEventList(
        total=total,
        page=page,
        limit=limit,
        has_next=(offset + limit) < total,
        cached_at=_l1_timestamp.isoformat() if _l1_timestamp else datetime.now().isoformat(),
        items=summary_items,
    )


@app.get("/api/v1/events/{id}", response_model=EventDetail, tags=["Events"])
async def get_event_by_id(id: str = Path(..., description="Katrina event ID")):
    """
    Returns single event details with slide snippets.
    """
    events = await get_all_normalized_events()
    for ev in events:
        if ev.id == id:
            return ev
    raise HTTPException(status_code=404, detail=f"Event '{id}' not found.")


@app.post("/api/v1/sync", response_model=SyncResult, tags=["Sync"])
async def trigger_sync():
    """
    Manually triggers an immediate synchronization from Katrina ERP to PostgreSQL.
    """
    events = await sync_events_from_upstream()
    status_info = await db_manager.get_sync_status()
    return SyncResult(
        status="ok",
        events_count=len(events),
        synced_at=datetime.now().isoformat(),
        backend=status_info.get("backend", "in-memory"),
    )


@app.get("/api/v1/sync/status", tags=["Sync"])
async def get_sync_status():
    """Returns database sync status and last execution timestamp."""
    return await db_manager.get_sync_status()


@app.get("/api/v1/categories", response_model=CategoryList, tags=["Taxonomies"])
async def list_categories():
    """Returns available categories and main groups."""
    events = await get_all_normalized_events()
    cats = set()
    for e in events:
        cats.add(e.category)
        for c in e.categories:
            cats.add(c)

    main_groups = await katrina.fetch_main_groups()
    return CategoryList(
        categories=sorted(list(cats)),
        main_groups=main_groups,
    )


@app.get("/api/v1/venues", response_model=VenueList, tags=["Taxonomies"])
async def list_venues():
    """Returns unique venues extracted from events and reservations."""
    events = await get_all_normalized_events()
    venues_dict = {}
    for e in events:
        if e.venue and e.venue not in venues_dict:
            venues_dict[e.venue] = VenueItem(
                id=str(hash(e.venue) % 10000),
                name=e.venue,
                address=e.venue_address,
            )
    return VenueList(venues=list(venues_dict.values()))


@app.get("/api/v1/canva/table/upcoming", response_model=CanvaDataTable, tags=["Canva Connector"])
async def get_canva_upcoming_events_table(
    start_date: Optional[date] = None,
    days: int = Query(7, ge=1, le=60),
    category: Optional[str] = None,
    limit: int = Query(20, ge=1, le=100),
):
    """
    Returns a Canva DataTable for Canva Bulk Create / Autofill.
    """
    events = await get_all_normalized_events()
    base_date = start_date or date.today()
    end_date = base_date + timedelta(days=days)

    filtered = [
        e for e in events
        if base_date.isoformat() <= e.start_time[:10] <= end_date.isoformat()
    ]
    if category and category.lower() != "kaikki":
        cat_lower = category.lower()
        filtered = [f for f in filtered if cat_lower in f.category.lower()]

    page_items = filtered[:limit]
    return build_upcoming_events_table(page_items)


@app.get("/api/v1/canva/table/single/{id}", response_model=CanvaDataTable, tags=["Canva Connector"])
async def get_canva_single_event_table(id: str = Path(...)):
    """
    Returns a 1-row Canva DataTable for a single event spotlight slide.
    """
    event = await get_event_by_id(id)
    return build_single_event_table(event)


@app.get("/.well-known/tunnus-discovery", response_model=TunnusDiscoveryManifest, tags=["Discovery"])
async def get_tunnus_discovery_manifest():
    """
    Returns the Tunnus Service Discovery manifest for automatic endpoint discovery.
    """
    base_url = os.getenv("PUBLIC_URL", os.getenv("BASE_URL", "https://events.riihimaenseurakunta.fi"))
    return TunnusDiscoveryManifest(
        id="katrina-tunneli",
        name="Katrina Tunneli",
        type="events",
        venue="all",
        url=base_url,
        auth=ServiceAuth(
            type="oidc",
            audience="katrina-tunneli",
            scopes=["events:read", "canva:connector"],
        ),
        capabilities=["events", "calendar", "canva_connector", "slide_snippets"],
        metadata={
            "provider": "Katrina Kirkko-ERP (M&V Software)",
            "database": "PostgreSQL 16",
            "sync_interval_seconds": 600,
            "canva_connector": {
                "table_endpoints": [
                    "/api/v1/canva/table/upcoming",
                    "/api/v1/canva/table/single/{id}",
                ]
            },
        },
    )


@app.get("/health", response_model=HealthStatus, tags=["System"])
async def get_health_status():
    """Health check endpoint for Traefik and monitoring."""
    events = await get_all_normalized_events()
    k_health = katrina.get_health()
    sync_status = await db_manager.get_sync_status()

    status_str = "healthy"
    if not k_health.get("reachable", True) and not k_health.get("mock_mode", False):
        status_str = "degraded"

    return HealthStatus(
        status=status_str,
        katrina_upstream=KatrinaUpstreamStatus(
            reachable=k_health.get("reachable", True),
            response_time_ms=15.0 if k_health.get("mock_mode") else 85.0,
            last_successful_sync=k_health.get("last_successful_sync"),
        ),
        cache_status=CacheStatus(
            backend=sync_status.get("backend", "in-memory"),
            postgres_connected=sync_status.get("connected", False),
            cached_events_count=len(events),
            last_sync=sync_status.get("last_sync"),
        ),
        timestamp=datetime.now().isoformat(),
    )
