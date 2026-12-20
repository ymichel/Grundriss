import httpx

from grundriss_importer import boris

FLAECHE = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}


def leipzig(**p):
    [(kennung, a, _)] = boris.sn_leipzig([{"geometry": FLAECHE, "properties": {
        "objectid": 7, "wnum": "71300002", "brw": 100, "stag": "2026-01-01T00:00:00+01:00", "entw": "Baureifes Land   ", "nuta": "Wohnbaufläche   ", "bem": "---"} | p}])
    return kennung, a


def test_leipzig():
    kennung, a = leipzig(wgfz="1,0")
    assert (kennung, a["_stichtag"], a["_ez"], a["_code"], a["_nutzung"], a["_gfz"]) == ("L-71300002", "2026-01-01", "B", "W", "Wohnbaufläche", "1,0")
    assert "bem" not in a and "objectid" not in a
    a = leipzig(entw="Sonstige Flächen", nuta="Gemeinbedarfsfläche (kein Bauland)")[1]
    assert (a["_ez"], a["_code"]) == ("SF", "GF")
    a = leipzig(ergnuta="Bebaute Flächen im Außenbereich  ")[1]
    assert a["nutzung.ergaenzung"] == "ASB" and a["_nutzung"] == "Wohnbaufläche – Bebaute Flächen im Außenbereich"


def test_chemnitz():
    def zone(i, art, brw="120"):
        return {"geometry": FLAECHE, "properties": {"ID": i, "NUTZUNGSART": art, "BRW": brw, "STICHTAG": "01.01.2026", "WGFZ": " ", "FLAECHE": "900"}}
    z = {k: a for k, a, _ in boris.sn_chemnitz([zone(1, "WA"), zone(2, "SU-MI"), zone(3, "ASB"), zone(4, "GR", "0.83"), zone(5, "GAR"), zone(6, "SAN", None)])}
    assert list(z) == ["C-1", "C-2", "C-3", "C-4", "C-5"]  # Umriss des Sanierungsgebiets hat keinen Wert
    assert (z["C-1"]["_stichtag"], z["C-1"]["_nutzung"], z["C-1"]["_gfz"]) == ("2026-01-01", "allgemeines Wohngebiet (WA)", None)
    assert z["C-2"]["_code"] == "MI" and "Sanierung" in z["C-2"]["_name"]
    assert z["C-3"]["nutzung.ergaenzung"] == "ASB" and z["C-4"]["_ez"] == "LF"
    assert z["C-5"]["_code"] == "S-GAR"  # nicht G…, sonst zählte es als Gewerbe


def test_nur_jahrgaenge_beider_staedte():
    def antwort(r):
        if "leipzig" in r.url.host:
            return httpx.Response(200, text="<Name>OpenData:BRW_Zonen_2025</Name><Name>OpenData:BRW_Zonen_2026</Name><Name>OpenData:BRW_Zonen_2027</Name>")
        return httpx.Response(200, json={"services": [{"name": f"Bodenrichtwerte_{j}"} for j in (2024, 2025, 2026)]})
    with httpx.Client(transport=httpx.MockTransport(antwort)) as client:
        assert boris.sn_jahre(client) == [2025, 2026]
