"""Kogub IMF-i, Maailmapanga, OECD, Euroopa Komisjoni, JRC, Eesti Panga, Arenguseire Keskuse, Productivity Institute'i, ETLA, LSE CEP-i,
tootlikkuse nõukogude (Austria, Iirimaa, Läti) ja NEP-EFF-i uued tootlikkuse-teemalised paberid
ning Swiss Inclusive Productivity Monitori soovitatud paberid ja kolme blogi postitused.

  python koguja.py koguda      -> kirjutab kandidaadid.json (ainult seni nägemata paberid)
  python koguja.py lisada      -> liidab uued.json kirjed faili paberid.json
  python koguja.py kinnitada  -> märgib kandidaadid nähtuks (käivita pärast ülevaate valmimist)

Vaateaken on 35 päeva, sest allikad lisavad pabereid viitega; kordused välistab nahtud.json.
RePEci (IDEAS) sarjades on uus see paber, mida nimekirjas varem polnud.
"""
import datetime as dt
import html
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from pathlib import Path

KAUST = Path(__file__).resolve().parent
NAHTUD = KAUST / "nahtud.json"
KANDIDAADID = KAUST / "kandidaadid.json"
ARHIIV = KAUST.parent / "paberid.json"
PAEVI = 35
IDEAS = {"Euroopa Komisjon": ["euf/dispap", "euf/ecobri"],
         "JRC": ["ipt/termod", "ipt/iptwpa"],
         "Eesti Pank": ["eea/boewps"],
         "ETLA": ["rif/wpaper", "rif/report"],
         "LSE CEP": ["cep/cepdps"]}
BLOGID = {"Silicon Continent": "https://www.siliconcontinent.com/feed",
          "New Things Under the Sun": "https://www.newthingsunderthesun.com/rss.xml",
          "Agglomerations": "https://agglomerations.substack.com/feed"}
IDEAS_KORRAGA = 40      # detaillehti ühe allika kohta ühel käivitusel
IDEAS_ALGUSES = 10      # sarja esmakordsel lugemisel vaadatakse ainult uusimaid
ideas_lukk = threading.Lock()
crossref_lukk = threading.Lock()

TUGEV = re.compile(r"productiv|\bTFP\b|total factor|allocative efficiency|misallocation|tootlik|tööviljak", re.I)
NORK = re.compile(
    r"innovation|technology adoption|artificial intelligence|\bAI\b|digitali[sz]|automation|"
    r"firm dynamics|business dynamism|competitiveness|human capital|management practices|"
    r"structural reform|potential growth|intangible|R&D|economic growth", re.I)


def lae(url):
    if "api.crossref.org" in url:
        with crossref_lukk:  # üks päring korraga, muidu vastab Crossref veaga 429
            time.sleep(1)
            return json.loads(lae_tekst(url))
    return json.loads(lae_tekst(url))


def lae_tekst(url):
    for katse in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "paper-digest/1.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            if katse == 2 or getattr(e, "code", 0) == 404:
                raise
            time.sleep((10 if getattr(e, "code", 0) == 429 else 2) * (katse + 1))


def paranda_kodeering(m):
    try:
        return m[0].encode("cp1252").decode("utf-8")
    except UnicodeError:
        return m[0]


def puhas(s):
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    # NEP-i voos on osa märke topelt kodeeritud (â€™ asemel peab olema ’)
    s = re.sub(r"â..|Ã.", paranda_kodeering, s)
    return re.sub(r"\s+", " ", s).strip()


def crossref(allikas, prefiks, algus):
    read, kursor = [], "*"
    while True:
        q = urllib.parse.urlencode({
            "filter": f"from-created-date:{algus}", "rows": 500, "cursor": kursor,
            "select": "DOI,title,type,created,container-title,abstract,author"})
        m = lae(f"https://api.crossref.org/prefixes/{prefiks}/works?{q}")["message"]
        for w in m["items"]:
            # Peatükid, joonised ja ajakirjanumbrid ei ole omaette paberid
            if w["type"] in ("component", "book-chapter", "report-component", "journal-issue",
                             "journal", "dataset") or not w.get("title"):
                continue
            read.append({
                "id": w["DOI"].lower(), "allikas": allikas, "pealkiri": puhas(w["title"][0]),
                "sari": puhas((w.get("container-title") or [""])[0]),
                "autorid": [" ".join(filter(None, (a.get("given"), a.get("family"))))
                            for a in w.get("author", [])],
                "kuupaev": w["created"]["date-time"][:10],
                "link": "https://doi.org/" + w["DOI"], "kokkuvote": puhas(w.get("abstract"))})
        kursor = m.get("next-cursor")
        if len(m["items"]) < 500 or not kursor:
            return read


