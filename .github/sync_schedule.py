"""Keep the Winner League dates in next-game-strip.html equal to basket.co.il.

Games are matched by round number. Only the date/time of games that have not
been played yet is changed. Anything the script cannot safely handle (a changed
opponent, swapped home side, a new cup/playoff game) is left alone and written
to the notes file, so a person can deal with it.

A game with instead:"YYYY-MM-DD" was moved by the club before the league site
showed it. Its date is kept while the site still has that old date, or the new
one, as "not final". Anything else on the site wins, and the mark is removed.

Usage: python sync_schedule.py [--html saved_page.html] [--dry-run] [--notes FILE]
"""
import argparse
import html
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

URL = "https://basket.co.il/team.asp?TeamId=2115"
HOLON_ID = "2115"
STRIP = Path(__file__).resolve().parent.parent / "next-game-strip.html"
MIN_LEAGUE_ROWS = 20  # a full season has 26; fewer means the page changed or broke

# Short name on basket.co.il -> name in the strip
NAMES = {
    'מכבי ת"א': "מכבי תל אביב",
    'הפועל ת"א': "הפועל תל אביב",
    "הפועל י-ם": "הפועל ירושלים",
    'הפועל ב"ש': "הפועל באר שבע",
    "מכבי רמת גן": "מכבי רמת גן",
    "נס ציונה": "עירוני נס ציונה",
    "קריית אתא": "עירוני קריית אתא",
    "הפועל אילת": "הפועל אילת",
    "ראשון לציון": "מכבי ראשון לציון",
    "גליל עליון": "הפועל גליל עליון",
    "הפועל העמק": "הפועל העמק",
    "מכבי אשדוד": "מכבי אשדוד",
    "בני הרצליה": "בני הרצליה",
}


def download():
    request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return response.read().decode("utf-8")
        except OSError as error:
            print(f"Download attempt {attempt + 1} failed: {error}")
            time.sleep(15)
    sys.exit("Could not download the schedule; nothing was changed.")


def clean(cell):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", cell)).split())


def parse_page(page):
    """Return a list of dicts: date (YYYY-MM-DD or YYYY-MM-DDTHH:MM), title, home, opponent."""
    games = []
    for row in re.findall(r'<tr class="row (?:odd|even)">(.*?)</tr>', page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        teams = re.findall(
            r'team\.asp\?TeamId=(\d+)">.*?class="game_item mid">(.*?)</div>', row, re.S
        )
        if len(cells) < 5 or len(teams) != 2 or HOLON_ID not in (teams[0][0], teams[1][0]):
            continue
        day = re.match(r"\s*(\d{2})/(\d{2})/(\d{4})", cells[0])
        if not day:
            continue
        date = f"{day[3]}-{day[2]}-{day[1]}"
        datetime.strptime(date, "%Y-%m-%d")
        clock = re.fullmatch(r"\s*([01]\d|2[0-3]):([0-5]\d)\s*", re.sub(r"<[^>]+>", "", cells[1]))
        if clock and clock[0].strip() != "00:00":
            date += f"T{clock[1]}:{clock[2]}"
        home = teams[0][0] == HOLON_ID
        games.append({
            "date": date,
            "tentative": "לא סופי" in clean(cells[0]),
            "title": clean(cells[2]),
            "home": home,
            "opponent": clean(teams[1 if home else 0][1]),
        })
    return games


def sync(source, games, today):
    """Return (new source, list of changes, list of notes)."""
    changes, notes = [], []
    league_rows = 0
    for game in games:
        day = game["date"][:10]
        label = f'{game["title"]}, {game["opponent"]}, {game["date"].replace("T", " ")}'
        number = re.search(r"ליגת.*מחזור\s+(\d+)\s*$", game["title"])
        if number:
            league_rows += 1
        if day < today:
            continue
        if not number:
            notes.append(f"משחק חדש שלא נמצא בבלוק: {label}")
            continue
        pattern = re.compile(
            r'\{ date:"([^"]+)",(\s*)opponent:"([^"]+)",\s*home:(true|false),'
            r'\s*competition:"ליגת ווינר סל",\s*round:"מחזור ' + number[1] + r'"(,\s*instead:"([^"]+)")?'
        )
        found = list(pattern.finditer(source))
        if len(found) != 1:
            notes.append(f"המחזור לא נמצא בבלוק: {label}")
            continue
        match = found[0]
        if NAMES.get(game["opponent"]) != match[3]:
            notes.append(f"היריבה שונה מהבלוק ({match[3]}): {label}")
            continue
        if (match[4] == "true") != game["home"]:
            notes.append(f"הביתיות שונה מהבלוק: {label}")
            continue
        if match[5]:
            if game["tentative"] and day in (match[6], match[1][:10]):
                continue  # the club's date holds
            source = source[:match.start(5)] + source[match.end(5):]
        elif match[1] == game["date"]:
            continue
        gap = " " * max(1, 17 - len(game["date"]))
        new = f'{{ date:"{game["date"]}",{gap}opponent:'
        old = f'{{ date:"{match[1]}",{match[2]}opponent:'
        source = source[:match.start()] + new + source[match.start() + len(old):]
        changes.append(f'מחזור {number[1]}, {match[3]}: {match[1]} -> {game["date"]}')
    if league_rows < MIN_LEAGUE_ROWS:
        sys.exit(f"Only {league_rows} league games were read; nothing was changed.")
    return source, changes, notes


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--html")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--notes")
    args = parser.parse_args()

    page = Path(args.html).read_text(encoding="utf-8") if args.html else download()
    source = STRIP.read_bytes().decode("utf-8")
    today = datetime.now(ZoneInfo("Asia/Jerusalem")).strftime("%Y-%m-%d")
    updated, changes, notes = sync(source, parse_page(page), today)

    print("\n".join(changes) or "No date changes.")
    for note in notes:
        print("NOTE:", note)
    if args.notes and notes:
        Path(args.notes).write_text("\n".join(f"- {n}" for n in notes) + "\n", encoding="utf-8")
    if changes and not args.dry_run:
        STRIP.write_bytes(updated.encode("utf-8"))


if __name__ == "__main__":
    main()
