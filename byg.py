"""Bygger siden (index.html) ud fra dataprojektet.

    python byg.py DATA UD.html

DATA/episoder/<podcast>/<dato titel>/Resumé.md   -> fanen "Hver podcast"
DATA/sammenligninger/<år>-<uge>.json             -> fanen "Sammenligning"

Siden virker uden scripts: faner og ugevælger er radioknapper og CSS.
Et lille script åbner episoden, når man trykker på et tidspunkt i sammenligningen.
Kun Resumé.md og sammenligningerne kommer med. Udskrifterne bruges kun til episodens link.
"""
import html
import json
import re
import sys
from datetime import date
from pathlib import Path

PODS = json.loads((Path(__file__).resolve().parent / "podcasts.json").read_text(encoding="utf-8"))["podcasts"]
NAVN = {p["kort"]: p["navn"] for p in PODS}
KORT = {p["navn"]: p["kort"] for p in PODS}
ORDEN = ["SP", "BB", "BI", "MK"]
ENIGHED = ["Enige", "Uenige", "Delte meninger"]
MDR = ["jan.", "feb.", "marts", "april", "maj", "juni", "juli", "aug.", "sep.", "okt.", "nov.", "dec."]
DAG = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"]


def esc(s):
    return html.escape(str(s), quote=False)


def rich(s):
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(s))


def dag(s):
    return date(*map(int, s.split("-")))


def dato(s, ugedag=False):
    d = dag(s)
    return (DAG[d.weekday()] + " " if ugedag else "") + f"{d.day}. {MDR[d.month - 1]}"


def periode(datoer):
    a, b = dag(min(datoer)), dag(max(datoer))
    if a == b:
        return f"{a.day}. {MDR[a.month - 1]}"
    if a.month == b.month:
        return f"{a.day}.–{b.day}. {MDR[b.month - 1]}"
    return f"{a.day}. {MDR[a.month - 1]}–{b.day}. {MDR[b.month - 1]}"


def minutter(t):
    h, m = map(int, t.split(":")[:2])
    n = h * 60 + m
    return f"{n} min. inde" if n else "fra starten"


# ---------- læs dataprojektet ----------

def les_resume(mappe):
    r = (mappe / "Resumé.md").read_text(encoding="utf-8")
    m = re.match(r"# (.+) \((\d{4}-\d\d-\d\d)\)\n\n\*(.+?)\*\n", r)
    if not m:
        raise ValueError(f"{mappe}: Resumé.md mangler overskrift eller metalinje")
    titel, d, meta = m[1], m[2], m[3]
    meta = re.sub(r"^[^·]+· ", "", meta)
    link = ""
    t = mappe / "Transskription.md"
    if t.exists():
        with t.open(encoding="utf-8") as f:
            for _ in range(4):
                lm = re.search(r"\[Afsnit\]\(([^)]*)\)", f.readline())
                if lm:
                    link = lm[1]
                    break
    blokke = re.split(r"\n## ", r)[1:]
    k, s = [], []
    for b in blokke:
        navn, _, krop = b.partition("\n")
        navn, linjer = navn.strip(), krop.strip("\n").splitlines()
        if navn == "Kort fortalt":
            k = [x[2:].strip() for x in linjer if x.startswith("- ")]
            continue
        dele, afsn = [], []
        for x in linjer + [""]:
            if x.startswith("|"):
                if not re.match(r"^\|[\s:|-]+\|$", x):
                    celler = [c.strip() for c in x.strip().strip("|").split("|")]
                    dele.append(["h" if not any(d[0] in "hr" for d in dele[-1:]) else "r", *celler])
                continue
            punkt = re.match(r"^(?:- |\d+\. )(.*)", x)
            if punkt:
                if afsn:
                    dele.append(["p", " ".join(afsn)])
                    afsn = []
                dele.append(["b", punkt[1].strip()])
            elif x.strip():
                afsn.append(x.strip())
            elif afsn:
                dele.append(["p", " ".join(afsn)])
                afsn = []
        s.append([navn, dele])
    return {"d": d, "t": titel, "m": meta, "l": link, "k": k, "s": s}


