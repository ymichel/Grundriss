import gzip
import json

from grundriss_importer import bplan_rp

ISO = """<r xmlns:gmd="http://www.isotc211.org/2005/gmd" xmlns:gco="http://www.isotc211.org/2005/gco"><gmd:MD_Metadata>
<gmd:fileIdentifier><gco:CharacterString>u1</gco:CharacterString></gmd:fileIdentifier>
<gmd:identificationInfo><gmd:MD_DataIdentification><gmd:citation><gmd:CI_Citation><gmd:date><gmd:CI_Date>
<gmd:date><gco:Date>22.12.1995</gco:Date></gmd:date><gmd:dateType><gmd:CI_DateTypeCode codeListValue="publication"/></gmd:dateType>
</gmd:CI_Date></gmd:date></gmd:CI_Citation></gmd:citation>
<gmd:keyword><gco:CharacterString>Aussenbereichssatzung</gco:CharacterString></gmd:keyword>
<gmd:keyword><gco:CharacterString>Untergegangen</gco:CharacterString></gmd:keyword>
<gmd:otherConstraints><gco:CharacterString>Lizenz: cc-by-nc-nd-3.0 - Creative Commons</gco:CharacterString></gmd:otherConstraints>
</gmd:MD_DataIdentification></gmd:identificationInfo>
<gmd:URL>http://www.epsg-registry.org/</gmd:URL><gmd:URL>https://x.de/BPlan2/07143281_Oberahr/pdf/a.pdf</gmd:URL>
</gmd:MD_Metadata></r>"""


def test_metadaten():
    assert bplan_rp.metadaten(ISO.encode()) == {"u1": {
        "datum": "1995-12-22", "art": "Außenbereichssatzung", "stand": "ausser_kraft", "lizenz": "cc-by-nc-nd-3.0",
        "dokument": "https://x.de/BPlan2/07143281_Oberahr/pdf/a.pdf"}}
    assert bplan_rp._datum("1900-01-01") is None and bplan_rp._datum("2099-01-01") is None and bplan_rp._datum("1984-11-08") == "1984-11-08"


def test_plan():
    m = bplan_rp.metadaten(ISO.encode())["u1"]
    a = bplan_rp.plan("Auf den Püschen 1. Änderung  - Ortsgemeinde Oberahr", "Plan [BPlan.07143281.2.0]", "https://x/?id=BPlan.07143281.2.0", m)
    assert (a["_name"], a["_gemeinde"], a["nummer"], a["_lizenz"]) == ("Auf den Püschen 1. Änderung", "Oberahr", "07143281.2.0", "nur nicht kommerziell")
    a = bplan_rp.plan("Heinert - Trierer Weg 4. Änderung - Konz", "[BPlan.07235068.1.4]", "", {"lizenz": "dl-de-by-2.0"})
    assert a["_name"] == "Heinert - Trierer Weg 4. Änderung" and "_lizenz" not in a
    assert bplan_rp.plan("Beim Brunn - Nord", "Mannebach", "https://y/?gid=3", {})["_name"] == "Beim Brunn - Nord"


def test_flaechen_mit_gleicher_uuid_sind_ein_plan(tmp_path):
    eine = ('<g:bplan_polygon><g:geometry><gml:Polygon><gml:exterior><gml:LinearRing><gml:posList>0 0 1 0 1 1 0 0</gml:posList></gml:LinearRing>'
            '</gml:exterior></gml:Polygon></g:geometry><g:uuid>u1</g:uuid><g:title>A</g:title></g:bplan_polygon>')
    fnp = eine.replace("u1", "u2").replace(">A<", ">Flaechennutzungsplan VG X<")
    gml = f'<w xmlns:g="https://www.geoportal.rlp.de" xmlns:gml="http://www.opengis.net/gml/3.2">{eine * 2}{fnp}</w>'
    (tmp_path / "umringe.gml.gz").write_bytes(gzip.compress(gml.encode()))
    (tmp_path / "metadaten.json").write_text("{}")
    [(kennung, _, geo)] = list(bplan_rp.features_lesen(tmp_path))
    assert kennung == "u1" and len(json.loads(geo)["coordinates"]) == 2 and json.loads(geo)["coordinates"][0][0][0] == [0, 0]
