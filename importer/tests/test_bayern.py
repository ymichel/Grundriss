import gzip
import json
import struct

import httpx
import pytest

from grundriss_importer import bplan_by, lod2

FLAECHE = {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 0]]]}


def _lesen(stelle, *eigenschaften):
    features = [{"type": "Feature", "geometry": FLAECHE, "properties": p} for p in eigenschaften]
    return {kennung: (attr, json.loads(g)) for kennung, attr, g in bplan_by.plaene_lesen(stelle, features)}


def test_muenchen_fasst_flaechen_zusammen_und_trennt_aufstellung():
    p = _lesen("muenchen", {"objectid": 1, "nr_plan": "698", "nr_va": "6799"}, {"objectid": 2, "nr_plan": "698", "nr_va": "6799"},
               {"objectid": 3, "nr_plan": "A57_T1", "nr_va": "unbekannt"}, {"objectid": 4, "nr_plan": "U12", "nr_va": "unbekannt"},
               {"objectid": 5, "nr_plan": "ABS3", "nr_va": "1"})
    assert {k: (a["_stand"], a["_name"]) for k, (a, _) in p.items()} == {
        "muenchen:698:6799": ("festgesetzt", "Nr. 698"), "muenchen:A57_T1:unbekannt": ("im_verfahren", "Nr. A57 T1"),
        "muenchen:ABS3:1": ("festgesetzt", "Nr. ABS3")}
    attr, g = p["muenchen:698:6799"]
    assert len(g["geometries"]) == 2 and g["crs"]["properties"]["name"] == "EPSG:25833" and "objectid" not in attr


def test_regensburg_und_amberg():
    p = _lesen("regensburg", {"PLANID": "1", "NAME": "Weiher ", "PLANART": 2000, "RECHTSSTA": 4000, "INKRAFTTRE": "18.07.2001", "SCANURL": "null"})
    attr, g = p["regensburg:1:"]
    assert (attr["_name"], attr["_art"], attr["_datum"], attr["_stand"]) == ("Weiher", "Qualifizierter Bebauungsplan", "2001-07-18", "festgesetzt")
    assert "_dokument" not in attr and g["crs"]["properties"]["name"] == "EPSG:4326"
    p = _lesen("amberg_sulzbach", {"planid": "a", "name": "A", "recht_co": "3000", "inkrafttre": "20231002"},
               {"planid": "b", "name": "B", "recht_co": "3000", "inkrafttre": None}, {"planid": "c", "name": "C", "recht_co": "5000"})
    assert [a["_stand"] for a, _ in p.values()] == ["festgesetzt", "im_verfahren", "ausser_kraft"]


def test_cham_aufhebung_und_doppelte_nummer():
    zeile = {"BBP_NR": "B.Nr. 1", "BBP_NAM": "Anger", "BBP_TYP": "Plan", "RVB_DAT1": 564274800000, "GDE_NAM": "Musterort"}
    p = _lesen("cham", zeile, zeile, {**zeile, "BBP_NAM": "Anger Aufhebung", "BBP_TYP": "Aufhebung"})
    assert list(p) == ["cham:B.Nr. 1:Anger", "cham:B.Nr. 1:Anger:2", "cham:B.Nr. 1:Anger Aufhebung"]
    assert [a["_stand"] for a, _ in p.values()] == ["festgesetzt", "festgesetzt", "ausser_kraft"]
    assert p["cham:B.Nr. 1:Anger"][0]["_datum"] == "1987-11-19"


def test_memmingen_dokument():
    p = _lesen("memmingen", {"Name": "Klösterle", "Nummer": "55", "Datum_Rechtsverbindlich": "2012-10-19",
                             "Dateien": '<a href="  https://example.org/55.pdf">Plan</a>'})
    assert p["memmingen:55:Klösterle"][0]["_dokument"] == "https://example.org/55.pdf"


def test_geometrie_aus_geopackage():
    ring = struct.pack("<I6d", 3, 0, 0, 10, 0, 0, 0)
    polygon = struct.pack("<BII", 1, 3, 1) + ring
    assert bplan_by._flaeche(polygon)["coordinates"] == [[[0, 0], [10, 0], [0, 0]]]
    assert bplan_by._flaeche(struct.pack("<BII", 1, 6, 1) + polygon)["type"] == "MultiPolygon"


def test_ausgefallene_quelle_behaelt_alten_abruf(tmp_path, monkeypatch):
    def holen(client, s):
        if kaputt and s is bplan_by.STELLEN["cham"]:
            raise httpx.ConnectError("weg")
        return [{"geometry": FLAECHE, "properties": {}}] * 3
    monkeypatch.setattr(bplan_by, "_holen", holen)
    kaputt = True
    with pytest.raises(RuntimeError, match="cham"):  # ohne früheren Abruf gäbe es nichts weiterzuführen
        bplan_by.herunterladen(tmp_path / "2026-01-01")
    kaputt = False
    bplan_by.herunterladen(tmp_path / "2026-01-02")
    kaputt = True
    meta = bplan_by.herunterladen(tmp_path / "2026-01-03")
    assert meta["anzahl_quelle"] == 15 and "weg" in meta["quellen"]["cham"]["fehler"]
    assert len(json.loads(gzip.decompress((tmp_path / "2026-01-03" / "cham.json.gz").read_bytes()))) == 3


def test_unvollstaendiger_abruf_wird_abgelehnt():
    def antwort(_):
        return httpx.Response(200, json={"features": [{"geometry": FLAECHE, "properties": {}}], "numberMatched": 2})
    with httpx.Client(transport=httpx.MockTransport(antwort)) as client, pytest.raises(RuntimeError, match="hat mehr"):
        bplan_by._holen(client, bplan_by.STELLEN["muenchen"])


METALINK = """<metalink xmlns="urn:ietf:params:xml:ns:metalink"><published>2026-12-01T00:00:00Z</published>%s</metalink>"""
DATEI = """<file name="%s.gml"><size>7</size><hash type="sha-256">%s</hash><url>https://a/%s.gml</url><url>https://b/%s.gml</url></file>"""


def test_kacheln_wechseln_den_server_und_behalten_ihren_stand():
    k = lod2.by_kacheln((METALINK % "".join(DATEI % (n, h, n, n) for n, h in (("x", "1"), ("y", "2")))).encode())
    assert [v["url"] for v in k.values()] == ["https://a/x.gml", "https://b/y.gml"]
    lod2.by_stand_uebernehmen(k, {"x.gml.gz": {"sha256": "1", "stand": "2026-06-01"}, "y.gml.gz": {"sha256": "9", "stand": "2026-06-01"}})
    assert [v["stand"] for v in k.values()] == ["2026-06-01", "2026-12-01"]


def test_falsche_pruefsumme(tmp_path, monkeypatch):
    monkeypatch.setattr(lod2.time, "sleep", lambda _: None)
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"<CityModel/>")))
    with pytest.raises(httpx.HTTPError, match="Prüfsumme"):
        lod2._laden(client, "https://a/x.gml", tmp_path / "x.gml.gz", sha256="0")
