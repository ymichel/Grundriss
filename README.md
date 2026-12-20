# Grundriss

Grundriss ist ein Grundstücks-Steckbrief auf Basis offener Geodaten der deutschen Bundesländer. Er lädt
amtliche Flurstücke (ALKIS), Bodenrichtwerte (BORIS), Adressen, 3D-Gebäude (LoD2) und Bebauungspläne in eine
eigene PostGIS-Datenbank, hält ihre Historie fest und zeigt alles auf einer Karte. Ein Klick auf ein Flurstück
öffnet den Steckbrief mit Fläche, Lage, Bodenrichtwert, rechnerischem Bodenwert, Gebäuden und Planungsrecht.

Alles läuft lokal: Die Daten werden direkt von den Diensten der Länder geladen und bleiben auf deinem Rechner.

> **Hinweis zu den Daten:** Dieses Repository enthält nur Code. Die Geodaten gehören den jeweiligen Landesämtern
> und Kommunen und haben eigene Lizenzen (z. B. Datenlizenz Deutschland, CC BY 4.0). Grundriss lädt sie erst
> auf deinem Rechner. Für ihre Nutzung, insbesondere eine Weitergabe oder gewerbliche Nutzung, gelten die
> Bedingungen der Quelle; die Quellenangaben speichert Grundriss je Importlauf. Siehe [Datenquellen](#datenquellen).

## Schnellstart mit Docker

Voraussetzung: Docker mit Compose (Docker Desktop auf dem Mac oder unter Windows, Docker Engine unter Linux,
Container Station auf einem NAS). Die Images gibt es für ARM (arm64) und Intel/AMD (amd64).

```bash
mkdir grundriss && cd grundriss
curl -fsSLO https://raw.githubusercontent.com/ymichel/Grundriss/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/ymichel/Grundriss/main/.env.example -o .env   # optional
docker compose up -d
```

Danach ist Grundriss unter http://127.0.0.1:8380 erreichbar. Unter http://127.0.0.1:8380/daten wählst du die
Bundesländer und startest das Laden. Ein großes Land braucht je nach Datenart einige Stunden und viel Platz
(alle Länder zusammen mehrere hundert GB).

### Was beim ersten Start passiert

Neben der `docker-compose.yml` entstehen zwei Ordner:

| Ordner | Inhalt |
|---|---|
| `config/` | `grundriss.env` mit allen Einstellungen und Kommentaren, `secrets.env` mit einem zufällig erzeugten Datenbank-Passwort (nur für den Besitzer lesbar), Sicherungen unter `backups/`. Klein, gehört ins Backup. |
| `data/` | Datenbank (`postgres/`), Rohdaten der Länder (`raw/`) und Protokolle (`logs/`). Groß. |

Der Container `init` prüft bei jedem Start, ob `config/` schon eingerichtet ist. Bei einer Neuinstallation legt er
die Dateien mit Standardwerten an, sonst nutzt er die vorhandenen und ergänzt nur Einstellungen, die eine neue
Version mitbringt. Eigene Änderungen werden nie überschrieben.

### Einstellungen

- **`.env`** neben der `docker-compose.yml` (Vorlage `.env.example`): Version der Images, Benutzer (`PUID`, `PGID`), Adresse und Port
  (Standard `127.0.0.1:8380`) und der Pfad der Daten (Standard `./data`, z. B. auf ein anderes Laufwerk umbiegen).
- **`config/grundriss.env`**: alles andere, z. B. wer Daten laden und löschen darf (`GRUNDRISS_AKTIONEN`),
  Zeitzone und Speicher der Datenbank. Nach einer Änderung `docker compose up -d`.

### Erreichbarkeit und Sicherheit

- Datenbank und App laufen **ohne root** und ohne Sonderrechte, mit dem Benutzer aus `PUID` und `PGID` in der `.env`
  (Standard 1000:1000). Ihm gehören auch `config/` und `data/`. Trage unter Linux und auf einem NAS deinen eigenen
  Benutzer ein (`id -u`, `id -g`), dann kannst du die Dateien auch direkt lesen. Nur der Container `init` läuft bei
  jedem Start kurz als root, setzt den Besitzer der beiden Ordner und beendet sich. Nach einer Änderung der Werte:
  `docker compose down && docker compose up -d`.
- Die Weboberfläche lauscht im Container auf allen Adressen, ist also auch über die Container-IP erreichbar.
  Auf dem Host wird der Port standardmäßig nur auf `127.0.0.1` freigegeben.
- Die Datenbank hat keinen Port nach außen und ist nur für den App-Container erreichbar.
- Es gibt **keine Anmeldung**. Wer die Seite fürs Heimnetz öffnet (`GRUNDRISS_BIND=0.0.0.0`), macht sie für alle
  im Netz sichtbar. Laden, Aktualisieren und Entfernen bleiben mit `GRUNDRISS_AKTIONEN=lokal` trotzdem dem
  Rechner vorbehalten, auf dem Docker läuft.
- Auf dem Mac erreicht man die Container-IP wegen Docker Desktop nicht direkt, dort nur über `127.0.0.1`.
- Die Ordner `config/` und `data/` nicht in einen Cloud-synchronisierten Ordner legen (Dropbox, OneDrive o. Ä.):
  Die Datenbank verträgt keine Synchronisation, und Docker kann beim Einbinden solcher Ordner hängen.

### Updates

```bash
docker compose pull && docker compose up -d
```

Beim Start einer neuen Version sichert Grundriss zuerst `config/` nach `config/backups/` und wendet dann die
Datenbank-Migrationen automatisch an. Ob es eine neuere Version gibt, zeigt die Kopfzeile oben rechts und die Seite
`/daten` an (Abfrage bei GitHub alle 6 Stunden, abschaltbar mit `GRUNDRISS_UPDATE_PRUEFEN=aus`). Eine bestimmte Version hältst du mit `GRUNDRISS_VERSION=1.0.0` in der `.env` fest.

**Einmalig beim Wechsel auf Version 1.1.0:** Ab dieser Version laufen die Container ohne root. Dafür brauchst du die neue
`docker-compose.yml`, und die Datenbank muss einmal ganz angehalten werden, weil ihre Dateien den Besitzer wechseln:

```bash
docker compose down
curl -fsSLO https://raw.githubusercontent.com/ymichel/Grundriss/main/docker-compose.yml   # eigene Änderungen vorher sichern
docker compose pull && docker compose up -d
```

Läuft die Datenbank dabei noch, bricht `init` mit einem Hinweis ab und ändert nichts. Mit der alten `docker-compose.yml`
läuft Version 1.1.0 weiter wie bisher als root.

**Einmaliger Umbau nach Version 0.1.2:** Flurstücke, Gebäude und Adressen werden beim ersten Start nach Bundesland
aufgeteilt und dafür einmal umkopiert. Das braucht vorübergehend etwa so viel freien Platz wie die größte dieser
Tabellen samt Indizes und dauert je nach Datenmenge Minuten bis über eine Stunde; so lange ist die Seite nicht
erreichbar. Vorher eine Sicherung von `data/` anlegen und den Container während des Umbaus nicht stoppen. Wird er
doch unterbrochen, bleiben die Daten unverändert, und der Umbau beginnt beim nächsten Start neu.

### Befehle im Container

```bash
docker compose exec app grundriss --help                  # alle Befehle des Importers
docker compose exec app grundriss flurstuecke --land BE   # ein Land von Hand laden
docker compose exec app grundriss pruefen --land BE       # Kennzahlen eines Landes
docker compose logs -f app                                # Protokoll der Weboberfläche
```

## Aufbau

| Ordner | Inhalt |
|---|---|
| `importer/` | Python-Importer je Quelle und Land |
| `web/` | Next.js mit MapLibre: Karte, Steckbrief, Datenübersicht, davor ein kleiner Proxy (`proxy.mjs`) |
| `db/migrations/` | Schema als nummerierte SQL-Dateien, angewendet beim Start |
| `docker/` | Startskript, Standard-Einstellungen und Konfiguration des Kachelservers Martin |
| `Dockerfile` | ein Image mit Weboberfläche, Kachelserver und Importer; die Datenbank ist PostGIS 17 / 3.6 |

## Entwicklung

Lokal bauen statt fertige Images zu laden; dabei sind Datenbank (5432) und Kachelserver (3100) zusätzlich auf
`127.0.0.1` erreichbar:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Importer und Weboberfläche lassen sich dann direkt auf dem Rechner starten. Sie lesen das Datenbank-Passwort aus
`config/secrets.env`. Voraussetzungen: [uv](https://docs.astral.sh/uv/), Node.js 24, `make`.

```bash
make migrate                  # Schema anlegen
make flurstuecke-be           # Berliner Flurstücke laden (~404.000, etwa 2 Minuten)
make brw-be                   # Bodenrichtwerte Berlin, alle Stichtage
make adressen-be              # Adressen für die Suche
make web                      # Weboberfläche mit Hot Reload: http://127.0.0.1:3000
make test                     # Tests (legen eine eigene Datenbank grundriss_test an)
```

Rohdaten landen dabei unter `~/grundriss-data` (änderbar mit `GRUNDRISS_DATA_DIR`).

## Datenquellen

Jeder Importlauf speichert seine Quellenangabe in `meta.import_lauf.quellenangabe`. Die wichtigsten Quellen:

| Land | Flurstücke | Bodenrichtwerte | Lizenz (Auswahl) |
|---|---|---|---|
| Berlin | Geoportal Berlin (WFS) | Geoportal Berlin (WFS je Jahrgang) | dl-de/zero-2.0 |
| Brandenburg | LGB, Shape-Pakete je Kreis | LGB BORIS (WFS) | dl-de/by-2.0, Quellenangabe Pflicht |
| Hessen | HVBG | BORIS Hessen | frei nach § 18 HVGG bzw. § 17 BauGB-AV |
| Nordrhein-Westfalen | Geobasis NRW | BORIS-NRW (Shapefile je Jahrgang) | dl-de/zero-2.0 |
| Niedersachsen | LGLN | BORIS.NI | CC BY 4.0 bzw. dl-de/by-2.0 |
| Bremen | Landesamt GeoInformation Bremen | BORIS Bremen (WFS) | CC BY 4.0 |
| Hamburg | LGV Hamburg | LGV Hamburg (WFS) | dl-de/by-2.0 |
| Mecklenburg-Vorpommern | LAiV | LAiV (WFS) | CC BY 4.0 |
| Sachsen-Anhalt | LVermGeo ST | LVermGeo ST (CSV je Stichtag) | dl-de/by-2.0 |
| Thüringen | TLBG | TLBG (WFS) | Bodenrichtwerte und Gebäude CC BY 4.0 |
| Schleswig-Holstein | LVermGeo SH (WFS, Abruf je Gemeinde) | – | CC BY 4.0 |
| Saarland | LVGL (WFS) | – | dl-de/by-2.0 |
| Baden-Württemberg | LGL (Shape-Pakete je Gemarkung) | – | dl-de/by-2.0 |
| Sachsen | GeoSN (WFS) | nur Leipzig und Chemnitz | dl-de/by-2.0 |
| Rheinland-Pfalz | LVermGeo (WFS) | nur live als Karte | dl-de/by-2.0 |

Grundkarte: basemap.de (© GeoBasis-DE / BKG, CC BY 4.0). Luftbilder: live aus den Kartendiensten der Landesvermessungen, Quellen auf der Seite „Daten“. Landesgrenzen: BKG VG250 (dl-de/by-2.0).
Bayern stellt Flurstücke und Bodenrichtwerte nur kostenpflichtig bereit. Ladbar sind dort die 3D-Gebäude (LDBV, CC BY 4.0, rund 153 GB Download,
gespeichert rund 10 GB) und die Bebauungspläne von München (dl-de/by-2.0), Memmingen (CC BY 4.0) und den Landkreisen Regensburg (CC0),
Amberg-Sulzbach und Cham (beide CC BY 4.0). Dazu kommen live als Karte die Flurstücksgrenzen (Parzellarkarte) und die Pläne aus dem DiPlanPortal.
Statt des Steckbriefs zeigt ein Klick in Bayern die Pläne und Gebäude an dieser Stelle.
In Baden-Württemberg kommen rund 32.000 Bebauungspläne aus dem Raumordnungskataster (dl-de/by-2.0), ohne GRZ und ohne Planurkunde; für den
Regierungsbezirk Stuttgart gibt es dort keine. Die Stadt Stuttgart liefert ihre rund 3.300 Pläne selbst (CC BY 4.0), mit Bild der Planzeichnung.
Nordrhein-Westfalen (rund 73.000 Pläne, dl-de/by-2.0) und Thüringen (rund 6.400, CC BY 4.0) haben landesweite Dienste mit den Plänen der Kommunen,
die sie dem Land melden, mit Link zur Planurkunde, ohne GRZ.
In Rheinland-Pfalz kommen rund 14.400 Bebauungspläne von etwa 1.150 Gemeinden aus dem Geoportal des Landes (Planumringe dl-de/by-2.0, mit Link
zur Planurkunde, ohne GRZ); einige große Städte wie Mainz, Trier und Ludwigshafen melden dort keine. Pläne, deren Kommune nur eine nicht
kommerzielle Nutzung erlaubt, sind gekennzeichnet.
In Sachsen kommen Bebauungspläne aus Dresden, Chemnitz und Zwickau (alle dl-de/by-2.0, ohne GRZ). Für die übrigen Kommunen zeigt Grundriss live die Karte
der Landesdirektion (RAPIS), mit Link zur Auskunft im Steckbrief.
In Niedersachsen kommen rund 15.500 Bebauungspläne und Satzungen aus den Landkreisen Nienburg/Weser, Osterholz, Rotenburg (Wümme) und Stade sowie
aus rund 45 weiteren Städten und Gemeinden (dl-de/zero-2.0, dl-de/by-2.0 oder CC BY 4.0, Rotenburg ohne Nutzungsbedingungen), meist mit Link zur Planurkunde, ohne GRZ.
In Schleswig-Holstein ergänzen Norderstedt (dl-de/by-2.0) und Elmshorn (CC BY 4.0) mit zusammen rund 600 Plänen den Dienst des Landes.
In den übrigen Ländern ohne landesweiten Dienst kommen Bebauungspläne aus kommunalen Diensten; einige davon erlauben nur eine nicht kommerzielle Nutzung,
Grundriss markiert solche Pläne im Steckbrief.
Für die Stadt Bremen und Schleswig-Holstein liefern XPlanung-Dienste bei einem Teil der Pläne die GRZ je Baugebiet; sie erscheint dann von selbst im Steckbrief.
Im Saarland hat nur ein Teil der Gemeinden einen Dienst, ohne GRZ und ohne Datum des Inkrafttretens.

## Importer Adressen

```bash
grundriss adressen --land BE|BB|BW|…
```

- Berlin: WFS `adressen_berlin` des Geoportals (dl-de/zero-2.0), rund 403.000 Hausnummern mit Punkt.
- Brandenburg: Es gibt keinen offenen Adressdienst mit Hausnummern. Die Adressen kommen deshalb aus der Lagebezeichnung der Gebäude (`GebauedeBauwerk.lagebeztxt`) in den ALKIS-Paketen, Punkt ist der Gebäudemittelpunkt (rund 773.000). Dazu kommen Lagebezeichnungen von Flurstücken ohne Gebäude (rund 51.000, in der Suche nachrangig).
- Baden-Württemberg: amtliche Hauskoordinaten des LGL (dl-de/by-2.0), rund 3,4 Mio. Adressen.
- Alle anderen Länder: aus den Lagebezeichnungen der Flurstücke.
- Jeder Lauf ersetzt die Adressen eines Landes komplett, ohne Historie.
- Suche: `adresse.suchen(begriff, anzahl)` mit Trigramm-Index, Schreibweisen wie „Str.“, „ß“ und Satzzeichen werden angeglichen.

## Importer ALKIS-Flurstücke

```bash
grundriss flurstuecke --land BE|BB [--limit N] [--kreise ff,brb] [--nur-download] [--rohdaten ORDNER] [--erzwingen]
```

### Brandenburg

- Quelle: AdV-ALKIS-Shape des LGB, je Landkreis eine ZIP-Datei unter `https://data.geobasis-bb.de/geobasis/daten/alkis/Vektordaten/shape/`. Lizenz dl-de/by-2.0: **Quellenangabe „GeoBasis-DE/LGB“ ist Pflicht** (steht je Lauf in `meta.import_lauf.quellenangabe` und wird im Steckbrief angezeigt).
- Der Rohdaten-Ordner heißt nach dem Datenstand der Pakete (HTTP Last-Modified), und dieser Datenstand ist auch der Stichtag. Ein Abruf ohne neue Daten lädt nichts nach.
- Die ZIPs werden komplett behalten, sie enthalten auch Gebäude und Nutzung für spätere Importer.
- Zusätzlich zu Berlin: `lage` (Lagebezeichnung) und `nutzung_text` (tatsächliche Nutzung als `Art;m²|…`). `nutzung_text` ist in der Quelle nach 254 Zeichen abgeschnitten (Shape-Grenze); für genaue Werte später die Ebene `NutzungFlurstueck` importieren.
- `--kreise ff,brb` lädt nur einzelne Kreise in einen eigenen Ordner, zum Testen.

### Berlin

- Quelle: WFS `https://gdi.berlin.de/services/wfs/alkis_flurstuecke`, Lizenz dl-de/zero-2.0, EPSG:25833.
- Download seitenweise (10.000 je Seite, sortiert nach `uuid`) als `seite_NNNNN.geojson.gz`. Ein abgebrochener Download setzt beim nächsten Aufruf fort.
- `--rohdaten` importiert einen schon geladenen Ordner erneut, ohne Download.
- `--limit` lädt nur einen Ausschnitt in einen eigenen Ordner `…_test-N`. Der Abgleich bricht dann ab, weil sonst alle übrigen Flurstücke als entfallen gelten würden (mit `--erzwingen` trotzdem).
- Der Abgleich bricht auch ab, wenn die Quelle weniger als 90 % der aktuellen Objekte liefert, oder wenn der Stichtag vor dem letzten Import liegt.

### Historie

Tabelle `alkis.flurstueck`, eine Zeile je Version, Schlüssel ist der ALKIS-Objektidentifikator (`objekt_id`).

- `gueltig_von` / `gueltig_bis` (ohne Umlaut, damit SQL ohne Anführungszeichen auskommt). `gueltig_bis IS NULL` heißt aktuell.
- Stichtag ist der Tag des Abrufs, weil der WFS keinen eigenen Datenstand mitliefert.
- `hash` = sha256 über alle Attribute und die auf mm gerundete, normalisierte Geometrie (`alkis.flurstueck_hash`). Eine neue Version entsteht nur, wenn sich der Hash ändert.
- Ein Objekt, das in der Quelle fehlt, bekommt `gueltig_bis` und keine neue Version. Teilungen zeigen sich so als ein entfallenes und mehrere neue Objekte mit gleichem Stamm (Gemarkung, Flur, Zähler).
- `alkis.flurstueck_aktuell` (View) zeigt den aktuellen Stand, `alkis.flurstueck_am(datum)` den Stand zu einem Stichtag.
- Jeder Lauf steht mit Zahlen (neu, geändert, entfallen, unverändert) in `meta.import_lauf`.

## Importer Bodenrichtwerte (BORIS)

```bash
grundriss bodenrichtwerte --land BE|BB|HB|HE|HH|MV|NI|NW|SN|ST|TH [--jahre 2025,2026] [--nur-download] [--rohdaten ORDNER]
```

| | Berlin | Brandenburg |
|---|---|---|
| Quelle | WFS je Jahrgang `https://gdi.berlin.de/services/wfs/brw<JAHR>` (GeoJSON) | WFS `https://isk.geobasis-bb.de/ows/boris_wfs`, nur GML; Attribute (`BR_Bodenrichtwert`) und Flächen (`BR_BodenrichtwertFlaeche`) getrennt |
| Stichtage | 01.01.2002 bis 01.01.2026 (25) | 01.01.2010 bis 01.01.2026 (17; der Jahrgang 2021 hat Stichtag 31.12.2020) |
| Lizenz | dl-de/zero-2.0 | dl-de/by-2.0, Quellenangabe Pflicht |

| Weitere Länder | Quelle | Stichtage | Lizenz |
|---|---|---|---|
| Hessen, Niedersachsen | WFS im AdV-Modell | HE ab 2020 alle zwei Jahre, NI aktueller Stichtag | frei nach § 17 Abs. 4 BauGB-AV; dl-de/by-2.0 |
| Bremen | WFS im AdV-Modell beim LGLN, gefiltert auf das Land Bremen | aktueller Stichtag | CC BY 4.0 |
| Hamburg | WFS mit allen Jahrgängen, je Zone ein Wert je Gebäudeart | ab 2022 jährlich | dl-de/by-2.0 |
| Mecklenburg-Vorpommern | WFS, je Nutzungsart eine Ebene, ohne Zonennummern | aktueller Stichtag | CC BY 4.0 |
| Nordrhein-Westfalen | ZIP mit Shapefile je Jahrgang (je 150 bis 220 MB) | ab 2011 jährlich | dl-de/zero-2.0 |
| Sachsen | nur Leipzig (WFS) und Chemnitz (ArcGIS-Dienst), je Jahrgang eine Ebene | ab 2020, Jahrgänge beider Städte | dl-de/by-2.0 |
| Sachsen-Anhalt | ZIP mit CSV je Stichtag | ab 2016 alle zwei Jahre | dl-de/by-2.0 |
| Thüringen | WFS mit allen Stichtagen | ab 2008 alle zwei Jahre | CC BY 4.0 |

Hamburg, Nordrhein-Westfalen, Sachsen, Sachsen-Anhalt und Thüringen laden ohne `--jahre` nur den neuesten Stichtag.
Rheinland-Pfalz gibt die Werte nur als Karte frei (dl-de/by-2.0). Sie erscheint live mit den Bodenrichtwertzonen, der Steckbrief verlinkt die Auskunft zur Stelle.

- Tabelle `boris.brw_zone`: eine Zeile je Zone und Stichtag, mit typisierten Spalten (BRW, Entwicklungszustand B/R/E/LF/SF, Nutzung im Klartext, GFZ, …) und allen Originalattributen in `attribute`. Spannen aus Brandenburg (z. B. Fläche 900–1500 m²) stehen als Mittelwert in den Spalten.
- Historie wie bei den Flurstücken, abgeglichen je Stichtag: `gueltig_von` ist der Abruftag. Wird ein alter Jahrgang nachträglich korrigiert, entsteht eine neue Version.
- Der Brandenburger WFS kann nicht sortieren. Beim Laden wird geprüft, dass jede Fläche genau einmal angekommen ist.
- Views: `boris.brw_zone_aktuell`, `boris.brw_zone_neuester_stichtag`, `boris.letzter_stichtag`.

### Bodenrichtwert und Bodenwert je Flurstück

```sql
SELECT * FROM boris.bodenwert_flurstueck(<version_id>);  -- Stichtag, Fläche, gewichteter BRW, Bodenwert, Abdeckung
SELECT * FROM boris.zonen_flurstueck(<version_id>);      -- alle berührten Zonen mit wirksamer Fläche
```

Zonen des neuesten Stichtags überlagern sich oft (Berlin 2026: 1.038 km² Zonen auf 845 km² Fläche; dieselbe Fläche hat z. B. einen Wohn-BRW je GFZ-Stufe, darunter liegen Acker- oder Waldzonen). Damit jeder Quadratmeter genau einmal zählt, bekommt jeder Teil des Flurstücks die Zone mit dem höchsten Vorrang:

1. Entwicklungszustand: B > R > E > SF > LF
2. Nutzung: Wohnen > gemischt > Gewerbe > Sonderbau > Gemeinbedarf > Sonstiges
3. **niedrigerer BRW** (vorsichtiger Ansatz, bis die tatsächliche GFZ aus LoD2 oder B-Plan bekannt ist)

Danach wird nach Fläche gewichtet. Bodenwert = amtliche Fläche × gewichteter BRW, ohne GFZ- oder Tiefenumrechnung. Splitter unter 1 m² werden ignoriert.


## Datenbestand und Pipelines in der Oberfläche

Unter http://127.0.0.1:8380/daten stehen alle 16 Länder mit ihrem lokalen Stand. Dort lassen sich die Pipelines auch auslösen:

Die Knöpfe stehen im Landesfeld und gelten immer für alle Datenarten, die es für das Land gibt:

- **Laden** gibt es bei Ländern ohne Daten, für die eine Pipeline existiert.
- **Aktualisieren** prüft zuerst online, ob es neuere Daten gibt, und zeigt dann eine Liste der Datenarten. Vorausgewählt ist, was neuer ist oder fehlt; was „aktuell“ ist, bleibt aus. Ist keine Änderung erkennbar oder der Stand online nicht prüfbar, wird nur vorausgewählt, was vor mehr als 30 Tagen importiert wurde. Die Auswahl lässt sich vor dem Start ändern. Änderungen werden als neue Version gespeichert, die Historie bleibt. Scheitert eine Datenart, laufen die übrigen weiter (nur die Adressen brauchen die Flurstücke).
- **Entfernen** löscht alle Daten des Landes samt Historie und Rohdateien und gibt den Plattenplatz frei (Flurstücke, Gebäude und Adressen sind je Land partitioniert und werden nur geleert; die kleinen Tabellen schreibt `VACUUM FULL` neu). Eingetragene GRZ-Werte (`bplan.festsetzung`) bleiben.
- Unter „Mehr“ steht **Löschen und neu laden (auch Historie)**: entfernt das Land samt Rohdateien und Historie und lädt es danach neu, nur nach Importfehlern oder Strukturänderungen nötig.
- Jede Aktion fragt vorher nach.
- Der Tab **Quellen** nennt Quellenvermerk und Lizenz je Land und Datenart.
- Jede Aktion kommt als Auftrag in eine Warteschlange, auch mehrere Länder nacheinander. Der Tab **Aufträge** zeigt je Land den Auftrag mit seinen einzelnen Schritten; aktive Aufträge sind aufgeklappt (je Datenart Download und Import).
  - Es läuft höchstens ein Download und daneben höchstens ein Import oder Entfernen. Scheitert ein Schritt, entfallen nur die Schritte, die ihn brauchen; mit „Neu starten“ geht es dort weiter.
  - Downloads lassen sich pausieren und auch an einem anderen Tag fortsetzen. Importe lassen sich nur abbrechen, dann bleibt der bisherige Datenstand. Ein laufendes Entfernen wird immer zu Ende geführt.
  - Die Warteschlange steht in der Datenbank (`meta.auftrag`) und wird vom Hintergrundprozess `grundriss arbeiter` abgearbeitet, den die Oberfläche bei Bedarf startet. Nach einem Neustart läuft sie weiter.
- Wer die Aktionen auslösen darf, regelt `GRUNDRISS_AKTIONEN` in `config/grundriss.env` (Standard: nur der Rechner, auf dem Docker läuft). Die Logs liegen unter `data/logs/<land>_<art>.log`.

## Lizenz

Der Code steht unter der [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0). Wer Grundriss verändert und
anderen als Webdienst anbietet, muss den geänderten Quellcode ebenfalls unter der AGPL-3.0 bereitstellen.
Für die geladenen Geodaten gelten die Lizenzen ihrer Quellen.
