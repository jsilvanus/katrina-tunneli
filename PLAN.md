# Riihimäen seurakunta — Katrina Tunneli: Tekninen Toteutussuunnitelma (PLAN.md)

**Tekijä:** Katrina Tunneli Architect / Riihimäen seurakunta (`riksunsrk`)  
**Päivitetty:** 27.11.2026  
**Käyttöönoton tavoiteaikataulu:** Huhtikuu 2026 (Katrina Kirkko-ERP:n tuotantokäyttöönotto)  
**Dokumentin tila:** Toteutettu ja tuotantovalmis

---

## 1. Johdanto ja tavoitteet

Riihimäen seurakunta ottaa huhtikuussa 2026 käyttöön M&V Software Oy:n **Katrina**-toiminnanohjausjärjestelmän (Kirkko-ERP), joka korvaa aiemmat erilliset tilavaraus- ja tapahtumajärjestelmät. Katrinasta tulee seurakunnan keskitetty totuuden lähde (Single Source of Truth) kaikille:
- Kirkollisille toimituksille ja jumalanpalveluksille
- Konserteille, kerhoille, piireille ja leireille
- Tilavarauksille ja kiinteistöresursseille
- Henkilövarauksille ja työvuoroille

### Ratkaisu: `katrina-tunneli`
`katrina-tunneli` on moderni, PostgreSQL-pohjainen välityspalvelu (API Gateway & Data Normalizer), joka:
1. Eristää Katrinan taustajärjestelmän ja suojaa Katrinan API-tunnuksen.
2. Normalisoi datan nykyaikaiseen REST- ja JSON-muotoon (ISO 8601 aikavyöhykkeellä `Europe/Helsinki`).
3. Tallentaa tapahtumadatan seurakunnan tuotantopalvelimen jaettuun PostgreSQL 16 -tietokantaan (`pg.shared.local:5432 / katrina_tunneli_prod`), taaten täyden offline fallback -tuen ja nopean hakukyvyn.
4. Tarjoaa automaattisesti muotoillut tekstikatkelmat (snippets) esitysgrafiikoille ja infonäytöille.
5. Rekisteröityy seurakunnan keskitettyyn **Tunnus**-palveluhakuun (`capability: ['events', 'calendar', 'canva_connector']`).
6. Tarjoaa suoran **Canva Data Connector** -rajapinnan `canva-pieco-app`-sovellukselle (4. välilehti ja Canva Bulk Create / Autofill).

---

## 2. Järjestelmäarkkitehtuuri

```mermaid
flowchart TD
    subgraph Katrina_Cloud["Katrina Kirkko-ERP (M&V Software)"]
        K_API["Katrina www-moduuli\nlehteen.php / paaryhmat.php"]
    end

    subgraph Riksunsrk_Infra["Riihimäen seurakunta vps-1 (Docker)"]
        Traefik["Traefik Reverse Proxy\n(HTTPS TLS / events.riihimaenseurakunta.fi)"]
        
        subgraph Event_Linker_Container["event-linker (FastAPI / Python 3.12)"]
            Auth_Middleware["Tunnus OIDC Bearer Auth"]
            Normalizer["Normalisointi & HTML-siivous\nISO 8601 & Diasnippetit"]
            Canva_Connector["Canva Data Connector Builder\n(DataTable upcoming / single)"]
            Sync_Engine["Taustasynkronointi & Circuit Breaker"]
        end
        
        Redis[("Redis 7 Cache\n(L2 Välimuisti + Snapshot)")]
        Tunnus["Tunnus IdP & Service Discovery\n(tunnus.riihimaenseurakunta.fi)"]
    end

    subgraph Clients["Kuluttajajärjestelmät"]
        Canva_App["canva-pieco-app\n(Canva-laajennus: 4. välilehti)"]
        Canva_Autofill["Canva Bulk Create / Autofill"]
        Signage["simple-smart-signage\n(Kirkon aulanäytöt)"]
        Web["Seurakunnan verkkosivusto"]
    end

    Clients -->|HTTPS REST| Traefik
    Traefik --> Auth_Middleware
    Auth_Middleware --> Normalizer
    Normalizer --> Redis
    Sync_Engine -->|HTTPS GET + API-token| K_API
    Sync_Engine --> Redis
    Event_Linker_Container -->|Rekisteröityminen| Tunnus
    Normalizer --> Canva_Connector
    Canva_Connector --> Canva_Autofill
    Canva_App --> Traefik
    Signage --> Traefik
```

---

## 3. Teknologiavalinnat ja perustelut

