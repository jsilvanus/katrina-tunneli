import re
import html
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional, Tuple, List
from bs4 import BeautifulSoup
from .models import (
    KatrinaRawEvent,
    EventDetail,
    EventSummary,
    SlideSnippets,
    RoomReservation,
)

HELSINKI_TZ = ZoneInfo("Europe/Helsinki")

WEEKDAYS_FI = {
    0: "Ma",
    1: "Ti",
    2: "Ke",
    3: "To",
    4: "Pe",
    5: "La",
    6: "Su",
}


def parse_finnish_datetime(date_str: str, time_str: Optional[str] = "00:00") -> datetime:
    """
    Parses Katrina's Finnish date format 'P.K.VVVV' (e.g. '12.4.2026' or '1.4.2026')
    and time 'tt:mm' into a timezone-aware datetime in Europe/Helsinki.
    """
    date_clean = (date_str or "").strip()
    parts = date_clean.split(".")
    if len(parts) != 3:
        raise ValueError(f"Invalid Finnish date format: {date_str}")

    day, month, year = int(parts[0]), int(parts[1]), int(parts[2])

    t_clean = (time_str or "").strip()
    if not t_clean:
        t_clean = "00:00"

    t_parts = t_clean.split(":")
    hour = int(t_parts[0]) if len(t_parts) > 0 else 0
    minute = int(t_parts[1]) if len(t_parts) > 1 else 0

    return datetime(year, month, day, hour, minute, 0, tzinfo=HELSINKI_TZ)


def format_date_display(dt: datetime) -> str:
    """Formats datetime as 'Su 12.4.2026'"""
    weekday = WEEKDAYS_FI.get(dt.weekday(), "")
    return f"{weekday} {dt.day}.{dt.month}.{dt.year}"


def format_time_display(start_dt: datetime, end_dt: Optional[datetime]) -> str:
    """Formats time as 'klo 10:00' or 'klo 10:00–11:30'"""
    start_str = f"{start_dt.hour:02d}:{start_dt.minute:02d}"
    if end_dt and (end_dt.hour != 0 or end_dt.minute != 0):
        end_str = f"{end_dt.hour:02d}:{end_dt.minute:02d}"
        return f"klo {start_str}–{end_str}"
    return f"klo {start_str}"


