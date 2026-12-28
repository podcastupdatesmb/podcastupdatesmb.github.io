"""Trin 1-test: kan GitHub hente de fire feeds og køre Edda v0.2 på CPU?

Loggen viser kun tal og titler. Udskriften gemmes i ud/udskrift.json og krypteres
af workflowet, før den uploades. Den skrives aldrig til loggen.
"""
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import numpy as np
import requests

HEADERS = {"User-Agent": "Podcastresume/1.0 (privat brug)"}
FEEDS = {
    "Millionærklubben": "https://www.omnycontent.com/d/playlist/1283f5f4-2508-4981-a99f-acb500e64dcf/27dfeb66-f61a-4fcc-aa6d-ad0800b05139/dc61232c-7e07-438e-981a-ad0800b05142/podcast.rss",
    "Store Penge": "https://www.omnycontent.com/d/playlist/87e48115-d0ce-4e9b-83f0-ae5b01244e0a/3fbe8edc-3bc4-464e-9bcf-b11100854baf/077d3658-064a-4a8d-8f3d-b11100854dff/podcast.rss",
    "Børsen brænder": "https://www.omnycontent.com/d/playlist/414edbb4-4b91-4960-8650-ad4000dbc027/a9a80167-49ec-4598-9ec5-ad4800e693e3/33f428b7-2f95-4d9d-92a8-ad4800e693e8/podcast.rss",
    "Børsen investor": "https://feed.pod.space/borseninvestor",
}
TEST_GUID = os.environ.get("TEST_GUID", "79f96fbe-5802-46ca-ac04-b52a0041f1bc")
SR, FRAME = 16000, 800
UD = Path("ud")
UD.mkdir(exist_ok=True)


def say(*a):
    print(*a, flush=True)


# ---------- 1. feeds og lyd ----------
say("## Feeds")
test_url = None
feeds_ok = 0
for navn, url in FEEDS.items():
    try:
        r = requests.get(url, headers=HEADERS, timeout=60)
        r.raise_for_status()
        items = list(ET.fromstring(r.content).iter("item"))
        nyeste = items[0]
        lyd = nyeste.find("enclosure").get("url")
        a = requests.get(lyd, headers={**HEADERS, "Range": "bytes=0-65535"}, timeout=60, allow_redirects=True)
        ok = a.status_code in (200, 206) and len(a.content) > 1000
        feeds_ok += ok
        say(f"- {navn}: feed HTTP {r.status_code}, {len(items)} episoder, nyeste "
            f"{nyeste.findtext('pubDate')[:16]} '{nyeste.findtext('title')[:60]}', lyd HTTP {a.status_code} "
            f"{'OK' if ok else 'FEJL'}")
        for it in items:
            if (it.findtext("guid") or "").strip() == TEST_GUID:
                test_url = it.find("enclosure").get("url")
    except Exception as e:
        say(f"- {navn}: FEJL {type(e).__name__}: {e}")
say(f"Feeds med lyd: {feeds_ok}/4")
if not test_url:
    sys.exit("Testepisoden blev ikke fundet i feedet")

# ---------- 2. hent og afkod ----------
import imageio_ffmpeg  # noqa: E402

t = time.time()
mp3 = UD / "lyd.mp3"
with requests.get(test_url, headers=HEADERS, stream=True, timeout=60) as r:
    r.raise_for_status()
    with open(mp3, "wb") as f:
        for b in r.iter_content(1 << 20):
            f.write(b)
raw = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin", "-i", str(mp3),
                      "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], check=True, capture_output=True).stdout
audio = np.frombuffer(raw, dtype=np.float32).copy()
mp3.unlink()
say(f"\n## Lyd\nHentet og afkodet {len(audio) / SR / 60:.1f} min lyd på {time.time() - t:.0f} s")


# ---------- 3. del ved pauser (samme metode som på Mac'en) ----------
def _rms(a):
    n = len(a) // FRAME
    rms = np.sqrt((a[:n * FRAME].reshape(n, FRAME) ** 2).mean(axis=1))
    return rms, np.convolve(rms, np.ones(5) / 5, mode="same")


