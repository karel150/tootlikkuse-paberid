"""Proovikäivituse jaoks: unustab Arenguseire Keskuse ja Productivity Institute'i kirjed, et need tuleksid uuesti."""
import json
from pathlib import Path

KAUST = Path(__file__).resolve().parent
ALLIKAD = ("Arenguseire Keskus", "Productivity Institute")

nahtud = KAUST / "nahtud.json"
eemalda = ("ask:", "tpi:") + tuple(f"t|{a}|" for a in ALLIKAD)
nahtud.write_text(json.dumps([x for x in json.loads(nahtud.read_text("utf-8")) if not x.startswith(eemalda)]), "utf-8")
arhiiv = KAUST.parent / "paberid.json"
arhiiv.write_text(json.dumps([p for p in json.loads(arhiiv.read_text("utf-8")) if p["allikas"] not in ALLIKAD],
                             ensure_ascii=False), "utf-8")