def clean_html_text(raw_html: Optional[str]) -> str:
    """
    Strips HTML tags, converts line breaks, resolves entities, and trims whitespace.
    """
    if not raw_html:
        return ""

    # Replace breaks with linefeeds before stripping
    text = re.sub(r"(?i)<br\s*/?>", "\n", raw_html)
    text = re.sub(r"(?i)</p>|</div>", "\n\n", text)

    # Use BeautifulSoup to strip remaining tags
    soup = BeautifulSoup(text, "html.parser")
    clean = soup.get_text()

    # Unescape HTML entities (&amp; -> &, &nbsp; -> ' ')
    clean = html.unescape(clean)
    clean = clean.replace("\xa0", " ")

    # Normalize double linebreaks and spaces
    clean = re.sub(r"[ \t]+", " ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean.strip()


def resolve_venue(raw: KatrinaRawEvent) -> Tuple[str, Optional[str]]:
    """
    Resolves the most user-friendly venue name and street address.
    """
    # 1. Check tila2
    if raw.tila2 and raw.tila2.strip():
        name = raw.tila2.strip()
        # Find matching address from tilat if available
        address = None
        for r in raw.tilat or []:
            if r.oikeaNimi == name or r.nimi == name:
                address = f"{r.lahiosoite}, {r.postinumero} {r.toimipaikka}".strip(" ,")
                break
        return name, address

    # 2. Check tilat with tilaValittu == '1'
    if raw.tilat:
        for r in raw.tilat:
            if str(r.tilaValittu) == "1":
                vname = r.oikeaNimi or r.nimi or "Seurakuntakoti"
                vaddr = f"{r.lahiosoite}, {r.postinumero} {r.toimipaikka}".strip(" ,") if r.lahiosoite else None
                return vname, vaddr

        # Fallback to first room in list
        first = raw.tilat[0]
        vname = first.oikeaNimi or first.nimi or "Riihimäen seurakunta"
        vaddr = f"{first.lahiosoite}, {first.postinumero} {first.toimipaikka}".strip(" ,") if first.lahiosoite else None
        return vname, vaddr

    return "Riihimäen seurakunta", None


def generate_slide_snippets(
    title: str,
    date_display: str,
    time_display: str,
    venue: str,
    clean_desc: str,
    link_url: Optional[str] = None,
) -> SlideSnippets:
    """
    Creates presentation-ready text snippets for 1-click insertion into Canva slides.
    """
    headline = title.strip()
    time_and_venue = f"{date_display} {time_display} • {venue}"

    # Generate short body (first 1-2 sentences or max 240 chars)
    sentences = re.split(r"(?<=[.!?])\s+", clean_desc)
    short_body = ""
    for s in sentences:
        if len(short_body) + len(s) < 220:
            short_body += (" " if short_body else "") + s
        else:
            break
    if not short_body:
        short_body = clean_desc[:200] + ("…" if len(clean_desc) > 200 else "")

    contact_line = f"Lisätiedot: {link_url}" if link_url else "riihimaenseurakunta.fi"

    full_slide_block = f"{headline}\n{time_and_venue}\n\n{clean_desc}\n\n{contact_line}"

    return SlideSnippets(
        headline=headline,
        time_and_venue=time_and_venue,
        short_body=short_body,
        contact_line=contact_line,
        full_slide_block=full_slide_block,
    )


def normalize_event(raw: KatrinaRawEvent) -> EventDetail:
    """
    Transforms a raw Katrina ERP event object into a modern normalized EventDetail.
    """
    start_dt = parse_finnish_datetime(raw.alkuPvm, raw.alkuKlo)
    end_dt = parse_finnish_datetime(raw.loppuPvm, raw.loppuKlo) if raw.loppuPvm else None

    date_display = format_date_display(start_dt)
    time_display = format_time_display(start_dt, end_dt)

    venue_name, venue_address = resolve_venue(raw)
    clean_desc = clean_html_text(raw.kuvaus)

    # Categories normalization
    cat_list: List[str] = []
    if isinstance(raw.alueet, list):
        cat_list = [c.strip() for c in raw.alueet if c and c.strip()]
    elif isinstance(raw.alueet, str) and raw.alueet.strip():
        cat_list = [raw.alueet.strip()]

    primary_category = raw.alue or (cat_list[0] if cat_list else "Yleinen")
    if primary_category not in cat_list:
        cat_list.insert(0, primary_category)

    snippets = generate_slide_snippets(
        title=raw.otsikko or "Tapahtuma",
        date_display=date_display,
        time_display=time_display,
        venue=venue_name,
        clean_desc=clean_desc,
        link_url=raw.linkki,
    )

    rooms_list: List[RoomReservation] = []
    for r in raw.tilat or []:
        rooms_list.append(
            RoomReservation(
                room_id=r.tilanId or "0",
                name=r.nimi or "",
                public_name=r.oikeaNimi or r.nimi or "",
                start_time=r.alkuKlo,
                end_time=r.loppuKlo,
                address=f"{r.lahiosoite}, {r.postinumero} {r.toimipaikka}".strip(" ,") if r.lahiosoite else None,
                is_primary=str(r.tilaValittu) == "1",
            )
        )

    return EventDetail(
        id=str(raw.id),
        series_id=str(raw.ryhmaid) if raw.ryhmaid else None,
        title=raw.otsikko or "Tapahtuma",
        start_time=start_dt.isoformat(),
        end_time=end_dt.isoformat() if end_dt else None,
        date_display=date_display,
        time_display=time_display,
        venue=venue_name,
        venue_address=venue_address,
        category=primary_category,
        categories=cat_list,
        link_url=raw.linkki,
        description_raw_html=raw.kuvaus,
        description_clean=clean_desc,
        slide_snippets=snippets,
        rooms=rooms_list,
        modified_at=raw.muutettu,
    )
