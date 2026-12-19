"""Leser der Bodenrichtwerte: Besonderheiten der einzelnen Länder (ohne Netz)."""

from __future__ import annotations

import gzip
import io
import zipfile

import httpx

from grundriss_importer import boris
from test_historie import conn  # noqa: F401  (gleiche Testdatenbank)

WFS = '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:b="b">{}</wfs:FeatureCollection>'


def _ring(*werte):
    return f"<gml:LinearRing><gml:posList>{' '.join(map(str, werte))}</gml:posList></gml:LinearRing>"


def _flaeche(*ringe):
    return ("<gml:Polygon><gml:exterior>" + ringe[0] + "</gml:exterior>"
            + "".join(f"<gml:interior>{r}</gml:interior>" for r in ringe[1:]) + "</gml:Polygon>")


def _seite(ordner, inhalt):
    ordner.mkdir(parents=True)
    (ordner / "seite_00000.gml.gz").write_bytes(gzip.compress(WFS.format(inhalt).encode()))


def test_mv_ohne_kennung_und_mit_entarteten_ringen(tmp_path):
    gut = _ring(0, 0, 0, 1, 1, 1, 0, 0)
    kaputt = _ring(0, 0, 0, 1, 0, 0)

    def zone(brw, *flaechen):
        geom = "".join(f"<gml:surfaceMember>{f}</gml:surfaceMember>" for f in flaechen)
        return (f"<wfs:member><b:forst><b:geometry><gml:MultiSurface>{geom}</gml:MultiSurface></b:geometry>"
                f"<b:brwkon>{brw}</b:brwkon></b:forst></wfs:member>")

    _seite(tmp_path / "forst", zone("1,9", _flaeche(gut, kaputt), _flaeche(kaputt)) + zone("2,5", _flaeche(gut)) + zone("3", _flaeche(kaputt)))
    zonen = list(boris.flache_zonen_lesen(tmp_path, "MV"))
    assert [z[3] for z in zonen] == ["MULTIPOLYGON(((0 0,0 1,1 1,0 0)))"] * 2 + [None]
    # gleiche Fläche, zwei Werte: beide Zonen bleiben unterscheidbar
    assert zonen[1][0] == zonen[0][0] + "-2" and zonen[0][2]["ebene"] == "forst"


def test_th_ohne_kontaktdaten(tmp_path):
    _seite(tmp_path / "2026", '<wfs:member><b:zone gml:id="ID_BODENRICHTWERTZONE.DETH1"><b:BODENRICHTWERT>105</b:BODENRICHTWERT>'
           "<b:GUTACHTERAUSSCHUSS>16GA50</b:GUTACHTERAUSSCHUSS><b:GUTACHTERAUSSCHUSS_TELEFON>1</b:GUTACHTERAUSSCHUSS_TELEFON>"
           f"<b:GEOM>{_flaeche(_ring(0, 0, 0, 1, 1, 1, 0, 0))}</b:GEOM><b:pto_geom><gml:Point/></b:pto_geom></b:zone></wfs:member>")
    (zone_id, flaeche_id, attr, gml), = boris.flache_zonen_lesen(tmp_path, "TH")
    assert (zone_id, flaeche_id) == ("DETH1", "2026:DETH1")
    assert attr == {"BODENRICHTWERT": "105", "GUTACHTERAUSSCHUSS": "16GA50"} and "Polygon" in gml


def test_st_paket_und_adressen(tmp_path):
    (tmp_path / "2026").mkdir()
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.writestr("uf_15_2026-01-01.csv", "x")
        z.writestr("br_15_2026-01-01.csv", "\ufeffGESL|GASL|WNUM|BRW|KOORWERT\n|032|0569|50|POLYGON((0 0,0 1,1 1,0 0))\n")
    (tmp_path / "2026" / "paket.zip").write_bytes(puffer.getvalue())
    (zone_id, _, attr, flaeche), = boris.st_zonen_lesen(tmp_path)
    assert zone_id == "032-0569" and flaeche.startswith("POLYGON") and "KOORWERT" not in attr

    seite = "".join(f'<a href="/datei/anzeigen/id/1,501/{n}">' for n in
                    ("brw_20260101_v1.zip", "brw_01012024_v03.zip", "brw_20201231.zip", "brw_layer_20230101_v1.zip", "brw_20111231.zip"))
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=seite))) as client:
        gefunden = boris.st_dateien(client)
    assert {j: p["stand"] for j, p in gefunden.items()} == {2026: "2026-01-01", 2024: "2024-01-01", 2020: "2020-12-31"}


def test_zahlen_und_aussenbereich(conn):  # noqa: F811
    texte = {"1,9": 1.9, "f2000": 2000, "GRZ0,4": 0.4, "0,8-1,2": 1.0, "1717.32": 1717.32, "": None}
    for text, zahl in texte.items():
        wert = conn.execute("SELECT boris.zahl_text(%s)", (text,)).fetchone()[0]
        assert (wert is None and zahl is None) or float(wert) == zahl
    asb = "SELECT boris.ist_asb(%s, %s::jsonb)"
    assert conn.execute(asb, ("NW", '{"ERGNUTA": "ASB"}')).fetchone()[0]
    assert conn.execute(asb, ("TH", '{"NUTZUNG_ERGAENZUNG": "Bebaute Flächen im Außenbereich (ASB)"}')).fetchone()[0]
    assert conn.execute(asb, ("BB", '{"nutzung.ergaenzung": "1022"}')).fetchone()[0]
    assert not conn.execute(asb, ("MV", '{"ebene": "forst"}')).fetchone()[0]
    conn.rollback()
