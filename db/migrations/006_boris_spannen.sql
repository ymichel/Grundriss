-- Brandenburg liefert manche Merkmale als Spanne (zwei Werte), z. B. Fläche 900–1500 m² oder
-- GFZ 0,4–0,8. In den typisierten Spalten steht dann der Mittelwert, das Original bleibt in attribute.
CREATE FUNCTION boris.zahl(v jsonb) RETURNS numeric
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE jsonb_typeof(v)
        WHEN 'array' THEN (SELECT avg(e::numeric) FROM jsonb_array_elements_text(v) e)
        WHEN 'null' THEN NULL
        ELSE (v #>> '{}')::numeric END
$$;