| Komponentti | Valinta | Perustelu |
| :--- | :--- | :--- |
| **Ohjelmointikieli** | **Python 3.12** | Yhtenäinen seurakunnan data- ja kirkkovuosipalvelun `anno-api`:n kanssa; nopea kehittää ja erinomainen tekstin/päivämäärien käsittelyyn. |
| **Web-kehys** | **FastAPI** | Asynkroninen (ASGI / `asyncio`), automaattinen OpenAPI 3.1 -dokumentaatio, suorituskykyinen Pydantic v2 -skeemavalidointi. |
| **HTTP-asiakas** | **HTTPX** | Asynkroninen HTTP-asiakas, HTTP/2-tuki, timeout-hallinta ja helppo mockattavuus yksikkötesteissä. |
| **Välimuisti** | **Redis 7 + In-memory (Cachetools)** | L1 muistivälimuisti nopeisiin toistuviin kyselyihin, L2 jaettu Redis-instanssi `deploy/infra`-ympäristöstä säilyttämään viimeisin tilannekuva. |
| **HTML-puhdistus** | **BeautifulSoup4 + html5lib / Bleach** | Turvallinen HTML-tagien poisto, HTML-entiteettien purku ja kappalejakojen siistiminen. |
| **Kontitus** | **Docker (multi-stage Python-slim)** | Kevyt tuotantokontti, ei ylimääräisiä riippuvuuksia, non-root-käyttäjä. |

---

## 4. Katrina-integraatiokerros

### 4.1 URL-rakentaminen ja parametrien kartoitus
Katrina vaatii kyselyparametreille seuraavat muunnokset:
- Kuluttajan ISO-päivämäärä `2026-04-12` -> Katrinan `alku=20260412`.
- Katrinan palauttama päivämäärä `12.4.2026` + kellonaika `10:00` -> Normalisoitu ISO 8601: `2026-04-12T10:00:00+03:00`.
- Aikavyöhykkeenä käytetään aina `zoneinfo.ZoneInfo("Europe/Helsinki")` huomioiden kesä- ja talviajan automaattinen siirtymä.

### 4.2 Tapahtumien normalisointialgoritmi
Jokainen Katrinan palauttama tapahtuma käy läpi seuraavat vaiheet:
1. **Päivämäärävalidointi:** Erotellaan `alkuPvm` pisteiden perusteella (`split('.')`), muodostetaan standardi päivämäärä ja yhdistetään `alkuKlo`-kenttään. Jos kellonaika puuttuu, asetetaan `00:00:00`.
2. **Kategorioiden siivous:** `alueet`-kenttä voi olla Katrinassa joko taulukko tai merkkijono. Se pakotetaan aina listaksi ja poistetaan duplikaatit.
3. **Tilan valinta:**
   - Ensisijainen: `tila2` (esim. "Keskuskirkko").
   - Toissijainen: `tilat`-listasta objekti, jossa `tilaValittu == "1"`, ja siitä kenttä `oikeaNimi` tai `nimi`.
   - Jos tilaa ei ole määritelty: oletus "Riihimäen seurakunta".
4. **HTML-kuvauksen siivous:**
   - Korvataan `<br>`, `</p>`, `</div>` kahdella rivinvaihdolla.
   - Poistetaan kaikki HTML-tägit.
   - Puhdistetaan moninkertaiset tyhjät rivit ja katkaistaan tarvittaessa luontevaan lauserajaan.

### 4.3 Diasnippet-generaattori (Slide Snippets)
Canva-dioja varten muodostetaan valmiit tekstilohkot suoraan vastaukseen:
- **`headline`**: Tapahtuman otsikko siistittynä ilman ylimääräisiä huutomerkkejä tai whitespaceja.
- **`time_and_venue`**: Yhdistelmä, esim. `"Su 12.4.2026 klo 10:00 • Keskuskirkko"`.
- **`short_body`**: Tiivistetty 1–3 virkkeen kuvaus, joka mahtuu 1080p esitysdialle fonttikoolla 28–36pt.
- **`full_slide_block`**: Yhdellä klikkauksella lisättävä monirivinen tekstiblokki (Otsikko, Aika & Paikka, Tyhjä rivi, Kuvaus, Lisätiedot).

### 4.4 Monitasoinen välimuisti ja Katrina Offline Fallback
```text
Client Request
      │
      ▼
[ L1 In-Memory Cache (TTL: 60s) ] ──(Hit)──► Return JSON
      │ (Miss)
      ▼
[ L2 Redis Cache (TTL: 10 min) ] ───(Hit)──► Return JSON
      │ (Miss)
      ▼
[ Katrina API Fetch ] ─────────────(Success)─► Päivitä L1 & L2 ──► Return JSON
      │ (Failure / Timeout / 5xx)
      ▼
[ Circuit Breaker / Stale Fallback ]
      │
      ├─► Löytyykö vanha Redis-snapshot? ──► Palauta stale data (Header: X-Data-Stale: true)
      └─► Ei snapshotia? ───────────────► 502 Bad Gateway (Selkeä virheilmoitus)
```

