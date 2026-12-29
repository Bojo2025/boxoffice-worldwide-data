"""Daily official trailer lookup. Manual rows in overrides.json:
[title,year,videoId,officialHandle]; null videoId suppresses that title.
Reserve 15 daily searches for due retries, up to three per miss. Dates use Pacific time.
Queue priority: current Netflix India chart, Indian titles abroad, then the
worldwide Netflix chart, the manual target queue and older weeks. The
Numbers and Apple theatrical sources are no longer read.
"""
import html
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CHANNELS = """marvel sonypictures UniversalPictures pixar WBPicsInternational JioStudios
Netflix paramountpictures AmazonMGMStudios NetflixIndiaOfficial Disney disneyanimation
WarnerBros 20thCenturyStudios LionsgateMovies PrimeVideo AppleTV
Illumination SearchlightPictures FocusFeatures A24 HBO PrimeVideoIN
yrf DharmaMovies RedChilliesEntertainment tseries SonyPicturesIndia
AngelStudiosInc AvatarOfficial UTVMotionPictures netflixkcontent NetflixJP netflixph
NetflixBrasil NetflixFrance stillwatchingnetflix FXNetworks dcofficial paramountplus
neonrated DisneyUK HombaleFilms MaddockFilms suntv VyjayanthiNetwork MythriMovieMakers
SonyMusicIndia ZeeStudios TipsOfficial SunPictures JungleePictures LycaProductions
JioHotstar SaregamaMusic ThinkMusicOfficial MangoMusic ExcelEntertainment
GoldminesTelefilms AGSEntertainment PanoramaStudios TSeriesTamil ManoramaMAX""".split()
LIMIT = 75
RETRY_LIMIT = 15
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



def targets(active):
    # Priority: current Netflix India chart, Indian titles abroad, the
    # worldwide Netflix chart, then the manual queue and older weeks.
    weeks = sorted(Path("weeks").glob("20*.json"), reverse=True)
    if not weeks:
        yield from read("trailer-targets.json")
        return
    latest = read(weeks[0])
    for chart in latest["charts"].values():
        active.update(key(r[0]) for r in chart["points"])
    for rows in latest["world"].values():
        active.update(key(r[0]) for r in rows)
    india_now = []
    for kind in ("Films", "TV"):
        chart = latest["charts"][kind]
        india_now.append([chart["points"][i][0] for i in chart["ranks"]["IN"]])
    for film, show in zip(*india_now):
        yield film, None
        yield show, None
    # Indian titles abroad: charted in India's Top 10 in some week of the
    # feed, ordered by this week's country count, then #1 spots.
    payloads = [latest] + [read(path) for path in weeks[1:]]
    indian = set()
    for week in payloads:
        for chart in week["charts"].values():
            indian.update(key(chart["points"][i][0]) for i in chart["ranks"]["IN"])
    abroad = []
    for chart in latest["charts"].values():
        for row in chart["points"]:
            if key(row[0]) in indian:
                abroad.append((-row[2], -row[3], row[0]))
    for _, _, title in sorted(abroad):
        yield title, None
    for category in ("Films (Non-English)", "TV (Non-English)",
                     "Films (English)", "TV (English)"):
        for row in latest["world"].get(category, []):
            yield row[0], None
    yield from read("trailer-targets.json")
    for week in payloads:
        for chart in week["charts"].values():
            for row in chart["points"]:
                yield row[0], None


# Match a whole title, never a substring of a sequel. Only approved studio
# branding and release labels may surround the name before the trailer marker.
BRAND = (r"(?:marvel studios|marvel|disney(?:s| pixar)?|pixar|netflix|"
         r"warner bros(?: pictures)?|20th century studios|universal pictures|"
         r"sony pictures|paramount pictures|angel studios|prime video|"
         r"dc studios|a24|jio studios|amazon mgm studios|zee studios|sun pictures|"
         r"excel entertainment)(?: presents)?")