def maailmapank(algus):
    read, nihe = [], 0
    while True:
        q = urllib.parse.urlencode({
            "format": "json", "docty_exact": "Policy Research Working Paper", "strdate": algus,
            "rows": 100, "os": nihe, "srt": "docdt", "order": "desc",
            "fl": "docdt,display_title,abstracts,url,repnb,authr"})
        d = lae(f"https://search.worldbank.org/api/v3/wds?{q}")
        dokid = [v for k, v in d.get("documents", {}).items() if k != "facets"]
        for w in dokid:
            autorid = w.get("authors") or {}
            autorid = autorid.values() if isinstance(autorid, dict) else autorid
            read.append({
                "id": "wb:" + str(w.get("repnb") or w["id"]), "allikas": "Maailmapank",
                "pealkiri": puhas(w.get("display_title")),
                "sari": f"Policy Research Working Paper {w.get('repnb', '')}".strip(),
                "autorid": [a.get("author", "") for a in autorid if isinstance(a, dict)],
                "kuupaev": (w.get("docdt") or "")[:10],
                "link": (w.get("url") or "").replace("http://", "https://"),
                "kokkuvote": puhas((w.get("abstracts") or {}).get("cdata!"))})
        nihe += len(dokid)
        if not dokid or nihe >= int(d["total"]):
            return read


def nep_eff():
    s = lae_tekst("https://nep.repec.org/rss/nep-eff.rss.xml")
    number = re.search(r"<dc:date>([\d-]+)</dc:date>", s)
    read = []
    for i in re.findall(r"<rss:item[\s>].*?</rss:item>", s, re.S):
        def v(silt):
            return [puhas(x) for x in re.findall(rf"<{silt}>(.*?)</{silt}>", i, re.S)]
        link = v("rss:link")[0]
        read.append({
            "id": "repec:" + re.search(r"RePEc:([^&]+)", link)[1].lower(), "allikas": "NEP-EFF",
            "pealkiri": v("rss:title")[0], "sari": f"RePEci uudiskiri {number[1] if number else ''}".strip(),
            "autorid": v("dc:creator"), "kuupaev": (v("dc:date") or [""])[0], "link": link,
            "kokkuvote": (v("rss:description") or [""])[0]})
    return read


def ideas_leht(tee):
    with ideas_lukk:  # üks päring korraga, et mitte koormata RePEci
        time.sleep(0.5)
        return lae_tekst("https://ideas.repec.org" + tee)