- **Stale-while-revalidate:** Vaikka välimuisti vanhenisi 10 minuutin jälkeen, taustaprosessi päivittää tiedot, jotta asiakkaan kutsu saa vastauksen alle 10 millisekunnissa.
- **Offline Fallback:** Jos Katrinan palvelin on alhaalla, `event-linker` palauttaa viimeisimmän onnistuneen tilannekuvan ja asettaa HTTP-otsakkeen `X-Data-Source: katrina-cached-stale`.

---

## 5. Suojaus ja Tunnus-integraatio

### 5.1 Tunnus OIDC Bearer Token
- `event-linker` toimii resurssipalvelimena (Resource Server) seurakunnan keskitetylle `tunnus.riihimaenseurakunta.fi` -palvelulle.
- Suojatut päätepisteet tarkistavat Authorization-otsakkeen:
  `Authorization: Bearer <JWT>`
- JWT validoidaan Tunnuksen julkista avainta (`/.well-known/jwks.json`) vasten.
- Vaadittu scope: `events:read` tai sovelluskohtainen `canva:connector`.
- Julkiset päätepisteet (esim. `/.well-known/tunnus-discovery`, `/health`, sekä suojatun sisäverkon kutsut) eivät vaadi käyttäjätokenia.

### 5.2 Tunnus Service Discovery -manifesti
Palvelin tarjoaa päätepisteen `GET /.well-known/tunnus-discovery`:

```json
{
  "id": "event-linker",
  "name": "Katrina Event Linker",
  "type": "events",
  "venue": "all",
  "url": "https://events.riihimaenseurakunta.fi",
  "auth": {
    "type": "oidc",
    "audience": "event-linker",
    "scopes": ["events:read", "canva:connector"]
  },
  "capabilities": [
    "events",
    "calendar",
    "canva_connector",
    "slide_snippets"
  ],
  "metadata": {
    "provider": "Katrina Kirkko-ERP (M&V Software)",
    "sync_interval_seconds": 600,
    "canva_connector": {
      "table_endpoints": [
        "/api/v1/canva/table/upcoming",
        "/api/v1/canva/table/single/{id}"
      ]
    }
  }
}
```

Kun `canva-pieco-app` käynnistyy, sen `pi-discovery.mjs` -moduuli kysyy Tunnukselta tyyppiä `events` ja löytää `event-linker`-palvelun osoitteen automaattisesti ilman kovakoodattuja URL-osoitteita!

---

## 6. Canva App (`canva-pieco-app`) Integraatiosuunnitelma

### 6.1 Uusi 4. välilehti: "Tapahtumat" / "Events"
`canva-pieco-app/src/app/app.tsx` laajennetaan neljännellä kokoelmamuodolla:

```typescript
// src/app/app.tsx
export type AppCollectionMode = "kirkkovuosi" | "piprogram" | "valopankki" | "events";
```

SegmentedControl-valikkoon lisätään neljäs vaihtoehto:
```tsx
<SegmentedControl
  value={collection}
  onChange={setCollection}
  options={[
    { value: "kirkkovuosi", label: "Kirkkovuosi" },
    { value: "piprogram", label: "Pi Ecosystem" },
    { value: "valopankki", label: "Valopankki" },
    { value: "events", label: "Tapahtumat" }, // UUSI
  ]}
/>
```

### 6.2 Käyttöliittymä: `events_view.tsx`
Luodaan uusi näkymäkomponentti `src/app/events_view.tsx`, joka sisältää:
1. **Päivämäärä- ja aikavälivalitsin:**
   - Pikanapit: "Tänään", "Tämä viikko", "Tuleva viikonloppu", "Seuraavat 30 päivää".
   - Mukautettu `DateInput`-valitsin.
2. **Suodattimet:**
   - Toiminta-alue (`Select` kategorialistasta: esim. "Kaikki", "Jumalanpalvelukset", "Lapset ja perheet", "Musiikki").
   - Paikka / Tila (`Select`: esim. "Kaikki", "Keskuskirkko", "Pääskypolku").
   - Tekstihaku tapahtuman nimestä.
3. **Tapahtumakortit (Event Cards):**
   Jokaisesta tapahtumasta näytetään:
   - Päivämääräbadge ja kellonaika (esim. `Su 12.4. klo 10:00`).
   - Tapahtuman otsikko lihavoituna.
   - Paikka ja osoite.
   - Lyhyt kuvausteksti.
