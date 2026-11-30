# The World Today — Sunday, 29 November 2026

[![make.fun · news-image-20261129](https://make.fun/badge/news-image-20261129.svg)](https://make.fun/bounty/news-image-20261129?utm_source=github&utm_medium=readme&utm_campaign=news-image-20261129)
[![rank](https://make.fun/badge/news-image-20261129/sata333/news-image-20261129/rank.svg)](https://make.fun/bounty/news-image-20261129/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=news-image-20261129)
[![reward](https://make.fun/badge/news-image-20261129/sata333/news-image-20261129/reward.svg)](https://make.fun/bounty/news-image-20261129?utm_source=github&utm_medium=readme&utm_campaign=news-image-20261129)

One image summing up the world news of **Sunday, 29 November 2026**: **38 sourced
stories** across 9 regions (North America, Latin America, Europe West,
Europe East & Ukraine, Middle East & Africa, Asia & Pacific, Markets &
Business, Tech & Science, Sport), in three tiers — 3 hero stories, 12
illustrated stories with program-drawn vector scenes, and 23 further
headlines — plus a UTC timeline of the day's major events and a code-drawn
world map marking where the day happened.

The day's biggest stories: Spain's snap election, won by the conservative
People's Party with far-right Vox taking 53 seats as Pedro Sanchez conceded
defeat; Pakistan sending troops to defend Saudi Arabia against Houthi
attacks; and France beating South Africa 40–34 to win the inaugural Nations
Championship. Also in the picture: Shenzhou-23 undocking with Pakistan's
first astronaut aboard, Antonelli's Qatar GP win, day-two protests in
Tirana, about 2,000 migrants reaching Crete in 48 hours, a record $13.1bn
Black Friday online, and the death of Beach Boys co-founder Mike Love at 85.

**Date check:** every story was first reported on 29 November 2026,
00:00–23:59 UTC; each story's publication time was checked against that
window at research time and anything outside it was excluded. 29 November
2026 was a Sunday. Contested or unverified claims carry a CLAIMED /
UNVERIFIED tag next to the headline.

**Sources:** Reuters, AP, BBC, Al Jazeera, AFP, Xinhua, Euronews, Adobe
Analytics.

## Build

`main.py` uses only the Python standard library. It contains a small
TrueType engine of its own that parses the bundled DejaVu Sans and DejaVu
Sans Bold fonts, flattens the glyph outlines and rasterises them with 2x
supersampling; the finished 1024×1024 page is then encoded as a PNG by hand
(struct + zlib). The fonts are bundled in `fonts/` so the program does not
depend on system fonts, and the world map is drawn from the 108×45 land
bitmap in `worldmap.txt`. The output is deterministic: two runs produce
byte-identical files. Line pitch is asserted to stay at least 1.15× the
font height, and the program exits 0 on empty or single-region data too.

```sh
python3 main.py        # writes output/entry.png (1024x1024, < 1 MiB)
                       # or $MAKEFUN_OUTPUT_DIR/entry.png when that is set
```
