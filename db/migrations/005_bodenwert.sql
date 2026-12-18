-- Bodenrichtwert je Flurstück: Verschneidung mit den Zonen des neuesten Stichtags, nach Fläche gewichtet.
--
-- Zonen überlagern sich (z. B. Wohn- und Gewerbezone über demselben Gebiet, in Berlin 2026
-- 1.038 km² Zonenfläche auf 845 km² Stadtgebiet). Damit jeder Quadratmeter genau einmal zählt,
-- bekommt jeder Teil des Flurstücks die Zone mit dem höchsten Vorrang:
--   1. Entwicklungszustand: B (baureif) > R > E > SF > LF
--   2. Art der Nutzung: Wohnen > gemischt > Gewerbe > Sonderbau > Gemeinbedarf > Sonstiges
--   3. niedrigerer Bodenrichtwert (vorsichtiger Ansatz): Berlin veröffentlicht für dieselbe Fläche
--      mehrere Werte je GFZ-Stufe, z. B. W 2.000 €/m² bei GFZ 2,0 und 490 €/m² bei GFZ 0,4. Welcher
--      gilt, hängt von der tatsächlichen Bebauung ab; das lässt sich erst mit LoD2 bzw. B-Plan entscheiden.
--   4. Zonennummer (nur damit das Ergebnis eindeutig ist)
-- Die überdeckten Zonen werden trotzdem mit ausgegeben (flaeche_wirksam = 0), damit der
-- Steckbrief Alternativen zeigen kann.

CREATE FUNCTION boris.entwicklungszustand_rang(ez text) RETURNS int
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE ez WHEN 'B' THEN 1 WHEN 'R' THEN 2 WHEN 'E' THEN 3 WHEN 'SF' THEN 4 WHEN 'LF' THEN 5 ELSE 9 END
$$;

CREATE FUNCTION boris.nutzung_rang(land text, code text) RETURNS int
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN land = 'BB' THEN CASE left(code, 2) WHEN '11' THEN 1 WHEN '12' THEN 2 WHEN '13' THEN 3
                                                 WHEN '14' THEN 4 WHEN '15' THEN 5 ELSE 9 END
        WHEN code LIKE 'W%' THEN 1
        WHEN code LIKE 'M%' THEN 2
        WHEN code LIKE 'GB%' THEN 5
        WHEN code LIKE 'G%' THEN 3
        WHEN code LIKE 'S-%' OR code = 'S' THEN 4
        ELSE 9 END
$$;

-- Alle Zonen des neuesten Stichtags auf einem Flurstück (aktuelle Version), mit wirksamer Fläche
CREATE FUNCTION boris.zonen_flurstueck(p_flurstueck_version bigint)
RETURNS TABLE (
    stichtag date, zone_version bigint, zonen_nr text, zonen_name text, brw numeric,
    entwicklungszustand text, nutzung text, gfz numeric,
    flaeche_m2 numeric, flaeche_wirksam_m2 numeric, rang int
)
LANGUAGE sql STABLE AS $$
    WITH f AS (
        SELECT land, geom FROM alkis.flurstueck WHERE version_id = p_flurstueck_version
    ),
    z AS (
        SELECT z.*, ST_Intersection(z.geom, f.geom) AS schnitt,
               row_number() OVER (ORDER BY boris.entwicklungszustand_rang(z.entwicklungszustand),
                                           boris.nutzung_rang(z.land, z.nutzung_code), z.brw NULLS LAST,
                                           z.zonen_nr, z.zone_id) AS rang
        FROM f
        JOIN boris.letzter_stichtag l ON l.land = f.land
        JOIN boris.brw_zone z ON z.land = f.land AND z.stichtag = l.stichtag AND z.gueltig_bis IS NULL
                              AND ST_Intersects(z.geom, f.geom)
    ),
    w AS (
        -- wirksam = eigener Schnitt minus alle Schnitte mit höherem Vorrang
        SELECT z.*, coalesce(ST_Difference(z.schnitt,
                     (SELECT ST_Union(h.schnitt) FROM z h WHERE h.rang < z.rang)), z.schnitt) AS wirksam
        FROM z
    )
    SELECT w.stichtag, w.version_id, w.zonen_nr, w.zonen_name, w.brw, w.entwicklungszustand, w.nutzung, w.gfz,
           round(ST_Area(w.schnitt)::numeric, 1), round(ST_Area(w.wirksam)::numeric, 1), w.rang::int
    FROM w
    WHERE ST_Area(w.schnitt) >= 1   -- Randberührungen und Digitalisierungssplitter ignorieren
    ORDER BY w.rang
$$;

-- Gewichteter Bodenrichtwert und grober Bodenwert (Fläche × BRW, ohne GFZ- oder Tiefenumrechnung)
CREATE FUNCTION boris.bodenwert_flurstueck(p_flurstueck_version bigint)
RETURNS TABLE (
    stichtag date, amtliche_flaeche numeric, brw_gewichtet numeric, bodenwert numeric,
    abdeckung numeric, anzahl_zonen int, ueberlagert boolean
)
LANGUAGE sql STABLE AS $$
    WITH z AS (SELECT * FROM boris.zonen_flurstueck(p_flurstueck_version)),
         f AS (SELECT amtliche_flaeche, ST_Area(geom) AS geom_flaeche
               FROM alkis.flurstueck WHERE version_id = p_flurstueck_version),
         g AS (SELECT max(z.stichtag) AS stichtag,
                      sum(z.brw * z.flaeche_wirksam_m2) / nullif(sum(z.flaeche_wirksam_m2) FILTER (WHERE z.brw IS NOT NULL), 0) AS brw,
                      sum(z.flaeche_wirksam_m2) AS wirksam,
                      count(*) FILTER (WHERE z.flaeche_wirksam_m2 >= 1) AS zonen,
                      bool_or(z.flaeche_wirksam_m2 < z.flaeche_m2 - 1) AS ueberlagert
               FROM z)
    SELECT g.stichtag, f.amtliche_flaeche, round(g.brw, 2), round(f.amtliche_flaeche * g.brw, 0),
           round((g.wirksam / f.geom_flaeche)::numeric, 3), g.zonen::int, coalesce(g.ueberlagert, false)
    FROM f, g
$$;
