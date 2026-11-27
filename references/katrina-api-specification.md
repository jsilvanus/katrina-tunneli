# Katrina WWW-Moduuli — Rajapintaspesifikaatio (Katrina API Reference)

**Julkaisija:** M&V Software Oy  
**Järjestelmä:** Katrina Kirkko-ERP (Henkilö- ja tilavaraukset, toiminnanohjaus ja tapahtumahallinta)  
**Dokumentaation versio:** 2.0 (Pohjautuu viralliseen Katrina WWW-moduuli rajapintakuvaukseen 2016 sekä Riihimäen seurakunnan 2026 integraatiovaatimuksiin)  
**Käyttökohteet Riihimäen seurakunnassa:** `event-linker` (integraatiopalvelu), `canva-pieco-app` (Canva-laajennus), verkkosivusto, digitaalinen infonäyttöjärjestelmä.

---

## 1. Yleiskatsaus ja arkkitehtuuri

Katrina www-moduulin rajapinta on HTTP GET -pohjainen REST/RPC-rajapinta, jolla haetaan seurakunnan julkisia tapahtuma-, tila- ja henkilötietoja. Palvelin palauttaa dataa JSON- tai XML/RSS-muodossa.

### 1.1 Osoiterakenne (Base URL Format)

Rajapinnan kutsut muodostetaan seuraavalla URL-kaavalla:

```http
https://{palvelin}/data/{srktunnus}/{srknimi}/lehteen/{endpoint}
```

#### Parametrit:
| Parametri | Kuvaus | Esimerkki Riihimäellä |
| :--- | :--- | :--- |
| `{palvelin}` | M&V Softwaren Katrina-palvelimen isäntänimi | `www.katrina.fi` tai seurakuntakohtainen DNS |
| `{srktunnus}` | Seurakuntayhtymän tai seurakunnan järjestelmätunnus | `srk` |
| `{srknimi}` | Seurakunnan yksilöivä URL-nimi järjestelmässä | `riihimaki` |
| `{endpoint}` | Kutsuttava PHP-päätepiste (esim. `lehteen.php`) | `lehteen.php` |

**Täysi esimerkkiosoite:**
```http
https://www.katrina.fi/data/srk/riihimaki/lehteen/lehteen.php?tunnus=ABC123TOKEN&alku=20260401&loppu=20260430
```

---

## 2. Autentikointi ja tietoturva

- Autentikointi perustuu salaiseen avaimeen / API-tunnukseen (`tunnus`), joka välitetään jokaisen pyynnön query-parametrina:
  `?tunnus={token}`
- `tunnus` on seurakuntakohtainen alfanumeerinen merkkijono, jonka M&V Software konfiguroi asiakkaan tilille.
- **Tietoturvahuomio:** Koska `tunnus` välitetään URL-parametrina, sitä **ei koskaan saa vuotaa julkiseen internetiin, selaimeen tai Canva-käyttöliittymään**. `event-linker` toimii suojaavana välityspalvelimena (backend-to-backend proxy ja välimuisti).

---

## 3. Päätepisteet (API Endpoints)

Katrina www-moduuli tarjoaa viisi keskeistä päätepistettä:

1. `paaryhmat.php` — Seurakunnan pääryhmät (organisaatioyksiköt/työalat)
2. `lehteen.php` — Tapahtumat ja varaukset (pääasiallinen tapahtumarajapinta, JSON)
3. `rss.php` — Tapahtumien RSS 2.0 XML-syöte
4. `henkilot.php` — Työntekijä- ja yhteystietoluettelo
5. `vuosikalenteri.php` — Vuosikalenterin kohokohdat ja jaksot

---

### 3.1 Pääryhmät: `paaryhmat.php`

Palauttaa seurakunnassa määritellyt pääryhmät (kuten eri alueneuvostot, vastuualueet tai seurakuntayhtymän alaiset seurakunnat).

#### Kyselyparametrit:
| Parametri | Tyyppi | Pakollinen | Kuvaus |
| :--- | :--- | :--- | :--- |
| `tunnus` | string | Kyllä | Autentikointitunnus |

#### HTTP-pyyntö:
```http
GET https://www.katrina.fi/data/srk/riihimaki/lehteen/paaryhmat.php?tunnus={token} HTTP/1.1
Accept: application/json
```

#### Vastaus (JSON):
```json
[
  {
    "id": "1",
    "paaryhma": "Riihimäen seurakunta"
  },
  {
    "id": "2",
    "paaryhma": "Keskuskirkon alue"
  }
]
```

---

### 3.2 Tapahtumat: `lehteen.php`

