-- Überlagerte Bodenrichtwerte :
-- Liegen auf derselben Fläche mehrere Bauland-Werte (z. B. Berlin: EFH mit GFZ 0,4 und Geschossbau mit GFZ 2,0),
-- wird keiner automatisch gewählt. Der Steckbrief zeigt alle mit dem jeweiligen Bodenwert.
-- Alternative = Zone gleichen Entwicklungszustands, die mindestens 90 % des angesetzten Teils einer anderen Zone
-- überdeckt. Bodenwert der Alternative = Bodenwert mit diesem Teil zum Wert der Alternative.
DROP FUNCTION IF EXISTS boris.alternativen_flurstueck(bigint);
CREATE FUNCTION boris.alternativen_flurstueck(p_flurstueck_version bigint)
RETURNS TABLE(zonen_nr text, zonen_name text, brw numeric, nutzung text, gfz numeric, ersetzt_zone text, flaeche_m2 numeric,
              bodenwert numeric, angesetzt boolean)
LANGUAGE sql STABLE AS $$
    WITH f AS (SELECT land, geom, amtliche_flaeche, ST_Area(geom)::numeric AS gf FROM alkis.flurstueck WHERE version_id = p_flurstueck_version),
    z AS (SELECT x.*, ST_Intersection(b.geom, f.geom) AS schnitt
          FROM boris.zonen_flurstueck(p_flurstueck_version) x JOIN boris.brw_zone b ON b.version_id = x.zone_version, f
          WHERE x.regel IS NULL),
    bw AS (SELECT * FROM boris.bodenwert_flurstueck(p_flurstueck_version)),
    paare AS (
        SELECT w.zonen_nr AS w_nr, w.brw AS w_brw, w.flaeche_wirksam_m2 AS w_flaeche, a.*
        FROM z w JOIN z a ON a.entwicklungszustand = w.entwicklungszustand AND a.zonen_nr IS DISTINCT FROM w.zonen_nr
        WHERE w.flaeche_wirksam_m2 >= 1 AND w.brw IS NOT NULL AND a.brw IS NOT NULL
          AND ST_Area(ST_Intersection(a.schnitt, w.schnitt)) >= 0.9 * w.flaeche_wirksam_m2
    )
    SELECT w.zonen_nr, w.zonen_name, w.brw, w.nutzung, w.gfz, w.zonen_nr, w.flaeche_wirksam_m2, bw.bodenwert, true
    FROM z w, bw WHERE w.zonen_nr IN (SELECT w_nr FROM paare)
    UNION ALL
    SELECT p.zonen_nr, p.zonen_name, p.brw, p.nutzung, p.gfz, p.w_nr, p.w_flaeche,
           round(bw.bodenwert + (p.brw - p.w_brw) * p.w_flaeche * f.amtliche_flaeche / f.gf::numeric, 0), false
    FROM paare p, bw, f
    ORDER BY 7 DESC, 3
$$;
