"""Converts a Brest pair-league spreadsheet into the committed tournament format.

The Brest organizers keep their round-robin pair league in an Excel workbook: a score matrix
("Зачет (счет)"), the final standings ("итоговая таблица") and the weekly schedule
("Расписание"). This script turns it into the same JSON that tools/drivevolan/export.js
produces, so SR.Scraper rates it exactly like a drivevolan.by tournament:

    python tools/brest/convert_xlsx.py data/brest/Brest_turnament_09.26.xlsx \
        --id 1 --name "Брестская лига пар, сентябрь 2026"

Every week of the schedule becomes a tour of its own — a separate tournament dated on its
last day — so the league interleaves with other events in the rating timeline instead of
landing on its final date. League 1 is written as data/brest/tournaments/101.json, 102.json…
(stale tour files of that league are removed). Names stay as the sheet spells them, minus
substitutes in parentheses
("Фамилия Имя"); data/brest/players.csv maps them to ours. Names the map doesn't know yet are
listed on stdout so they can be reviewed and appended.

Only the standard library is used: an .xlsx is a zip of XML parts.
"""

import argparse
import datetime as dt
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
PAIR_RE = re.compile(r"^П-(\d+)$")

DATE_RE = re.compile(r"(\d\d)\.(\d\d)\.(\d{4})")
REPO = Path(__file__).resolve().parents[2]

SCHEDULE = "Расписание"
SCORES = "Зачет (счет)"
STANDINGS = "итоговая таблица"


def col_index(ref):
    """'AB12' -> 28 (1-based column)."""
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n


def row_index(ref):
    return int(re.search(r"\d+", ref).group(0))


def read_workbook(path):
    """{sheet name: {(row, col): value}} with cached values of formula cells."""
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))

    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels}
    wb = ET.fromstring(z.read("xl/workbook.xml"))

    sheets = {}
    for s in wb.find("m:sheets", NS):
        target = targets[s.get(REL_NS)].lstrip("/")
        part = target if target.startswith("xl/") else "xl/" + target
        cells = {}
        for c in ET.fromstring(z.read(part)).iter(f"{{{NS['m']}}}c"):
            v = c.find("m:v", NS)
            if v is None or v.text is None:
                continue
            val = shared[int(v.text)] if c.get("t") == "s" else v.text
            ref = c.get("r")
            cells[(row_index(ref), col_index(ref))] = val.strip()
        sheets[s.get("name")] = cells
    return sheets


def as_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


SUBSTITUTE_RE = re.compile(r"\s*\([^)]*\)")


def clean_name(name):
    """"Сокол Сергей (Бурко Александр)" -> "Сокол Сергей": a substitute in parentheses isn't
    attributed to individual games, so the games count for the main player."""
    return " ".join(SUBSTITUTE_RE.sub("", name).split())


# Final-table headers -> totals keys. A header covering two columns (won/lost) maps to a
# pair of keys.
TOTALS_HEADERS = [
    ("Игры", ("games",)),
    ("Победы", ("wins",)),
    ("Поражения", ("losses",)),
    ("Партии (выиграл/проиграл)", ("sets_w", "sets_l")),
    ("Выйгр. Партии", ("sets_w",)),
    ("Проигр. Партии", ("sets_l",)),
    ("Воланы (выиграл/проиграл)", ("pts_w", "pts_l")),
    ("Выйгр. Очки", ("pts_w",)),
    ("Проигр. Очки", ("pts_l",)),
]


def read_pairs(standings):
    """Pair number -> (player names, totals) from the final table: П-1 in column C,
    "Фамилия Имя/Фамилия Имя" in D, then the totals under a header row ("Игры", "Победы"…).
    The workbooks differ in which totals they keep; totals is {key: value} of those found."""
    header = next(r for (r, c), v in standings.items() if v == "Игры")
    columns = {}
    for (r, c), v in standings.items():
        if r != header:
            continue
        for title, keys in TOTALS_HEADERS:
            if v.startswith(title):
                columns.update({c + k: key for k, key in enumerate(keys)})
    pairs = {}
    for (r, c), v in standings.items():
        m = PAIR_RE.match(v)
        if c != 3 or not m or r <= header:
            continue
        names = standings.get((r, 4), "")
        if "/" not in names:
            continue  # empty slot (П-19…П-21)
        totals = {key: as_int(standings.get((r, col))) for col, key in columns.items()}
        pairs[int(m.group(1))] = ([clean_name(n) for n in names.split("/")], totals)
    return pairs


