# importer

Python-Importer je Quelle und Land. Aufruf und Historie: siehe `../README.md`.

| Datei | Inhalt |
|---|---|
| `src/grundriss_importer/cli.py` | Kommandozeile `grundriss` (`migrate`, `flurstuecke`) |
| `src/grundriss_importer/config.py` | liest Umgebungsvariablen (für die Entwicklung auch `../.env`) |
| `src/grundriss_importer/db.py` | Verbindung und Migrationen aus `../db/migrations` |
| `src/grundriss_importer/wfs.py` | seitenweiser WFS-Download als Rohdaten |
| `src/grundriss_importer/lgb_shape.py` | Download und Lesen der Shape-Pakete des LGB Brandenburg |
| `src/grundriss_importer/boris.py` | Bodenrichtwerte: Download, GML-Lesen, Abgleich je Stichtag |
| `src/grundriss_importer/alkis_flurstuecke.py` | Flurstücke: Staging, Abgleich, Historie |
| `tests/` | Tests gegen eine eigene Datenbank `grundriss_test` |

Ein neues Land braucht in `alkis_flurstuecke.py` einen Download- und Lesepfad sowie einen Eintrag in `SPALTEN` und `QUELLENANGABE`.
