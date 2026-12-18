# db

PostGIS-Schema als nummerierte SQL-Dateien in `migrations/`. Der Importer wendet sie in Reihenfolge an
und merkt sich angewendete Dateien in `public.schema_migration`. Eine angewendete Datei nicht mehr ändern,
sondern eine neue anlegen.

| Schema | Inhalt |
|---|---|
| `meta` | `import_lauf`: ein Eintrag je Importlauf mit Zahlen |
| `alkis` | `flurstueck` (Historie), View `flurstueck_aktuell`, Funktionen `flurstueck_am(datum)`, `flurstueck_hash(...)` |
| `boris` | `brw_zone` (Historie je Stichtag), Views, Codelisten, `zonen_flurstueck(id)`, `bodenwert_flurstueck(id)` |
| `staging` | Zwischentabellen der Importer (UNLOGGED) |

Koordinaten durchgehend ETRS89 / UTM 33N (EPSG:25833).