def ideas(allikas, varem, vaadatud):
    """Tagastab (paberid, nimekirjas nähtud arv, hoiatus). Läbivaadatud id-d lisab hulka vaadatud."""
    read, kokku, hoiatus = [], 0, ""
    for sari in IDEAS[allikas]:
        leht = ideas_leht(f"/s/{sari}.html")
        plokid = re.split(r"<h3[^>]*>\s*(20\d\d)", leht)[1:]
        teed = [t for a, plokk in zip(plokid[::2], plokid[1::2]) if int(a) >= dt.date.today().year - 1
                for t in re.findall(r'<A HREF="(/p/[^"]+)\.html"', plokk, re.I)]
        teed = list(dict.fromkeys(teed))
        kokku += len(teed)
        if not teed:
            hoiatus = f"sarjast {sari} ei leitud ühtegi paberit"
            continue
        algus = "sari:" + sari not in varem
        uued = [t for t in teed if "repec:" + t[3:].replace("/", ":").lower() not in varem]
        if algus:
            vaadatud.update("repec:" + t[3:].replace("/", ":").lower() for t in uued[IDEAS_ALGUSES:])
            uued = uued[:IDEAS_ALGUSES]
        elif len(uued) > IDEAS_KORRAGA:
            hoiatus = f"sarjas {sari} on {len(uued)} uut, vaadati {IDEAS_KORRAGA}, ülejäänud järgmisel korral"
            uued = uued[:IDEAS_KORRAGA]
        piir = (dt.date.today() - dt.timedelta(days=183)).isoformat()[:7]
        for t in uued:
            try:
                m = dict(re.findall(r'<meta name="(citation_\w+)" content="([^"]*)"', ideas_leht(t + ".html"), re.I))
                pealkiri = puhas(m["citation_title"])
            except Exception:
                hoiatus = f"paberit {t} ei saanud lugeda, proovitakse järgmisel korral"
                continue
            pid = "repec:" + t[3:].replace("/", ":").lower()
            vaadatud.add(pid)
            kuupaev = m.get("citation_publication_date", "").replace("/", "-")
            if algus and kuupaev < piir:
                continue
            read.append({
                "id": pid, "allikas": allikas, "pealkiri": pealkiri,
                "sari": puhas(m.get("citation_journal_title")),
                "autorid": [puhas(a) for a in m.get("citation_authors", "").split(";")],
                "kuupaev": kuupaev, "link": "https://ideas.repec.org" + t + ".html",
                "kokkuvote": re.sub(r"^No abstract is available.*", "", puhas(m.get("citation_abstract")))})
        vaadatud.add("sari:" + sari)
    return read, kokku, hoiatus


def tpi(algus, varem):
    """Ühendkuningriigi Productivity Institute: Insights Papers (107) ja Working Papers (109)."""
    q = urllib.parse.urlencode({"publications_type": "107,109", "after": algus + "T00:00:00", "per_page": 100,
                                "_fields": "id,date,link,title,content"})
    kirjed = lae("https://www.productivity.ac.uk/wp-json/wp/v2/publications?" + q)
    read, hoiatus = [], ""
    for w in kirjed:
        pid = f"tpi:{w['id']}"
        if pid in varem:
            continue
        time.sleep(0.5)
        try:
            leht = lae_tekst(w["link"])  # autorid ja paberi number on ainult lehel endal
        except Exception:
            hoiatus = f"paberit {w['link']} ei saanud lugeda, proovitakse järgmisel korral"
            continue
        autorid = re.search(r"<h4>\s*Authors?\s*</h4>(.*?)</ul>", leht, re.S)
        number = re.search(r"Productivity (?:Insights?|Working) Papers? No\.?\s*\d+", puhas(leht))
        read.append({
            "id": pid, "allikas": "Productivity Institute", "pealkiri": puhas(w["title"]["rendered"]),
            "sari": number[0] if number else "The Productivity Institute",
            "autorid": [puhas(x) for x in re.findall(r"<li>(.*?)</li>", autorid[1], re.S)] if autorid else [],
            "kuupaev": w["date"][:10], "link": w["link"],
            "kokkuvote": re.sub(r"\s*Authors?:? [^.]{3,200}$", "", puhas(w["content"]["rendered"]))})
    return read, len(kirjed), hoiatus


