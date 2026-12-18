-- Schnellere Adresssuche: eine LIKE-Bedingung je Wort als Literal, damit der Trigramm-Index greift.
CREATE OR REPLACE FUNCTION adresse.suchen(begriff text, anzahl int DEFAULT 10)
RETURNS TABLE (id bigint, land char(2), strasse text, hausnummer text, plz text, ort text,
               lon double precision, lat double precision)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    n text := adresse.normalisieren(begriff);
    woerter text[];
    bedingung text;
BEGIN
    SELECT array_agg(x) INTO woerter FROM regexp_split_to_table(n, ' ') x WHERE x <> '';
    IF woerter IS NULL THEN RETURN; END IF;
    SELECT string_agg(format('a.suchtext LIKE %L', '%' || x || '%'), ' AND ') INTO bedingung FROM unnest(woerter) x;
    RETURN QUERY EXECUTE format(
        $q$SELECT a.id, a.land, a.strasse, a.hausnummer, a.plz, a.ort,
                  ST_X(ST_Transform(a.geom, 4326)), ST_Y(ST_Transform(a.geom, 4326))
           FROM adresse.adresse a
           WHERE %s
           ORDER BY (lower(coalesce(a.hausnummer, '')) = ANY (%L::text[])) DESC,
                    similarity(a.suchtext, %L) DESC,
                    a.quelle = 'alkis_flurstueck', a.strasse, a.hausnummer
           LIMIT %s$q$,
        bedingung, woerter, n, anzahl);
END
$$;
