-- Bodenrichtwerte HH, MV, NW, ST, TH: Zahlen stehen dort als Text mit Komma, Vorsilbe oder Spanne
-- („1,9“, „f2000“, „GRZ0,4“, „0,8-1,2“). Bei Spannen gilt wie bisher der Mittelwert.
CREATE OR REPLACE FUNCTION boris.zahl_text(t text) RETURNS numeric
LANGUAGE sql IMMUTABLE AS $$
    SELECT avg(replace(m[1], ',', '.')::numeric) FROM regexp_matches(t, '(\d+(?:[.,]\d+)?)', 'g') m
$$;

-- Kürzel am Ende eines Textes in Klammern: „Baureifes Land (B)“ -> B
CREATE OR REPLACE FUNCTION boris.kuerzel_klammer(t text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT substring(t from '\(([^()]+)\)\s*$') $$;

-- Bebaute Flächen im Außenbereich: je Land steht das Merkmal in einem anderen Feld
CREATE OR REPLACE FUNCTION boris.ist_asb(land text, attribute jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE land
        WHEN 'TH' THEN coalesce(attribute->>'NUTZUNG_ERGAENZUNG', '') LIKE '%(ASB)'
        WHEN 'ST' THEN coalesce(attribute->>'ERGNUTA', '') = 'ASB'
        WHEN 'NW' THEN coalesce(attribute->>'ERGNUTA', '') = 'ASB'
        WHEN 'MV' THEN attribute->>'ebene' = 'bebaute_flaeche_im_aussenbereich'
        ELSE coalesce(attribute->>'nutzung.ergaenzung', '') IN ('1022', 'ASB') END
$$;
