"""Koostab teate paberitest, mis viimase uuendusega lisandusid.

Kasutus: teade.py VANA_COMMIT KASUTAJA VÄLJUNDFAIL [proov]
"""
import json
import re
import subprocess
import sys
from pathlib import Path

LEHT = "https://mkm-ee.github.io/tootlikkuse-paberid/"


def ohutu(s):
    """Allikate tekst on andmed: ei mainimisi, HTML-i ega Markdowni."""
    s = re.sub(r"\s+", " ", s or "").strip()
    return re.sub(r"([\\`*_\[\]<>#|~])", r"\\\1", s).replace("@", "@\u200b")


def rida(p, pikk):
    link = re.sub(r"[<>\s]", "", p["link"])
    osad = [x for x in (p["allikas"], p["kuupaev"]) if x]
    r = f"- **[{ohutu(p['pealkiri'])}](<{link}>)** ({ohutu(', '.join(osad))})"
    if p["kokkuvote"]:
        r += "\n  " + ohutu(p["kokkuvote"])
    if pikk and p["eesti"]:
        r += "\n  Eesti vaates: " + ohutu(p["eesti"])
    return r


def vanad_lingid(commit):
    r = subprocess.run(["git", "show", f"{commit}:paberid.json"], capture_output=True, check=True)
    return {p["link"] for p in json.loads(r.stdout.decode("utf-8"))}


def torked():
    """Allikad, mida robot sel korral täielikult lugeda ei saanud."""
    f = Path("robot/kandidaadid.json")
    seis = json.loads(f.read_text("utf-8")).get("allikad", {}) if f.exists() else {}
    return [a for a, s in seis.items() if not s.startswith("ok")]


def koosta(uued, kasutaja):
    n = len(uued)
    blogid = [p for p in uued if p["allikas"] == "Blogid"]
    olulised = [p for p in uued if p["oluline"] and p not in blogid]
    muud = [p for p in uued if p not in blogid and p not in olulised]
    osad = [f"@{kasutaja}, lehele [Tootlikkuse paberid]({LEHT}) lisandus {n} {'kirje' if n == 1 else 'kirjet'}."]
    for nimi, hulk in (("Olulisemad", olulised), ("Muud asjakohased", muud), ("Blogid", blogid)):
        if hulk:
            osad.append(f"## {nimi}\n\n" + "\n".join(rida(p, nimi == "Olulisemad") for p in hulk))
    if torked():
        osad.append("Sel korral ei saanud täielikult lugeda: " + ohutu(", ".join(torked())) + ".")
    osad.append("Kokkuvõtted on koostanud Claude allikate annotatsioonide põhjal. Enne tsiteerimist ava originaal.")
    return "\n\n".join(osad) + "\n"


def main():
    commit, kasutaja, valjund = sys.argv[1:4]
    koik = json.loads(Path("paberid.json").read_text("utf-8"))
    vanad = vanad_lingid(commit)
    uued = [p for p in koik if p["link"] not in vanad]
    if not uued:
        print("Uusi pabereid pole, teadet ei saada")
        return
    proov = "Proov: " if "proov" in sys.argv[4:] else ""
    kuupaev = ".".join(reversed(max(p["nadal"] for p in uued).split("-")))
    pealkiri = f"{proov}Uued tootlikkuse paberid {kuupaev} ({len(uued)})"
    Path(valjund).write_text(koosta(uued, kasutaja), "utf-8", newline="\n")
    Path(valjund + ".pealkiri").write_text(pealkiri, "utf-8", newline="\n")
    print(pealkiri)


if __name__ == "__main__":
    main()
