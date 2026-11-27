from __future__ import annotations
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field


# --- Raw Katrina Models ---

class KatrinaRoom(BaseModel):
    tilanId: Optional[str] = None
    nimi: Optional[str] = None
    oikeaNimi: Optional[str] = None
    alkuKlo: Optional[str] = None
    loppuKlo: Optional[str] = None
    lahiosoite: Optional[str] = None
    postinumero: Optional[str] = None
    toimipaikka: Optional[str] = None
    puhelin: Optional[str] = None
    tilaValittu: Optional[str] = "0"


class KatrinaRawEvent(BaseModel):
    id: str
    ryhmaid: Optional[str] = None
    otsikko: str = ""
    kuvaus: Optional[str] = ""
    linkki: Optional[str] = None
    linkinNimi: Optional[str] = None
    alue: Optional[str] = "Yleinen"
    alueet: Optional[Union[List[str], str]] = None
    alkuPvm: str
    alkuVp: Optional[str] = ""
    alkuKlo: Optional[str] = "00:00"
    loppuPvm: Optional[str] = None
    loppuVp: Optional[str] = None
    loppuKlo: Optional[str] = None
    tilat: Optional[List[KatrinaRoom]] = []
    tila2: Optional[str] = None
    valittuTilaId: Optional[str] = None
    nakyvyysAlkaaPvm: Optional[str] = None
    nakyvyysLoppuuPvm: Optional[str] = None
    paaryhmanId: Optional[str] = None
    paaryhmanNimi: Optional[str] = None
    kieli: Optional[str] = "fi"
    varausId: Optional[str] = None
    luotu: Optional[str] = None
    muutettu: Optional[str] = None


# --- Normalized Consumer Models ---

class SlideSnippets(BaseModel):
    headline: str
    time_and_venue: str
    short_body: str
    contact_line: Optional[str] = None
    full_slide_block: str


class RoomReservation(BaseModel):
    room_id: str
    name: str
    public_name: str
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    address: Optional[str] = None
    is_primary: bool = False


class EventSummary(BaseModel):
    id: str
    series_id: Optional[str] = None
    title: str
    start_time: str = Field(description="ISO 8601 formatted datetime with Helsinki timezone offset")
    end_time: Optional[str] = None
    date_display: str = Field(description="Finnish display date, e.g. 'Su 12.4.2026'")
    time_display: str = Field(description="Display time, e.g. 'klo 10:00–11:30'")
    venue: str
    venue_address: Optional[str] = None
    category: str
    categories: List[str] = []
    link_url: Optional[str] = None


class EventDetail(EventSummary):
    description_raw_html: Optional[str] = None
    description_clean: str
    slide_snippets: SlideSnippets
    rooms: List[RoomReservation] = []
    modified_at: Optional[str] = None


class PaginatedEventList(BaseModel):
    total: int
    page: int
    limit: int
    has_next: bool
    cached_at: str
    items: List[EventSummary]


class CategoryList(BaseModel):
    categories: List[str]
    main_groups: List[Dict[str, str]]


class VenueItem(BaseModel):
    id: str
    name: str
    address: Optional[str] = None
    phone: Optional[str] = None


class VenueList(BaseModel):
    venues: List[VenueItem]


# --- Canva Data Connector Models ---

class CanvaColumn(BaseModel):
    name: str
    type: Literal["string", "number", "date", "boolean", "image"]


class CanvaCellValue(BaseModel):
    type: Literal["string", "number", "date", "boolean", "image"]
    value: Optional[Union[str, int, float, bool]] = None


class CanvaRow(BaseModel):
    values: List[CanvaCellValue]


class CanvaDataTable(BaseModel):
    columns: List[CanvaColumn]
    rows: List[CanvaRow]


# --- Tunnus Service Discovery Models ---

class ServiceAuth(BaseModel):
    type: Literal["none", "api_key", "bearer", "oidc"]
    audience: Optional[str] = None
    scopes: Optional[List[str]] = None


class TunnusDiscoveryManifest(BaseModel):
    id: str = "katrina-tunneli"
    name: str = "Katrina Tunneli"
    type: str = "events"
    venue: str = "all"
    url: str
    auth: ServiceAuth
    capabilities: List[str]
    metadata: Dict[str, Any]


# --- System Health Models ---

class KatrinaUpstreamStatus(BaseModel):
    reachable: bool
    response_time_ms: Optional[float] = None
    last_successful_sync: Optional[str] = None


class CacheStatus(BaseModel):
    backend: str
    postgres_connected: bool
    cached_events_count: int
    last_sync: Optional[str] = None


class HealthStatus(BaseModel):
    status: Literal["healthy", "degraded", "unhealthy"]
    katrina_upstream: KatrinaUpstreamStatus
    cache_status: CacheStatus
    timestamp: str


class SyncResult(BaseModel):
    status: str
    events_count: int
    synced_at: str
    backend: str