def les_data(data):
    eps = []
    for pmappe in sorted((data / "episoder").iterdir()):
        if pmappe.name not in KORT:
            continue
        p = KORT[pmappe.name]
        for em in sorted(x for x in pmappe.iterdir() if (x / "Resumé.md").exists()):
            e = les_resume(em)
            e.update(p=p, ref=f"{pmappe.name}/{em.name}", mappedato=em.name[:10])
            eps.append(e)
    # id: podcast + MMDD, og a/b/c ved flere samme dag (mappenavnenes rækkefølge)
    grp = {}
    for e in eps:
        grp.setdefault((e["p"], e["mappedato"]), []).append(e)
    for (p, d), g in grp.items():
        for i, e in enumerate(g):
            e["id"] = p + d[5:7] + d[8:10] + ("abcdefghij"[i] if len(g) > 1 else "")
    for e in eps:
        y, w, _ = dag(e["d"]).isocalendar()
        e["uge"] = (y, w)
    uger = {}
    for f in sorted((data / "sammenligninger").glob("*.json")):
        y, w = map(int, f.stem.split("-"))
        uger[(y, w)] = json.loads(f.read_text(encoding="utf-8"))
    return eps, uger


# ---------- HTML ----------

def afsnit(sektion):
    titel, linjer = sektion
    o, ul = [f"<h4>{esc(titel)}</h4>"], False
    for k, *c in linjer:
        if ul and k != "b":
            o.append("</ul>")
            ul = False
        if k == "b":
            if not ul:
                o.append("<ul>")
                ul = True
            o.append(f"<li>{rich(c[0])}</li>")
        elif k == "p":
            o.append(f"<p>{rich(c[0])}</p>")
        else:
            cls = "row head" if k == "h" else "row"
            o.append(f'<div class="{cls}">' + "".join(
                f"<b>{rich(x)}</b>" if i == 0 else f"<span>{rich(x)}</span>" for i, x in enumerate(c)) + "</div>")
    if ul:
        o.append("</ul>")
    return "".join(o)


def link(e):
    if not e["l"]:
        return '<span class="who">Søg på titlen i din podcast-app</span>'
    tekst = "Find afsnittet hos Radio 4" if "radio4.dk" in e["l"] else "Hør afsnittet"
    return f'<a href="{html.escape(e["l"])}" rel="noopener">{tekst}</a>'


def episode(e):
    return (f'<article class="ep" id="ep-{e["id"]}"><p class="date">{dato(e["d"], True)}</p>'
            f'<h3 class="t">{esc(e["t"])}</h3><p class="who">{esc(e["m"])}</p>'
            f'<ul class="say">{"".join(f"<li>{rich(x)}</li>" for x in e["k"])}</ul>'
            f'<div class="act">{link(e)}</div>'
            f'<details><summary>Flere detaljer med tidspunkter (timer:minutter)</summary>'
            f'<div>{"".join(afsnit(s) for s in e["s"])}</div></details></article>')


def uid(u):
    return f"{u[0]}{u[1]:02d}"


def hver_podcast(u, eps, nyeste):
    w = u[1]
    o = [f'<div class="u u{uid(u)}"><div class="hop">'
         + "".join(f'<a class="{p}" href="#pod{uid(u)}-{p}">{NAVN[p]}</a>' for p in ORDEN) + "</div>"]
    for p in ORDEN:
        a = [e for e in eps if e["uge"] == u and e["p"] == p]
        antal = "1 episode" if len(a) == 1 else f"{len(a)} episoder"
        o.append(f'<section class="pod {p}" id="pod{uid(u)}-{p}"><h2>{NAVN[p]}: uge {w}<span>{antal}</span></h2>')
        o.append("".join(episode(e) for e in a) if a else
                 f'<p class="none">Der er ingen episode fra uge {w}{" endnu" if nyeste else ""}.</p>')
        o.append("</section>")
    return "".join(o) + "</div>"


def sammenligning(u, info, byref):
    w = u[1]
    o = [f'<div class="u u{uid(u)}"><h2>Uge {w}: Det talte flere om</h2>']
    if not info:
        return o[0] + '<p class="lead">Sammenligningen for ugen er ikke skrevet endnu.</p></div>'
    o.append(f'<p class="lead">{esc(info["lead"])}</p>')
    for emne in info["emner"]:
        o.append(f'<article class="topic"><h3>{esc(emne["emne"])}'
                 f'<span class="kind k{ENIGHED.index(emne["enighed"])}">{emne["enighed"]}</span></h3>')
        for x in emne["udsagn"]:
            e = byref.get(x["episode"])
            if e is None:
                continue                                   # episoden findes ikke (længere): udelad udsagnet
            o.append(f'<div class="st {e["p"]}"><div><span class="tag">{NAVN[e["p"]]}</span></div>'
                     f'<p>{esc(x["tekst"])}</p><label class="til" data-ep="{e["id"]}" for="v1">'
                     f'Episode {dato(e["d"])}<br/>{minutter(x["tid"])}</label></div>')
        o.append("</article>")
    return "".join(o) + "</div>"


