"""Converts a Brest pair-league spreadsheet into the committed tournament format.

The Brest organizers keep their round-robin pair league in an Excel workbook: a score matrix
("Зачет (счет)"), the final standings ("итоговая таблица") and the weekly schedule
("Расписание"). This script turns it into the same JSON that tools/drivevolan/export.js
produces, so SR.Scraper rates it exactly like a drivevolan.by tournament:

    python tools/brest/convert_xlsx.py data/brest/Brest_turnament_09.26.xlsx \
        --id 1 --name "Брестская лига пар 2026"

Every week of the schedule becomes a tour of its own — a separate tournament dated on its
last day — so the league interleaves with other events in the rating timeline instead of
landing on its final date. League 1 is written as data/brest/tournaments/101.json, 102.json…
(stale tour files of that league are removed). Names stay exactly as the sheet spells them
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


def read_pairs(standings):
    """Pair number -> (player names, standings row) from the final table: П-1 in column C,
    "Фамилия Имя/Фамилия Имя" in D, then games, wins, losses, sets won/lost, points won/lost."""
    pairs = {}
    for (r, c), v in standings.items():
        m = PAIR_RE.match(v)
        if c != 3 or not m:
            continue
        names = standings.get((r, 4), "")
        if "/" not in names:
            continue  # empty slot (П-19…П-21)
        row = [as_int(standings.get((r, col))) for col in range(5, 14)]
        pairs[int(m.group(1))] = ([n.strip() for n in names.split("/")], row)
    return pairs


def read_scores(scores, pairs):
    """The score matrix: pair i occupies rows 4+3(i-1)…+2, opponent j columns 3+3(j-1)…+2.
    In that 3×3 block the first column holds sets won by i (row 1) and by j (row 2); the other
    two columns hold i's and j's points of games 1–3. Returns {(i, j): [[i, j], …]} for i < j."""
    games = {}
    for i in pairs:
        for j in pairs:
            if i == j:
                continue
            r0, c0 = 4 + 3 * (i - 1), 3 + 3 * (j - 1)
            g = []
            for k in range(3):
                a, b = as_int(scores.get((r0 + k, c0 + 1))), as_int(scores.get((r0 + k, c0 + 2)))
                if a is not None and b is not None and (a or b):
                    g.append([a, b])
            if not g:
                continue
            if i < j:
                games[(i, j)] = g
            else:
                mirror = [[b, a] for a, b in g]
                other = games.get((j, i))
                if other is not None and other != mirror:
                    sys.exit(f"П-{j} vs П-{i}: matrix halves disagree: {other} vs {mirror}")
                games.setdefault((j, i), mirror)
    return games


def read_weeks(schedule):
    """Weeks of the schedule, in order: [(first day, last day, [pair keys])]. Each week block
    has a header row with dates in columns D, F, H, J, L, and below it the two pairs of every
    game in (D,E), (F,G)… Days are read left to right. A block whose dates go back in time is
    taken for a typo (the sheet has a "15.06.2026" week between October ones) and merged into
    the week before it."""
    day_cols = [4, 6, 8, 10, 12]
    rows = sorted({r for (r, _) in schedule})
    weeks, seen = [], set()
    header, block = None, []

    def date_at(r, c):
        m = DATE_RE.match(schedule.get((r, c), ""))
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None

    def flush():
        if header is None:
            return
        days = [d for d in (date_at(header, c) for c in day_cols) if d]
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
        if date_at(r, 4):
            flush()
            header, block = r, []
        else:
            block.append(r)
    flush()
    return weeks


def check_totals(pairs, games):
    """Recomputes every pair's line of the final table from the matrix — a guard against
    reading the matrix with the wrong offsets."""
    for i, (_, row) in pairs.items():
        played = wins = sets_w = sets_l = pts_w = pts_l = 0
        for (a, b), g in games.items():
            if i not in (a, b):
                continue
            mine = g if i == a else [[y, x] for x, y in g]
            played += 1
            w = sum(1 for x, y in mine if x > y)
            l = len(mine) - w
            wins += w > l
            sets_w, sets_l = sets_w + w, sets_l + l
            pts_w += sum(x for x, _ in mine)
            pts_l += sum(y for _, y in mine)
        got = [played, wins, played - wins, sets_w, sets_l, sets_w - sets_l, pts_w, pts_l, pts_w - pts_l]
        if got != row:
            sys.exit(f"П-{i}: matrix gives {got}, final table says {row}")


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
    games = read_scores(sheets[SCORES], pairs)
    check_totals(pairs, games)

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
