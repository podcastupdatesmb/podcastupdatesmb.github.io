"""Styrer én kørsel. Loggen er offentlig: her skrives kun titler, tal og fejltyper, aldrig udskrifter.

    python koer.py transskriber DATA [--minutter 300]   nye episoder -> Transskription.md (gemmes efter hver)
    python koer.py mangler DATA                          episoder med udskrift, men uden Resumé.md
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import hent


def gem(data, besked):
    """Commit og push i dataprojektet (privat). Git-uddata vises ikke."""
    g = ["git", "-C", str(data)]
    subprocess.run(g + ["add", "-A"], check=True, capture_output=True)
    if subprocess.run(g + ["diff", "--cached", "--quiet"]).returncode == 0:
        return
    subprocess.run(g + ["commit", "-q", "-m", besked], check=True, capture_output=True)
    for forsøg in range(3):
        if subprocess.run(g + ["push", "-q"], capture_output=True).returncode == 0:
            return
        subprocess.run(g + ["pull", "-q", "--rebase"], capture_output=True)
    raise RuntimeError("kunne ikke gemme i dataprojektet (git push fejlede)")


def output(**kv):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def transskriber(data, minutter):
    t0 = time.time()
    nye = [e for e in hent.episoder(data) if e["status"] == "ny"]
    print(f"{len(nye)} nye episoder")
    if not nye:
        return 0
    from transskriber import Edda, kør
    edda, fejl = Edda(), 0
    for e in nye:
        navn = f"{e['podcast']['navn']}: {e['mappe'].name}"
        brugt = (time.time() - t0) / 60
        skøn = (e["varighed"] or 3600) / 60 * 1.9                 # målt: ca. 1,7 min pr. lydminut
        if brugt + skøn > minutter:
            print(f"Venter til næste kørsel (ikke tid nok): {navn}")
            continue
        try:
            tal = kør(edda, e)
            gem(data, f"Udskrift: {navn}")
            print(f"OK {navn}: {tal['lyd_min']} min lyd på {tal['min']} min, {tal['klip']} klip, "
                  f"{tal['løkker']} løkker, {tal['delt_igen']} delt igen, {tal['fjernet']} fjernet")
        except Exception as x:                                     # prøves igen ved næste kørsel
            fejl += 1
            print(f"FEJL {navn}: {type(x).__name__}")
    return 1 if fejl else 0


def mangler(data):
    m = [e for e in hent.episoder(data) if e["status"] == "mangler resumé"]
    for e in m:
        print(f"Mangler resumé: {e['mappe'].relative_to(data)}")
    uger = sorted({"%d-%02d" % tuple(__import__("datetime").date.fromisoformat(e["dato"][:10]).isocalendar()[:2])
                   for e in m})
    output(antal=len(m), uger=" ".join(uger))
    print(f"{len(m)} mangler resumé" + (f" (uge {', '.join(uger)})" if uger else ""))
    return 0


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("trin", choices=["transskriber", "mangler"])
    a.add_argument("data", type=Path)
    a.add_argument("--minutter", type=float, default=300)
    x = a.parse_args()
    sys.exit(transskriber(x.data, x.minutter) if x.trin == "transskriber" else mangler(x.data))
