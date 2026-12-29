"""Daily official trailer lookup. Manual rows in overrides.json:
[title,year,videoId,officialHandle]; null videoId suppresses that title.
Only unprocessed normalized titles consume search quota, including after misses.
"""
import html
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CHANNELS = """marvel sonypictures UniversalPictures pixar WBPicsInternational JioStudios
Netflix paramountpictures AmazonMGMStudios NetflixIndiaOfficial Disney disneyanimation
WarnerBros 20thCenturyStudios LionsgateMovies PrimeVideo AppleTV
Illumination SearchlightPictures FocusFeatures A24 HBO PrimeVideoIN
yrf DharmaMovies RedChilliesEntertainment tseries SonyPicturesIndia""".split()
LIMIT = 75
OUT = Path("trailers.json")
STATE = Path("trailer-checks.json")


def api(resource, **params):
    url = "https://www.googleapis.com/youtube/v3/" + resource + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-Goog-Api-Key": os.environ["YOUTUBE_API_KEY"]})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response).get("items", [])


def key(title):
    return re.sub(r"[\W_]+", " ", title.lower().replace("’", "").replace("'", "")).strip()


def read(path):
    return json.loads(Path(path).read_text())


def live_targets():
    """Use the same public charts as the app. If unavailable, retain the saved queue."""
    sources = {
        "schedule": "https://www.the-numbers.com/movies/release-schedule",
        "day": "https://www.the-numbers.com/daily-box-office-chart",
        "weekend": "https://www.the-numbers.com/international-charts-overview",
        "apple": "https://itunes.apple.com/us/rss/topmovies/limit=50/json",
    }
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    horizon = (datetime.fromisoformat(today) + timedelta(days=90)).date().isoformat()
    for source, url in sources.items():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "BoxOfficeWorldwide/0.10"})
            with urllib.request.urlopen(req, timeout=12) as response:
                text = response.read().decode("utf-8")
            if source == "apple":
                for movie in json.loads(text)["feed"]["entry"]:
                    yield movie["im:name"]["label"], None
                continue
            date = ""
            for row in re.findall(r"<tr\b.*?</tr>", text, re.I | re.S):
                if source == "schedule":
                    stamp = re.search(r'id="(\d{4}-\d\d-\d\d)"', row)
                    if stamp:
                        date = stamp[1]
                    if not today <= date <= horizon or "(wide)" not in row.lower():
                        continue
                elif "$" not in row:
                    continue
                film = re.search(r'<a\b[^>]*href="/movie/([^"]+)"[^>]*>(.*?)</a>', row, re.I | re.S)
                if not film:
                    continue
                title = html.unescape(re.sub("<[^>]*>", "", film[2])).strip()
                year = re.search(r"\(((?:19|20)\d{2})", film[1])
                if title and "…" not in title:
                    yield title, int(year[1]) if year else None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print("Skipping unavailable chart", source, type(exc).__name__)


def targets():
    # Prioritise the current Netflix charts, followed by the cross-tab queue.
    weeks = sorted(Path("weeks").glob("20*.json"), reverse=True)
    if weeks:
        latest = read(weeks[0])
        for rows in latest["world"].values():
            for row in rows[:3]:
                yield row[0], None
    yield from live_targets()
    yield from read("trailer-targets.json")
    for path in weeks:
        week = read(path)
        for chart in week["charts"].values():
            for row in chart["points"]:
                yield row[0], None


def matches(title, video):
    text = key(html.unescape(video))
    name = key(title)
    if not name or not text.startswith(name + " "):
        return False
    rest = text[len(name):].strip()
    return bool(re.match(r"^(?:\d{4} )?(?:official |new |final |teaser |main |international |hd |hindi |english )*trailer\b", rest)
                and not re.search(r"\b(reaction|fan|concept|parody|breakdown|recap|review|recast)\b", rest))


def main():
    today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    state = read(STATE) if STATE.exists() else {}
    used = state.get("used", 0) if state.get("day") == today else 0
    checked = set(state.get("checked", []))
    manual = read("overrides.json")
    blocked = {key(r[0]) for r in manual}
    previous = read(OUT)["items"]
    retained = [r for r in previous if key(r[0]) not in blocked]
    result = []
    checked.update(key(r[0]) for r in retained)
    queue = {}
    for title, year in targets():
        name = key(title)
        if name and name not in checked and name not in blocked:
            queue.setdefault(name, (title, year))
    batch = list(queue.items())[:max(0, LIMIT-used)]
    pending = [r for r in manual if r[2] and r not in previous]
    channels = {}
    if batch or pending:
        for handle in CHANNELS:
            rows = api("channels", part="id", forHandle="@"+handle)
            if not rows:
                print("Skipping unresolved channel", handle)
            if rows:
                channels[rows[0]["id"]] = handle
        if not channels:
            raise ValueError("Channel lookup failed")
    for row in manual:
        title, year, vid, handle = row
        if vid is None:
            continue
        if handle not in CHANNELS or not re.fullmatch(r"[\w-]{11}", vid, re.ASCII):
            raise ValueError(title)
        if row in pending:
            v, = api("videos", part="snippet,status", id=vid)
            if channels.get(v["snippet"]["channelId"]) != handle or "trailer" not in v["snippet"]["title"].lower() or not v["status"]["embeddable"] or v["status"]["privacyStatus"] != "public":
                raise ValueError(title)
        result.append(row)
    result.extend(retained)
    hits = 0
    for name, (title, year) in batch:
        rows = api("search", part="snippet", q=title+" official trailer", type="video",
                   videoEmbeddable="true", maxResults=25)
        for row in rows:
            s = row["snippet"]
            handle = channels.get(s["channelId"])
            if handle and matches(title, s["title"]):
                # Avoid remakes with a conflicting year in the official title.
                years = re.findall(r"\b(?:19|20)\d{2}\b",s["title"][len(title):])
                if year and years and str(year) not in years:
                    continue
                result.append([title, year, row["id"]["videoId"], handle])
                hits += 1
                break
        checked.add(name)
    if not result:
        raise ValueError("empty feed")
    print(f"Searches {len(batch)}, new matches {hits}, daily searches {used+len(batch)}/{LIMIT}, feed rows {len(result)}")
    # The workflow publishes both files in one commit, only on success.
    for path, obj in [(OUT,dict(items=result, verified=today)),
                      (STATE,dict(day=today,used=used+len(batch),checked=sorted(checked)))]:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1)+"\n")


if __name__ == "__main__":
    main()
