-- Zählstände je Land und Datenart für die Seite /daten. Das Zählen dauert bei vielen Millionen Objekten
-- etliche Sekunden; deshalb zählt der Importer einmal nach jedem Import und jedem Entfernen.
CREATE VIEW meta.bestand_gezaehlt AS
    SELECT 'alkis_flurstuecke'::text AS quelle, land::text AS land, count(*) AS anzahl, max(alkis_beginn)::text AS stand_daten
      FROM alkis.flurstueck WHERE gueltig_bis IS NULL GROUP BY land
    UNION ALL SELECT 'adressen', land::text, count(*), NULL FROM adresse.adresse GROUP BY land
    UNION ALL SELECT 'boris', land::text, count(*),
           count(DISTINCT stichtag) || ' Stichtage ' || min(extract(year FROM stichtag)) || '–' || max(extract(year FROM stichtag))
           || ', neuester ' || to_char(max(stichtag), 'DD.MM.YYYY')
      FROM boris.brw_zone WHERE gueltig_bis IS NULL GROUP BY land
    UNION ALL SELECT 'lod2', land::text, count(*), NULL FROM gebaeude.gebaeude WHERE gueltig_bis IS NULL GROUP BY land
    UNION ALL SELECT 'bplan', land::text, count(*), count(*) FILTER (WHERE stand = 'festgesetzt') || ' festgesetzt'
      FROM bplan.plan WHERE gueltig_bis IS NULL GROUP BY land;

CREATE TABLE meta.bestand (
    quelle       text NOT NULL,
    land         text NOT NULL,
    anzahl       bigint NOT NULL,
    stand_daten  text,
    gezaehlt     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (quelle, land)
);

-- Ohne p_quelle werden alle Datenarten des Landes neu gezählt
CREATE FUNCTION meta.bestand_aktualisieren(p_land text, p_quelle text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM meta.bestand WHERE land = p_land AND (p_quelle IS NULL OR quelle = p_quelle);
    IF p_quelle IS NULL THEN
        INSERT INTO meta.bestand (quelle, land, anzahl, stand_daten)
        SELECT quelle, land, anzahl, stand_daten FROM meta.bestand_gezaehlt WHERE land = p_land;
    ELSE
        EXECUTE format('INSERT INTO meta.bestand (quelle, land, anzahl, stand_daten)
            SELECT quelle, land, anzahl, stand_daten FROM meta.bestand_gezaehlt WHERE land = %L AND quelle = %L', p_land, p_quelle);
    END IF;
END $$;

INSERT INTO meta.bestand (quelle, land, anzahl, stand_daten)
SELECT quelle, land, anzahl, stand_daten FROM meta.bestand_gezaehlt;