Palauttaa tapahtumat ja kirkolliset ilmoitukset määritellyltä aikaväliltä. Tämä on `event-linker`-palvelun tärkein datalähde.

#### Kyselyparametrit:
| Parametri | Tyyppi | Pakollinen | Muoto / Rajoite | Kuvaus |
| :--- | :--- | :--- | :--- | :--- |
| `tunnus` | string | Kyllä | Alfanumeerinen | Autentikointiavain |
| `alku` | string | Ei | `YYYYMMDD` (esim. `20260401`) | Aikavälin alkupäivä |
| `loppu` | string | Ei | `YYYYMMDD` (esim. `20260430`) | Aikavälin loppupäivä |
| `paaryhma` | string/int | Ei | ID (esim. `1`) | Rajaus tiettyyn pääryhmään |
| `viimeksiMuutettu` | string | Ei | `YYYYMMDD` | Inkrementaalinen synkronointi: palauttaa vain tämän jälkeen muuttuneet tapahtumat |

#### HTTP-pyyntö:
```http
GET https://www.katrina.fi/data/srk/riihimaki/lehteen/lehteen.php?tunnus={token}&alku=20260401&loppu=20260414 HTTP/1.1
Accept: application/json
```

#### Vastauksen skeema ja kenttäkuvaukset:
Vastauksena on JSON-taulukko tapahtumaobjekteista:

```json
[
  {
    "id": "1166",
    "ryhmaid": "42",
    "otsikko": "Messu Keskuskirkossa",
    "kuvaus": "<p>Tervetuloa viettämään sunnuntain messua. Liturgina ja saarnaajana toimii Matti Meikäläinen, kanttorina Maija Musiikki. Kirkkokahvit seurakuntasalissa messun jälkeen.</p>",
    "linkki": "https://www.riihimaenseurakunta.fi/tapahtumat/messu-1166",
    "linkinNimi": "Lue lisää ja ilmoittaudu kyytiin",
    "alue": "Jumalanpalvelukset ja uskonelämä",
    "alueet": [
      "Jumalanpalvelukset",
      "Musiikki ja konsertit",
      "Keskuskirkko"
    ],
    "alkuPvm": "12.4.2026",
    "alkuVp": "Su",
    "alkuKlo": "10:00",
    "loppuPvm": "12.4.2026",
    "loppuVp": "Su",
    "loppuKlo": "11:30",
    "tilat": [
      {
        "tilanId": "101",
        "nimi": "Keskuskirkko Kirkkosali",
        "oikeaNimi": "Keskuskirkko",
        "alkuKlo": "09:00",
        "loppuKlo": "12:30",
        "lahiosoite": "Hämeenkatu 5",
        "postinumero": "11100",
        "toimipaikka": "Riihimäki",
        "puhelin": "019 7481",
        "tilaValittu": "1"
      },
      {
        "tilanId": "102",
        "nimi": "Keskuskirkko Seurakuntasali",
        "oikeaNimi": "Seurakuntasali",
        "alkuKlo": "11:00",
        "loppuKlo": "13:00",
        "lahiosoite": "Hämeenkatu 5",
        "postinumero": "11100",
        "toimipaikka": "Riihimäki",
        "puhelin": "019 7481",
        "tilaValittu": "0"
      }
    ],
    "tila2": "Keskuskirkko",
    "valittuTilaId": "101",
    "nakyvyysAlkaaPvm": "1.3.2026",
    "nakyvyysLoppuuPvm": "12.4.2026 12:00",
    "paaryhmanId": "1",
    "paaryhmanNimi": "Riihimäen seurakunta",
    "kieli": "fi",
    "varausId": "88521",
    "luotu": "2026-02-15 08:32:00",
    "muutettu": "2026-03-20 14:15:22"
  }
]
```

#### Yksityiskohtainen kenttäspesifikaatio:

