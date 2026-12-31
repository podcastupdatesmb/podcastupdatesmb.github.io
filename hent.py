"""Læser de fire RSS-feeds og finder hver episodes mappe i dataprojektet.

    python hent.py DATA        # viser, hvad der mangler

En episode er færdig, når DATA/episoder/<podcast>/<dato titel>/Resumé.md findes.
Der er ingen database: mappens navn regnes ud fra feedets dato og titel.
"""
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

KODE = Path(__file__).resolve().parent
CFG = json.loads((KODE / "podcasts.json").read_text(encoding="utf-8"))
HEADERS = {"User-Agent": "Podcastresume/1.0 (privat brug)"}
NS = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"}
DK = ZoneInfo("Europe/Copenhagen")


def safe_name(s, maks=120):
    s = re.sub(r"[/\\:*?\"<>|\x00-\x1f]", " ", s)
    s = re.sub(r"[^\w\s\-–.,'&()!]", "", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:maks].strip() or "uden titel"


def _sek(v):
    try:
        s = 0
        for x in (v or "").strip().split(":"):
            s = s * 60 + float(x)
        return int(s) or None
    except ValueError:
        return None


def spring_over(ep):
    r = CFG["regler"]
    if ep["guid"] in CFG["spring_over"] or ep["episodetype"] in r["episodetyper"]:
        return True
    if any(o in ep["titel"].lower() for o in r["titelord"]):
        return True
    return bool(ep["varighed"] and ep["varighed"] < r["min_minutter"] * 60)


def feed(p):
    r = requests.get(p["feed"], headers=HEADERS, timeout=60)
    r.raise_for_status()
    eps = []
    for it in ET.fromstring(r.content).iter("item"):
        enc, pub = it.find("enclosure"), it.findtext("pubDate")
        if enc is None or not enc.get("url") or not pub:
            continue
        d = parsedate_to_datetime(pub)
        d = (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(DK)
        eps.append({
            "podcast": p, "guid": (it.findtext("guid") or enc.get("url")).strip(),
            "titel": (it.findtext("title") or "Uden titel").strip(), "dato": d.isoformat(timespec="seconds"),
            "lyd": enc.get("url"), "link": (it.findtext("link") or "").strip(),
            "varighed": _sek(it.findtext("itunes:duration", namespaces=NS)),
            "episodetype": (it.findtext("itunes:episodeType", namespaces=NS) or "full").strip().lower(),
        })
    return eps


def episoder(data):
    """Alle episoder siden 'fra', ældste først, med mappe og status."""
    ud = []
    for p in CFG["podcasts"]:
        eps = sorted((e for e in feed(p) if e["dato"][:10] >= CFG["fra"] and not spring_over(e)),
                     key=lambda e: (e["dato"], e["guid"]))
        brugt = set()
        for e in eps:
            navn = f"{e['dato'][:10]} {safe_name(e['titel'])}"
            if navn in brugt:                                  # to episoder med samme dato og titel
                navn += " " + hashlib.sha1(f"{p['id']}|{e['guid']}".encode()).hexdigest()[:6]
            brugt.add(navn)
            e["mappe"] = Path(data) / "episoder" / p["navn"] / navn
            e["status"] = ("færdig" if (e["mappe"] / "Resumé.md").exists() else
                           "mangler resumé" if (e["mappe"] / "Transskription.md").exists() else "ny")
            ud.append(e)
    return sorted(ud, key=lambda e: e["dato"])


if __name__ == "__main__":
    from collections import Counter
    eps = episoder(sys.argv[1])
    print(Counter(e["status"] for e in eps))
    for e in eps:
        if e["status"] != "færdig":
            print(f"  {e['status']:15} {e['podcast']['navn']}: {e['mappe'].name}")