def parse_game(v):
    """One game's score from a two-column-layout cell: "21-10" or "21:10" as text, or — when
    Excel took "21:10" for a time of day — a fraction of a day (21 h 10 min)."""
    if v is None:
        return None
    m = re.fullmatch(r"(\d+)\s*[-:]\s*(\d+)", v)
    if m:
        return [int(m.group(1)), int(m.group(2))]
    try:
        f = float(v)
    except ValueError:
        sys.exit(f"unreadable game score: {v!r}")
    if not 0 <= f < 2:
        sys.exit(f"unreadable game score: {v!r}")
    minutes = round(f * 24 * 60)
    return [minutes // 60, minutes % 60]


def read_scores(scores, pairs):
    """The score matrix: pair i occupies rows 4+3(i-1)…+2 (one row per game), opponent j a block
    of columns starting at 3+w(j-1). Two layouts exist, told apart by the header row's width
    w of a block:
      w = 3: sets won by i (row 1) and by j (row 2), then i's and j's points of each game;
      w = 2: sets as text ("2-1"), then each game's score ("21-10").
    Returns {(i, j): [[i, j], …]} for i < j, the games where the two halves disagree, and
    {i: games as read from row i alone}."""
    head = {int(m.group(1)): c for (r, c), v in scores.items()
            if r == 3 and (m := PAIR_RE.match(v))}
    w = head[2] - head[1]
    if head[1] != 3 or w not in (2, 3):
        sys.exit(f"unknown score matrix layout: П-1 at column {head[1]}, block width {w}")

    def block(i, j):
        r0, c0 = 4 + 3 * (i - 1), 3 + w * (j - 1)
        g = []
        for k in range(3):
            if w == 3:
                a, b = as_int(scores.get((r0 + k, c0 + 1))), as_int(scores.get((r0 + k, c0 + 2)))
                game = [a, b] if a is not None and b is not None else None
            else:
                game = parse_game(scores.get((r0 + k, c0 + 1)))
            if game and any(game):
                g.append(game)
        return g

    games, conflicts = {}, []
    own_rows = {i: {} for i in pairs}
    for i in pairs:
        for j in pairs:
            if i != j and (g := block(i, j)):
                own_rows[i][(i, j)] = g
    for i in pairs:
        for j in pairs:
            if i >= j:
                continue
            g, mirror = block(i, j), [[b, a] for a, b in block(j, i)]
            if g and mirror and g != mirror:
                conflicts.append((i, j, g, mirror))
            if g or mirror:
                games[(i, j)] = g or mirror
    return games, conflicts, own_rows


def read_weeks(schedule):
    """Weeks of the schedule, in order: [(first day, last day, [pair keys])]. Each week block
    has a header row whose leftmost cells are the days' dates, two columns apart; below it the
    two pairs of every game sit under its day's date column and the one after it. Days are read
    left to right. A block whose dates go back in time is taken for a typo (the September 2026
    sheet has a "15.06.2026" week between October ones) and merged into the week before it."""
    rows = sorted({r for (r, _) in schedule})
    weeks, seen = [], set()
    header, day_cols, block = None, [], []

    def date_at(r, c):
        m = DATE_RE.match(schedule.get((r, c), ""))
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None

    def leading_dates(r):
        """Columns of the dates the row starts with if a game sits under one of them, else []
        (the side tables are titled with dates too, but have headers, not games, below)."""
        dates = []
        for c in sorted(c for (rr, c) in schedule if rr == r):
            if not date_at(r, c):
                break
            dates.append(c)
        if any(PAIR_RE.match(schedule.get((r + 1, c), "")) for c in dates):
            return dates
        return []

    def flush():
        if header is None:
            return
        days = [date_at(header, c) for c in day_cols]
        keys = []
        for col in day_cols:
            for r in block:
                a = PAIR_RE.match(schedule.get((r, col), ""))
                b = PAIR_RE.match(schedule.get((r, col + 1), ""))
                if a and b:
                    key = tuple(sorted((int(a.group(1)), int(b.group(1)))))
                    if key not in seen:
                        seen.add(key)
                        keys.append(key)
        if weeks and min(days) <= weeks[-1][1]:
            print(f"warning: schedule week {min(days):%d.%m.%Y} goes back in time; "
                  f"its {len(keys)} games are merged into the week of {weeks[-1][0]:%d.%m.%Y}")
            weeks[-1][2].extend(keys)
        else:
            weeks.append((min(days), max(days), keys))

    for r in rows:
        cols = leading_dates(r)
        if cols:
            flush()
            header, day_cols, block = r, cols, []
        else:
            block.append(r)
    flush()
    return weeks


def tally(i, games):
    """Pair i's totals recomputed from the matrix."""
    t = dict.fromkeys(("games", "wins", "losses", "sets_w", "sets_l", "pts_w", "pts_l"), 0)
    for (a, b), g in games.items():
        if i not in (a, b):
            continue
        mine = g if i == a else [[y, x] for x, y in g]
        won = sum(1 for x, y in mine if x > y)
        t["games"] += 1
        t["wins" if won > len(mine) - won else "losses"] += 1
        t["sets_w"] += won
        t["sets_l"] += len(mine) - won
        t["pts_w"] += sum(x for x, _ in mine)
        t["pts_l"] += sum(y for _, y in mine)
    return t


def mismatches(i, totals, games):
    got = tally(i, games)
    return {k: (got[k], v) for k, v in totals.items() if v is not None and got[k] != v}


def check_totals(pairs, games, own_rows):
    """Recomputes every pair's line of the final table from the matrix — a guard against
    reading the matrix with the wrong offsets. Only the totals the workbook keeps are checked.
    Where the matrix halves disagree the table may have been summed from the pair's own row
    (own_rows: {i: games as read from row i}), so that reading passes too. A line that
    contradicts itself (wins + losses != games) is a typo in the table: its wins and losses
    aren't checked."""
    for i, (_, totals) in pairs.items():
        totals = dict(totals)
        if None not in (totals.get("games"), totals.get("wins"), totals.get("losses")) \
                and totals["wins"] + totals["losses"] != totals["games"]:
            got = tally(i, games)
            print(f"warning: П-{i}: the final table says {totals['games']} games, "
                  f"{totals['wins']} wins, {totals['losses']} losses; the matrix gives "
                  f"{got['wins']} wins, {got['losses']} losses")
            del totals["wins"], totals["losses"]
        bad = mismatches(i, totals, games)
        if bad and mismatches(i, totals, own_rows[i]):
            sys.exit(f"П-{i}: matrix vs final table (got, table): {bad}")


def resolve_conflicts(pairs, games, conflicts):
    """A game whose score differs between the two halves of the matrix is a typo in one of
    them. Keep the version both pairs' lines of the final table agree with; if neither or both
    fit (the table keeps no points, or was summed from each pair's own row), keep the
    lower-numbered pair's row and say so."""
    for i, j, g, mirror in conflicts:
        fits = [cand for cand in (g, mirror)
                if not mismatches(i, pairs[i][1], {**games, (i, j): cand})
                and not mismatches(j, pairs[j][1], {**games, (i, j): cand})]
        games[(i, j)] = fits[0] if len(fits) == 1 else g
        if sorted(g) != sorted(mirror):  # not just the games listed in another order
            print(f"warning: П-{i} vs П-{j}: the matrix halves disagree, {g} vs {mirror}; "
                  f"kept {games[(i, j)]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx", type=Path)
    ap.add_argument("--id", type=int, required=True,
                    help="league number: tour k is written as tournaments/<id*100+k>.json")
    ap.add_argument("--name", required=True, help="league name shown on the site; the tour is appended")
    ap.add_argument("--category", default="XD", help="event code: XD = mixed without a level")
    ap.add_argument("--out", type=Path, default=REPO / "data" / "brest",
                    help="data/brest of this repository by default, wherever the script is run from")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    sheets = read_workbook(args.xlsx)
    pairs = read_pairs(sheets[STANDINGS])
    games, conflicts, own_rows = read_scores(sheets[SCORES], pairs)
    resolve_conflicts(pairs, games, conflicts)
    check_totals(pairs, games, own_rows)

    weeks = [(first, last, [k for k in keys if k in games]) for first, last, keys in read_weeks(sheets[SCHEDULE])]
    weeks = [w for w in weeks if w[2]]
    scheduled = {k for _, _, keys in weeks for k in keys}
    unscheduled = sorted(k for k in games if k not in scheduled)
    if unscheduled:
        # Played but missing from the schedule: the last tour is the latest they can be.
        print(f"warning: {len(unscheduled)} games are not in the schedule; added to the last tour")
        weeks[-1][2].extend(unscheduled)

    def match(a, b):
        g = games[(a, b)]
        won_a = sum(1 for x, y in g if x > y) > len(g) / 2
        return {
            "category": args.category,
            "round": None,
            "side_a": pairs[a][0],
            "side_b": pairs[b][0],
            "winner": "a" if won_a else "b",
            "score": ", ".join(f"{x}-{y}" for x, y in g),
            "status": "",
        }

    tours_dir = args.out / "tournaments"
    tours_dir.mkdir(parents=True, exist_ok=True)
    for stale in tours_dir.glob(f"{args.id}[0-9][0-9].json"):
        stale.unlink()

    names = sorted({n for p, _ in pairs.values() for n in p})
    for k, (first, last, keys) in enumerate(weeks, 1):
        tour_id = args.id * 100 + k
        export = {
            "id": tour_id,
            "url": "",
            "name": f"{args.name}, тур {k} ({first:%d.%m}–{last:%d.%m})",
            "date": last.isoformat(),
            "players": [{"id": i + 1, "name": n} for i, n in enumerate(names)],
            "matches": [match(a, b) for a, b in keys],
        }
        out = tours_dir / f"{tour_id}.json"
        out.write_text(json.dumps(export, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{out}: {export['name']}, {export['date']}, {len(keys)} matches")
    print(f"{len(pairs)} pairs, {len(games)} matches in {len(weeks)} tours")

    known = set()
    map_path = args.out / "players.csv"
    if map_path.exists():
        for line in map_path.read_text(encoding="utf-8").splitlines()[1:]:
            if line.strip():
                known.add(line.split(";", 1)[0])
    missing = [n for n in names if n not in known]
    if missing:
        print(f"Not in {map_path} yet — add 'name_brest;player' lines for:")
        for n in missing:
            print("  " + n)


if __name__ == "__main__":
    main()