| Kenttä | Katrina-tyyppi | Esimerkki | Huomioitavaa normalisoinnissa (`event-linker`) |
| :--- | :--- | :--- | :--- |
| `id` | string (num) | `"1166"` | Yksittäisen tapahtumakerran ID. |
| `ryhmaid` | string (num) | `"42"` | Tapahtumasarjan (toistuva tapahtuma) ryhmätunniste. Tyhjä jos ei sarjaa. |
| `otsikko` | string | `"Messu Keskuskirkossa"` | Tapahtuman julkinen nimi. Saattaa sisältää erikoismerkkejä tai ylimääräisiä välilyöntejä. |
| `kuvaus` | string (HTML) | `"<p>Tervetuloa...</p>"` | Saattaa sisältää HTML-tageja (`<p>`, `<br>`, `<b>`), entiteettejä (`&amp;`) tai pelkkää tekstiä. Vaatii puhdistuksen Canva-tekstielementeille. |
| `linkki` | string (URL) | `"https://..."` | Voi olla tyhjä merkkijono `""`. |
| `linkinNimi` | string | `"Lue lisää"` | Linkin tekstikuvaus. |
| `alue` | string | `"Lapset ja perheet"` | Ensisijainen toiminta-alue / kategoria. |
| `alueet` | array[string] | `["Lapset", "Kerhot"]` | Kaikki tapahtumalle valitut avainsanat/kategoriat. Jos vain yksi, vanha Katrina saattaa joskus palauttaa merkkijonona. |
| `alkuPvm` | string | `"12.4.2026"` | **Huomio:** Muoto `P.K.VVVV` (ei etunollia). Muunnettava ISO 8601 -muotoon `2026-04-12`. |
| `alkuVp` | string | `"Su"` | Viikonpäivän suomenkielinen lyhenne (`Ma`, `Ti`, `Ke`, `To`, `Pe`, `La`, `Su`). |
| `alkuKlo` | string | `"10:00"` | Kellonaika muodossa `tt:mm`. Yhdistetään `alkuPvm`:ään täydeksi ISO 8601 aikaleimaksi aikavyöhykkeellä `Europe/Helsinki`. |
| `loppuPvm` | string | `"12.4.2026"` | Päättymispäivämäärä `P.K.VVVV`. |
| `loppuVp` | string | `"Su"` | Viikonpäivälyhenne. |
| `loppuKlo` | string | `"11:30"` | Päättymiskellonaika. |
| `tilat` | array[object] | `[{...}]` | Lista tilavarauksista kyseiseen tapahtumaan liittyen. |
| `tilat[].tilanId` | string | `"101"` | Tilan tekninen ID. |
| `tilat[].nimi` | string | `"Keskuskirkko Kirkkosali"` | Sisäinen tilanimi. |
| `tilat[].oikeaNimi`| string | `"Keskuskirkko"` | Julkinen tilanimi (esim. lehteen ja esityksiin tarkoitettu). |
| `tilat[].alkuKlo` | string | `"09:00"` | Tilan varauksen aloitusaika (usein aiempi kuin tilaisuuden alkuaika!). |
| `tilat[].loppuKlo`| string | `"12:30"` | Tilan varauksen päättymisaika. |
| `tilat[].lahiosoite`| string | `"Hämeenkatu 5"` | Tilan katuosoite. |
| `tilat[].postinumero`| string | `"11100"` | Postinumero. |
| `tilat[].toimipaikka`| string | `"Riihimäki"` | Postitoimipaikka. |
| `tilat[].puhelin` | string | `"019 7481"` | Yhteyspuhelinnumero. |
| `tilat[].tilaValittu`| string ("1"/"0") | `"1"` | Onko tämä tila merkitty tapahtuman pääpaikaksi. |
| `tila2` | string | `"Keskuskirkko"` | Julkinen oletuspaikkamerkkijono esityksiin ja lehti-ilmoituksiin. |
| `valittuTilaId` | string | `"101"` | Ensisijaisesti valitun tilan ID. |
| `nakyvyysAlkaaPvm`| string | `"1.3.2026"` | Julkaisun alkamisaika verkkosivuilla/lehdissä. |
| `nakyvyysLoppuuPvm`| string | `"12.4.2026 12:00"` | Julkaisun päättymisaika. |
| `paaryhmanId` | string | `"1"` | Pääryhmän ID. |
| `paaryhmanNimi` | string | `"Riihimäen seurakunta"`| Pääryhmän nimi. |
| `kieli` | string | `"fi"` | Kieli (`fi`, `sv`, `en`). |
| `varausId` | string | `"88521"` | Katrinan sisäinen varauskanta-ID. |
| `luotu` | string | `"2026-02-15 08:32:00"`| Luontiaikaleima. |
| `muutettu` | string | `"2026-03-20 14:15:22"`| Viimeisimmän muokkauksen aikaleima. |

---

### 3.3 RSS-syöte: `rss.php`

Palauttaa tapahtumat standardina RSS 2.0 XML -muotona.

#### Kyselyparametrit:
Samat kuin `lehteen.php`:ssä (`tunnus`, `alku`, `loppu`, `paaryhma`).