def noukogud(varem, vaadatud):
    """Austria, Iirimaa ja Läti tootlikkuse nõukogud: uus on see, mida nende lehel varem polnud."""
    read, kokku, hoiatused = [], 0, []
    piir = (dt.date.today() - dt.timedelta(days=183)).isoformat()

    def lisa(riik, pealkiri, kuupaev, link, kokkuvote, sari):
        nonlocal kokku
        kokku += 1
        pid = f"{riik}:{Pealkirjad.votmed(pealkiri)[0]}"
        if pid in varem or any(p["id"] == pid for p in read):
            return
        # Esmakordsel lugemisel jäävad vanad väljaanded välja, edaspidi tuleb kaasa kõik lisandunu
        if "sari:noukogu/" + riik not in varem and (not kuupaev or kuupaev < piir[:len(kuupaev)]):
            vaadatud.add(pid)
            return
        if callable(kokkuvote):
            kokkuvote = kokkuvote()
        read.append({"id": pid, "allikas": "Tootlikkuse nõukogud", "pealkiri": pealkiri, "sari": sari,
                     "autorid": [], "kuupaev": kuupaev, "link": link, "kokkuvote": kokkuvote})

    def austria():
        juur = "https://produktivitaetsrat.at"
        for osa in ("productivity-report", "short-analyses", "reports", "research-papers"):
            time.sleep(0.5)
            leht = lae_tekst(f"{juur}/en/publications/{osa}.html")
            for plokk in re.split(r'<div class="wrapper">', leht)[1:]:
                pk = re.search(r"<h2[^>]*>(.*?)</h2>", plokk, re.S)
                fail = re.search(r'href="(/dam/[^"]+)"', plokk)
                if not pk or not fail:
                    continue
                aasta = re.search(r"Year of publication:\s*(20\d\d)", plokk)
                sisu = re.search(r'class="publication-description"[^>]*>(.*?)Year of publication', plokk, re.S)
                lisa("at", puhas(pk[1]), aasta[1] if aasta else "", juur + html.unescape(fail[1]),
                     puhas(sisu[1]) if sisu else "", "Austria tootlikkuse nõukogu")

    def iirimaa():
        juur = "https://www.competitiveness.ie"

        def voti(t):
            return re.sub(r"ncpc|bulletin|[\W_]+", "", t.lower())
        leht = lae_tekst(juur + "/publications/")
        uudised = {voti(puhas(t)): (juur + u, puhas(t)) for u, t in
                   re.findall(r'href="(/latest-news/[^"]+)"[^>]*>(.*?)</a>', leht, re.S)}
        kp = [(m.start(), dt.datetime.strptime(m[1], "%d %B %Y").date().isoformat())
              for m in re.finditer(r'date">\s*(\d{1,2} \w+ 20\d\d)\s*<', leht)]
        for m in re.finditer(r'href="(/media/[^"]+\.pdf)"[^>]*>(.*?)</a>', leht, re.S):
            pk = re.sub(r"^NCPC (?:Bulletin )?(?=Bulletin)", "", puhas(m[2]))
            if re.search(r"press release", pk, re.I):
                continue
            uudis, pk = uudised.get(voti(pk), ("", pk))

            def tutvustus(uudis=uudis):
                if not uudis:
                    return ""
                h = re.sub(r"<(script|style)\b.*?</\1>", " ", lae_tekst(uudis), flags=re.S)
                return puhas(h[h.find("</h1>"):].split("Related file")[0])[:3000]
            kuupaev = ([""] + [k for koht, k in kp if koht < m.start()])[-1]  # kuupäev on lingi ees
            lisa("ie", pk, kuupaev, uudis or juur + html.unescape(m[1]), tutvustus,
                 "Iirimaa konkurentsivõime ja tootlikkuse nõukogu (NCPC)")

    def lati():
        leht = lae_tekst("https://www.lvpeak.lu.lv/zinatniskie-projekti/latvijas-produktivitates-zinojums/")
        for u, t in re.findall(r'href="([^"]+\.pdf)"[^>]*>(.*?)</a>', leht, re.S):
            aasta = re.search(r"produktivitātes ziņojums (20\d\d)", puhas(t), re.I)
            if aasta:
                lisa("lv", f"Latvijas produktivitātes ziņojums {aasta[1]}", aasta[1],
                     urllib.parse.urljoin("https://www.lvpeak.lu.lv/", html.unescape(u)), "", "Läti tootlikkuse nõukogu (LV PEAK)")

    for riik, nimi, f in (("at", "Austria", austria), ("ie", "Iirimaa", iirimaa), ("lv", "Läti", lati)):
        enne = kokku
        try:
            f()
            if kokku == enne:
                hoiatused.append(f"{nimi} nõukogu lehelt ei leitud ühtegi väljaannet")
            else:
                vaadatud.add("sari:noukogu/" + riik)
        except Exception as e:
            hoiatused.append(f"{nimi} nõukogu lehte ei saanud lugeda ({type(e).__name__})")
    return read, kokku, "; ".join(hoiatused)


