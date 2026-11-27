import os
import logging
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
import httpx

from .models import KatrinaRawEvent, KatrinaRoom

logger = logging.getLogger("event-linker.katrina")

KATRINA_BASE_URL = os.getenv("KATRINA_BASE_URL", "https://www.katrina.fi/data/srk/riihimaki/lehteen")
KATRINA_API_TOKEN = os.getenv("KATRINA_API_TOKEN", "")
MOCK_MODE = os.getenv("KATRINA_MOCK_MODE", "auto")  # 'auto', 'always', 'never'


class KatrinaClient:
    def __init__(self, base_url: str = KATRINA_BASE_URL, token: str = KATRINA_API_TOKEN):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._last_successful_sync: Optional[datetime] = None
        self._last_error: Optional[str] = None
        self._is_online = False

    @property
    def is_configured(self) -> bool:
        return bool(self.token and self.token != "mock")

    async def fetch_events(
        self,
        start_date: Optional[str] = None,  # YYYYMMDD
        end_date: Optional[str] = None,    # YYYYMMDD
        paaryhma: Optional[str] = None,
    ) -> List[KatrinaRawEvent]:
        """
        Fetches events from Katrina's lehteen.php endpoint.
        Falls back to mock parish events if token is not configured or in auto-mock mode.
        """
        if (MOCK_MODE == "always") or (MOCK_MODE == "auto" and not self.is_configured):
            logger.info("Using simulated Katrina parish event feed (mock mode)")
            self._is_online = True
            self._last_successful_sync = datetime.now()
            return self._generate_mock_events()

        params = {"tunnus": self.token}
        if start_date:
            params["alku"] = start_date
        if end_date:
            params["loppu"] = end_date
        if paaryhma:
            params["paaryhma"] = paaryhma

        url = f"{self.base_url}/lehteen.php"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(url, params=params)
                res.raise_for_status()
                data = res.json()

                if not isinstance(data, list):
                    logger.warning("Katrina returned non-list response: %s", type(data))
                    return []

                raw_events = [KatrinaRawEvent.model_validate(item) for item in data]
                self._is_online = True
                self._last_successful_sync = datetime.now()
                self._last_error = None
                return raw_events

        except Exception as exc:
            self._is_online = False
            self._last_error = str(exc)
            logger.error("Error communicating with Katrina ERP: %s", exc)
            if MOCK_MODE == "auto":
                logger.warning("Falling back to simulated events due to Katrina error")
                return self._generate_mock_events()
            raise

    async def fetch_main_groups(self) -> List[Dict[str, str]]:
        """Fetches main groups from paaryhmat.php"""
        if not self.is_configured:
            return [
                {"id": "1", "paaryhma": "Riihimäen seurakunta"},
                {"id": "2", "paaryhma": "Keskuskirkko"},
                {"id": "3", "paaryhma": "Pääskypolku"},
            ]

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.get(f"{self.base_url}/paaryhmat.php", params={"tunnus": self.token})
                res.raise_for_status()
                return res.json()
        except Exception as exc:
            logger.error("Error fetching main groups: %s", exc)
            return [{"id": "1", "paaryhma": "Riihimäen seurakunta"}]

    def get_health(self) -> Dict[str, Any]:
        return {
            "reachable": self._is_online,
            "last_successful_sync": self._last_successful_sync.isoformat() if self._last_successful_sync else None,
            "last_error": self._last_error,
            "mock_mode": not self.is_configured or MOCK_MODE == "always",
        }

    def _generate_mock_events(self) -> List[KatrinaRawEvent]:
        """Generates realistic upcoming events for Riihimäen seurakunta."""
        now = datetime.now()
        
        # Calculate upcoming Sunday
        days_ahead = 6 - now.weekday()
        if days_ahead <= 0:
            days_ahead += 7
        next_sunday = now + timedelta(days=days_ahead)
        sun_str = f"{next_sunday.day}.{next_sunday.month}.{next_sunday.year}"
        wed_dt = next_sunday - timedelta(days=4)
        wed_str = f"{wed_dt.day}.{wed_dt.month}.{wed_dt.year}"
        fri_dt = next_sunday - timedelta(days=2)
        fri_str = f"{fri_dt.day}.{fri_dt.month}.{fri_dt.year}"

        return [
            KatrinaRawEvent(
                id="1166",
                ryhmaid="10",
                otsikko="Messu Keskuskirkossa",
                kuvaus="<p>Tervetuloa viettämään sunnuntain messua Riihimäen Keskuskirkkoon. Liturgina ja saarnaajana toimii Matti Meikäläinen, kanttorina Maija Musiikki. Messun jälkeen kirkkokahvit seurakuntasalissa.</p>",
                linkki="https://www.riihimaenseurakunta.fi/tapahtumat/messu-1166",
                linkinNimi="Ilmoittaudu kyyditykseen",
                alue="Jumalanpalvelukset",
                alueet=["Jumalanpalvelukset", "Musiikki ja konsertit", "Keskuskirkko"],
                alkuPvm=sun_str,
                alkuVp="Su",
                alkuKlo="10:00",
                loppuPvm=sun_str,
                loppuVp="Su",
                loppuKlo="11:30",
                tila2="Keskuskirkko",
                valittuTilaId="101",
                tilat=[
                    KatrinaRoom(
                        tilanId="101",
                        nimi="Keskuskirkko Kirkkosali",
                        oikeaNimi="Keskuskirkko",
                        alkuKlo="09:00",
                        loppuKlo="12:30",
                        lahiosoite="Hämeenkatu 5",
                        postinumero="11100",
                        toimipaikka="Riihimäki",
                        puhelin="019 7481",
                        tilaValittu="1",
                    )
                ],
                paaryhmanId="1",
                paaryhmanNimi="Riihimäen seurakunta",
                muutettu="2026-04-01 10:00:00",
            ),
            KatrinaRawEvent(
                id="1167",
                otsikko="Perhekerho ja vauvakahvila",
                kuvaus="<p>Lapsiperheiden avoin kohtaamispaikka. Tarjolla leikkiä, juttuseuraa ja pientä välipalaa. Vapaa pääsy ilman ennakkoilmoittautumista!</p>",
                linkki="https://www.riihimaenseurakunta.fi/perheet",
                alue="Lapset ja perheet",
                alueet=["Lapset ja perheet", "Pääskypolku"],
                alkuPvm=wed_str,
                alkuVp="Ke",
                alkuKlo="09:30",
                loppuPvm=wed_str,
                loppuVp="Ke",
                loppuKlo="11:30",
                tila2="Pääskypolun seurakuntakoti",
                valittuTilaId="201",
                tilat=[
                    KatrinaRoom(
                        tilanId="201",
                        nimi="Pääskypolku Kerhotila",
                        oikeaNimi="Pääskypolun seurakuntakoti",
                        alkuKlo="09:00",
                        loppuKlo="12:00",
                        lahiosoite="Pääskypolku 1",
                        postinumero="11130",
                        toimipaikka="Riihimäki",
                        puhelin="019 748 200",
                        tilaValittu="1",
                    )
                ],
                paaryhmanId="1",
                paaryhmanNimi="Riihimäen seurakunta",
                muutettu="2026-04-02 08:30:00",
            ),
            KatrinaRawEvent(
                id="1168",
                otsikko="Urkukonsertti: Kevään valoa",
                kuvaus="<p>Urkutaiteilija Maija Musiikki tulkitsee J.S. Bachin ja ranskalaisten romantikkojen urkumusiikkia Keskuskirkon upeilla uruilla. Vapaa pääsy, ohjelma 10 € Yhteisvastuukeräyksen hyväksi.</p>",
                linkki="https://www.riihimaenseurakunta.fi/konsertit/kevaan-valoa",
                alue="Musiikki ja konsertit",
                alueet=["Musiikki ja konsertit", "Keskuskirkko"],
                alkuPvm=fri_dt.strftime("%d.%m.%Y"),
                alkuVp="Pe",
                alkuKlo="19:00",
                loppuPvm=fri_dt.strftime("%d.%m.%Y"),
                loppuVp="Pe",
                loppuKlo="20:15",
                tila2="Keskuskirkko",
                valittuTilaId="101",
                tilat=[
                    KatrinaRoom(
                        tilanId="101",
                        nimi="Keskuskirkko Kirkkosali",
                        oikeaNimi="Keskuskirkko",
                        alkuKlo="17:30",
                        loppuKlo="21:00",
                        lahiosoite="Hämeenkatu 5",
                        postinumero="11100",
                        toimipaikka="Riihimäki",
                        puhelin="019 7481",
                        tilaValittu="1",
                    )
                ],
                paaryhmanId="1",
                paaryhmanNimi="Riihimäen seurakunta",
                muutettu="2026-04-03 12:00:00",
            ),
            KatrinaRawEvent(
                id="1169",
                otsikko="Nuorten ilta",
                kuvaus="<p>Pelailua, hengailua, iltahartaus ja pizzaa rippikouluikäisille ja sitä vanhemmille nuorille. Tule sellaisena kuin olet!</p>",
                linkki="https://www.riihimaenseurakunta.fi/nuoret",
                alue="Nuoret ja rippikoulu",
                alueet=["Nuoret ja rippikoulu", "Keskuskirkko"],
                alkuPvm=fri_dt.strftime("%d.%m.%Y"),
                alkuVp="Pe",
                alkuKlo="18:00",
                loppuPvm=fri_dt.strftime("%d.%m.%Y"),
                loppuVp="Pe",
                loppuKlo="21:00",
                tila2="Keskuskirkon nuortentila",
                valittuTilaId="103",
                tilat=[
                    KatrinaRoom(
                        tilanId="103",
                        nimi="Keskuskirkko Nuortentila",
                        oikeaNimi="Keskuskirkon nuortentila",
                        alkuKlo="17:30",
                        loppuKlo="21:30",
                        lahiosoite="Hämeenkatu 5",
                        postinumero="11100",
                        toimipaikka="Riihimäki",
                        puhelin="019 7481",
                        tilaValittu="1",
                    )
                ],
                paaryhmanId="1",
                paaryhmanNimi="Riihimäen seurakunta",
                muutettu="2026-04-03 14:00:00",
            ),
        ]