#### Esimerkkisyöte (XML):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Riihimäen seurakunta - Tapahtumat</title>
    <link>https://www.riihimaenseurakunta.fi</link>
    <description>Riihimäen seurakunnan tapahtumakalenteri</description>
    <language>fi-fi</language>
    <item>
      <title>Messu Keskuskirkossa</title>
      <link>https://www.riihimaenseurakunta.fi/tapahtumat/messu-1166</link>
      <description>&lt;p&gt;Tervetuloa viettämään sunnuntain messua...&lt;/p&gt;</description>
      <pubDate>Sun, 12 Apr 2026 10:00:00 +0300</pubDate>
      <guid isPermaLink="false">katrina-event-1166</guid>
      <category>Jumalanpalvelukset</category>
    </item>
  </channel>
</rss>
```

---

### 3.4 Henkilöstö: `henkilot.php`

Palauttaa seurakunnan työntekijät ja yhteystiedot työaloittain.

#### Kyselyparametrit:
| Parametri | Tyyppi | Pakollinen | Kuvaus |
| :--- | :--- | :--- | :--- |
| `tunnus` | string | Kyllä | Autentikointitunnus |
| `paaryhma` | string/int | Ei | Rajaus pääryhmään |

#### Vastaus (JSON):
```json
[
  {
    "id": "501",
    "etunimi": "Matti",
    "sukunimi": "Meikäläinen",
    "titteli": "Kappalainen",
    "sahkoposti": "matti.meikalainen@evl.fi",
    "puhelin": "+358 50 123 4567",
    "tyoala": "Papit ja hengellinen työ",
    "toimipaikka": "Keskuskirkko",
    "kuvaUrl": "https://www.katrina.fi/data/srk/riihimaki/kuvat/501.jpg"
  }
]
```

---

### 3.5 Vuosikalenteri: `vuosikalenteri.php`

Palauttaa seurakunnan vuosikalenterin kohokohdat, leirijaksot ja kirkkovuoden suurtapahtumat.

#### Kyselyparametrit:
| Parametri | Tyyppi | Pakollinen | Kuvaus |
| :--- | :--- | :--- | :--- |
| `tunnus` | string | Kyllä | Autentikointitunnus |
| `vuosi` | string | Ei | Vuosiluku `YYYY` (esim. `2026`) |

#### Vastaus (JSON):
```json
[
  {
    "id": "vk-2026-01",
    "nimi": "Pääsiäisjakso 2026",
    "alkuPvm": "2.4.2026",
    "loppuPvm": "6.4.2026",
    "kuvaus": "Kiirastorstaista toiseen pääsiäispäivään"
  }
]
```

---

## 4. Katrina API:n tunnetut haasteet ja normalisointitarpeet

`event-linker`-palvelun on käsiteltävä seuraavat Katrinan ominaispiirteet luotettavasti:

1. **Epästandardi päivämäärämuoto (`P.K.VVVV`):**
   - Päivät ja kuukaudet eivät aina sisällä etunollia (esim. `1.4.2026` tai `13.12.2026`).
   - Pyyntöparametrit puolestaan vaativat muodon `YYYYMMDD` (`20260401`).
   - Aikavyöhyke ei ilmene Katrinan merkkijonosta -> Käytetään aina `Europe/Helsinki` (talviaika UTC+2, kesäaika UTC+3).
2. **HTML-sisältö `kuvaus`-kentässä:**
   - Canva-diat ja näytöt tarvitsevat siistiä raakatekstiä ilman `<p>`, `<span>`, `&nbsp;` tai `<br>` -tageja.
   - Puhdistuksessa HTML-koodit puretaan, kappalejaot siistitään kahdella rivinvaihdolla (`\n\n`) ja katkaistaan tarvittaessa maksimipituuteen.
3. **Array vs. String -tyyppivaihtelut:**
   - Jos tapahtumalla on vain yksi kategoria `alueet`-kentässä, vanhempi PHP-sarjallistus saattaa palauttaa sen merkkijonona eikä taulukkona. Parserin on pakotettava tulos aina `string[]`-taulukoksi.
4. **Tilan nimen valinta:**
   - `tila2` on usein lyhyt ja käyttäjäystävällinen ("Keskuskirkko"), kun taas `tilat[].nimi` saattaa olla tekninen kiinteistönhallintanimi ("KK Kirkkosali 101").
   - `event-linker` normalisoi `venue`:
     1. `tila2` jos olemassa
     2. `tilat`-listasta valitun tilan (`tilaValittu == "1"`) kenttä `oikeaNimi`
     3. Ensimmäisen tilan `nimi`
5. **Vikasietoisuus ja suorituskyky:**
   - Katrina-palvelin voi olla hidas tai tilapäisesti saavuttamattomissa huoltokatkojen aikana.
   - `event-linker` käyttää monitasoista välimuistia (Redis / In-Memory TTL 10 min) ja palauttaa edellisen onnistuneen tilannekuvan (stale-if-error), jos Katrina ei vastaa.
