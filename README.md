# shuttle-rank [web](https://mikitay.github.io/shuttle-rank/)

Rating system for the Minsk Badminton League. Scrapes tournament results from
[tournamentsoftware.com](https://www.tournamentsoftware.com), computes Elo,
points and inferred skill levels, and publishes them to a Vue web app.

**Live:** deployed to GitHub Pages on every push to `develop`.

## How it works

```
tournamentsoftware ──scrape──────┐
drivevolan.by ──export.js────────┼──▶ data/league.json ──rate──▶ web/public/data/ratings.json ──▶ Vue app
Brest .xlsx ──convert_xlsx.py──┘                          └──▶ web/public/export/ (plain HTML/CSV/JSON)
```

1. Discover the organizer's tournaments (plus one-off events named in `config.json`).
2. Parse every match — across **all days** of multi-day tournaments — resolve
   playoff placeholders from group standings, and normalize player names via the
   alias map.
3. Add the drivevolan.by tournaments and the Brest pair league committed in `data/drivevolan/`
   and `data/brest/` (see below) and order everything by date — Elo is path-dependent, so all
   sources are rated as one timeline.
4. Compute ratings and write `ratings.json`, which the frontend renders, plus the plain
   export tables in `web/public/export/`.

## Layout

| Path | What |
|------|------|
| `src/SR.Core` | Domain models + `RatingEngine` (Elo, points, level inference). Pure, no I/O. |
| `src/SR.Scraper` | Console app: scrape → `league.json` → `ratings.json`. |
| `tests/SR.Core.Tests` | xUnit tests for the rating engine. |
| `web/` | Vue 3 + Vite frontend that reads `ratings.json`. |
| `config.json` | Organizer, tournaments, aliases, Elo/points/level parameters. |
| `data/drivevolan/` | drivevolan.by exports (`tournaments/<id>.json`) and the name map `players.csv` (drivevolan name → ours). |
| `data/brest/` | Brest pair league: source spreadsheets (`.xlsx`, as received from the organizers, password removed), their conversions (`tournaments/<id>.json`) and the name map `players.csv`. |
| `tools/drivevolan/` | Browser export script and the player-matching helper for drivevolan.by. |
| `tools/brest/` | Converter from a Brest league spreadsheet to the drivevolan export format. |

## Running

Regenerate ratings (.NET 10 SDK):

```bash
dotnet run --project src/SR.Scraper                # picks up new tournaments
dotnet run --project src/SR.Scraper -- --refresh   # re-fetch every page, cache and all
dotnet test                                        # run the engine tests
```

The plain run is the one to use after a tournament weekend. Pages of a finished event never
change, so they are cached on disk forever and cost nothing on a re-run; the two things that
*do* change are always downloaded anew — the organizer's tournament listing, and every page of
a tournament played in the last `Scraper.RevalidateDays` days (results keep being corrected for
a few days after the final). `--refresh` is only for when the cache itself is suspect.

### drivevolan.by tournaments

drivevolan.by shows results only to a signed-in user, so its tournaments are exported by hand
and committed rather than scraped on every run. Only individual tournaments are used; team
tournaments are skipped.

1. Sign in on drivevolan.by and run `tools/drivevolan/export.js` in the browser console. It
   downloads `<id>.json` for every individual tournament — names, rounds and scores exactly as
   the site shows them. Put the files into `data/drivevolan/tournaments/`.
2. `python tools/drivevolan/match_players.py` lists names `players.csv` doesn't know yet in
   `players-candidates.csv`, each with a suggested match from the current ratings.
3. Review the candidates and append the confirmed `name_drivevolan;player` pairs to
   `data/drivevolan/players.csv`. The candidates file is a scratch file and isn't committed.
   Column `player` holds our spelling ("Имя Фамилия"); our naming wins over the site's.
4. `dotnet run --project src/SR.Scraper`. A name missing from `players.csv` stops the run
   instead of slipping into the ratings under the site's spelling.

The site's rounds are mapped onto tournamentsoftware terms (`Полуфинал` → `Semi final`,
`Группа A` → `Group A`…), so stage points are the same for both sources. A straight-zero
result (21-0, 21-0) is how the site records a no-show; it's treated as a walkover.

### Brest pair league

The Brest organizers run a round-robin pair league in an Excel workbook (sheets `Расписание`,
`Зачет (счет)`, `итоговая таблица`). It is converted once and committed, like drivevolan.by:

1. Put the workbook into `data/brest/` with its password removed, named
   `Brest_turnament_<MM>.<YY>.xlsx` after the month the league is named for.