MARKER = re.compile(
    r"\b(?:(?:official|new|final|main|international|theatrical|teaser|"
    r"hd|hindi|english|telugu|tamil|kannada|malayalam) )*"
    r"(?:trailer(?: oficial)?|official teaser|teaser oficial|bande annonce officielle)"
    r"(?: \d{1,2})?\b")
REJECT = re.compile(
    r"\b(?:clips?|reactions?|reacts?|fan|concept|parody|breakdown|recap|"
    r"review|recast|remake|explained|featurette|behind the scenes|sneak peek|"
    r"deleted scene|movie scene|first look|tv spot|compilation|mashup|"
    r"watch party|trailer launch|making of|bloopers?|interview|promo)\b")


def clean(text):
    text = key(html.unescape(text))
    text = re.sub(r"\bs0*(\d{1,2})\b", r"season \1", text)
    return re.sub(r"\b(season|part) 0*(one|two|three|four|five|\d+)\b",
                  lambda m: m[1]+" "+dict(one="1", two="2", three="3",
                                           four="4", five="5").get(m[2], m[2]), text)


def title_pattern(title):
    name = clean(re.sub(r"\s*\((?:19|20)\d{2}\)$", "", title))
    name = re.sub(r" limited series$", "", name)
    # A generic series trailer is acceptable for the first season only.
    first = name.endswith(" season 1")
    if first:
        name = name.removesuffix(" season 1")
    name = name.removeprefix("disneys ")
    if not name:
        return None
    return (rf"(?:{BRAND} )?{re.escape(name)}" +
            (r"(?: season 1)?" if first else "") +
            r"(?: limited series)?(?: (?:19|20)\d{2})?")


def matches(title, video, year=None, published=None):
    pattern = title_pattern(title)
    raw = html.unescape(video)
    text = clean(raw)
    if not pattern or REJECT.search(text) or re.search(
            r"\b(?:trailer|teaser) (?:comparison|edit|music|song|soundtrack|launch|event|announcement)\b", text):
        return False
    year_in_title = re.search(r"\(((?:19|20)\d{2})\)$", title)
    year = int(year or (year_in_title[1] if year_in_title else 0))
    if year:
        base = re.sub(r"\(((?:19|20)\d{2})\)$", "", title)
        dates = set(re.findall(r"\b(?:19|20)\d{2}\b", text)) - set(key(base).split())
        if dates - {str(year)}:
            return False
        if published and not dates and not year-2 <= int(published[:4]) <= year+1:
            return False
    # Never substitute a different season or part.
    for kind, number in re.findall(r"\b(season|part) (\d+)\b", text):
        if (kind, number) not in re.findall(r"\b(season|part) (\d+)\b", clean(title)):
            return False
    # Normalize e.g. "Show | Official Trailer | Season 2" without ignoring the number.
    suffix = re.search(r" (season|part) (\d+)$", clean(title))
    if suffix:
        number = suffix[0].strip()
        text = re.sub(r"(official trailer|official teaser|teaser trailer|trailer) "
                      + re.escape(number) + r"\b", lambda m: number+" "+m[1], text)
    # Only consider publisher-branded or exact titles, not free-form substring hits.
    for marker in MARKER.finditer(text):
        before, after = text[:marker.start()].strip(), text[marker.end():].strip()
        if re.fullmatch(pattern, before):
            if re.match(r"^(?:for|of|vs|and|chapter|episode|season|part)\b", after):
                continue
            return True
        # Trailer first, possibly with the studio or cast in another segment.
        if not before or re.fullmatch(BRAND, before):
            after = re.sub(r"^(?:for|hd) ", "", after)
            if re.fullmatch(pattern + rf"(?: {BRAND})?", after):
                return True
        for field in re.split(r"\s*(?:[|–—]|\s-\s)\s*", raw):
            if re.fullmatch(pattern, clean(field)):
                others = clean(raw.replace(field, "", 1))
                rest = MARKER.sub("", others).strip()
                if not rest or re.fullmatch(rf"(?:{BRAND} ?)+", rest):
                    return True
    return False


def due_date(day, current):
    if current:
        return day + timedelta(days=7)
    # Advance one calendar month, clamping dates such as January 31.
    first = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return min(first + timedelta(days=day.day-1),
               (first + timedelta(days=32)).replace(day=1) - timedelta(days=1))


