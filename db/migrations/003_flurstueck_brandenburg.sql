-- Erweiterungen für Brandenburg (AdV-ALKIS-Shape des LGB).
-- Brandenburg liefert zusätzlich Lagebezeichnung und tatsächliche Nutzung, Berlin (WFS) nicht.

ALTER TABLE alkis.flurstueck
    ADD COLUMN lage          text,   -- Lagebezeichnung, z. B. Straßenname
    ADD COLUMN nutzung_text  text;   -- tatsächliche Nutzung "Art;m²|Art;m²" (in der Quelle nach 254 Zeichen abgeschnitten)

-- Quellenangabe je Land (Pflicht für Brandenburg, dl-de/by-2.0)
ALTER TABLE meta.import_lauf ADD COLUMN quellenangabe text;

CREATE OR REPLACE VIEW alkis.flurstueck_aktuell AS
SELECT version_id, land, objekt_id, kennzeichen, gemarkung_nr, gemarkung, flur,
       zaehler, nenner, gemeinde_nr, gemeinde, amtliche_flaeche, entstehung,
       alkis_beginn, gueltig_von, geom, lage, nutzung_text
FROM alkis.flurstueck
WHERE gueltig_bis IS NULL;

-- Hash um lage und nutzung_text erweitert. Diese beiden gehen ohne coalesce ein:
-- concat_ws überspringt NULL, daher bleiben die Hashes der Berliner Flurstücke
-- (beide Felder NULL) exakt gleich und ein erneuter Import erzeugt keine Versionen.
DROP FUNCTION alkis.flurstueck_hash(text, text, text, text, text, text, text, text, numeric, date, text, date, geometry);

CREATE FUNCTION alkis.flurstueck_hash(
    kennzeichen text, gemarkung_nr text, gemarkung text, flur text, zaehler text, nenner text,
    gemeinde_nr text, gemeinde text, amtliche_flaeche numeric, entstehung date,
    zustaendige_stelle text, alkis_beginn date, lage text, nutzung_text text, geom geometry
) RETURNS bytea
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT sha256(
        convert_to(concat_ws(E'\x1f',
            coalesce(kennzeichen, ''), coalesce(gemarkung_nr, ''), coalesce(gemarkung, ''),
            coalesce(flur, ''), coalesce(zaehler, ''), coalesce(nenner, ''),
            coalesce(gemeinde_nr, ''), coalesce(gemeinde, ''),
            coalesce(amtliche_flaeche::text, ''), coalesce(entstehung::text, ''),
            coalesce(zustaendige_stelle, ''), coalesce(alkis_beginn::text, ''),
            lage, nutzung_text
        ), 'UTF8')
        || ST_AsBinary(ST_Normalize(ST_SnapToGrid(geom, 0.001)))
    )
$$;

-- Staging nimmt jetzt auch WKB auf (Shape-Import), alternativ zu GeoJSON (WFS)
ALTER TABLE staging.alkis_flurstueck ADD COLUMN wkb bytea;