2. Convert it (standard-library Python only):

   ```bash
   python tools/brest/convert_xlsx.py data/brest/Brest_turnament_09.26.xlsx \
       --id 1 --name "Брестская лига пар, сентябрь 2026"
   ```

   Committed leagues: 1 — `09.26` (сентябрь 2026), 2 — `11.25` (ноябрь 2025), 3 — `02.26`
   (февраль 2026), 4 — `05.26` (май 2026); a new one takes the next free id.

   The workbooks differ between seasons: the score matrix keeps either three columns per
   opponent (sets, then each side's points) or two (sets as "2-1", then each game as "21-10" —
   or as a time of day where Excel took "21:10" for one), and the final table keeps more or
   fewer totals. The script reads both layouts, recomputes every total the final table keeps
   from the score matrix and stops on any mismatch. Organizer typos it can tell apart are
   reported as warnings and resolved: a game whose score differs between the two halves of the
   matrix (the version the final table agrees with is kept, else the lower-numbered pair's
   row), a table line whose wins and losses don't add up to its games (the matrix wins). Each week of the schedule becomes a tour — a tournament of its own dated on
   the week's last day (league 1 → `data/brest/tournaments/101.json`, `102.json`…, drivevolan
   export format) — so the league interleaves with other events in the rating timeline. A
   schedule week whose dates go back in time is treated as a typo and merged into the week
   before it (the script prints a warning). Matches are rated as mixed doubles without a level
   (`XD`: default seed, no level multiplier); like any tournament, every tour adds the
   participation points. Output goes to this repository's `data/brest/` wherever the script
   is run from (`--out` overrides it).
3. Names the script reports as unknown go into `data/brest/players.csv`
   (`name_brest;player`, the sheet's "Фамилия Имя" → our "Имя Фамилия"). A second name in
   parentheses — "Сокол Сергей (Бурко Александр)" — is a substitute the sheet doesn't
   attribute to individual games; the script drops it and the games count for the main
   player.
4. `dotnet run --project src/SR.Scraper`.

### Sources and per-source ratings

Every tournament carries a `source`: `mbl` (the organizer's tournaments), `drivevolan`,
`brest`, or `other`. Extra tournaments in `config.json` set it explicitly (the Brest
championship and the Konakh memorial league are `brest`; the republican competition is
`other`). Besides the overall cross-category rating, the engine builds one more per source in
`Sources.Rated` (`mbl`, `drivevolan`, `brest`) from that source's matches only — seeds
included. `other` tournaments count towards the overall rating only. The frontend shows them as
tabs under "Сквозной".

### Plain export

`web/public/export/` is regenerated on every run for people who pull ratings off the site with
a script or into Excel — the Vue app renders client-side, so its HTML has no data in it:

- `index.html` — a no-JavaScript page with one `<table data-rating="…">` per rating;
- `rating-all.csv`, `rating-mbl.csv`, `rating-drivevolan.csv`, `rating-brest.csv` —
  `;`-separated, UTF-8 with BOM (opens in Excel as is): place, surname, first name, rating,
  category, status, matches (`rating.json` also has `next_category` and the raw `status`);
- `rating.json` — all of them in one file.

Every player with a rated match is listed; "предварительная" in the status marks a category
not confirmed yet (fewer than `unified.provisional_matches` rated matches).

Frontend (Node 22):

```bash
cd web
npm ci
npm run dev      # local dev server
npm run build    # production build to web/dist
```

## Rating methodology

- **Elo** — updated per scope (`overall`, discipline, level, and discipline+level,
  e.g. `singles_D`). Initial 1500, K-factor 32, scale 400. Walkovers excluded.
- **Points** — participation per tournament, plus a win bonus scaled by round
  (group → final) and by the draw's level multiplier (E…A/M).
- **Level** — inferred from the levels a player actually competed in, adjusted up
  or down by their winrate.

All parameters live in `config.json`.

### Two rating styles

The frontend has a switcher between them; the backend computes both.

- **Per category** (`elo`, `points`) — a separate table per discipline, optionally
  narrowed to one level.
- **Cross-category** (`unified`) — one rating per player over *every* match. The seed
  is the midpoint of the category the player debuted in (E 1100, D 1300, C 1500,
  B 1700, A 1900; Masters seeds as B), so beating a stronger category pays off from the
  first match. K-factor falls with experience (40 / 32 / 24), doubles and mixed count
  0.75 as much as singles. Categories are 200-point chess-style bands: promotion at the
  next floor but only after 10 rated matches, demotion only 50 points below your own
  floor, and `D → C` once the next floor is within 60 points. Masters is not a rung —
  it's an age bracket. Pairs get no category of their own; the frontend's calculator
  averages two players' ratings, which is exactly the pair strength the engine uses.