def plan(state, excluded, today):
    misses = {k: dict(v) for k, v in state.get("misses", {}).items() if k not in excluded}
    active = set()
    fresh = {}
    for title, year in targets(active):
        name = key(title)
        if not name or name in excluded:
            continue
        if name in misses:
            if year and not misses[name]["year"]:
                misses[name]["year"] = year
        elif name not in fresh or (year and not fresh[name][1]):
            fresh[name] = (title, year)
    retries = []
    for name, info in misses.items():
        if info["retries"] >= 3:
            continue
        if not info.get("requeue"):
            last = date.fromisoformat(info["last"])
            current = name in active or (info["year"] or 0) >= today.year
            if today < due_date(last, current):
                continue
        retries.append((name, (info["title"], info["year"])))
    retries.sort(key=lambda item: (not misses[item[0]].get("requeue"), misses[item[0]]["last"]))
    return list(fresh.items()) + retries, misses


def allocate(queue, misses, remaining, retries_used):
    # Unneeded retry slots go to fresh titles. Respect earlier runs today.
    fresh, due = [], []
    for item in queue:
        (due if item[0] in misses else fresh).append(item)
    reserved = min(len(due), remaining, max(0, RETRY_LIMIT - retries_used))
    return fresh[:remaining - reserved] + due[:reserved]


def main():
    today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    state = read(STATE) if STATE.exists() else {}
    used = state.get("used", 0) if state.get("day") == today else 0
    retries_used = state.get("retries_used", 0) if state.get("day") == today else 0
    manual = read("overrides.json")
    blocked = {key(r[0]) for r in manual}
    previous = read(OUT)["items"]
    retained = [r for r in previous if key(r[0]) not in blocked]
    result = []
    remaining = max(0, LIMIT-used)
    excluded = blocked | {key(r[0]) for r in retained}
    if remaining:
        queue, misses = plan(state, excluded, date.fromisoformat(today))
    else:
        queue, misses = [], state.get("misses", {})
    batch = allocate(queue, misses, remaining, retries_used)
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
            if (channels.get(v["snippet"]["channelId"]) != handle
                    or not MARKER.search(clean(v["snippet"]["title"]))
                    or REJECT.search(clean(v["snippet"]["title"]))
                    or not v["status"]["embeddable"]
                    or v["status"]["privacyStatus"] != "public"):
                raise ValueError(title)
        result.append(row)
    result.extend(retained)
    hits = 0
    attempts = 0
    for name, (title, year) in batch:
        old = misses.get(name)
        query = re.sub(r"(?i)[: ]+limited series$", "", title).strip()
        suffix = " official teaser" if old and old["retries"] == 1 else " trailer"
        attempts += 1
        if old is not None:
            retries_used += 1
        try:
            rows = api("search", part="snippet", q=query+suffix, type="video",
                       videoEmbeddable="true", maxResults=50)
        except (OSError, ValueError) as exc:
            # Count the request, but never mark a network or API error as a miss.
            print("::warning::Stopped trailer searches after", type(exc).__name__)
            break
        for row in rows:
            snippet = row["snippet"]
            handle = channels.get(snippet["channelId"])
            if handle and matches(title, snippet["title"], year, snippet.get("publishedAt")):
                result.append([title, year, row["id"]["videoId"], handle])
                misses.pop(name, None)
                hits += 1
                break
        else:
            misses[name] = dict(title=title, year=year, last=today,
                                retries=old["retries"]+1 if old else 0)
    if not result:
        raise ValueError("empty feed")
    print(f"Searches {attempts}, new matches {hits}, daily searches {used+attempts}/{LIMIT}, retries {retries_used}/{RETRY_LIMIT}, feed rows {len(result)}")
    # The workflow publishes both files in one commit, only on success.
    for path, obj in [(OUT,dict(items=result, verified=today)),
                      (STATE,dict(day=today,used=used+attempts,retries_used=retries_used,misses=misses))]:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1)+"\n")


if __name__ == "__main__":
    main()
