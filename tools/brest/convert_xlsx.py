"""Converts a Brest pair-league spreadsheet into the committed tournament format.

The Brest organizers keep their round-robin pair league in an Excel workbook: a score matrix
("Зачет (счет)"), the final standings ("итоговая таблица") and the weekly schedule
("Расписание"). This script turns it into the same JSON that tools/drivevolan/export.js
produces, so SR.Scraper rates it exactly like a drivevolan.by tournament:

    python tools/brest/convert_xlsx.py data/brest/Brest_turnament_09.26.xlsx \
        --id 1 --name "Брестская лига пар, сентябрь–октябрь 2026" --date 2026-10-20

writes data/brest/tournaments/1.json. Names stay exactly as the sheet spells them
("Фамилия Имя"); data/brest/players.csv maps them to ours. Names the map doesn't know yet are
listed on stdout so they can be reviewed and appended.

Only the standard library is used: an .xlsx is a zip of XML parts.
"""

import argparse
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
PAIR_RE = re.compile(r"^П-(\d+)$")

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


def read_order(schedule):
    """Order in which pairs met, from the schedule: each week block has a header row with a
    date in columns D, F, H, J, L, and below it the two pairs of every game in (D,E), (F,G)…
    Blocks are read top to bottom, days left to right."""
    day_cols = [4, 6, 8, 10, 12]
    rows = sorted({r for (r, _) in schedule})
    order, seen = [], set()
    block = []

    def flush():
        for col in day_cols:
            for r in block:
                a = PAIR_RE.match(schedule.get((r, col), ""))
                b = PAIR_RE.match(schedule.get((r, col + 1), ""))
                if a and b:
                    key = tuple(sorted((int(a.group(1)), int(b.group(1)))))
                    if key not in seen:
                        seen.add(key)
                        order.append(key)

    for r in rows:
        if re.match(r"\d\d\.\d\d\.\d{4}", schedule.get((r, 4), "")):
            flush()
            block = []
        else:
            block.append(r)
    flush()
    return order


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
    ap.add_argument("--id", type=int, required=True, help="number of the output file, tournaments/<id>.json")
    ap.add_argument("--name", required=True, help="tournament name shown on the site")
    ap.add_argument("--date", required=True, help="YYYY-MM-DD, the last day of play")
    ap.add_argument("--category", default="XD", help="event code: XD = mixed without a level")
    ap.add_argument("--out", type=Path, default=Path("data/brest"))
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    sheets = read_workbook(args.xlsx)
    pairs = read_pairs(sheets[STANDINGS])
    games = read_scores(sheets[SCORES], pairs)
    check_totals(pairs, games)

    order = read_order(sheets[SCHEDULE])
    unscheduled = sorted(k for k in games if k not in order)
    sequence = [k for k in order if k in games] + unscheduled

    matches = []
    for a, b in sequence:
        g = games[(a, b)]
        won_a = sum(1 for x, y in g if x > y) > len(g) / 2
        matches.append({
            "category": args.category,
            "round": None,
            "side_a": pairs[a][0],
            "side_b": pairs[b][0],
            "winner": "a" if won_a else "b",
            "score": ", ".join(f"{x}-{y}" for x, y in g),
            "status": "",
        })

    names = sorted({n for p, _ in pairs.values() for n in p})
    export = {
        "id": args.id,
        "url": "",
        "name": args.name,
        "date": args.date,
        "players": [{"id": i + 1, "name": n} for i, n in enumerate(names)],
        "matches": matches,
    }
    out = args.out / "tournaments" / f"{args.id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(export, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{out}: {len(pairs)} pairs, {len(matches)} matches ({len(unscheduled)} not found in the schedule)")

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
