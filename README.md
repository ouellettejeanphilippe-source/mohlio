# mohlio

Utilitaires personnels de génération de fichiers XML statiques.

## Utilisation

```bash
pip install -r requirements.txt
python main.py
```

## Tests

```bash
python -m unittest
```

## Spectacles d'humour

`feed_spectacles.xml` réunit les spectacles d'humour complets d'OHdio. La
liste vient de `SPECTACLES` dans `main.py`, complétée à chaque exécution par
les émissions de la catégorie Humour qui ont la forme d'un spectacle : un seul
épisode d'au moins 50 minutes, plus au besoin une bande-annonce courte.

La plupart de ces spectacles sont réservés au Canada. GitHub Actions tourne aux
États-Unis : il ajoute ceux qui sont offerts partout et signale les autres dans
les avertissements ci-dessous. Pour ajouter ces derniers, lancer une fois depuis
le Canada, puis publier :

```bash
git pull
python main.py --shows spectacles
git add feed_spectacles.xml
git commit -m "feeds: update spectacles"
git push
```

Une fois dans le feed, un spectacle y reste : les exécutions suivantes le
conservent sans avoir à le résoudre de nouveau. À refaire seulement quand un
nouveau spectacle réservé au Canada apparaît dans les avertissements.

## Journal

<!-- RUN_LOG_START -->
Last update: 2026-12-17 13:21 UTC

### Feeds

- ✅ [betisier](https://ouellettejeanphilippe-source.github.io/mohlio/feed_6327.xml) — 10 episodes, latest 2025-12-29 06:00 ET
- ✅ [changement](https://ouellettejeanphilippe-source.github.io/mohlio/feed_13061.xml) — 37 episodes, latest 2026-12-16 15:20 ET
- ✅ [decrypteurs](https://ouellettejeanphilippe-source.github.io/mohlio/feed_11099.xml) — 63 episodes, latest 2026-12-11 12:00 ET
- ✅ [evelyne](https://ouellettejeanphilippe-source.github.io/mohlio/feed_14015.xml) — 19 episodes, latest 2026-11-23 16:30 ET
- ✅ [explique](https://ouellettejeanphilippe-source.github.io/mohlio/feed_6108.xml) — 104 episodes, latest 2026-12-12 06:00 ET
- ✅ [gtav](https://ouellettejeanphilippe-source.github.io/mohlio/feed_yt_gtav.xml) — 20 episodes, latest unknown
- ✅ [histoire](https://ouellettejeanphilippe-source.github.io/mohlio/feed_14021.xml) — 33 episodes, latest 2026-12-16 18:30 ET
- ✅ [hockey](https://ouellettejeanphilippe-source.github.io/mohlio/feed_6104.xml) — 79 episodes, latest 2026-12-15 15:45 ET
- ✅ [journee](https://ouellettejeanphilippe-source.github.io/mohlio/feed_9887.xml) — 133 episodes, latest 2026-12-16 14:30 ET
- 🆕 [niquet](https://ouellettejeanphilippe-source.github.io/mohlio/feed_12095.xml) — 117 episodes, latest 2026-12-17 08:00 ET
- ✅ [question](https://ouellettejeanphilippe-source.github.io/mohlio/feed_7791.xml) — 66 episodes, latest 2026-12-12 20:00 ET
- 🆕 [recherche](https://ouellettejeanphilippe-source.github.io/mohlio/feed_6056.xml) — 115 episodes, latest 2026-12-11 10:01 ET
- ✅ [spectacles](https://ouellettejeanphilippe-source.github.io/mohlio/feed_spectacles.xml) — 10 episodes, latest 2026-07-31 06:00 ET
- 🆕 [une](https://ouellettejeanphilippe-source.github.io/mohlio/feed_302.xml) — 418 episodes, latest 2026-12-17 05:06 ET

### Warnings

- `betisier`: podcast RSS unavailable (podcast RSS returned no channel)
- `changement`: podcast RSS unavailable (podcast RSS returned no channel)
- `decrypteurs`: podcast RSS unavailable (podcast RSS returned no channel)
- `evelyne`: podcast RSS unavailable (podcast RSS returned no channel)
- `explique`: no new episode for the last 3 expected publications
- `histoire`: podcast RSS unavailable (podcast RSS returned no channel)
- `hockey`: podcast RSS unavailable (podcast RSS returned no channel)
- `niquet`: podcast RSS unavailable (podcast RSS returned no channel)
- `recherche`: no new episode for the last 3 expected publications
- `spectacles`: 7 special(s) not resolved, most likely reserved to Canada: run `python main.py --shows spectacles` from Canada to add them
<!-- RUN_LOG_END -->
