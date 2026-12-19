-- Neuester Stichtag je Land über den Index (land, stichtag) statt über alle Zonen: der Steckbrief fragt ihn mehrfach ab
CREATE OR REPLACE VIEW boris.letzter_stichtag AS
    SELECT l.kuerzel AS land, s.stichtag
    FROM meta.land l
    CROSS JOIN LATERAL (SELECT max(z.stichtag) AS stichtag FROM boris.brw_zone z
                        WHERE z.land = l.kuerzel AND z.gueltig_bis IS NULL) s
    WHERE s.stichtag IS NOT NULL;
