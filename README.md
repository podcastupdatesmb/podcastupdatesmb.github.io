# Fire podcasts, uge for uge

Resuméer af Millionærklubben, Store Penge, Børsen brænder og Børsen investor på
https://podcastupdatesmb.github.io. Kun til privat brug.

Siden opdaterer sig selv på GitHub:

1. `hent.py` læser de fire feeds (`podcasts.json`).
2. `transskriber.py` laver nye episoder til tekst med Edda v0.2. Lyden deles ved pauser,
   og mikrofontest og gentagelser fjernes.
3. Claude skriver `Resumé.md` efter `resume.md` og opdaterer ugens sammenligning efter `sammenlign.md`.
4. `byg.py` bygger siden. `koer.py` styrer det hele, og `.github/workflows/opdater.yml` kører det.

Udskrifter og resuméer ligger i det private projekt `podcast-data`:
`episoder/<podcast>/<dato titel>/` og `sammenligninger/<år>-<uge>.json`.
En episode er færdig, når `Resumé.md` findes. Udskrifter og nøgler kommer aldrig herind eller i loggen.