CSS_TOP = """:root{color-scheme:light;--bg:#fff;--ink:#0b0d14;--soft:#4a5068;--zone:#eef2ff;--line:#cfd7f5;--top:#1240e0;--link:#1240e0}

*{box-sizing:border-box;min-width:0}html{scroll-padding-top:90px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Inter,system-ui,sans-serif;overflow-x:clip}
h1,h2,h3,h4{font-family:"Space Grotesk",Inter,sans-serif;font-weight:600;line-height:1.15;margin:0;text-wrap:balance}
p,ul{margin:0}ul{padding:0;list-style:none}a{color:var(--link)}
button{font:inherit;color:inherit;cursor:pointer;min-height:44px}
:focus-visible{outline:3px solid #ffb000;outline-offset:2px}
.pad{padding-inline:max(5vw,16px)}.in{max-width:1080px;margin:auto}[hidden]{display:none!important}
.MK{--c:#1240e0}.SP{--c:#c71d66}.BB{--c:#b8400a}.BI{--c:#0b7267}
.tag{display:inline-block;padding:1px 9px;border-radius:3px;background:var(--c);color:#fff;font-size:14px;font-weight:600}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}


header{background:var(--top);color:#fff;padding-top:22px}
header h1{font-size:clamp(28px,4vw,40px)}
#view{display:flex;gap:4px;margin-top:18px}
#view label{flex:0 1 270px;border:0;background:#0d31b4;color:#fff;padding:12px 18px;border-radius:4px 4px 0 0;text-align:left;font:600 19px/1.2 "Space Grotesk",sans-serif}
#view small{display:block;font:400 14px/1.3 Inter,sans-serif;color:#dbe3ff;margin-top:3px}

#bar{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding-block:12px}
#uger{display:flex;gap:8px;overflow-x:auto;scrollbar-width:none}
#uger label{flex:none;border:2px solid var(--line);background:var(--bg);border-radius:4px;padding:5px 14px;text-align:left;line-height:1.25;font-weight:600}
#uger small{display:block;font-weight:400;font-size:13px;color:var(--soft)}



main{padding-block:28px 56px}
.hop{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:28px}
.hop a{border:2px solid var(--c);background:transparent;border-radius:4px;padding:5px 14px;font-weight:600}
.pod{margin-bottom:48px;scroll-margin-top:90px}
.pod>h2{background:var(--c);color:#fff;padding:14px 20px;font-size:clamp(22px,3vw,28px);display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 20px;align-items:baseline}
.pod>h2 span{font:500 16px Inter,sans-serif}
.none{padding:18px 20px;background:var(--zone)}
.ep{padding:22px 20px;border:1px solid var(--line);border-top:0;scroll-margin-top:90px}
.ep h3{font-size:21px;margin-top:3px}.date{font-weight:600;font-size:15px}
.who{color:var(--soft);font-size:15px;margin-top:5px}
.ep .say{margin-top:14px;max-width:74ch}.say li{padding-left:20px;position:relative;margin-top:8px}
.say li::before{content:"";position:absolute;left:2px;top:.55em;width:8px;height:8px;background:var(--c)}
.act{display:flex;flex-wrap:wrap;gap:6px 20px;margin-top:14px;align-items:center}
.act a{display:inline-flex;align-items:center;min-height:44px;font-weight:600}
summary{cursor:pointer;font-weight:600;color:var(--link);padding:10px 0;min-height:44px}
details>div{max-width:80ch}details h4{font-size:17px;margin:20px 0 6px}details p,details li{margin-top:8px}details li{padding-left:18px;position:relative}details li::before{content:"–";position:absolute;left:0}
.row{display:grid;grid-template-columns:minmax(0,150px) minmax(0,1fr) minmax(0,92px);gap:4px 16px;padding:9px 0;border-top:1px solid var(--line)}.row b{overflow-wrap:break-word}.row span:last-child:not(:nth-child(2)){color:var(--soft);font-size:14px}
.flash{animation:f 2s}@keyframes f{0%,40%{background:#fff0c2}}
.sml .lead{font-size:18px;max-width:68ch;margin:8px 0 26px}.sml h2{font-size:clamp(24px,3.2vw,32px)}
.topic{border-top:3px solid var(--ink);padding:16px 0 30px}
.topic h3{font-size:22px;display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center}
.kind{font:600 14px Inter,sans-serif;padding:3px 10px;border-radius:99px}
.k0{background:#d3f2e2}.k1{background:#ffdbe1}.k2{background:#e6e9f7}
.st{display:grid;grid-template-columns:170px minmax(0,1fr) 140px;gap:4px 20px;padding:12px 0;border-top:1px solid var(--line);align-items:start}
.topic h3+.st{border:0;margin-top:6px}
.st .til{justify-self:end;border:0;background:none;padding:0;min-height:44px;margin-block:-10px;color:var(--link);text-align:right;font-size:15px;font-weight:600;text-decoration:underline;text-underline-offset:3px}
@media(max-width:680px){.st{grid-template-columns:minmax(0,1fr)}.st .til{justify-self:start;margin:0;text-align:left}.row{grid-template-columns:minmax(0,1fr)}#view label{flex:1;padding:12px;font-size:17px}.ep,.pod>h2{padding-inline:16px}}

html{-webkit-text-size-adjust:100%}label{cursor:pointer;display:block;min-height:44px}
.valg{position:fixed;top:0;left:0;opacity:0;pointer-events:none}
.hop a{color:inherit;text-decoration:none;display:inline-flex;align-items:center;min-height:44px}
.u,#p1,#p2{display:none}#v1:checked~main #p1,#v2:checked~main #p2{display:block}
#v1:checked~header label[for=v1],#v2:checked~header label[for=v2]{background:#fff;color:var(--ink)}
#v1:checked~header label[for=v1] small,#v2:checked~header label[for=v2] small{color:var(--soft)}
"""
CSS_FOCUS = "#v1:focus-visible~header label[for=v1],#v2:focus-visible~header label[for=v2]{outline:3px solid #ffb000}"
SCRIPT = ("<script>document.addEventListener('click',function(e){var l=e.target.closest&&e.target.closest('[data-ep]');"
          "if(!l)return;e.preventDefault();document.getElementById('v1').checked=true;"
          "var x=document.getElementById('ep-'+l.getAttribute('data-ep'));"
          "if(x){x.querySelector('details').open=true;x.scrollIntoView()}})</script>")


