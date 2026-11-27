import pytest
from src.models import KatrinaRawEvent
from src.normalizer import normalize_event
from src.canva_table import build_upcoming_events_table, build_single_event_table


@pytest.fixture
def sample_events():
    raw1 = KatrinaRawEvent(
        id="1",
        otsikko="Messu Keskuskirkossa",
        kuvaus="Sunnuntain juhlava messu.",
        alkuPvm="12.4.2026",
        alkuKlo="10:00",
        loppuPvm="12.4.2026",
        loppuKlo="11:30",
        tila2="Keskuskirkko",
        alue="Jumalanpalvelukset",
    )
    raw2 = KatrinaRawEvent(
        id="2",
        otsikko="Perhekerho",
        kuvaus="Aamukahvit ja leikkiä.",
        alkuPvm="14.4.2026",
        alkuKlo="09:30",
        tila2="Pääskypolku",
        alue="Perheet",
    )
    return [normalize_event(raw1), normalize_event(raw2)]


def test_build_upcoming_events_table(sample_events):
    table = build_upcoming_events_table(sample_events)
    col_names = [c.name for c in table.columns]
    assert "otsikko" in col_names
    assert "paiva" in col_names
    assert "klo" in col_names
    assert "aika_ja_paikka" in col_names
    assert "paikka" in col_names
    assert "kategoria" in col_names
    assert "pvm_aikaleima" in col_names

    assert len(table.rows) == 2
    row0_vals = [c.value for c in table.rows[0].values]
    assert "Messu Keskuskirkossa" in row0_vals
    assert "Keskuskirkko" in row0_vals


def test_build_single_event_table(sample_events):
    single_table = build_single_event_table(sample_events[0])
    col_names = [c.name for c in single_table.columns]
    assert "otsikko" in col_names
    assert "otsikko_iso" in col_names
    assert "kuvaus" in col_names
    assert "lyhyt_kuvaus" in col_names

    assert len(single_table.rows) == 1
    row_vals = [c.value for c in single_table.rows[0].values]
    assert "MESSU KESKUSKIRKOSSA" in row_vals