def split_at_pauses(a, max_sek=12, soeg_sek=4, min_rms=0.004):
    rms, smooth = _rms(a)
    i, n, out = 0, len(rms), []
    while i < n:
        e = min(i + max_sek * 20, n)
        if e < n:
            lo = max(i + 20, e - soeg_sek * 20)
            e = lo + int(np.argmin(smooth[lo:e])) + 1
        if e - i >= 6 and rms[i:e].max() > min_rms:
            out.append((i / 20, e / 20))
        i = e
    return out


def quietest_split(a, s, e):
    _, smooth = _rms(a[int(s * SR):int(e * SR)])
    n = len(smooth)
    lo, hi = n // 4, max(n // 4 + 1, 3 * n // 4)
    return s + (lo + int(np.argmin(smooth[lo:hi]))) / 20


def looping(text):
    b = text.encode()
    if len(b) > 100 and len(b) / len(zlib.compress(b)) > 2.4:
        return True
    w = text.split()
    return len(w) >= 12 and len(set(w)) / len(w) < 0.25


segs = split_at_pauses(audio)
say(f"Delt i {len(segs)} klip ved pauser")

# ---------- 4. Edda på CPU ----------
import torch  # noqa: E402
from transformers import WhisperForConditionalGeneration, WhisperProcessor  # noqa: E402
from transformers.utils import logging as hf_logging  # noqa: E402

hf_logging.set_verbosity_error()
torch.set_num_threads(os.cpu_count())
say(f"\n## Edda\nCPU-kerner: {os.cpu_count()}, torch {torch.__version__}")
t = time.time()
MODEL = "danish-foundation-models/edda-v0.2"
REV = "698f8d04b5970f963d31c4079c05a76fa7f4f5bb"
proc = WhisperProcessor.from_pretrained(MODEL, revision=REV)
model = WhisperForConditionalGeneration.from_pretrained(MODEL, revision=REV, dtype=torch.float32).eval()
say(f"Model indlæst på {time.time() - t:.0f} s")
BEAMS = int(os.environ.get("BEAMS", "5"))


def tr(clips, **extra):
    f = proc.feature_extractor(clips, sampling_rate=SR, return_tensors="pt", return_attention_mask=True)
    with torch.inference_mode():
        ids = model.generate(f.input_features, attention_mask=f.attention_mask, language="da",
                             task="transcribe", num_beams=BEAMS, max_new_tokens=400, **extra)
    return [x.strip() for x in proc.tokenizer.batch_decode(ids, skip_special_tokens=True)]


out, t0, loops, resplit = [], time.time(), 0, 0
for i in range(0, len(segs), 4):
    part = segs[i:i + 4]
    clips = [audio[int(s * SR):int(e * SR)] for s, e in part]
    for (s, e), clip, text in zip(part, clips, tr(clips)):
        if looping(text):
            loops += 1
            text = tr([clip], repetition_penalty=1.15, no_repeat_ngram_size=6)[0]
            if looping(text):
                text = "[utydeligt]"
        pieces = [(s, e, text)]
        if e - s > 5 and len(text.split()) / (e - s) < 1.8:
            m = quietest_split(audio, s, e)
            a, b = tr([audio[int(s * SR):int(m * SR)], audio[int(m * SR):int(e * SR)]])
            if len(a.split()) + len(b.split()) > len(text.split()) * 1.2 and not looping(a + " " + b):
                resplit += 1
                pieces = [(s, m, a), (m, e, b)]
        out += [{"start": round(ps, 2), "slut": round(pe, 2), "tekst": pt} for ps, pe, pt in pieces if pt]
    if (i // 4) % 25 == 0:
        say(f"  {min(i + 4, len(segs))}/{len(segs)} klip efter {(time.time() - t0) / 60:.1f} min")

asr = time.time() - t0
lyd_min = len(audio) / SR / 60
ord_ = sum(len(x["tekst"].split()) for x in out)
say(f"\n## Resultat\nTranskription: {asr / 60:.1f} min for {lyd_min:.1f} min lyd "
    f"({asr / 60 / lyd_min:.2f} min pr. lydminut, num_beams={BEAMS})")
say(f"{ord_} ord ({ord_ / lyd_min:.0f} pr. minut), {loops} gentagelsesløkker, {resplit} klip delt igen")
(UD / "udskrift.json").write_text(json.dumps({"segmenter": out, "asr_sek": asr}, ensure_ascii=False))
