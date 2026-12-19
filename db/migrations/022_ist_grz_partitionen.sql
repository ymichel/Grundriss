-- Ist-GRZ: erst das Flurstück lesen, dann mit seiner festen Geometrie die Gebäude suchen. So nutzt die Suche in jeder
-- Partition den räumlichen Index; als Verbund beider Tabellen wählt der Planer bei Partitionen einen langsamen Weg.
-- Anteile werden auf die Geometriefläche bezogen und mit der amtlichen Fläche hochgerechnet,
-- damit die Verzerrung von UTM33 westlich von 12° Ost herausfällt.
CREATE OR REPLACE FUNCTION gebaeude.ist_grz(fs_version bigint)
RETURNS TABLE (flurstueck_flaeche numeric, ueberbaut_haupt numeric, ueberbaut_gesamt numeric, grz_haupt numeric,
               grz_gesamt numeric, anzahl integer, hoehe_max numeric, gebaeude jsonb)
LANGUAGE plpgsql STABLE AS $$
#variable_conflict use_column
DECLARE
    v_geom    geometry;
    v_flaeche double precision;
    v_faktor  double precision;
BEGIN
    SELECT f.geom, coalesce(f.amtliche_flaeche, ST_Area(f.geom)),
           coalesce(f.amtliche_flaeche, ST_Area(f.geom)) / nullif(ST_Area(f.geom), 0)
      INTO v_geom, v_flaeche, v_faktor
      FROM alkis.flurstueck f WHERE f.version_id = fs_version;
    IF NOT FOUND THEN RETURN; END IF;

    RETURN QUERY
    WITH g AS (
        SELECT b.*, ST_Intersection(b.geom, v_geom) AS schnitt
        FROM gebaeude.gebaeude_aktuell b
        WHERE ST_Intersects(b.geom, v_geom) AND b.grz_klasse <> 'sonstige'
    ), t AS (
        SELECT g.*, ST_Area(schnitt) AS anteil FROM g WHERE ST_Area(schnitt) >= 0.5
    ), summe AS (
        SELECT coalesce(ST_Area(ST_Union(t.schnitt) FILTER (WHERE t.grz_klasse = 'haupt')), 0) AS haupt,
               coalesce(ST_Area(ST_Union(t.schnitt)), 0) AS gesamt
        FROM t
    )
    SELECT v_flaeche::numeric,
           round((s.haupt * v_faktor)::numeric, 1),
           round((s.gesamt * v_faktor)::numeric, 1),
           round((s.haupt * v_faktor / v_flaeche)::numeric, 3),
           round((s.gesamt * v_faktor / v_flaeche)::numeric, 3),
           count(t.version_id)::integer,
           max(t.hoehe),
           coalesce(jsonb_agg(jsonb_build_object(
               'id', t.gebaeude_id, 'funktion', coalesce(t.funktion_text, t.funktion), 'klasse', t.grz_klasse,
               'dachform', coalesce(t.dachform_text, t.dachform), 'hoehe', t.hoehe,
               'grundflaeche', t.grundflaeche, 'auf_flurstueck', round((t.anteil * v_faktor)::numeric, 1)
           ) ORDER BY t.anteil DESC) FILTER (WHERE t.version_id IS NOT NULL), '[]')
    FROM summe s LEFT JOIN t ON true
    GROUP BY s.haupt, s.gesamt;
END $$;
