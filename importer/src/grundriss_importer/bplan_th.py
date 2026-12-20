"""Bebauungspläne Thüringen: landesweiter Dienst mit den Plänen und Satzungen der meldenden Kommunen, CC BY 4.0.
Die GRZ steht nur in den Planurkunden.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from functools import partial

from . import bplan_by
from .bplan_by import Plan, Stelle, _datum, _wfs
from .bplan_sn import gml_lesen

URL = "https://www.geoproxy.geoportal-th.de/geoproxy/services/kommunal/komm_wfs"
TYP = "kommunal:komm_bp"
QUELLENANGABE = "© GDI-Th, Kommunen in Thüringen, Bebauungspläne, CC BY 4.0, Daten bearbeitet"
# Datum der letzten Prüfung und Verweise: ändern sich ohne Änderung am Plan
WEG = ("Daten_geprueft", "Objekt_geaendert", "Weitere_Informationen")


def _plaene(features: list[dict]) -> Iterator[Plan]:
    """Die Kennung des Dienstes ist nur eine laufende Nummer, deshalb bestimmen Gemeinde, Name, Art und Datum den Plan."""
    for f in features:
        p = f["properties"]
        stand, kraft, ende = p.get("Rechtsstand") or "4000", _datum(p.get("Datum_Rechtskraft")), _datum(p.get("Datum_Aufhebung"))
        # Aufgehobene Pläne behalten im Dienst den Stand „Inkraftgetreten“; gleiches Datum bei beidem ist ein Versehen
        aus = stand.startswith("50") or bool(ende and ende != kraft and ende <= date.today().isoformat())
        schluessel = ":".join(p.get(k) or "" for k in ("Gemeinde", "Name", "Planart", "Datum_Rechtskraft"))
        yield schluessel, {
            **{k: v for k, v in p.items() if k not in WEG}, "_name": " ".join((p.get("Name") or "ohne Namen").split()),
            "_gemeinde": p.get("Gemeinde"), "_art": p.get("Planart_Beschreibung") or "Bebauungsplan", "_datum": kraft,
            "_stand": "ausser_kraft" if aus else "im_verfahren" if stand < "4" else "festgesetzt",
            "_inhalt": "teilweise aufgehoben" if stand.startswith("45") else None, "_dokument": p.get("Planunterlagen")}, f["geometry"]


STELLEN = {"thueringen": Stelle(URL, _wfs(TYP), 25832, _plaene, format=gml_lesen, seiten=("count", "startIndex", 1000))}
herunterladen = partial(bplan_by.herunterladen, stellen=STELLEN)
features_lesen = partial(bplan_by.features_lesen, stellen=STELLEN)