def arenguseire(varem, vaadatud):
    """Arenguseire Keskuse raportid (20 uusimat); teema otsustab ülevaate koostaja."""
    algus, read, kokku = "sari:arenguseire" not in varem, [], 0
    piir = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    for leht in (1, 2):
        voog = ET.fromstring(lae_tekst(f"https://arenguseire.ee/raportid/feed/?paged={leht}"))
        for i in voog.iter("item"):
            kokku += 1
            link, pid = i.findtext("link"), "ask:" + i.findtext("link")
            kuupaev = parsedate_to_datetime(i.findtext("pubDate")).date().isoformat()
            if pid in varem:
                continue
            if algus and kuupaev < piir:
                vaadatud.add(pid)
                continue
            sisu = i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or i.findtext("description")
            read.append({"id": pid, "allikas": "Arenguseire Keskus", "pealkiri": puhas(i.findtext("title")),
                         "sari": "Arenguseire Keskuse raportid", "autorid": [], "kuupaev": kuupaev, "link": link,
                         "kokkuvote": puhas(sisu)[:5000]})
        time.sleep(0.5)
    if kokku:
        vaadatud.add("sari:arenguseire")
    return read, kokku, ""


def blogid(algus):
    """Blogipostitused, mis räägivad tootlikkusest (New Things Under the Sun kõik: voos pole sisu)."""
    read, kokku, hoiatused = [], 0, []
    for blogi, voog in BLOGID.items():
        try:
            kirjed = list(ET.fromstring(lae_tekst(voog)).iter("item"))
        except Exception as e:
            hoiatused.append(f"{blogi}: {type(e).__name__}")
            continue
        kokku += len(kirjed)
        for i in kirjed:
            kuupaev = parsedate_to_datetime(i.findtext("pubDate")).date().isoformat()
            pealkiri, lyhi = puhas(i.findtext("title")), puhas(i.findtext("description"))
            sisu = puhas(i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded"))
            teema = TUGEV.search(pealkiri + " " + lyhi) or len(TUGEV.findall(sisu)) >= 3
            if kuupaev < algus or sisu and not teema:
                continue
            read.append({"id": "blogi:" + i.findtext("link"), "allikas": "Blogid", "pealkiri": pealkiri, "sari": blogi,
                         "autorid": [puhas(i.findtext("{http://purl.org/dc/elements/1.1/}creator"))],
                         "kuupaev": kuupaev, "link": i.findtext("link"),
                         "kokkuvote": (lyhi + " " + sisu[:5000]).strip()})
    return read, kokku, "; ".join(hoiatused)


def crossref_vaste(link, pealkiri, autorid):
    """Leiab soovitatud paberi Crossrefist: lingi järgi või pealkirja ja autori järgi."""
    doi = re.search(r"10\.\d{4,9}/[^?#\s]+", link)
    ssrn = re.search(r"ssrn\.com/.*abstract_id=(\d+)", link)
    pii = re.search(r"sciencedirect\.com/.*/pii/(\w+)", link)
    if doi or ssrn:
        doi = doi[0] if doi else "10.2139/ssrn." + ssrn[1]
        try:
            return lae("https://api.crossref.org/works/" + urllib.parse.quote(doi))["message"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            return None
    if pii:
        q = {"filter": "alternative-id:" + pii[1], "rows": 1}
    elif pealkiri:
        q = {"query.bibliographic": pealkiri, "rows": 5}
    else:
        return None
    vasted = lae("https://api.crossref.org/works?" + urllib.parse.urlencode(q))["message"]["items"]
    if pii:
        return vasted[0] if vasted else None
    tais, pea = Pealkirjad.votmed(pealkiri)
    for w in vasted:
        if w["type"] in ("component", "book-chapter", "report-component") or not w.get("title"):
            continue
        t = Pealkirjad.votmed(puhas(w["title"][0]))[0]
        nimed = [n["family"].lower() for n in w.get("author", []) if n.get("family")]
        if t == tais and not nimed or t in (tais, pea) and any(n in autorid.lower() for n in nimed):
            return w
    return None


def monitor(varem):
    """Swiss Inclusive Productivity Monitori ülevaadetes soovitatud paberid (raamatud jäävad välja)."""
    voog = ET.fromstring(lae_tekst("https://incprodmonitor.substack.com/feed"))
    leitud, hoiatus, postitusi = {}, "", 0
    for i in voog.iter("item"):
        if "Updates" not in (i.findtext("title") or ""):
            continue
        postitusi += 1
        paev = parsedate_to_datetime(i.findtext("pubDate")).date().isoformat()
        sisu = i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
        loigud = re.findall(r"<(p|h\d|li|blockquote)\b[^>]*>(.*?)</\1>", sisu, re.S)
        for n, (_, loik) in enumerate(loigud):
            for m in re.finditer(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', loik, re.S):
                link, tekst, jarg = html.unescape(m[1]), puhas(m[2]), puhas(loik[m.end():])
                if re.search(r"substack|amazon\.|link\.amazon|amzn\.|forms\.|paypal|prod-mon", link):
                    continue
                autor = re.match(r'["“”\s]*by (.+?)(?:\.\s*["“”](.*)|\.?)$', jarg, re.S)
                if autor:
                    kokkuvote = (autor[2] or "").strip(' "“”')
                    if not kokkuvote and n + 1 < len(loigud) and loigud[n + 1][0] == "blockquote":
                        kokkuvote = puhas(loigud[n + 1][1])
                    k = leitud.setdefault(Pealkirjad.votmed(tekst)[0], {
                        "pealkiri": tekst, "autorid": autor[1], "link": link, "kokkuvote": ""})
                    # Tsitaadi järel on vahel kriipsurida ja toimetuse enda jutt
                    kokkuvote = re.split(r'["“”]?\s*-{4,}', kokkuvote)[0].strip()
                    k["kokkuvote"] = max(k["kokkuvote"], kokkuvote, key=len)
                elif re.search(r"\bpaper\b", tekst, re.I):
                    k = leitud.setdefault(link, {"pealkiri": "", "autorid": "", "link": link, "kokkuvote": ""})
                else:
                    continue
                k["paev"] = paev  # voog algab uusimast, seega jääb alles esimene soovitamine
    read = []
    piir = (dt.date.today() - dt.timedelta(days=183)).isoformat()
    for voti, k in leitud.items():
        if "sipm:" + voti in varem:
            continue
        try:
            w = crossref_vaste(k["link"], k["pealkiri"], k["autorid"])
        except Exception:
            hoiatus = f"{k['link']} andmeid ei saanud lugeda, proovitakse järgmisel korral"
            continue
        if not w and not k["pealkiri"]:
            continue  # veebinari link, mille pealkirja ei saa kindlaks teha
        w = w or {}
        kuupaev = w["created"]["date-time"][:10] if w else k["paev"]
        if kuupaev < piir:
            continue
        valjaanne = puhas((w.get("container-title") or [""])[0])
        read.append({
            "id": "sipm:" + voti, "doi": w.get("DOI", "").lower(), "allikas": "Swiss IP Monitor",
            "pealkiri": k["pealkiri"] or puhas(w["title"][0]),
            "sari": (valjaanne + ", " if valjaanne else "") + "soovitas Swiss Inclusive Productivity Monitor"
                    + ("" if w else " (soovitamise kuupäev)"),
            "autorid": [" ".join(filter(None, (a.get("given"), a.get("family")))) for a in w.get("author", [])]
                       or [a for a in re.split(r",\s*(?:and\s+)?|\s+and\s+", re.sub(r"\s*\(.*?\)", "", k["autorid"])) if a],
            "kuupaev": kuupaev, "link": "https://doi.org/" + w["DOI"] if w else k["link"].replace("http://", "https://"),
            "kokkuvote": puhas(w.get("abstract")) or k["kokkuvote"]})
    if not postitusi:
        hoiatus = "voos ei olnud ühtegi Updates-postitust"
    return read, len(leitud), hoiatus


class Pealkirjad:
    """Leiab sama paberi teisest allikast, ka siis, kui ühel on alapealkiri ja teisel mitte."""

    def __init__(self):
        self.koht = {}

    @staticmethod
    def votmed(pealkiri):
        def lihtne(s):
            return re.sub(r"[\W_]+", " ", s.lower()).strip()
        taiend = ":" in pealkiri
        return lihtne(pealkiri), lihtne(pealkiri.split(":")[0]) if taiend else None

    def lisa(self, allikas, pealkiri, pid):
        tais, pea = self.votmed(pealkiri)
        self.koht.setdefault(("tais", tais), {})[allikas] = pid
        if pea:
            self.koht.setdefault(("pea", pea), {})[allikas] = pid

    def leia(self, allikas, pealkiri):
        tais, pea = self.votmed(pealkiri)
        for liik, v in (("tais", tais), ("pea", tais), ("tais", pea)):
            # Lühikesed pealkirjad (nt "Hungary") korduvad ka eri paberitel
            if v and len(v) >= 20:
                for a, pid in self.koht.get((liik, v), {}).items():
                    if a != allikas:
                        return pid
        return None


def hinda(p):
    if p["allikas"] == "NEP-EFF":
        return "tugev" if TUGEV.search(p["pealkiri"]) else "keskmine"
    if TUGEV.search(p["pealkiri"]):
        return "tugev"
    if TUGEV.search(p["kokkuvote"]):
        return "keskmine"
    if NORK.search(p["pealkiri"]) and p["allikas"] not in ("JRC", "LSE CEP"):
        return "nork"
    if p["allikas"] in ("Euroopa Komisjon", "Eesti Pank", "Productivity Institute", "Swiss IP Monitor",
                        "Tootlikkuse nõukogud", "Arenguseire Keskus", "Blogid"):
        return "nork"  # väikesed sarjad: teema otsustab ülevaate koostaja
    # Kokkuvõtteta (peamiselt OECD) paberi teemat ei saa sõnaotsinguga välistada
    return None if p["kokkuvote"] else "hindamata"


def nahtud():
    return set(json.loads(NAHTUD.read_text("utf-8"))) if NAHTUD.exists() else set()


def koguda():
    algus = (dt.date.today() - dt.timedelta(days=PAEVI)).isoformat()
    tood = {"IMF": lambda: crossref("IMF", "10.5089", algus),
            "OECD": lambda: crossref("OECD", "10.1787", algus),
            "Maailmapank": lambda: maailmapank(algus)}
    varem, valik, seis, vaadatud, pealkirjad = nahtud(), {}, {}, set(), Pealkirjad()
    for t in varem:
        if t.startswith("t|"):
            _, a, pk = t.split("|", 2)
            pealkirjad.lisa(a, pk, "varem")
    arhiiv = ARHIIV
    for p in json.loads(arhiiv.read_text("utf-8")) if arhiiv.exists() else []:
        pealkirjad.lisa(p["allikas"], p["pealkiri"], "varem")
    for a in IDEAS:
        tood[a] = lambda a=a: ideas(a, varem, vaadatud)
    tood["Productivity Institute"] = lambda: tpi(algus, varem)
    tood["Tootlikkuse nõukogud"] = lambda: noukogud(varem, vaadatud)
    tood["Arenguseire Keskus"] = lambda: arenguseire(varem, vaadatud)
    tood["Blogid"] = lambda: blogid(algus)
    tood["NEP-EFF"] = nep_eff  # viimasena: korduse korral jääb alles algallika kirje
    tood["Swiss IP Monitor"] = lambda: monitor(varem)
    with ThreadPoolExecutor(len(tood)) as ex:
        for nimi, f in {n: ex.submit(t) for n, t in tood.items()}.items():
            try:
                koik = f.result()
                koik, arv, hoiatus = koik if isinstance(koik, tuple) else (koik, len(koik), "")
                uued = kordusi = 0
                for p in koik:
                    if p["id"] in varem or p["id"] in valik:
                        continue
                    if p.get("doi") and p["doi"] in varem:
                        vaadatud.add(p["id"])  # IMF-i või OECD kaudu juba läbi vaadatud
                        kordusi += 1
                        continue
                    vaste = p.get("doi") if p.get("doi") in valik else None
                    vaste = vaste or pealkirjad.leia(p["allikas"], p["pealkiri"])
                    if vaste:
                        # Sama paber juba valikus: võta sealt puuduv annotatsioon
                        teine = valik.get(vaste)
                        if teine and not teine["kokkuvote"]:
                            teine["kokkuvote"] = p["kokkuvote"]
                            teine["seos"] = hinda(teine) or "nork"
                        vaadatud.add(p["id"])
                        kordusi += 1
                        continue
                    p["seos"] = hinda(p)
                    if p["seos"]:
                        valik[p["id"]] = p
                        pealkirjad.lisa(p["allikas"], p["pealkiri"], p["id"])
                        uued += 1
                seis[nimi] = f"ok: vaadati {arv}, uusi kandidaate {uued}, kordusi {kordusi}"
                if hoiatus:
                    seis[nimi] = f"HOIATUS: {hoiatus} (uusi kandidaate {uued})"
                if not arv and not hoiatus and nimi not in ("Swiss IP Monitor", "Productivity Institute"):
                    seis[nimi] = "HOIATUS: allikas ei andnud ühtegi paberit"
            except Exception as e:
                seis[nimi] = f"VIGA: {type(e).__name__}: {e}"
    jark = {"tugev": 0, "keskmine": 1, "nork": 2, "hindamata": 3}
    paberid = sorted(valik.values(), key=lambda p: p["kuupaev"], reverse=True)
    paberid.sort(key=lambda p: jark[p["seos"]])
    KANDIDAADID.write_text(json.dumps(
        {"kogutud": dt.date.today().isoformat(), "alates": algus, "allikad": seis,
         "vaadatud": sorted(vaadatud), "paberid": paberid}, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(seis, ensure_ascii=False, indent=1))
    print("Kandidaate:", len(paberid))
    vigu = sum(x.startswith("VIGA") for x in seis.values())
    for nimi, x in seis.items():
        if not x.startswith("ok"):
            print(f"::warning::{nimi}: {x}")
    if vigu * 2 > len(seis):
        sys.exit(f"VIGA: {vigu} allikat {len(seis)}-st ei vastanud, uuendus jääb ära")


def kinnitada():
    d = json.loads(KANDIDAADID.read_text("utf-8"))
    uued = {p["id"] for p in d["paberid"]}
    koik = nahtud() | uued | set(d.get("vaadatud", []))
    koik |= {f"t|{p['allikas']}|{p['pealkiri']}" for p in d["paberid"]}
    NAHTUD.write_text(json.dumps(sorted(koik), indent=0), "utf-8")
    print(f"Nähtuks märgitud {len(uued)}, kokku {len(koik)}")


def lisada():
    """Liidab uued.json kirjed lehe arhiivi; vigase sisendi korral ei muuda midagi."""
    arhiiv = ARHIIV
    vanad = json.loads(arhiiv.read_text("utf-8"))
    lubatud = {p["link"]: p for p in json.loads(KANDIDAADID.read_text("utf-8"))["paberid"]}
    olemas, lisa = {p["link"] for p in vanad}, []
    for u in json.loads((KAUST / "uued.json").read_text("utf-8-sig")):
        k = lubatud.get(u["link"])
        if not k:
            sys.exit(f"VIGA: link puudub kandidaatide seas: {u['link']}")
        if not isinstance(u["oluline"], bool) or not u["teemad"] or not isinstance(u["teemad"], list):
            sys.exit(f"VIGA: vigane oluline või teemad: {u['link']}")
        if u["link"] in olemas:
            continue
        olemas.add(u["link"])
        # Faktiväljad tulevad allikast, ainult hinnang ja tekst ülevaatest
        lisa.append({"nadal": dt.date.today().isoformat(), "oluline": u["oluline"],
                     "allikas": k["allikas"], "sari": k["sari"], "kuupaev": k["kuupaev"],
                     "pealkiri": k["pealkiri"].replace(" : ", ": "),
                     "autorid": ", ".join(a for a in k["autorid"] if a), "link": k["link"],
                     "kokkuvote": u.get("kokkuvote", ""), "eesti": u.get("eesti", ""),
                     "teemad": u["teemad"]})
    read = ",\n".join(json.dumps(p, ensure_ascii=False) for p in lisa + vanad)
    ajutine = arhiiv.with_suffix(".tmp")
    ajutine.write_text("[\n" + read + "\n]\n", "utf-8")
    ajutine.replace(arhiiv)
    print(f"Lisatud {len(lisa)}, arhiivis kokku {len(lisa) + len(vanad)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    {"koguda": koguda, "lisada": lisada, "kinnitada": kinnitada}[sys.argv[1]]()
