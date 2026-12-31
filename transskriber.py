"""Edda v0.2 på CPU: hent lyd, del ved pauser, transskribér, ryd op og skriv Transskription.md.

Samme metode som på Mac'en: klip på højst 12 s, klippet på det mest stille sted.
Teksten skrives kun til filen, aldrig til loggen.
"""
import os
import re
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

import numpy as np
import requests

from hent import CFG, HEADERS

SR, FRAME = 16000, 800
MODEL, REV = "danish-foundation-models/edda-v0.2", "698f8d04b5970f963d31c4079c05a76fa7f4f5bb"


# ---------- lyd ----------

def hent_lyd(url):
    import imageio_ffmpeg
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "lyd"
        with requests.get(url, headers=HEADERS, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(mp3, "wb") as f:
                for b in r.iter_content(1 << 20):
                    f.write(b)
        raw = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin", "-i", str(mp3),
                              "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], check=True, capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.float32).copy()
    if len(a) < SR:
        raise RuntimeError("lydfilen er tom eller ødelagt")
    return a


def _rms(a):
    n = len(a) // FRAME
    rms = np.sqrt((a[:n * FRAME].reshape(n, FRAME) ** 2).mean(axis=1))
    return rms, np.convolve(rms, np.ones(5) / 5, mode="same")


def del_ved_pauser(a, max_sek=12, soeg_sek=4, min_rms=0.004):
    """Klip på højst max_sek, delt på det mest stille sted i de sidste soeg_sek. Ren stilhed udelades."""
    rms, glat = _rms(a)
    i, n, ud = 0, len(rms), []
    while i < n:
        e = min(i + max_sek * 20, n)
        if e < n:
            lo = max(i + 20, e - soeg_sek * 20)
            e = lo + int(np.argmin(glat[lo:e])) + 1
        if e - i >= 6 and rms[i:e].max() > min_rms:
            ud.append((i / 20, e / 20))
        i = e
    return ud


def stilleste(a, s, e):
    _, glat = _rms(a[int(s * SR):int(e * SR)])
    n = len(glat)
    lo, hi = n // 4, max(n // 4 + 1, 3 * n // 4)
    return s + (lo + int(np.argmin(glat[lo:hi]))) / 20


# ---------- oprydning ----------

def i_ring(t):
    """Talemodeller kan gå i ring; gentaget tekst komprimeres unormalt godt."""
    b = t.encode()
    if len(b) > 100 and len(b) / len(zlib.compress(b)) > 2.4:
        return True
    w = t.split()
    return len(w) >= 12 and len(set(w)) / len(w) < 0.25


TEST_ORD = {"test", "tester", "testing", "lydprøve", "lydtest", "mikrofontest"}
TEST_FYLD = TEST_ORD | {"en", "et", "to", "tre", "fire", "fem", "seks", "syv", "otte", "ni", "ti",
                        "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "123", "øh", "hallo",
                        "ja", "okay", "ok", "lyd", "prøve", "mikrofon", "og", "så", "igen", "hører", "du", "mig"}
NUL_TEKST = re.compile(r"^(undertekst(er)?|tekstet|oversat) af\b", re.I)


def er_mikrofontest(t):
    w = re.findall(r"[a-zæøå0-9]+", t.lower())
    if not w or len(w) > 15 or not set(w) <= TEST_FYLD:
        return False
    return bool(set(w) & TEST_ORD) or "en to tre" in " ".join(w) or "1 2 3" in " ".join(w)


GENTAG = re.compile(r"\b(\w+(?:\W+\w+){0,5}?)(?:[\s,.]+\1\b){2,}", re.I)


def ryd_op(segs):
    """Fjerner mikrofontest ("Tester en to tre"), undertekstlinjer ("Undertekster af ..."), klip der gentager forrige klip,
    og samme ord eller vending sagt tre eller flere gange i træk (beholdes én gang)."""
    ud, fjernet = [], 0
    for s in segs:
        t = GENTAG.sub(r"\1", s["tekst"]).strip()
        if not t or er_mikrofontest(t) or NUL_TEKST.search(t):
            fjernet += 1
            continue
        norm = " ".join(re.findall(r"\w+", t.lower()))
        if ud and len(norm.split()) >= 4 and norm == " ".join(re.findall(r"\w+", ud[-1]["tekst"].lower())):
            fjernet += 1
            continue
        ud.append(dict(s, tekst=t))
    return ud, fjernet


def ret(segs, vindue=30):
    """Kendte hørefejl fra podcasts.json (søg og erstat; nogle kun når et bestemt ord står i nærheden)."""
    regler = []
    for r in CFG["rettelser"]:
        fejl, rigtigt, ctx = r[0], r[1], set(r[2]) if len(r) > 2 else set()
        regler.append((re.compile(r"(?<![\wæøåÆØÅ])" + re.escape(fejl) + r"(?![\wæøåÆØÅ])", re.I), rigtigt, ctx))
    ord_ = [set(re.findall(r"[a-zæøåé0-9]+", s["tekst"].lower())) for s in segs]
    ud = [dict(s) for s in segs]
    for i, s in enumerate(ud):
        for pat, rigtigt, ctx in regler:
            if not pat.search(s["tekst"]):
                continue
            if ctx and not ctx & set().union(*[ord_[j] for j in range(len(ud))
                                               if abs(segs[j]["start"] - segs[i]["start"]) <= vindue]):
                continue
            s["tekst"] = pat.sub(rigtigt, s["tekst"])
    return ud


# ---------- Edda ----------

class Edda:
    def __init__(self, beams=5, batch=4):
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        from transformers.utils import logging as hf_logging
        hf_logging.set_verbosity_error()
        torch.set_num_threads(os.cpu_count())
        self.torch, self.beams, self.batch = torch, beams, batch
        self.proc = WhisperProcessor.from_pretrained(MODEL, revision=REV)
        self.model = WhisperForConditionalGeneration.from_pretrained(MODEL, revision=REV,
                                                                     dtype=torch.float32).eval()

    def _tr(self, klip, **ekstra):
        f = self.proc.feature_extractor(klip, sampling_rate=SR, return_tensors="pt", return_attention_mask=True)
        with self.torch.inference_mode():
            ids = self.model.generate(f.input_features, attention_mask=f.attention_mask, language="da",
                                      task="transcribe", num_beams=self.beams, max_new_tokens=400, **ekstra)
        return [x.strip() for x in self.proc.tokenizer.batch_decode(ids, skip_special_tokens=True)]

    def transskriber(self, a):
        segs, ud, ringe, delt = del_ved_pauser(a), [], 0, 0
        for i in range(0, len(segs), self.batch):
            del_ = segs[i:i + self.batch]
            klip = [a[int(s * SR):int(e * SR)] for s, e in del_]
            for (s, e), k, t in zip(del_, klip, self._tr(klip)):
                if i_ring(t):
                    ringe += 1
                    t = self._tr([k], repetition_penalty=1.15, no_repeat_ngram_size=6)[0]
                    if i_ring(t):
                        t = "[utydeligt]"
                stykker = [(s, e, t)]
                if e - s > 5 and len(t.split()) / (e - s) < 1.8:         # Edda er stoppet for tidligt
                    m = stilleste(a, s, e)
                    x, y = self._tr([a[int(s * SR):int(m * SR)], a[int(m * SR):int(e * SR)]])
                    if len(x.split()) + len(y.split()) > len(t.split()) * 1.2 and not i_ring(x + " " + y):
                        delt += 1
                        stykker = [(s, m, x), (m, e, y)]
                ud += [{"start": round(ps, 2), "slut": round(pe, 2), "tekst": pt} for ps, pe, pt in stykker if pt]
        return ud, {"klip": len(segs), "løkker": ringe, "delt_igen": delt}


# ---------- Transskription.md (samme format som på Mac'en) ----------

def stamp(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def afsnit(segs):
    """Klip -> afsnit med tidsstempel, delt ved pauser over 1,2 s eller ca. 600 tegn."""
    ud, cur, start, slut = [], [], None, None
    for s in segs:
        if cur and (s["start"] - slut > 1.2 or sum(len(x) for x in cur) > 600):
            ud.append(f"[{stamp(start)}] " + " ".join(cur))
            cur = []
        if not cur:
            start = s["start"]
        cur.append(s["tekst"])
        slut = s["slut"]
    if cur:
        ud.append(f"[{stamp(start)}] " + " ".join(cur))
    return ud


def skriv(ep, segs, sek):
    L = [f"# {ep['titel']} ({ep['dato'][:10]})", "",
         f"*{ep['podcast']['navn']} · {stamp(sek)} · [Afsnit]({ep['link']}) · Udskrift: Edda edda-v0.2*", "",
         "*Maskinel udskrift. Navne og tal kan være hørt forkert.*", ""]
    for p in afsnit(segs):
        L += [p, ""]
    ep["mappe"].mkdir(parents=True, exist_ok=True)
    tmp = ep["mappe"] / "Transskription.md.tmp"
    tmp.write_text("\n".join(L), encoding="utf-8")
    tmp.replace(ep["mappe"] / "Transskription.md")          # filen dukker først op, når den er hel


def kør(edda, ep):
    """Transskribér én episode. Returnerer tal til loggen (ingen tekst)."""
    t0 = time.time()
    a = hent_lyd(ep["lyd"])
    segs, tal = edda.transskriber(a)
    segs, fjernet = ryd_op(segs)
    skriv(ep, ret(segs), len(a) / SR)
    return dict(tal, lyd_min=round(len(a) / SR / 60, 1), min=round((time.time() - t0) / 60, 1), fjernet=fjernet)
