"""Build a rolling twelve-week feed from Netflix Tudum's public TSV files."""
import csv
import datetime as dt
import json
import os
import tempfile
import subprocess
from collections import defaultdict
from pathlib import Path

BASE = "https://www.netflix.com/tudum/top10/data/all-weeks-"
OUT = Path("weeks")
KINDS = ("Films", "TV")
N = 12


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(kind, folder):
    path = folder / (kind + ".tsv")
    if not path.exists():
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                        "--compressed", "--retry", "3", "--retry-all-errors",
                        "--max-time", "140", "--output", str(path), BASE + kind + ".tsv"],
                       check=True)
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)


def title(r):
    name = r["season_title"] if r["season_title"] not in ("N/A", "") else r["show_title"]
    require(name and name.strip(), "Missing title")
    return name.strip()


def metric(value):
    return None if value in ("", "N/A", "-") else int(value)


def build(folder):
    global_rows = list(rows("global", folder))
    dates = sorted({r["week"] for r in global_rows}, reverse=True)[:N]
    latest = dt.date.fromisoformat(dates[0])
    require(latest.weekday() == 6 and dates == [
        str(latest - dt.timedelta(weeks=i)) for i in range(N)
    ], "Missing global week")
    old = OUT / "index.json"
    if old.exists():
        require(dates[0] >= json.loads(old.read_text())["weeks"][0], "Stale source")
    world = defaultdict(lambda: defaultdict(dict))
    for r in global_rows:
        if r["week"] in dates:
            chart = world[r["week"]][r["category"]]
            rank = int(r["weekly_rank"])
            require(rank not in chart, "Duplicate global rank")
            chart[rank] = [title(r), metric(r["weekly_views"]), metric(r["weekly_hours_viewed"]),
                           metric(r["cumulative_weeks_in_top_10"])]
    local = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    countries = {}
    newest = ""
    for r in rows("countries", folder):
        newest = max(newest, r["week"])
        if r["week"] not in dates:
            continue
        code = r["country_iso2"]
        require(code and r["country_name"] and r["category"] in KINDS, "Invalid market")
        countries[code] = r["country_name"]
        chart = local[r["week"]][r["category"]][code]
        rank = int(r["weekly_rank"])
        require(rank not in chart, "Duplicate country rank")
        chart[rank] = title(r)
    require(newest == dates[0] and len(countries) >= 90, "Incomplete or mismatched sources")
    result = {}
    for week in dates:
        payload = {"week": week, "world": {}, "charts": {}}
        for kind in KINDS:
            for lang in ("English", "Non-English"):
                category = f"{kind} ({lang})"
                chart = world[week][category]
                require(set(chart) == set(range(1,11)), "Incomplete global chart")
                payload["world"][category] = [chart[i] for i in range(1,11)]
            ranks = {}
            scores = defaultdict(lambda: [0, 0, 0])
            markets = local[week][kind]
            require(markets.keys() == countries.keys(), "Missing market")
            for code, chart in sorted(markets.items()):
                require(set(chart) == set(range(1,11)),
                        f"Invalid ranks: {week} {kind} {code}")
                seen = set()
                for rank, name in chart.items():
                    totals = scores[name]
                    totals[0] += 11-rank
                    totals[1] += int(name not in seen)
                    seen.add(name)
                    totals[2] += int(rank == 1)
            # Rows are ordered by points. Country arrays refer to zero-based row indexes.
            names = sorted(scores, key=lambda t: (-scores[t][0], -scores[t][2], t))
            ids = {name: i for i, name in enumerate(names)}
            for code, chart in sorted(markets.items()):
                ranks[code] = [ids[chart[i]] for i in range(1,11)]
            payload["charts"][kind] = {"points": [[t,*scores[t]] for t in names], "ranks": ranks}
        result[week] = payload
    return {**result, "index": {"weeks": dates, "countries": dict(sorted(countries.items())),
                                "source": "Netflix Tudum", "schema": 1}}


def publish(result):
    OUT.mkdir(exist_ok=True)
    for name, obj in result.items():
        tmp = OUT / (name + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",",":"))+"\n", encoding="utf-8")
        tmp.replace(OUT / (name+".json"))
    for path in OUT.glob("*.json"):
        if path.stem not in result:
            path.unlink()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        publish(build(Path(temp)))
