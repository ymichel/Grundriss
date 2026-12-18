-- Bodenwert im Außenbereich:
-- Liegt ein Flurstück in einer Zone „Bauflächen im Außenbereich“ (ASB; BB: nutzung.ergaenzung 1022, HE: ASB)
-- und zugleich in land- oder forstwirtschaftlichen Zonen, gilt der Bauland-Wert nur für die Hoffläche.
-- Die übrige Fläche wird mit dem Wert der passenden LF-Zone angesetzt.
--
-- Hoffläche (Arbeitsannahme): konvexe Hülle aller Gebäude auf dem Flurstück, 10 m gepuffert, auf das
-- Flurstück beschnitten. Ohne Gebäude gibt es keine Hoffläche, das ganze Flurstück zählt als LF.
--
-- Passende LF-Zone: bei überwiegend Wald (ALKIS-Nutzung) die forstwirtschaftliche Zone,
-- sonst Acker vor landwirtschaftlicher Fläche vor Grünland vor sonstigen. Das gilt auch außerhalb der
-- ASB-Regel (vorher gewann bei sich überdeckenden LF-Zonen die billigste, meist der Wald).

CREATE OR REPLACE FUNCTION boris.ist_asb(land text, attribute jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT coalesce(attribute->>'nutzung.ergaenzung', '') IN ('1022', 'ASB')
$$;

CREATE OR REPLACE FUNCTION boris.lf_rang(code text, wald boolean) RETURNS int
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN code IN ('2800', 'F', 'LF-F') THEN CASE WHEN wald THEN 1 ELSE 6 END
        WHEN code IN ('2100', 'A', 'LF-A') THEN 2
        WHEN code IN ('LW') THEN 3
        WHEN code IN ('2200', 'GR', 'LF-GR') THEN 4
        ELSE 5 END
$$;

DROP FUNCTION IF EXISTS boris.zonen_flurstueck(bigint);
CREATE FUNCTION boris.zonen_flurstueck(p_flurstueck_version bigint)
RETURNS TABLE(stichtag date, zone_version bigint, zonen_nr text, zonen_name text, brw numeric,
              entwicklungszustand text, nutzung text, gfz numeric, flaeche_m2 numeric,
              flaeche_wirksam_m2 numeric, rang integer, regel text)
LANGUAGE sql STABLE AS $$
    WITH f AS (
        SELECT land, geom,
               -- überwiegend Wald laut ALKIS-Nutzung („Wald;5142|Landwirtschaft;2174“)
               coalesce((SELECT sum(split_part(t, ';', 2)::numeric) FILTER (WHERE t LIKE 'Wald;%')
                                > 0.5 * nullif(sum(split_part(t, ';', 2)::numeric), 0)
                         FROM regexp_split_to_table(nutzung_text, '\|') t
                         WHERE split_part(t, ';', 2) ~ '^\d+(\.\d+)?$'), false) AS wald
        FROM alkis.flurstueck WHERE version_id = p_flurstueck_version
    ),
    z0 AS (
        SELECT z.*, ST_Intersection(z.geom, f.geom) AS schnitt, boris.ist_asb(z.land, z.attribute) AS asb,
               row_number() OVER (ORDER BY boris.entwicklungszustand_rang(z.entwicklungszustand),
                                           boris.nutzung_rang(z.land, z.nutzung_code),
                                           CASE WHEN z.entwicklungszustand = 'LF' THEN boris.lf_rang(z.nutzung_code, f.wald) END,
                                           z.brw NULLS LAST, z.zonen_nr, z.zone_id) AS rang
        FROM f
        JOIN boris.letzter_stichtag l ON l.land = f.land
        JOIN boris.brw_zone z ON z.land = f.land AND z.stichtag = l.stichtag AND z.gueltig_bis IS NULL
                              AND ST_Intersects(z.geom, f.geom)
    ),
    regel AS (
        -- ASB-Regel greift nur, wenn LF-Zonen den Rest auch abdecken
        SELECT bool_or(asb) AND bool_or(entwicklungszustand = 'LF' AND ST_Area(schnitt) >= 1) AS aktiv FROM z0
    ),
    hof AS (
        SELECT ST_Intersection((SELECT geom FROM f), ST_Buffer(ST_ConvexHull(ST_Collect(g.geom)), 10)) AS geom
        FROM gebaeude.gebaeude_aktuell g
        WHERE ST_Intersects(g.geom, (SELECT geom FROM f)) AND (SELECT aktiv FROM regel)
    ),
    z AS (
        SELECT z0.*,
               CASE WHEN z0.asb AND r.aktiv
                    THEN coalesce(ST_Intersection(z0.schnitt, (SELECT geom FROM hof)), ST_GeomFromText('POLYGON EMPTY', 25833))
                    ELSE z0.schnitt END AS angesetzt,
               z0.asb AND r.aktiv AS asb_regel
        FROM z0, regel r
    ),
    w AS (
        -- wirksam = angesetzter Schnitt minus alle angesetzten Schnitte mit höherem Vorrang
        SELECT z.*, coalesce(ST_Difference(z.angesetzt,
                     (SELECT ST_Union(h.angesetzt) FROM z h WHERE h.rang < z.rang)), z.angesetzt) AS wirksam
        FROM z
    )
    SELECT w.stichtag, w.version_id, w.zonen_nr, w.zonen_name, w.brw, w.entwicklungszustand, w.nutzung, w.gfz,
           round(ST_Area(w.schnitt)::numeric, 1), round(ST_Area(w.wirksam)::numeric, 1), w.rang::int,
           CASE WHEN w.asb_regel THEN 'Außenbereich: Bauland-Wert nur für die Hoffläche' END
    FROM w
    WHERE ST_Area(w.schnitt) >= 1   -- Randberührungen und Digitalisierungssplitter ignorieren
    ORDER BY w.rang
$$;
