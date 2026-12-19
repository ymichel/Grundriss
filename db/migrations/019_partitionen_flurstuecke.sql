-- Große Tabellen nach Bundesland partitionieren (019 Flurstücke, 020 Gebäude, 021 Adressen).
-- Damit lässt sich ein Land entfernen, indem nur seine Partition geleert wird, statt die ganze Tabelle neu zu schreiben.
-- Bestehende Daten werden einmal umkopiert: je Migration braucht das vorübergehend etwa so viel freien Platz wie die Tabelle.

-- Baut p_tabelle in eine nach land partitionierte Tabelle gleichen Namens um: Daten, Standardwerte, Indizes,
-- Fremdschlüssel und direkt abhängige Sichten bleiben erhalten. Der Primärschlüssel wird (p_id, land).
CREATE FUNCTION meta.nach_land_partitionieren(p_schema text, p_tabelle text, p_id text) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE
    alt       regclass := format('%I.%I', p_schema, p_tabelle)::regclass;
    sequenz   text := pg_get_serial_sequence(format('%I.%I', p_schema, p_tabelle), p_id);
    indizes   text[];
    fremd     text[];
    sichten   text[];
    s         record;
    x         text;
    n_alt     bigint;
    n_neu     bigint;
BEGIN
    SELECT array_agg(pg_get_indexdef(indexrelid) ORDER BY indexrelid) INTO indizes
      FROM pg_index WHERE indrelid = alt AND NOT indisprimary;
    SELECT array_agg(format('ALTER TABLE %I.%I ADD CONSTRAINT %I %s', p_schema, p_tabelle, conname, pg_get_constraintdef(oid)) ORDER BY oid)
      INTO fremd FROM pg_constraint WHERE conrelid = alt AND contype = 'f';

    FOR s IN SELECT DISTINCT r.ev_class::regclass AS sicht, r.ev_class AS oid
               FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_class c ON c.oid = r.ev_class
              WHERE d.classid = 'pg_rewrite'::regclass AND d.refobjid = alt AND c.relkind = 'v' ORDER BY 2
    LOOP
        sichten := sichten || format('CREATE VIEW %s AS %s', s.sicht, pg_get_viewdef(s.oid));
        EXECUTE format('DROP VIEW %s', s.sicht);
    END LOOP;

    EXECUTE format('ALTER TABLE %s RENAME TO %I', alt, p_tabelle || '_alt');
    EXECUTE format('CREATE TABLE %I.%I (LIKE %I.%I INCLUDING DEFAULTS INCLUDING CONSTRAINTS INCLUDING COMMENTS INCLUDING STORAGE) PARTITION BY LIST (land)',
                   p_schema, p_tabelle, p_schema, p_tabelle || '_alt');
    FOR x IN SELECT kuerzel FROM meta.land ORDER BY kuerzel LOOP
        EXECUTE format('CREATE TABLE %I.%I PARTITION OF %I.%I FOR VALUES IN (%L)',
                       p_schema, p_tabelle || '_' || lower(x), p_schema, p_tabelle, x);
    END LOOP;

    EXECUTE format('INSERT INTO %I.%I SELECT * FROM %I.%I', p_schema, p_tabelle, p_schema, p_tabelle || '_alt');
    GET DIAGNOSTICS n_neu = ROW_COUNT;
    EXECUTE format('SELECT count(*) FROM %I.%I', p_schema, p_tabelle || '_alt') INTO n_alt;
    IF n_alt <> n_neu THEN
        RAISE EXCEPTION 'Partitionierung von %.%: % statt % Zeilen kopiert', p_schema, p_tabelle, n_neu, n_alt;
    END IF;

    IF sequenz IS NOT NULL THEN
        EXECUTE format('ALTER SEQUENCE %s OWNED BY %I.%I.%I', sequenz, p_schema, p_tabelle, p_id);
    END IF;
    EXECUTE format('DROP TABLE %I.%I', p_schema, p_tabelle || '_alt');

    EXECUTE format('ALTER TABLE %I.%I ADD CONSTRAINT %I PRIMARY KEY (%I, land)', p_schema, p_tabelle, p_tabelle || '_pkey', p_id);
    FOREACH x IN ARRAY coalesce(indizes, '{}') LOOP EXECUTE x; END LOOP;
    FOREACH x IN ARRAY coalesce(fremd, '{}') LOOP EXECUTE x; END LOOP;
    FOREACH x IN ARRAY coalesce(sichten, '{}') LOOP EXECUTE x; END LOOP;
    EXECUTE format('ANALYZE %I.%I', p_schema, p_tabelle);
    RETURN n_neu;
END $$;

-- Zählsicht: land ohne Umwandlung in text, damit beim Zählen eines Landes nur dessen Partition gelesen wird
DROP VIEW meta.bestand_gezaehlt;
CREATE VIEW meta.bestand_gezaehlt AS
    SELECT 'alkis_flurstuecke'::text AS quelle, land, count(*) AS anzahl, max(alkis_beginn)::text AS stand_daten
      FROM alkis.flurstueck WHERE gueltig_bis IS NULL GROUP BY land
    UNION ALL SELECT 'adressen', land, count(*), NULL FROM adresse.adresse GROUP BY land
    UNION ALL SELECT 'boris', land, count(*),
           count(DISTINCT stichtag) || ' Stichtage ' || min(extract(year FROM stichtag)) || '–' || max(extract(year FROM stichtag))
           || ', neuester ' || to_char(max(stichtag), 'DD.MM.YYYY')
      FROM boris.brw_zone WHERE gueltig_bis IS NULL GROUP BY land
    UNION ALL SELECT 'lod2', land, count(*), NULL FROM gebaeude.gebaeude WHERE gueltig_bis IS NULL GROUP BY land
    UNION ALL SELECT 'bplan', land, count(*), count(*) FILTER (WHERE stand = 'festgesetzt') || ' festgesetzt'
      FROM bplan.plan WHERE gueltig_bis IS NULL GROUP BY land;

CREATE OR REPLACE FUNCTION meta.bestand_aktualisieren(p_land text, p_quelle text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM meta.bestand WHERE land = p_land AND (p_quelle IS NULL OR quelle = p_quelle);
    EXECUTE format('INSERT INTO meta.bestand (quelle, land, anzahl, stand_daten)
        SELECT quelle, land, anzahl, stand_daten FROM meta.bestand_gezaehlt WHERE land = %L', p_land)
        || CASE WHEN p_quelle IS NULL THEN '' ELSE format(' AND quelle = %L', p_quelle) END;
END $$;

-- Der GRZ-Abgleich verweist nicht mehr per Fremdschlüssel auf das Flurstück: sonst ließe sich eine Partition nicht
-- einzeln leeren. Das Entfernen eines Landes löscht seine Abgleichzeilen stattdessen ausdrücklich.
ALTER TABLE bplan.grz_abgleich DROP CONSTRAINT grz_abgleich_fs_version_fkey;

DROP FUNCTION alkis.flurstueck_am(date);
SELECT meta.nach_land_partitionieren('alkis', 'flurstueck', 'version_id');
CREATE FUNCTION alkis.flurstueck_am(stichtag date) RETURNS SETOF alkis.flurstueck LANGUAGE sql STABLE AS $$
    SELECT * FROM alkis.flurstueck
    WHERE gueltig_von <= stichtag AND (gueltig_bis IS NULL OR gueltig_bis > stichtag)
$$;