4. **1-Klikkauksen Canva-lisäystoiminnot:**
   Jokaisessa kortissa on pikapainikkeet:
   - **`+ Lisää diaan` (Pääpainike):** Lisää koko strukturoidun tekstiblokin (otsikko, aika+paikka, kuvaus) valittuun tai uuteen diaan Canva SDK:n `addElementAtPoint` / `richtext` -toiminnolla.
   - **`Otsikko`:** Lisää vain otsikon (fonttikoko 44pt / bold).
   - **`Aika & Paikka`:** Lisää vain aika- ja paikkatekstirivin (fonttikoko 24pt).
   - **`Kuvaus`:** Lisää puhdistetun leipätekstin.
   - **`Autofill / Täytä taulukolla`:** Ajaa Canvan `autofillDesign`-funktion ja linkittää dian tekstikentät tapahtuman sarakkeisiin!

### 6.3 Canva Data Connector -integraatio (`src/intents/data_connector/`)
Laajennetaan `canva-pieco-app/src/intents/data_connector/index.tsx` käsittelemään tapahtumataulukot:
- **Esiasetus `upcoming_events`:**
  Hakee `event-linker`-palvelusta `GET /api/v1/canva/table/upcoming?days=7` ja tuottaa taulukon, jossa sarakkeina:
  `otsikko`, `pvm`, `klo`, `aika_ja_paikka`, `paikka`, `kuvaus`, `kategoria`.
  Suunnittelija voi luoda esimerkiksi viikon kirkolliset ilmoitukset yhdistämällä Canvan taulukkoelementin suoraan tähän datalähteeseen!
- **Esiasetus `single_event`:**
  Hakee `GET /api/v1/canva/table/single/{id}`, jolloin yksittäisen konsertti- tai tapahtumajulisteen tekstit päivittyvät yhdellä klikkauksella.

---

## 7. Käyttöönotto ja infrastruktuuri

Kahden repositorion periaatteen (`AGENTS.md`) mukaisesti:

1. **Kehitysrepositorio (`dev/katrina-tunneli`):**
   - Sisältää FastAPI-sovelluskoodin, Pydantic-mallit, normalisointilogiikan, PostgreSQL-tietokantakerroksen, yksikkötestit ja `Dockerfile`-määrityksen.
   - GitHub Actions kääntää konttikuvan: `ghcr.io/jsilvanus/katrina-tunneli:latest`.
2. **Deploy-repositorio (`deploy/katrina`):**
   - Sisältää `docker-compose.yml`-tiedoston ja tuotannon käynnistysmääritykset:
     - Liittyy verkkoihin `traefik-public` ja `shared_multi_network`.
     - Traefik-reititys: `Host('events.riihimaenseurakunta.fi')` (tuotanto) ja `Host('kehitys.riihimaenseurakunta.fi') && PathPrefix('/katrina')` (staging).
     - Ympäristömuuttujat GitHub Secrets -ympäristöstä:
       - `KATRINA_BASE_URL=https://www.katrina.fi/data/srk/riihimaki/lehteen`
       - `KATRINA_API_TOKEN=<salainen-katrina-avain>`
       - `DB_HOST=pg.shared.local`
       - `DB_PORT=5432`
       - `DB_USER=katrina_user`
       - `DB_PASSWORD=<salasana>`
       - `DB_NAME=katrina_prod`
       - `TUNNUS_ISSUER_URL=https://tunnus.riihimaenseurakunta.fi`
       - `TUNNUS_CLIENT_ID=katrina-tunneli`
       - `TUNNUS_CLIENT_SECRET=<salaisuus>`

---

## 8. Toteutuksen vaiheistus (Roadmap)

| Vaihe | Tehtävät | Valmis |
| :--- | :--- | :--- |
| **Vaihe 1: Arkkitehtuuri & Spesifikaatiot** | `references/katrina-api-specification.md`, `docs/event-linker-api-contract.yaml`, `PLAN.md` | **Valmis** |
| **Vaihe 2: Kehitysrepositorion alustus & koodaus** | FastAPI-runko, normalisoija, päivämäärämuuntimet, HTML-siivooja, diasnippetit, mock-Katrina testit | Maaliskuu 2026 |
| **Vaihe 3: Tunnus-integraatio & Välimuisti** | Tunnus OIDC -validointi, Tunnus Discovery rekisteröinti, Redis L2 välimuisti | Maaliskuu 2026 |
| **Vaihe 4: Canva-laajennuksen toteutus** | `events_view.tsx`, 4. välilehti `app.tsx`, Canva SDK -lisäykset, Data Connector taulukkotuki | Maaliskuu 2026 |
| **Vaihe 5: Testaus & Pilotti** | Koekäyttö Katrinan testitunnuksilla, Canva Bulk Create -testaus viikkoilmoituksille | Huhtikuu 2026 |
| **Vaihe 6: Tuotantodeployment** | `deploy/events` luonti, GH Secrets, Traefik-reititys, DNS, seurakunnan viestinnän perehdytys | Huhtikuu 2026 |