def byg(eps, uger):
    U = sorted({e["uge"] for e in eps} | set(uger), reverse=True)
    byref = {e["ref"]: e for e in eps}
    ids = [uid(u) for u in U]
    css = (CSS_TOP
           + ",".join(f"#u{i}:checked~main .u{i}" for i in ids) + "{display:block}\n"
           + ",".join(f"#u{i}:checked~#bar label[for=u{i}]" for i in ids)
           + "{background:var(--top);border-color:var(--top);color:#fff}\n"
           + ",".join(f"#u{i}:checked~#bar label[for=u{i}] small" for i in ids) + "{color:#dbe3ff}\n"
           + CSS_FOCUS)
    valg = ('<input class="valg" type="radio" name="v" id="v1" checked><input class="valg" type="radio" name="v" id="v2">'
            + "".join(f'<input class="valg" type="radio" name="u" id="u{i}"{" checked" if n == 0 else ""}>'
                      for n, i in enumerate(ids)))
    knapper = ""
    for u in U:
        ds = [e["d"] for e in eps if e["uge"] == u]
        per = (uger.get(u) or {}).get("periode") or (periode(ds) if ds else "")
        knapper += f'<label for="u{uid(u)}">Uge {u[1]}<small>{esc(per)}</small></label>'
    p1 = "".join(hver_podcast(u, eps, n == 0) for n, u in enumerate(U))
    p2 = "".join(sammenligning(u, uger.get(u), byref) for u in U)
    return ('<!DOCTYPE html>\n<html lang="da"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>Fire podcasts uge for uge</title>\n'
            f"<style>\n{css}</style></head><body>\n{valg}"
            '<header class="pad"><div class="in"><h1>Fire podcasts, uge for uge</h1><div id="view">'
            '<label for="v1">Hver podcast<small>Hvad de sagde hver for sig</small></label>'
            '<label for="v2">Sammenligning<small>Når flere taler om det samme</small></label></div></div></header>'
            f'<div id="bar" class="pad"><div class="in" id="uger">{knapper}</div></div>'
            f'<main class="pad"><div class="in"><section id="p1">{p1}</section>'
            f'<section id="p2" class="sml">{p2}</section></div></main>{SCRIPT}\n</body></html>')


if __name__ == "__main__":
    data, ud = Path(sys.argv[1]), Path(sys.argv[2])
    eps, uger = les_data(data)
    ud.parent.mkdir(parents=True, exist_ok=True)
    ud.write_text(byg(eps, uger), encoding="utf-8")
    print(f"Side bygget: {len(eps)} episoder, {len({e['uge'] for e in eps})} uger, {len(uger)} sammenligninger")
