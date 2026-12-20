import httpx

from grundriss_importer import bplan_sh

FLAECHE = {"type": "Polygon", "coordinates": [[[9.6, 53.7], [9.7, 53.7], [9.7, 53.8], [9.6, 53.7]]]}
CC = "http://dcat-ap.de/def/licenses/cc-by/4.0"


def _eintrag(titel, lizenz, *dateien):
    return {"title": titel, "license_id": lizenz, "notes": "Rechtsverbindliche BPläne Stadt Elmshorn: Am Markt. Rechtswirksam seit: 25.11.1975",
            "resources": [{"url": f"https://x.de/{d}"} for d in dateien]}


def test_elmshorn():
    eintraege = [_eintrag("B-Plan - B 5 (1)", CC, "B5.geojson", "B5_O_S.pdf", "B5_O_P.pdf"),
                 _eintrag("B-Plan - B 6", CC, "B6_O_P.pdf"),
                 _eintrag("B-Plan - B 7", CC.replace("cc-by", "cc-by-nd"), "B7.geojson"),
                 _eintrag("Flächennutzungsplan", CC, "fnp.geojson")]

    def antwort(request):
        if request.url.path.endswith(".geojson"):
            return httpx.Response(200, json={"features": [{"geometry": FLAECHE, "properties": {}}] * 2})
        return httpx.Response(200, json={"result": {"count": len(eintraege), "results": eintraege}})

    with httpx.Client(transport=httpx.MockTransport(antwort)) as client:
        [(kennung, p, flaeche)] = bplan_sh._elmshorn(bplan_sh._elmshorn_holen(client))
    assert (kennung, p["name"], p["inkrafttretensDatum"], p["_dokument"]) == ("B 5 (1)", "B 5 (1) Am Markt", "1975-11-25", "https://x.de/B5_O_P.pdf")
    assert len(flaeche["geometries"]) == 2


def test_norderstedt():
    def f(**p):
        return {"geometry": FLAECHE, "properties": p}

    alt, neu = bplan_sh._norderstedt([
        f(name="S34-X", bezeich="Satzung nach 34 X", stand="Rechtskraft", datum="24.08.1994", layer="bplan_34", _urkunde=None),
        f(name="B364-00", bezeich="Bebaungsplan 364", stand="in Aufstellung", datum="04.06.2026", layer="bplan_iv")])
    assert (alt[1]["planArtWert"], alt[1]["inkrafttretensDatum"], alt[1]["_stand"]) == ("Innenbereichssatzung", "1994-08-24", "festgesetzt")
    assert (neu[1]["name"], neu[1]["inkrafttretensDatum"], neu[1]["_stand"]) == ("Bebauungsplan 364", None, "im_verfahren")


def test_aeltere_abrufe_ohne_staedte(tmp_path):
    assert list(bplan_sh.features_lesen(tmp_path)) == []
