import gzip
import json

import httpx
import pytest

from grundriss_importer import bplan_by, bplan_ni
from grundriss_importer.bplan_by import Stelle

FLAECHE = {"type": "Polygon", "coordinates": [[[9, 52], [9.1, 52], [9.1, 52.1], [9, 52]]]}


def _f(kennung, geometrie=FLAECHE, **p):
    return {"id": kennung, "geometry": geometrie, "properties": p}


def test_rechtsstand():
    assert bplan_ni._stand(3000, "2001-01-01") == "festgesetzt"
    assert bplan_ni._stand(3000, None) == "im_verfahren"
    assert bplan_ni._stand(None, None) == "festgesetzt"
    assert bplan_ni._stand("5000", "2001-01-01") == "ausser_kraft"


def test_dokument_ohne_platzhalter():
    assert bplan_ni._dokument("https://x.de/Dummy_Ges.pdf", None, "https://x.de/Plan 1.pdf") == "https://x.de/Plan%201.pdf"
    assert bplan_ni._dokument("https://x.de/seite") is None


def test_xplan_dubletten_und_urkunde():
    def beleg(typ, url):
        return {"XP_SpezExterneReferenz": {"typ": typ, "referenzURL": url}}

    andere = {"type": "Polygon", "coordinates": [[[8, 52], [8.1, 52], [8.1, 52.1], [8, 52]]]}
    belege = [beleg("1000", "https://x.de/Begruendung.pdf"), beleg("1000", "https://x.de/BP/Tiff/7.pdf")]
    plaene = list(bplan_ni._xplan([
        _f("a", internalId="1", name="Nord", externeReferenz=belege, gemeinde={"XP_Gemeinde": {"gemeindeName": "Stadt Diepholz"}}),
        _f("b", internalId="1", name="Nord"),
        _f("c", andere, internalId="1", name="Süd", externeReferenz=beleg("1030", "https://x.de/8.pdf")),
        _f("d", andere, internalId="2", name="West", planArt="40002", inkrafttretensDatum="1899-12-30")]))
    assert [k for k, *_ in plaene] == ["1:Nord", "1:Süd", "2"]
    assert plaene[1][1]["_dokument"] == "https://x.de/8.pdf"
    assert plaene[2][1]["_art"] == "Ergänzungssatzung" and plaene[2][1]["_datum"] is None


def test_planurkunde_aus_diepholz():
    beleg = {"XP_SpezExterneReferenz": {"typ": "1000", "referenzURL": "https://x.de/BP/Tiff/7.pdf"}}
    [(_, p, _)] = bplan_ni._xplan([_f("a", internalId="1", name="Nord", externeReferenz=beleg, gemeinde={"XP_Gemeinde": {"gemeindeName": "Stadt Diepholz"}})])
    assert p["_dokument"] == "https://x.de/BP/Tiff/7.pdf" and p["_gemeinde"] == "Diepholz"


def test_plu_verbindet_dokumente():
    features = bplan_ni._plu_verbinden([
        _f("SpatialPlan_1", inspireId={"Identifier": {"localId": "1"}}, officialTitle="Nr. 5", officialDocument={"href": "#OfficialDoc_1"},
           processStepGeneral={"href": "http://x/legalForce"}),
        _f("OfficialDoc_1", None, planDocument={"DocumentCitation": {"shortName": "Rechtsplan", "link": "https://x.de/5.pdf"}})])
    [(kennung, p, _)] = bplan_ni.STELLEN["langenhagen"].lesen(features)
    assert (kennung, p["_gemeinde"], p["_stand"], p["_dokument"]) == ("1", "Langenhagen", "festgesetzt", "https://x.de/5.pdf")


def test_stade_ohne_veraenderungssperren():
    plaene = list(bplan_ni._stade([_f("a", NAME2="1", TYP="Veränderungssperre"),
                                   _f("b", NAME2="2", TYP="Bebauungsplan 1.Änderung", Plannummer="007", LANGNAME="Nord")]))
    assert [(p["_name"], p["_art"]) for _, p, _ in plaene] == [("Nr. 7 Nord (1. Änderung)", "Bebauungsplan")]


def test_ogr_verweis_auf_gemeinsame_flaeche():
    gml = b'''<c xmlns:ogr="http://ogr.maptools.org/" xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:xlink="http://www.w3.org/1999/xlink">
      <ogr:kdo_planung gml:id="P1"><ogr:geometryProperty><gml:Polygon gml:id="G1"><gml:exterior><gml:LinearRing>
        <gml:posList>52 9 52 10 53 10 52 9</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></ogr:geometryProperty><ogr:name>A</ogr:name></ogr:kdo_planung>
      <ogr:kdo_planung gml:id="P2"><ogr:geometryProperty xlink:href="#G1"/><ogr:name>B</ogr:name></ogr:kdo_planung></c>'''
    a, b = bplan_ni._ogr_lesen(gml)
    assert a["geometry"] == b["geometry"] and a["geometry"]["coordinates"][0][0][0] == [9, 52]
    assert b["properties"] == {"name": "B"}


def _stelle(name):
    return Stelle(f"https://x.de/{name}", {}, 4326, lambda fs: ((f["id"], f["properties"], f["geometry"]) for f in fs))


@pytest.fixture
def dienste(monkeypatch):
    """Dienst „gut“ antwortet, „weg“ nicht, „wackelig“ erst beim zweiten Mal."""
    abrufe = []

    def antwort(request):
        name = request.url.path[1:]
        abrufe.append(name)
        if name == "weg" or name == "wackelig" and abrufe.count(name) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"features": [_f(name)]})

    echt = httpx.Client
    monkeypatch.setattr(bplan_by.httpx, "Client", lambda **kw: echt(transport=httpx.MockTransport(antwort)))
    monkeypatch.setattr(bplan_by.time, "sleep", lambda s: None)
    return abrufe


def test_ausfaelle_und_wiederholung(tmp_path, dienste):
    stellen = {n: _stelle(n) for n in ("gut", "weg", "wackelig")}
    meta = bplan_by.herunterladen(tmp_path / "2026-01-01", stellen, gleichzeitig=3, ausfaelle=1)
    assert [e["anzahl"] for e in meta["quellen"].values()] == [1, 0, 1]
    assert dienste.count("weg") == 3
    with pytest.raises(RuntimeError):
        bplan_by.herunterladen(tmp_path / "neu" / "2026-01-01", stellen, gleichzeitig=3)


def test_letzter_abruf_gilt_weiter(tmp_path, dienste):
    alt = tmp_path / "2026-01-01"
    alt.mkdir()
    (alt / "weg.json.gz").write_bytes(gzip.compress(json.dumps([_f("alt")]).encode()))
    bplan_by.herunterladen(tmp_path / "2026-02-01", {"weg": _stelle("weg")})
    assert [k for k, *_ in bplan_by.features_lesen(tmp_path / "2026-02-01", {"weg": _stelle("weg")})] == ["weg:alt"]
