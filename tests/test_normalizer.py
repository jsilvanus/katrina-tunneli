import pytest
from datetime import datetime
from src.normalizer import (
    parse_finnish_datetime,
    format_date_display,
    format_time_display,
    clean_html_text,
    resolve_venue,
    generate_slide_snippets,
    normalize_event,
)
from src.models import KatrinaRawEvent, KatrinaRoom


def test_parse_finnish_datetime():
    dt = parse_finnish_datetime("12.4.2026", "10:00")
    assert dt.year == 2026
    assert dt.month == 4
    assert dt.day == 12
    assert dt.hour == 10
    assert dt.minute == 0
    assert dt.tzinfo is not None

    # Test single-digit day & month
    dt2 = parse_finnish_datetime("1.5.2026", "09:30")
    assert dt2.day == 1
    assert dt2.month == 5
    assert dt2.hour == 9
    assert dt2.minute == 30


def test_format_displays():
    dt_start = parse_finnish_datetime("12.4.2026", "10:00")
    dt_end = parse_finnish_datetime("12.4.2026", "11:30")

    date_str = format_date_display(dt_start)
    assert date_str == "Su 12.4.2026"

    time_str = format_time_display(dt_start, dt_end)
    assert time_str == "klo 10:00–11:30"

    time_single = format_time_display(dt_start, None)
    assert time_single == "klo 10:00"


def test_clean_html_text():
    raw_html = "<p>Tervetuloa <b>kirkkoon</b>!<br/>Kahvitus seurakuntasalissa.&nbsp;&amp;&nbsp;iloa.</p>"
    clean = clean_html_text(raw_html)
    assert "<b>" not in clean
    assert "<p>" not in clean
    assert "<br/>" not in clean
    assert "&nbsp;" not in clean
    assert "&" in clean
    assert "Tervetuloa kirkkoon!\nKahvitus seurakuntasalissa. & iloa." in clean


def test_resolve_venue():
    raw_with_tila2 = KatrinaRawEvent(
        id="1",
        otsikko="Messu",
        alkuPvm="12.4.2026",
        tila2="Keskuskirkko",
        tilat=[
            KatrinaRoom(
                nimi="Keskuskirkko Kirkkosali",
                oikeaNimi="Keskuskirkko",
                lahiosoite="Hämeenkatu 5",
                postinumero="11100",
                toimipaikka="Riihimäki",
            )
        ],
    )
    name, addr = resolve_venue(raw_with_tila2)
    assert name == "Keskuskirkko"
    assert "Hämeenkatu 5" in addr

    # Test fallback to selected room
    raw_with_room = KatrinaRawEvent(
        id="2",
        otsikko="Kerho",
        alkuPvm="12.4.2026",
        tilat=[
            KatrinaRoom(
                nimi="Pääskypolku Kerhotila",
                oikeaNimi="Pääskypolun seurakuntakoti",
                lahiosoite="Pääskypolku 1",
                postinumero="11130",
                toimipaikka="Riihimäki",
                tilaValittu="1",
            )
        ],
    )
    name2, addr2 = resolve_venue(raw_with_room)
    assert name2 == "Pääskypolun seurakuntakoti"
    assert "Pääskypolku 1" in addr2


def test_normalize_event_and_snippets():
    raw = KatrinaRawEvent(
        id="101",
        otsikko="Kevätkonsertti",
        kuvaus="<p>Riihimäen kamarikuoro esiintyy. Solistina huippuvierailija.<br>Vapaa pääsy.</p>",
        linkki="https://www.riihimaenseurakunta.fi/konsertti-101",
        alue="Musiikki",
        alueet=["Musiikki", "Keskuskirkko"],
        alkuPvm="20.5.2026",
        alkuKlo="19:00",
        loppuPvm="20.5.2026",
        loppuKlo="20:30",
        tila2="Keskuskirkko",
    )
    detail = normalize_event(raw)
    assert detail.id == "101"
    assert detail.title == "Kevätkonsertti"
    assert "2026-05-20T19:00:00" in detail.start_time
    assert detail.date_display == "Ke 20.5.2026"
    assert detail.time_display == "klo 19:00–20:30"
    assert detail.venue == "Keskuskirkko"
    assert detail.category == "Musiikki"
    assert "Keskuskirkko" in detail.categories

    snippets = detail.slide_snippets
    assert snippets.headline == "Kevätkonsertti"
    assert "Ke 20.5.2026 klo 19:00–20:30 • Keskuskirkko" in snippets.time_and_venue
    assert "Riihimäen kamarikuoro esiintyy" in snippets.short_body
    assert "https://www.riihimaenseurakunta.fi/konsertti-101" in snippets.contact_line
    assert snippets.headline in snippets.full_slide_block
