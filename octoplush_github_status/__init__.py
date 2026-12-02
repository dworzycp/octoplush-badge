"""
Octoplush keeps an eye on githubstatus.com and wears GitHub's mood on its face:
happy when all is well, worried during minor trouble or maintenance, and sad
during a major outage. The case lights flash for as long as GitHub has trouble
and stay off when all is well.

Status comes from the public Statuspage API, which needs no key. Each check
downloads the tiny status.json in the background so the animation never stalls;
incident and component details are only fetched while something is wrong. The
Wi-Fi details come from secrets.py. Without them, or while the network keeps failing,
the app falls back to a demo so the faces can still be shown.

Ambient mode keeps watching with the screen dimmed, so the badge can be left on.

Poke the Octoplush: the badge shows a QR code for a GitHub issue
(dworzycp/octoplush-badge#1 unless OCTOPLUSH_REPO and OCTOPLUSH_ISSUE in
secrets.py say otherwise). Each new emoji reaction on it pops up the
reactor's avatar and @username, and Octoplush acts the emoji out. Only emoji,
usernames and avatars are ever shown, never typed text.

Controls:
* Select = Check again now
* Hold Select = Ambient mode (any button wakes the full display)
* Up / Down = Demo: step through the moods
* Back = Leave the demo and go back to live status
* Right = Recent history (Up / Down scroll, Left or Back returns)
* Left = Poke page with the QR code (Select plays a test poke, Left or Back returns)
"""

import gc
import json
import math
import os
import random
import sys
import time

APP_DIR = "/system/apps/octoplush_github_status"
os.chdir(APP_DIR)
sys.path.insert(0, APP_DIR)

import missing_details

try:
    import secrets
except ImportError:
    secrets = None

MISSING = missing_details.missing("WIFI_SSID")
fetch = None
if not MISSING:
    import wifi
    try:
        import fetch
    except ImportError:
        import requests
if fetch:
    try:
        # GitHub's API replies with long headers
        fetch.AsyncFetch.MAX_HEADER_BYTES = max(8192, fetch.AsyncFetch.MAX_HEADER_BYTES)
    except (AttributeError, TypeError):
        pass

badge.mode(HIRES | VSYNC)

WIDTH, HEIGHT = screen.width, screen.height

API = "https://www.githubstatus.com/api/v2/"
STATUS_URL = API + "status.json"                       # ~0.2 KB, every check
INCIDENTS_URL = API + "incidents/unresolved.json"      # only while not "none"
MAINTENANCE_URL = API + "scheduled-maintenances/active.json"
COMPONENTS_URL = API + "components.json"
TEMP_FILE = "/state/octoplush_status.tmp"
REFRESH_MS = 60_000
RETRY_MS = 15_000
# slow Wi-Fi can take a while, so only give up on a download after this long
FETCH_TIMEOUT_MS = 45_000
REQUEST_TIMEOUT = 20
WIFI_TIMEOUT = 10
WIFI_RETRIES = 100000
FAILS_BEFORE_DEMO = 3
MAX_COMPONENTS = 3
MAX_TEXT = 90

HAPPY, WORRIED, SAD = 0, 1, 2
MOODS = (HAPPY, WORRIED, SAD)

MOOD_FOR_INDICATOR = {
    "none": HAPPY,
    "minor": WORRIED,
    "maintenance": WORRIED,
    "major": SAD,
    "critical": SAD,
}

HEADLINES = ("All good!", "Some trouble", "Major outage")
DEMO_DESCRIPTIONS = (
    "All Systems Operational",
    "Minor Service Outage",
    "Major System Outage",
)
DEMO_INCIDENTS = (
    None,
    "Degraded performance for Actions",
    "Incident with Git Operations",
)
DEMO_COMPONENTS = ((), ("Actions",), ("Git Operations", "Pull Requests", "API Requests"))

ACCENT_RGB = ((95, 237, 131), (255, 196, 70), (255, 110, 110))
ACCENTS = tuple(color.rgb(*rgb) for rgb in ACCENT_RGB)

background = color.rgb(13, 17, 23)
panel = color.rgb(22, 27, 34)
text_color = color.rgb(230, 237, 243)
muted = color.rgb(139, 148, 158)

title_font = font.futile
body_font = font.sins

# The sheet is four tentacle phases across, and (happy, worried, sad) x
# (eyes open, blinking) down.
SPRITE = 48
SCALE = 3
SIZE = SPRITE * SCALE
PHASES = 4
octoplush = image.load("assets/octoplush.png").spritesheet(PHASES, 6)

# The mascot stands with its feet at GROUND, centred on STAGE_X.
STAGE_X = 80
GROUND = 206

# per mood: tentacle frames a second, and case lights that flash (on, off) in ms
WIGGLE_FPS = (9, 6, 2.5)
LIGHT_FLASH = (None, (500, 1000), (300, 300))

MAX_PARTICLES = 64
BACK_KINDS = ("rain", "star", "flame", "smoke")   # drawn behind the mascot
CONFETTI_RGB = ((255, 90, 120), (255, 206, 70), (90, 200, 255), (120, 230, 120),
                (200, 130, 255), (255, 150, 60))

# Ambient mode: hold Select this long to enter, then a dim screen redrawn rarely.
HOLD_MS = 800
AMBIENT_BACKLIGHT = 0.05
AMBIENT_REDRAW_MS = 1000

# Recent history: incidents.json (~320 KB, the last 50 incidents) is fetched in
# the background now and then, scanned a slice per frame, and cached compactly.
HISTORY_URL = API + "incidents.json"
HISTORY_TEMP = "/state/octoplush_history.tmp"
HISTORY_CACHE = "/state/octoplush_history.json"
HISTORY_MS = 30 * 60_000
HISTORY_RETRY_MS = 5 * 60_000
HISTORY_TIMEOUT_MS = 180_000
SCAN_CHUNK = 4096           # most bytes scanned per frame
SCAN_MIN_CHUNK = 512        # fewest bytes scanned per frame (and the first step)
SCAN_BUDGET_US = 4000       # time the history scan may take from each frame
SCAN_WINDOW = 1200          # an incident's name and times sit this close before "impact"
STRIP_DAYS = 14
STRIP_Y = HEIGHT - 40       # main-screen strip, just above the footer
PAGE_DAYS = 30
LIST_ROWS = 5
DAY = 86400

IMPACTS = ("none", "minor", "major", "critical")
UNKNOWN, CLEAR = -2, -1     # day cells with no data, and with no incident
CELL_RGB = {
    UNKNOWN: (48, 54, 61),
    CLEAR: (63, 185, 80),
    0: (88, 166, 255),      # an incident with no impact (notices, maintenance)
    1: (255, 196, 70),
    2: (255, 140, 60),
    3: (255, 90, 90),
}

WORD_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"


def setting(name, default=""):
    value = getattr(secrets, name, default) if secrets else default
    return default if value is None else value


def valid_login(login):
    return (isinstance(login, str) and 0 < len(login) <= 39
            and all(c in WORD_CHARS for c in login)
            and login[0] != "-")


def read_repo(value):
    value = str(value or "").strip().strip("/")
    if value.startswith("https://github.com/"):
        value = value[len("https://github.com/"):]
    parts = value.split("/")
    if len(parts) != 2 or not valid_login(parts[0]):
        return ""
    if not 0 < len(parts[1]) <= 100 or not all(c in WORD_CHARS + "_." for c in parts[1]):
        return ""
    return value


def read_issue(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


# Poke the Octoplush: new reactions on one GitHub issue make the mascot act out.
# secrets.py can point it at another issue, or turn it off with OCTOPLUSH_ISSUE = 0.
POKE_REPO = read_repo(setting("OCTOPLUSH_REPO", "dworzycp/octoplush-badge"))
POKE_ISSUE = read_issue(setting("OCTOPLUSH_ISSUE", 1))
POKE_ON = bool(POKE_REPO and POKE_ISSUE)
TOKEN = str(setting("OCTOPLUSH_TOKEN") or setting("GITHUB_TOKEN") or "").strip()
GITHUB_API = "https://api.github.com/"
POKE_API = GITHUB_API + "repos/%s/issues/%d" % (POKE_REPO, POKE_ISSUE)
POKE_URL = "https://github.com/%s/issues/%d" % (POKE_REPO, POKE_ISSUE)
USER_AGENT = "GitHub Universe Badge 2026 - Octoplush"
# anonymous calls share 60 an hour per IP (and venue Wi-Fi shares IPs), so poll gently
POKE_POLL_MS = 8_000 if TOKEN else 90_000
# people are likely poking while the QR page is up and for this long after it closes or
# after the last poke; the big history download waits, so a poke never queues behind it
POKE_LIVELY_MS = 3 * 60_000
POKE_SYNC_MS = 10 * 60_000  # re-read the issue's reaction totals now and then
POKE_MAX_WAIT_MS = 5 * 60_000
AVATAR_URL = "https://wsrv.nl/?url=https://github.com/%s.png&w=%d&h=%d&fit=cover&mask=circle&output=png"
AVATAR_PX = 40
AVATAR_FILE = "/state/octoplush_av_%s.png"
AVATAR_TIMEOUT_MS = 30_000
AVATAR_WAIT_MS = 4_000      # a poke waits this long for its avatar before playing anyway
AVATAR_POP_MS = 300         # an avatar that arrives after that pops in mid-poke
MAX_RECENT = 6
MAX_QUEUE = 8
ACT_MS = 3_600
ACT_GAP_MS = 350
CHEER_MS = 20_000
QR_QUIET = 3                # light modules around the code

# in the API's order; the art is a row of 16x16 icons in assets/emoji.png
REACTIONS = ("+1", "-1", "laugh", "hooray", "confused", "heart", "rocket", "eyes")
ACT_LABELS = ("nods along!", "shakes its head", "giggles!", "party time!",
              "sulks...", "feels the love", "blasts off!", "looks around")
DEMO_ORDER = ("rocket", "hooray", "heart", "eyes", "laugh", "+1", "confused", "-1")
DEMO_LOGINS = ("octocat", "hubot", "defunkt", "mojombo")
emoji = image.load("assets/emoji.png").spritesheet(len(REACTIONS), 1)

try:
    from badgeware import get_backlight
except ImportError:
    get_backlight = None

ambient_on = False
ambient_drawn = None        # (mood, frame) last drawn in ambient mode
saved_backlight = 1.0
saved_clear = None
select_since = None         # when Select went down, if it may still become a hold

# What is on screen. `live` is the last real reading; `demo_mood` overrides it.
live = None                 # {"mood", "description", "incident", "components"}
demo_mood = None
fault = None                # why the last attempt failed
fails = 0
fetched_at = None
next_fetch = 0
download = None             # the request in flight, if any
stage = None                # what it is fetching: "status", "incident", "components" or "history"
lit = None                  # the case light level last set

# History: (name, severity, start, end or None) newest first, in UTC seconds.
history = None
history_since = None        # data before this time is unknown (the list is capped)
history_failed = False
scanner = None              # the incidents.json scan in progress
next_history = 0
clock_ref = None            # (UTC seconds, badge.ticks) from the newest timestamp seen
cells_cache = {}
fit_cache = {}
history_open = False        # the details page
scroll = 0

# Poke: reactions are read oldest first, so the newest id seen so far marks what's new.
poke_known = None           # reactions on the issue, as far as we know
poke_high = None            # newest reaction id seen; None until the first look
poke_settling = True        # the first look only notes what's there, it plays nothing
poke_counts = {}
poke_synced = 0
poke_page = (6, 1)          # (per_page, page) of the reactions request in flight
next_poke = 0
poke_wait = POKE_POLL_MS
poke_fault = None
poke_queue = []             # [login, reaction index, queued at]
lively_until = 0            # no history downloads until then
act = None                  # the poke playing: {"login", "kind", "start"}
act_done = 0
cheer_until = 0
recent = []                 # logins, newest first
avatars = {}                # login -> image, or None when it couldn't be fetched
avatar_at = {}              # login -> when its avatar arrived, for the pop
avatar_queue = []
avatar_login = None         # whose avatar is downloading
demo_pokes = 0
poke_open = False           # the QR page
poke_return = None          # the page a poke interrupted, to go back to
qr_image = None


def clip(value):
    value = str(value or "").strip()
    return value if len(value) <= MAX_TEXT else value[:MAX_TEXT - 3] + "..."


def read_incident(payload):
    for entry in payload.get("incidents") or ():
        if entry.get("status") not in ("resolved", "postmortem"):
            return clip(entry.get("name"))
    for entry in payload.get("scheduled_maintenances") or ():
        if entry.get("status") == "in_progress":
            return clip(entry.get("name"))
    return None


def read_components(payload):
    components = []
    for entry in payload.get("components") or ():
        if entry.get("group") or entry.get("status") in (None, "operational"):
            continue
        name = clip(entry.get("name"))
        if name and not name.startswith("Visit "):
            components.append(name)
        if len(components) >= MAX_COMPONENTS:
            break
    return tuple(components)


def forget(path):
    try:
        os.remove(path)
    except OSError:
        pass


def forget_temp():
    forget(TEMP_FILE)


# the simulator runs in a browser, which sets its own User-Agent; adding one makes
# the browser ask the server first (CORS), and wsrv.nl says no
IN_BROWSER = sys.platform == "webassembly"


def headers_for(url):
    headers = {} if IN_BROWSER else {"User-Agent": USER_AGENT}
    if url.startswith(GITHUB_API):
        headers["Accept"] = "application/vnd.github+json"
        if TOKEN:
            headers["Authorization"] = "Bearer " + TOKEN
    return headers


class Download:
    """One file download that is polled every frame, so the animation keeps going.

    Uses the firmware's background `fetch` when it exists. Without it, falls back
    to a blocking `requests` call made on the first poll.
    """

    def __init__(self, url, path=TEMP_FILE, timeout=FETCH_TIMEOUT_MS):
        forget(path)
        self.url = url
        self.path = path
        self.timeout = timeout
        self.started = badge.ticks
        self.request = fetch.url(url, headers=headers_for(url)).to(path) if fetch else None

    def ready(self):
        """True once the file is saved, False while waiting. Raises on failure."""
        if self.request is None:
            response = requests.get(self.url, headers=headers_for(self.url),
                                    timeout=REQUEST_TIMEOUT)
            try:
                if response.status_code != 200:
                    raise OSError("HTTP %d" % response.status_code)
                with open(self.path, "wb") as f:
                    f.write(response.content)
            finally:
                response.close()
            return True
        if self.request:
            return True
        if self.request.error:
            raise OSError(self.request.error)
        if badge.ticks - self.started > self.timeout:
            raise OSError("timed out")
        return False

    def payload(self):
        try:
            with open(self.path, "r") as f:
                return json.load(f)
        finally:
            forget(self.path)


def start(what, url, path=TEMP_FILE, timeout=FETCH_TIMEOUT_MS):
    global download, stage
    stage = what
    download = Download(url, path, timeout)


def take(payload):
    """Use a finished download, and start the next one if more detail is needed."""
    global live, fault, fails, fetched_at, next_fetch
    if stage == "status":
        status = payload["status"]
        note_time(parse_time((payload.get("page") or {}).get("updated_at")))
        indicator = status["indicator"]
        troubled = indicator != "none"
        # keep the old details on screen until fresh ones arrive
        old = live if troubled and live and live["mood"] != HAPPY else None
        live = {
            "mood": MOOD_FOR_INDICATOR.get(indicator, WORRIED),
            "description": clip(status.get("description") or indicator or "Unknown"),
            "incident": old["incident"] if old else None,
            "components": old["components"] if old else (),
        }
        fault = None
        fails = 0
        fetched_at = badge.ticks
        next_fetch = badge.ticks + REFRESH_MS
        if troubled:
            start("incident", MAINTENANCE_URL if indicator == "maintenance" else INCIDENTS_URL)
    elif stage == "incident":
        live["incident"] = read_incident(payload)
        start("components", COMPONENTS_URL)
    elif stage == "components":
        live["components"] = read_components(payload)


def step_network():
    global download, fault, fails, next_fetch, scanner, next_history, history_failed
    if download is None:
        if not network_ready():
            return
        if badge.ticks >= next_fetch:
            start("status", STATUS_URL)
            return
        job = poke_job()
        if job:
            start(*job)
        # the big history download would hold up pokes, so it waits for a quiet spell
        elif (live is not None and scanner is None and badge.ticks >= next_history
              and not poke_lively()):
            start("history", HISTORY_URL, HISTORY_TEMP, HISTORY_TIMEOUT_MS)
        return
    try:
        if not download.ready():
            return
        if stage == "history":
            download = None
            next_history = badge.ticks + HISTORY_MS
            scanner = Scanner(HISTORY_TEMP)
            return
        if stage == "avatar":
            path = download.path
            download = None
            avatar_saved(path)
            return
        payload = download.payload()
        download = None
        if stage in ("poke_issue", "poke_list"):
            take_poke(payload)
        else:
            take(payload)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as reason:
        path = download.path if download else TEMP_FILE
        download = None
        forget_temp()
        if stage == "status":
            fault = clip("%s: %s" % (type(reason).__name__, reason))
            fails += 1
            next_fetch = badge.ticks + RETRY_MS
        elif stage == "history":
            forget(HISTORY_TEMP)
            history_failed = True
            next_history = badge.ticks + HISTORY_RETRY_MS
        elif stage in ("poke_issue", "poke_list"):
            poke_failed(reason)
        elif stage == "avatar":
            forget(path)
            avatar_failed()
        # a failed detail fetch keeps the details already shown until next time
    payload = None
    gc.collect()


# --- History --------------------------------------------------------------------
#
# Times are UTC seconds since 1970, worked out by hand so they don't depend on
# the port's epoch. The badge clock may not be set, so "now" is the newest of a
# plausible RTC and the newest timestamp the API has sent.

def days_from_civil(y, m, d):
    y -= 1 if m <= 2 else 0
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    return era * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468


def parse_time(text):
    """'2026-12-02T16:26:01.677Z' -> UTC seconds, or None."""
    if not text or len(text) < 19:
        return None
    try:
        return (days_from_civil(int(text[0:4]), int(text[5:7]), int(text[8:10])) * DAY
                + int(text[11:13]) * 3600 + int(text[14:16]) * 60 + int(text[17:19]))
    except ValueError:
        return None


def now_seconds():
    best = clock_ref[0] + (badge.ticks - clock_ref[1]) // 1000 if clock_ref else None
    try:
        t = time.gmtime()
        if t[0] >= 2026:
            rtc = days_from_civil(t[0], t[1], t[2]) * DAY + t[3] * 3600 + t[4] * 60 + t[5]
            best = rtc if best is None else max(best, rtc)
    except (AttributeError, OSError, TypeError):
        pass
    return best


def note_time(seconds):
    global clock_ref
    if seconds is None:
        return
    now = now_seconds()
    if now is None or seconds > now:
        clock_ref = (seconds, badge.ticks)


def quoted(window, key):
    """The raw JSON string value that last follows `key` in `window`, or None."""
    at = window.rfind(key)
    if at < 0:
        return None
    start = at + len(key)
    if window[start:start + 1] != b'"':
        return None
    end = start + 1
    while True:
        end = window.find(b'"', end)
        if end < 0:
            return None
        if window[end - 1:end] != b"\\":
            return window[start:end + 1]
        end += 1


class Scanner:
    """Pulls (name, impact, created, resolved) out of incidents.json a chunk per
    frame. Each incident's "impact" key appears once, after its name and times
    and before the long list of updates, so it anchors each record."""

    def __init__(self, path):
        self.file = open(path, "rb")
        self.buf = b""
        self.found = []
        self.newest = None
        self.chunk = SCAN_MIN_CHUNK

    def step(self):
        """Scan one chunk. Returns True once the whole file has been read.

        The chunk size adapts so each frame spends about SCAN_BUDGET_US here,
        however fast the badge turns out to be."""
        began = time.ticks_us()
        done = self.scan(self.chunk)
        spent = time.ticks_diff(time.ticks_us(), began)
        if spent > SCAN_BUDGET_US:
            self.chunk = max(SCAN_MIN_CHUNK, self.chunk // 2)
        elif spent < SCAN_BUDGET_US // 3:
            self.chunk = min(SCAN_CHUNK, self.chunk * 2)
        return done

    def scan(self, size):
        chunk = self.file.read(size)
        buf = self.buf + chunk
        pos = 0
        while True:
            at = buf.find(b'"impact":"', pos)
            if at < 0:
                break
            end = buf.find(b'"', at + 10)
            if end < 0:
                break
            self.take(buf[max(0, at - SCAN_WINDOW):at], buf[at + 10:end])
            pos = end
        self.buf = buf[max(pos, len(buf) - SCAN_WINDOW):]
        if chunk:
            return False
        self.close()
        return True

    def take(self, window, impact):
        name = quoted(window, b'"name":')
        created = quoted(window, b'"created_at":')
        if name is None or created is None:
            return
        start = parse_time(created[1:-1].decode())
        if start is None:
            return
        resolved = quoted(window, b'"resolved_at":')
        end = parse_time(resolved[1:-1].decode()) if resolved else None
        updated = quoted(window, b'"updated_at":')
        if updated:
            stamp = parse_time(updated[1:-1].decode())
            if stamp and (self.newest is None or stamp > self.newest):
                self.newest = stamp
        impact = impact.decode()
        severity = IMPACTS.index(impact) if impact in IMPACTS else 1
        self.found.append((clip(json.loads(name.decode())), severity, start, end))

    def close(self):
        try:
            self.file.close()
        except OSError:
            pass


def finish_scan(found, newest):
    global history, history_since, history_failed
    found.sort(key=lambda entry: -entry[2])
    if not found:
        raise ValueError("no incidents found")
    history = found
    # the API returns the latest 50, so older days are unknown rather than clear
    history_since = found[-1][2] if len(found) >= 50 else None
    history_failed = False
    note_time(newest)
    try:
        with open(HISTORY_CACHE, "w") as f:
            json.dump({"at": newest, "since": history_since, "incidents": history}, f)
    except OSError:
        pass


def step_scan():
    global scanner, history_failed
    if scanner is None:
        return
    try:
        if scanner.step():
            found, newest = scanner.found, scanner.newest
            scanner = None
            forget(HISTORY_TEMP)
            finish_scan(found, newest)
            gc.collect()
    except (OSError, ValueError, TypeError, UnicodeError) as reason:
        print("history:", reason)
        if scanner:
            scanner.close()
        scanner = None
        forget(HISTORY_TEMP)
        history_failed = True


def load_history_cache():
    global history, history_since
    try:
        with open(HISTORY_CACHE, "r") as f:
            data = json.load(f)
        items = []
        for name, severity, start, end in data["incidents"]:
            items.append((clip(name), int(severity), int(start), None if end is None else int(end)))
        since = data.get("since")
        history_since = None if since is None else int(since)
        history = items
        note_time(data.get("at"))
    except (OSError, ValueError, KeyError, TypeError) as reason:
        print("history cache:", reason)
        history = None


def day_cells(days):
    """Worst severity per day, oldest first and today last, or None without data."""
    now = now_seconds()
    if history is None or now is None:
        return None
    today = now // DAY
    hit = cells_cache.get(days)
    if hit and hit[0] == today and hit[1] is history:
        return hit[2]
    # each incident marks only the days it covers, so this stays cheap
    first = today - days + 1
    cells = [CLEAR] * days
    if history_since is not None:
        for i in range(days):
            if (first + i + 1) * DAY <= history_since:
                cells[i] = UNKNOWN
    for entry in history:
        ended = now if entry[3] is None else entry[3]
        for day in range(max(entry[2] // DAY, first), min(ended // DAY, today) + 1):
            i = day - first
            if cells[i] != UNKNOWN and entry[1] > cells[i]:
                cells[i] = entry[1]
    cells_cache[days] = (today, history, cells)
    return cells


def ongoing():
    return history is not None and any(entry[3] is None for entry in history)


def network_ready():
    global fault
    if MISSING:
        return False
    try:
        return wifi.connect()
    except OSError as reason:
        fault = clip(reason)
        return False


def in_demo():
    return demo_mood is not None or MISSING or (live is None and fails >= FAILS_BEFORE_DEMO)


def shown():
    """The reading to draw: the demo override, the live one, or None while waiting."""
    if in_demo():
        mood = HAPPY if demo_mood is None else demo_mood
        return {
            "mood": mood,
            "description": DEMO_DESCRIPTIONS[mood],
            "incident": DEMO_INCIDENTS[mood],
            "components": DEMO_COMPONENTS[mood],
        }
    return live


def wrap(text, width):
    lines, line = [], ""
    for word in text.split():
        candidate = word if not line else line + " " + word
        if screen.measure_text(candidate)[0] <= width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def ago(ms):
    seconds = ms // 1000
    if seconds < 60:
        return "%ds ago" % seconds
    return "%dm ago" % (seconds // 60)


def footer():
    if MISSING:
        return "DEMO - add Wi-Fi to secrets.py"
    if demo_mood is not None:
        return "DEMO - Back for live status"
    if live is None and fails >= FAILS_BEFORE_DEMO:
        return "DEMO - offline, retrying"
    if live is None:
        return "checking githubstatus.com..." if download else "connecting to wifi..."
    text = "offline - showing last status" if fault else "updated " + ago(badge.ticks - fetched_at)
    if download and stage == "status":
        text += " - checking..."
    return text


# --- Poke the Octoplush --------------------------------------------------------
#
# The reactions list comes oldest first, so each poll reads the page holding the
# newest few, sized to leave room for new ones. Ids only grow, so anything newer
# than the newest id seen is a fresh poke; removing a reaction and adding it again
# gives it a new id, which counts as a fresh poke too.

def reactions_page():
    known = poke_known or 0
    for size in (6, 5, 7, 4, 8):
        page = max(1, (known + size - 1) // size)
        if page * size - known >= 2:
            return size, page
    return 6, max(1, (known + 5) // 6)


def poke_lively():
    """People are probably poking: the QR page is up, or was, or a poke just came in."""
    return POKE_ON and (poke_open or poke_return == "poke" or badge.ticks < lively_until)


def open_poke_page():
    global poke_open, poke_return
    poke_open = True
    poke_return = None


def close_poke_page():
    global poke_open, poke_return, lively_until
    poke_open = False
    poke_return = None
    lively_until = badge.ticks + POKE_LIVELY_MS


def poke_job():
    """The next poke download to start, as arguments for start(), or None."""
    global poke_page, avatar_login
    if avatar_queue:
        login = avatar_login = avatar_queue[0]
        return ("avatar", AVATAR_URL % (login, AVATAR_PX, AVATAR_PX),
                AVATAR_FILE % login.lower(), AVATAR_TIMEOUT_MS)
    if not POKE_ON or badge.ticks < next_poke:
        return None
    if poke_known is None or badge.ticks - poke_synced >= POKE_SYNC_MS:
        return ("poke_issue", POKE_API)
    poke_page = reactions_page()
    return ("poke_list", POKE_API + "/reactions?per_page=%d&page=%d" % poke_page)


def refused(payload):
    message = payload.get("message") if isinstance(payload, dict) else None
    return ValueError(str(message or "unexpected reply"))


def take_poke(payload):
    global poke_known, poke_counts, poke_synced, poke_high, poke_settling
    global next_poke, poke_wait, poke_fault, lively_until
    now = badge.ticks
    poke_fault = None
    poke_wait = POKE_POLL_MS
    if stage == "poke_issue":
        if not isinstance(payload, dict) or "reactions" not in payload:
            raise refused(payload)
        totals = payload["reactions"]
        poke_known = int(totals.get("total_count") or 0)
        poke_counts = {kind: int(totals.get(kind) or 0) for kind in REACTIONS}
        poke_synced = now
        next_poke = now             # straight on to the newest reactions
        return

    if not isinstance(payload, list):
        raise refused(payload)
    size, page = poke_page
    newest = poke_high or 0
    for entry in payload:
        rid = entry.get("id")
        if not isinstance(rid, int) or rid <= newest:
            continue
        newest = rid
        if not poke_settling and poke_high is not None:
            user = entry.get("user") or {}
            if queue_poke(user.get("login"), entry.get("content")):
                lively_until = now + POKE_LIVELY_MS
    poke_high = newest
    poke_known = (page - 1) * size + len(payload)
    if len(payload) >= size or (not payload and page > 1):
        next_poke = now             # more beyond this page, or fewer than we thought
    else:
        poke_settling = False
        next_poke = now + POKE_POLL_MS


def poke_failed(reason):
    global next_poke, poke_wait, poke_fault
    text = str(reason).lower()
    if "rate limit" in text or "403" in text or "429" in text:
        poke_fault = "rate limited - add a token"
    elif "credentials" in text or "401" in text:
        poke_fault = "token refused"
    elif "not found" in text or "404" in text:
        poke_fault = "issue not found"
    else:
        poke_fault = "can't reach GitHub"
    poke_wait = min(POKE_MAX_WAIT_MS, poke_wait * 2)
    next_poke = badge.ticks + poke_wait


def remember(login):
    """Move a login to the front of the recent row, fetching its avatar if needed."""
    if login in recent:
        recent.remove(login)
    recent.insert(0, login)
    while len(recent) > MAX_RECENT:
        drop(recent.pop())
    if login not in avatars and login not in avatar_queue and not MISSING:
        avatar_queue.append(login)


def drop(login):
    avatars.pop(login, None)
    avatar_at.pop(login, None)
    if login in avatar_queue:
        avatar_queue.remove(login)
    forget(AVATAR_FILE % login.lower())


def avatar_saved(path):
    login = avatar_login
    if login in avatar_queue:
        avatar_queue.remove(login)
    if login not in recent:
        forget(path)
        return
    try:
        avatars[login] = image.load(path)
        avatar_at[login] = badge.ticks
    except Exception:
        avatars[login] = None
        forget(path)


def avatar_failed():
    if avatar_login in avatar_queue:
        avatar_queue.remove(avatar_login)
    if avatar_login in recent:
        avatars[avatar_login] = None


def queue_poke(login, content):
    """Line up a poke; only real logins and the 8 reaction kinds get through."""
    if not valid_login(login) or content not in REACTIONS:
        return False
    kind = REACTIONS.index(content)
    if poke_counts:
        poke_counts[content] = poke_counts.get(content, 0) + 1
    if len(poke_queue) >= MAX_QUEUE:
        poke_queue.pop(0)
    poke_queue.append([login, kind, badge.ticks])
    remember(login)
    return True


def demo_poke():
    global demo_pokes
    demo_pokes += 1
    queue_poke(DEMO_LOGINS[demo_pokes % len(DEMO_LOGINS)],
               DEMO_ORDER[(demo_pokes - 1) % len(DEMO_ORDER)])


def poke_count():
    return (poke_known or 0) + demo_pokes


def step_poke():
    """Play queued pokes one at a time, then go back to the page a poke interrupted."""
    global act, act_done, cheer_until, poke_open, history_open, poke_return
    now = badge.ticks
    if act and now - act["start"] >= ACT_MS:
        act = None
        act_done = now
    if act is None and poke_queue and now - act_done >= ACT_GAP_MS:
        login, kind, queued = poke_queue[0]
        if login in avatar_queue and now - queued < AVATAR_WAIT_MS:
            return
        poke_queue.pop(0)
        act = {"login": login, "kind": kind, "start": now, "beat": -1}
        if poke_open or history_open:
            poke_return = "poke" if poke_open else "history"
            poke_open = history_open = False
        if REACTIONS[kind] == "heart":
            cheer_until = now + CHEER_MS
    if act is None and not poke_queue and poke_return and now - act_done >= ACT_GAP_MS:
        if poke_return == "poke":
            poke_open = True
        else:
            history_open = True
        poke_return = None


def cheered(mood):
    """The face to show: a heart cheers a worried or sad Octoplush up for a while."""
    if mood in (WORRIED, SAD) and badge.ticks < cheer_until:
        return HAPPY
    return mood




# --- Animation ----------------------------------------------------------------
#
# Everything moves off badge.ticks so it runs at the same speed whatever the
# frame rate. Particles are short-lived dicts in one bounded list.

particles = []
mood_shown = None           # the mood on screen, to spot changes
changed_at = -10_000        # ticks when it last changed, for the boing
next_blink = 0
blink_until = 0
next_spawn = 0              # the mood's ambient particle timer
next_tear = 0
tear_side = 0
last_landing = 0            # happy hops: when the last one touched down


def between(low, high):
    return low + (high - low) * random.random()


def rgba(rgb, alpha):
    return color.rgb(rgb[0], rgb[1], rgb[2], max(0, min(255, int(alpha))))


def spawn(kind, x, y, vx=0.0, vy=0.0, life=1.0, size=3.0, rgb=(255, 255, 255), gravity=0.0,
          data=None):
    if len(particles) >= MAX_PARTICLES:
        particles.pop(0)
    particles.append({"kind": kind, "x": x, "y": y, "vx": vx, "vy": vy, "age": 0.0,
                      "life": life, "size": size, "rgb": rgb, "g": gravity,
                      "seed": random.random() * 6.28, "data": data})


def burst(mood, x, y):
    """A ring of particles thrown out when the mood changes."""
    rgb = ACCENT_RGB[mood]
    for i in range(16):
        angle = i / 16 * 6.283 + random.random() * 0.3
        speed = 70 + random.random() * 70
        kind = "star" if mood == HAPPY else "drop" if mood == SAD else "dot"
        spawn(kind, x, y, math.cos(angle) * speed, math.sin(angle) * speed - 40,
              0.9 + random.random() * 0.4, 3 + random.random() * 2, rgb, 160)


def pose(mood, t, since_change):
    """Where and how the mascot stands: (x offset, hop height, x scale, y scale)."""
    global last_landing
    dx, hop, sx, sy = 0.0, 0.0, 1.0, 1.0
    if mood == HAPPY:
        period = 0.9
        p = (t % period) / period
        if p < 0.72:
            a = p / 0.72
            hop = 20 * math.sin(math.pi * a)
            stretch = 0.07 * math.sin(math.pi * a)
            sx, sy = 1 - stretch * 0.6, 1 + stretch
        else:
            k = (p - 0.72) / 0.28
            squash = 0.16 * math.sin(math.pi * k)
            sx, sy = 1 + squash, 1 - squash
            landing = int(t / period)
            if landing != last_landing:
                last_landing = landing
                for side in (-1, 1):
                    spawn("dust", STAGE_X + side * 30, GROUND - 2, side * 40, -12,
                          0.45, 4, (200, 210, 220), 0)
    elif mood == WORRIED:
        breath = math.sin(t * 2.2)
        sx, sy = 1 + 0.015 * breath, 1 - 0.02 * breath
        # a nervous shiver in short bursts
        if (t % 2.6) < 0.5:
            dx = math.sin(t * 55) * 2.0
        hop = 2 + 2 * math.sin(t * 2.2)
    else:
        droop = 0.5 + 0.5 * math.sin(t * 1.3)
        sx, sy = 1 + 0.035 * droop, 1 - 0.045 * droop
        dx = math.sin(t * 0.7) * 4

    # a springy boing for a moment after the mood changes
    if since_change < 0.9:
        spring = math.exp(-5.5 * since_change) * math.sin(since_change * 20)
        sx *= 1 - 0.22 * spring
        sy *= 1 + 0.28 * spring
    return dx, hop, sx, sy


def ambient(mood, t, box):
    """Spawn the mood's own particles: sparkles and hearts, sweat, or rain and tears."""
    global next_spawn, next_tear, tear_side
    now = badge.ticks
    x0, y0, w, h = box
    if mood == HAPPY and now >= next_spawn:
        next_spawn = now + 110 + int(random.random() * 150)
        if random.random() < 0.3:
            spawn("heart", STAGE_X + between(-55, 55), y0 + h * 0.4, 0, -28,
                  2.2, 6 + random.random() * 2, (255, 120, 160))
        else:
            spawn("star", STAGE_X + between(-72, 72), between(30, GROUND - 30),
                  0, 0, 1.0, 5 + random.random() * 4, (255, 240, 170))
    elif mood == WORRIED and now >= next_spawn:
        next_spawn = now + 1400 + int(random.random() * 600)
        spawn("sweat", x0 + w * 0.8, y0 + h * 0.28, 6, 18, 1.4, 4, (130, 200, 255))
        spawn("mark", x0 + w * 0.92, y0 + h * 0.05, 0, -10, 1.2, 9, ACCENT_RGB[WORRIED])
    elif mood == SAD:
        if now >= next_spawn:
            next_spawn = now + 55
            spawn("rain", STAGE_X + between(-50, 50), 52, 0, 230, 1.0, 6,
                  (120, 170, 230))
        if now >= next_tear:
            next_tear = now + 650
            tear_side = 1 - tear_side
            ex = x0 + w * (19.5 if tear_side else 31.5) / SPRITE
            spawn("tear", ex, y0 + h * 28 / SPRITE, (tear_side * 2 - 1) * -6, 20,
                  1.6, 3, (110, 190, 255), 260)


def step_particles(dt):
    keep = []
    for p in particles:
        p["age"] += dt
        if p["age"] >= p["life"]:
            continue
        p["vy"] += p["g"] * dt
        p["x"] += p["vx"] * dt
        p["y"] += p["vy"] * dt
        if p["kind"] in ("rain", "tear") and p["y"] >= GROUND:
            for side in (-1, 1):
                spawn("dot", p["x"], GROUND - 1, side * between(15, 40), -45,
                      0.3, 1.5, p["rgb"], 300)
            continue
        if p["kind"] == "heart":
            p["x"] += math.sin(p["age"] * 4 + p["seed"]) * 0.6
        elif p["kind"] == "confetti":
            p["vy"] = min(p["vy"], 70)
            p["x"] += math.sin(p["age"] * 5 + p["seed"]) * 0.9
        keep.append(p)
    particles[:] = keep


def heart(x, y, r):
    screen.shape(shape.circle(x - r * 0.5, y, r * 0.58))
    screen.shape(shape.circle(x + r * 0.5, y, r * 0.58))
    screen.shape(shape.custom([vec2(x - r * 1.05, y + r * 0.15), vec2(x + r * 1.05, y + r * 0.15),
                               vec2(x, y + r * 1.25)]))


def droplet(x, y, r):
    screen.shape(shape.circle(x, y, r))
    screen.shape(shape.custom([vec2(x - r * 0.9, y - r * 0.3), vec2(x + r * 0.9, y - r * 0.3),
                               vec2(x, y - r * 2.4)]))


def draw_particles(front):
    for p in particles:
        kind = p["kind"]
        if (kind in BACK_KINDS) == front:
            continue
        k = p["age"] / p["life"]
        fade = 255 * (1 - k)
        x, y, size = p["x"], p["y"], p["size"]
        if kind == "star":
            twinkle = math.sin(math.pi * k)
            screen.pen = rgba(p["rgb"], 255 * twinkle)
            if twinkle > 0.05:
                screen.shape(shape.star(x, y, 4, size * 0.3 * twinkle, size * twinkle * 1.6))
        elif kind == "heart":
            screen.pen = rgba(p["rgb"], fade)
            heart(x, y, size * (0.6 + 0.4 * min(1, k * 5)))
        elif kind == "rain":
            screen.pen = rgba(p["rgb"], 170)
            screen.shape(shape.line(x, y, x - 1, y - size, 1.5))
        elif kind in ("tear", "sweat", "drop"):
            screen.pen = rgba(p["rgb"], 230 if kind != "drop" else fade)
            droplet(x, y, size)
        elif kind == "mark":
            screen.font = font.futile
            screen.pen = rgba(p["rgb"], fade)
            screen.text(p["data"] or "!", x, y)
        elif kind == "confetti":
            flip = abs(math.cos(p["age"] * 9 + p["seed"]))
            screen.pen = rgba(p["rgb"], min(255, fade * 3))
            screen.rectangle(int(x), int(y), max(1, int(size * flip)), max(1, int(size * 0.5)))
        elif kind == "flame":
            hot = 1 - k
            screen.pen = color.rgb(255, int(90 + 150 * hot), int(40 + 80 * hot * hot),
                                   int(230 * hot))
            screen.shape(shape.circle(x, y, size * (1 - k * 0.6)))
        elif kind == "smoke":
            screen.pen = rgba((150, 158, 170), 110 * (1 - k))
            screen.shape(shape.circle(x, y, size * (1 + k * 1.6)))
        elif kind == "emoji":
            pop = min(1.0, k * 8)
            scale = (0.4 + 0.6 * pop + 0.25 * math.sin(math.pi * pop)) * (1 - max(0, k - 0.85) * 6)
            s = int(size * scale)
            if s > 2:
                screen.antialias = image.OFF
                screen.blit(emoji.sprite(p["data"], 0), rect(int(x - s / 2), int(y - s / 2), s, s))
                screen.antialias = image.X2
        else:
            screen.pen = rgba(p["rgb"], fade * 0.8)
            screen.shape(shape.circle(x, y, size * (1 - k * 0.5)))


def draw_cloud(t):
    """A grumpy rain cloud bobbing over the mascot's head."""
    x = STAGE_X + math.sin(t * 0.9) * 6
    y = 40 + math.sin(t * 1.7) * 2
    screen.pen = color.rgb(64, 72, 88)
    for cx, cy, r in ((-26, 6, 13), (-10, -2, 17), (10, -4, 19), (28, 5, 13), (0, 8, 15)):
        screen.shape(shape.circle(x + cx, y + cy, r))
    screen.pen = color.rgb(92, 102, 122)
    for cx, cy, r in ((-12, -6, 10), (8, -9, 11)):
        screen.shape(shape.circle(x + cx, y + cy, r))
    screen.pen = color.rgb(48, 54, 66)
    screen.rectangle(int(x - 38), int(y + 12), 76, 5)


# --- Poke acts ----------------------------------------------------------------
#
# Each poke plays for ACT_MS. act_pose() moves the mascot, act_effects() throws
# the particles, and act_light() flashes the case lights along.

def act_time():
    return (badge.ticks - act["start"]) / 1000


def cue(name, at):
    """True once, the first frame the act reaches `at` seconds."""
    fired = act.setdefault("fired", [])
    if act_time() >= at and name not in fired:
        fired.append(name)
        return True
    return False


def every(ms):
    """True at most once per `ms` while the act plays."""
    if badge.ticks >= act.get("next", 0):
        act["next"] = badge.ticks + ms
        return True
    return False


def ease(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def bounce(s, period, height):
    """Hops with a stretch in the air and a squash on landing: (hop, sx, sy)."""
    p = (s % period) / period
    if p < 0.8:
        a = p / 0.8
        stretch = 0.08 * math.sin(math.pi * a)
        return height * math.sin(math.pi * a), 1 - stretch * 0.6, 1 + stretch
    squash = 0.14 * math.sin(math.pi * (p - 0.8) / 0.2)
    return 0.0, 1 + squash, 1 - squash


def settle(k):
    """A springy wobble that dies away k seconds after a move ends: (sx, sy)."""
    spring = math.exp(-6 * k) * math.cos(k * 18)
    return 1 + 0.18 * spring, 1 - 0.22 * spring


def act_pose(kind, s):
    """(x offset, hop height, x scale, y scale, face or None) for a poke act."""
    dx, hop, sx, sy, face = 0.0, 0.0, 1.0, 1.0, HAPPY
    end = ACT_MS / 1000 - 0.5
    if kind == "rocket":
        if s < 0.6:                                 # crouch and rumble
            c = ease(s / 0.6)
            sx, sy = 1 + 0.14 * c, 1 - 0.2 * c
            dx = math.sin(s * 90) * 2.5 * c
        elif s < 1.5:                               # blast off
            u = (s - 0.6) / 0.9
            hop, sx, sy = 340 * u * u, 0.84, 1.24
        elif s < 2.3:                               # out of sight
            hop = 400
        elif s < 2.9:                               # back down
            u = (s - 2.3) / 0.6
            hop, sx, sy = 300 * (1 - u * u), 0.88, 1.16
        else:
            sx, sy = settle(s - 2.9)
    elif kind == "hooray":
        if s < 2.48:
            hop, sx, sy = bounce(s, 0.62, 30)
        else:
            sx, sy = settle(s - 2.48)
    elif kind == "laugh":
        if s < end:
            hop, sx, sy = bounce(s, 0.26, 9)
            dx = math.sin(s * 31) * 1.5
        else:
            sx, sy = settle(s - end)
    elif kind == "heart":
        beat = math.exp(-((s % 0.8) / 0.09)) + 0.6 * math.exp(-(((s - 0.2) % 0.8) / 0.09))
        sx = sy = 1 + 0.06 * beat
        dx = math.sin(s * 3) * 6
        hop = 3 + 3 * math.sin(s * 6)
    elif kind == "+1":
        if 0.3 < s < 2.1:                           # three big nods
            dip = math.sin(math.pi * ((s - 0.3) % 0.6) / 0.6) ** 2
            sx, sy = 1 + 0.08 * dip, 1 - 0.14 * dip
        elif s >= 2.1:
            hop, sx, sy = bounce(s - 2.1, 0.7, 14) if s < 2.8 else (0.0,) + settle(s - 2.8)
    elif kind == "-1":
        face = WORRIED
        for begin in (0.3, 1.7):
            if begin <= s < begin + 1.0:
                env = math.sin(math.pi * (s - begin))
                dx = math.sin((s - begin) * 26) * 10 * env
                sx = 1 - 0.04 * env
    elif kind == "confused":
        face = SAD
        if s < end:
            c = ease(s / 0.4)
            sx, sy = 1 + 0.1 * c, 1 - 0.15 * c
            dx = math.sin(s * 1.6) * 3 * c
        else:
            sx, sy = settle(s - end)
    elif kind == "eyes":
        face = None
        keys = ((0.0, 0), (0.35, -22), (1.2, -22), (1.6, 22), (2.5, 22), (2.9, 0))
        for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
            if t0 <= s < t1:
                dx = x0 + (x1 - x0) * ease((s - t0) / (t1 - t0))
                moving = 0.0 < (s - t0) / (t1 - t0) < 1.0 and x0 != x1
                sx = 0.95 if moving else 1.0
                break
        hop = 2 + 2 * math.sin(s * 5)
    return dx, hop, sx, sy, face


def act_effects(box):
    kind = REACTIONS[act["kind"]]
    s = act_time()
    x0, y0, w, h = box
    cx, head = x0 + w / 2, y0 + h * 0.2
    if cue("emoji", 0.1):
        spawn("emoji", STAGE_X + 44, 70, 0, -6, 2.6, 30, data=act["kind"])
    if kind == "rocket":
        if cue("smoke", 0.6):
            for i in range(10):
                side = -1 if i % 2 else 1
                spawn("smoke", STAGE_X + side * between(5, 25), GROUND - 4, side * between(30, 80),
                      between(-25, -5), between(0.8, 1.3), between(4, 7))
        if 0.6 <= s < 1.6 and every(25):
            for _ in range(2):
                spawn("flame", cx + between(-12, 12), y0 + h - 10, between(-25, 25),
                      between(90, 170), 0.4, between(5, 8))
        if 0.0 < s < 0.6 and every(90):
            spawn("dot", STAGE_X + between(-40, 40), GROUND - 1, between(-20, 20), -30,
                  0.4, 2, (200, 210, 220), 200)
        if cue("twinkle", 1.7):
            spawn("star", STAGE_X, 14, 0, 0, 0.6, 12, (255, 240, 170))
        if cue("land", 2.9):
            burst(HAPPY, STAGE_X, GROUND - 30)
    elif kind == "hooray":
        if cue("confetti", 0.0):
            for _ in range(34):
                spawn("confetti", between(0, STAGE_X * 2), between(-30, 0), between(-30, 30),
                      between(10, 50), 3.2, between(4, 7), random.choice(CONFETTI_RGB), 70)
            for _ in range(14):
                spawn("confetti", cx, head, between(-110, 110), between(-230, -140), 2.0,
                      between(4, 6), random.choice(CONFETTI_RGB), 260)
    elif kind == "heart":
        if cue("ring", 0.0):
            for i in range(10):
                angle = i / 10 * 6.283
                spawn("heart", cx + math.cos(angle) * 30, head + 30 + math.sin(angle) * 30,
                      math.cos(angle) * 40, math.sin(angle) * 40 - 30, 1.6, 6, (255, 90, 130))
        if s < 3.0 and every(140):
            spawn("heart", cx + between(-50, 50), y0 + h * 0.6, 0, between(-50, -30),
                  between(1.6, 2.2), between(5, 8), random.choice(((255, 90, 130), (255, 130, 170),
                                                                   (240, 60, 90))))
    elif kind == "laugh":
        if s < 3.0 and every(300):
            side = 1 if act.setdefault("side", 1) > 0 else -1
            act["side"] = -side
            spawn("mark", cx + side * 34 - 8, head, side * 12, -40, 1.0, 0, ACCENT_RGB[HAPPY],
                  data="ha")
    elif kind == "confused":
        if s < 3.0 and every(700):
            spawn("mark", cx + between(10, 36), y0 + 4, between(-5, 5), -18, 1.2, 0,
                  (180, 190, 210), data="?")
        if s < 3.0 and every(260) and random.random() < 0.6:
            spawn("smoke", cx + between(-30, 30), y0 + 2, 0, -12, 1.2, 3)
    elif kind == "+1":
        for i, at in enumerate((0.6, 1.2, 1.8)):
            if cue("nod%d" % i, at):
                for side in (-1, 1):
                    spawn("star", cx + side * between(36, 56), head + between(-10, 20), 0, 0,
                          0.8, 8, (255, 240, 170))
    elif kind == "-1":
        for i, at in enumerate((0.5, 1.9)):
            if cue("puff%d" % i, at):
                for side in (-1, 1):
                    spawn("smoke", cx + side * 40, head + 30, side * 40, -10, 0.8, 3)
    elif kind == "eyes":
        if cue("look-left", 0.5):
            spawn("mark", x0 - 6, y0 + 10, -6, -16, 0.9, 0, (180, 190, 210), data="?")
        if cue("look-right", 1.8):
            spawn("mark", x0 + w - 4, y0 + 10, 6, -16, 0.9, 0, ACCENT_RGB[WORRIED], data="!")


def act_light(kind, ms):
    """The case light level for a poke act, ms into it."""
    if kind == "rocket":
        if ms < 600:
            return ms / 600 * 0.6
        return 1.0 if ms < 1600 or (ms // 70) % 2 else 0.2
    if kind == "hooray":
        return 1.0 if (ms // 90) % 2 else 0.0
    if kind == "heart":
        beat = ms % 800
        return 1.0 if beat < 110 or 200 <= beat < 300 else 0.1
    if kind == "laugh":
        return 1.0 if (ms // 130) % 2 else 0.2
    if kind == "confused":
        return round(0.3 + 0.2 * math.sin(ms / 300), 1)
    if kind == "+1":
        return 1.0 if 300 <= ms < 2100 and (ms - 300) % 600 < 200 else 0.2
    if kind == "-1":
        return 1.0 if (300 <= ms < 1300 or 1700 <= ms < 2700) and (ms // 60) % 2 else 0.0
    return 1.0 if (ms // 400) % 2 else 0.3     # eyes: looking one way, then the other


def draw_stage(mood, t):
    """A soft spotlight in the mood's colour, breathing gently behind the mascot."""
    rgb = ACCENT_RGB[mood] if mood is not None else (139, 148, 158)
    pulse = 1 + 0.04 * math.sin(t * 2)
    for radius, alpha in ((96, 10), (76, 14), (56, 20)):
        screen.pen = rgba(rgb, alpha)
        screen.shape(shape.circle(STAGE_X, GROUND - 70, radius * pulse))
    screen.pen = rgba(rgb, 40)
    screen.shape(shape.rectangle(10, GROUND + 1, STAGE_X * 2 - 20, 1))


def draw_mascot(mood, t, since_change):
    if act:
        dx, hop, sx, sy, face = act_pose(REACTIONS[act["kind"]], act_time())
        mood = face if face is not None else WORRIED if mood == SAD else mood
    else:
        dx, hop, sx, sy = pose(mood, t, since_change)
    w, h = SIZE * sx, SIZE * sy
    x0 = STAGE_X + dx - w / 2
    y0 = GROUND - hop - h + 6          # the sprite's feet sit a little above its frame edge

    # the shadow shrinks and fades as it leaves the ground
    lift = 1 - min(1.0, hop / 40)
    screen.pen = color.rgb(0, 0, 0, int(70 + 70 * lift))
    screen.shape(shape.ellipse(STAGE_X + dx, GROUND + 1, 44 * lift * sx + 8, 6 * lift + 2))

    blinking = badge.ticks < blink_until
    phase = int(t * WIGGLE_FPS[mood]) % PHASES
    row = mood * 2 + (1 if blinking else 0)
    if y0 + h > 0:
        screen.antialias = image.OFF
        screen.blit(octoplush.sprite(phase, row), rect(int(x0), int(y0), int(w), int(h)))
        screen.antialias = image.X2
    return x0, y0, w, h


def update_blink():
    global next_blink, blink_until
    now = badge.ticks
    if now >= next_blink:
        blink_until = now + 130
        # now and then a quick double blink
        gap = 260 if random.random() < 0.2 else 2200 + int(random.random() * 2600)
        next_blink = now + gap


def draw_live_dot(x, y, rgb, t):
    ring = (t * 0.8) % 1.0
    screen.pen = rgba(rgb, 160 * (1 - ring))
    screen.shape(shape.circle(x, y, 3 + ring * 6).stroke(1.5))
    screen.pen = rgba(rgb, 255)
    screen.shape(shape.circle(x, y, 3))


def draw(reading):
    global mood_shown, changed_at
    t = badge.ticks / 1000
    dt = min(0.1, badge.ticks_delta / 1000)

    screen.pen = background
    screen.rectangle(0, 0, WIDTH, HEIGHT)
    screen.antialias = image.X2

    mood = reading["mood"] if reading else None
    accent = ACCENTS[mood] if reading else muted
    rgb = ACCENT_RGB[mood] if reading else (139, 148, 158)

    if mood is not None and mood != mood_shown:
        mood_shown = mood
        changed_at = badge.ticks
        burst(mood, STAGE_X, GROUND - 80)
    since_change = (badge.ticks - changed_at) / 1000

    draw_stage(mood, t)
    screen.pen = accent
    screen.rectangle(0, 0, WIDTH, 4)

    update_blink()
    step_particles(dt)
    draw_particles(front=False)
    face = cheered(mood)
    box = draw_mascot(HAPPY if face is None else face, t, since_change)
    if face == SAD and (act is None or REACTIONS[act["kind"]] == "confused"):
        draw_cloud(t)
    draw_particles(front=True)
    if act:
        act_effects(box)
    elif face is not None:
        ambient(face, t, box)

    left = 166
    width = WIDTH - left - 8
    y = 18

    screen.font = body_font
    screen.pen = muted
    screen.text("GitHub status", left + 14, y)
    draw_live_dot(left + 4, y + 6, rgb, t)
    y += 16

    # the headline drops in with a little overshoot when the mood changes
    settle = min(1.0, since_change / 0.5)
    drop = (1 - settle) ** 2 * -24 + math.sin(settle * math.pi) * 3
    screen.font = title_font
    screen.pen = accent
    headline = HEADLINES[mood] if reading else "Checking..."
    for line in wrap(headline, width):
        screen.text(line, left, y + drop)
        y += 20
    y += 2

    screen.font = body_font
    if reading:
        screen.pen = text_color
        for line in wrap(reading["description"], width)[:2]:
            screen.text(line, left, y)
            y += 13
        y += 6
        if reading["incident"]:
            screen.pen = accent
            for line in wrap(reading["incident"], width)[:3]:
                screen.text(line, left, y)
                y += 13
            y += 4
        screen.pen = muted
        for name in reading["components"]:
            if y > STRIP_Y - 30:
                break
            screen.text("- " + wrap(name, width - 10)[0], left, y)
            y += 13

    # recent history: the last two weeks as day cells, today on the right
    screen.pen = muted
    screen.text(strip_label(), left, STRIP_Y - 15)
    hint = "> more"
    screen.text(hint, WIDTH - 8 - screen.measure_text(hint)[0], STRIP_Y - 15)
    draw_strip(left, STRIP_Y, STRIP_DAYS, 9, 1, 12, t)

    if act:
        draw_poke_card(left - 6, 10, WIDTH - left - 2, STRIP_Y - 34)

    screen.pen = panel
    screen.rectangle(0, HEIGHT - 22, WIDTH, 22)
    screen.pen = muted
    text = footer()
    screen.text(text, 8, HEIGHT - 17)
    draw_poke_tally(16 + screen.measure_text(text)[0])

    flash_lights(mood)


def strip_label():
    if history is not None:
        return "Last %d days" % STRIP_DAYS
    if scanner is not None:
        return "Reading history..."
    if history_failed or in_demo():
        return "No history yet"
    return "Loading history..."


def draw_strip(x, y, days, cell, gap, height, t):
    cells = day_cells(days)
    pulse = cells is not None and ongoing()
    for i in range(days):
        rgb = CELL_RGB[cells[i] if cells else UNKNOWN]
        if pulse and i == days - 1:
            screen.pen = rgba(rgb, int(140 + 115 * (0.5 + 0.5 * math.sin(t * 5))))
        else:
            screen.pen = color.rgb(*rgb)
        screen.shape(shape.rounded_rectangle(x + i * (cell + gap), y, cell, height, 2))


def fit(text, width):
    """Clip text with "..." to fit width in the current font (cached)."""
    key = (text, width)
    if key in fit_cache:
        return fit_cache[key]
    if len(fit_cache) > 64:
        fit_cache.clear()
    clipped = text
    if screen.measure_text(text)[0] > width:
        while clipped and screen.measure_text(clipped + "...")[0] > width:
            clipped = clipped[:-1]
        clipped = clipped.rstrip() + "..."
    fit_cache[key] = clipped
    return clipped


def span(seconds):
    minutes = max(0, seconds) // 60
    if minutes < 60:
        return "%dm" % minutes
    if minutes < 24 * 60:
        return "%dh %dm" % (minutes // 60, minutes % 60)
    return "%dd %dh" % (minutes // 1440, minutes % 1440 // 60)


def when(seconds):
    minutes = max(0, seconds) // 60
    if minutes < 60:
        return "%dm ago" % minutes
    if minutes < 24 * 60:
        return "%dh ago" % (minutes // 60)
    return "%dd ago" % (minutes // 1440)


def since_major(now):
    if history is None or now is None:
        return None
    last = None
    for entry in history:
        if entry[1] >= 2:
            if entry[3] is None:
                return "Major outage ongoing"
            last = entry[3] if last is None else max(last, entry[3])
    if last is None:
        covered = (now - history_since) // DAY if history_since else PAGE_DAYS
        return "No major outage in %d+ days" % covered
    days = (now - last) // DAY
    return "%d day%s since last major outage" % (days, "" if days == 1 else "s")


def draw_history_page(reading):
    t = badge.ticks / 1000
    mood = reading["mood"] if reading else None
    accent = ACCENTS[mood] if reading else muted
    now = now_seconds()

    screen.pen = background
    screen.rectangle(0, 0, WIDTH, HEIGHT)
    screen.antialias = image.X2
    screen.pen = accent
    screen.rectangle(0, 0, WIDTH, 4)

    screen.font = title_font
    screen.pen = text_color
    screen.text("Recent history", 10, 12)

    left, cell = 10, 9
    draw_strip(left, 40, PAGE_DAYS, cell, 1, 22, t)
    screen.font = body_font
    screen.pen = muted
    right = left + PAGE_DAYS * (cell + 1) - 1
    screen.text("%dd" % PAGE_DAYS, left, 66)
    screen.text("today", right - screen.measure_text("today")[0], 66)

    headline = since_major(now)
    if history is None:
        screen.pen = muted
        screen.text("History isn't available yet." if not scanner else "Reading history...", 10, 86)
        screen.text("It loads in the background once online.", 10, 100)
    else:
        screen.pen = color.rgb(*CELL_RGB[2]) if headline == "Major outage ongoing" else text_color
        screen.text(headline, 10, 86)

        top = 106
        for row in range(LIST_ROWS):
            index = scroll + row
            if index >= len(history):
                break
            name, severity, began, ended = history[index]
            y = top + row * 16
            screen.pen = color.rgb(*CELL_RGB[severity])
            screen.shape(shape.circle(15, y + 6, 4))
            meta = when(now - began) if now else ""
            meta += "  " + ("ongoing" if ended is None else span(ended - began))
            meta_w = screen.measure_text(meta)[0]
            screen.pen = text_color if ended is None else muted
            screen.text(meta, WIDTH - 10 - meta_w, y)
            screen.pen = text_color
            screen.text(fit(name, WIDTH - 40 - meta_w - 10), 24, y)

    # a small Octoplush peeks up over the footer
    bob = math.sin(t * 2.2) * 3
    phase = int(t * WIGGLE_FPS[HAPPY if mood is None else mood]) % PHASES
    screen.antialias = image.OFF
    screen.blit(octoplush.sprite(phase, (HAPPY if mood is None else mood) * 2),
                rect(WIDTH - 58, HEIGHT - 22 - 44 + bob, SPRITE, SPRITE))
    screen.antialias = image.X2

    screen.pen = panel
    screen.rectangle(0, HEIGHT - 22, WIDTH, 22)
    screen.pen = muted
    footer_text = "< back"
    if history:
        footer_text += "   up/down: %d-%d of %d" % (
            scroll + 1, min(len(history), scroll + LIST_ROWS), len(history))
    screen.text(footer_text, 8, HEIGHT - 17)

    flash_lights(mood)


REACTION_RGB = ((255, 206, 70), (255, 206, 70), (255, 206, 70), (255, 150, 60),
                (255, 206, 70), (255, 90, 130), (90, 170, 255), (200, 210, 230))


def draw_avatar(login, x, y, size):
    picture = avatars.get(login)
    if picture:
        u = (badge.ticks - avatar_at.get(login, -AVATAR_POP_MS)) / AVATAR_POP_MS
        if u < 1:
            # grows from a dot, overshoots a little, settles
            size2 = max(2, int(size * (ease(u * 1.4) + 0.15 * math.sin(math.pi * u))))
            x += (size - size2) / 2
            y += (size - size2) / 2
            size = size2
        screen.blit(picture, rect(int(x), int(y), size, size))
        return
    # until the avatar arrives: the login's first letter on a colour of its own
    rgb = CONFETTI_RGB[sum(ord(c) for c in login) % len(CONFETTI_RGB)]
    screen.pen = color.rgb(*rgb)
    screen.shape(shape.circle(x + size / 2, y + size / 2, size / 2))
    if size >= 16:
        screen.font = title_font if size >= 32 else body_font
        letter = login[0].upper()
        screen.pen = background
        screen.text(letter, x + (size - screen.measure_text(letter)[0]) / 2,
                    y + size / 2 - (10 if size >= 32 else 6))


def draw_emoji(kind, x, y, size):
    screen.antialias = image.OFF
    screen.blit(emoji.sprite(kind, 0), rect(int(x), int(y), size, size))
    screen.antialias = image.X2


def draw_poke_card(x, y, w, h):
    """Who poked, and with what: slides in over the status while the act plays."""
    ms = badge.ticks - act["start"]
    shown_k = min(ease(ms / 280), ease((ACT_MS - ms) / 320))
    if shown_k <= 0:
        return
    x += (1 - shown_k) * (w + 12)
    login, kind = act["login"], act["kind"]
    tint = color.rgb(*REACTION_RGB[kind])
    screen.pen = panel
    screen.shape(shape.rounded_rectangle(x, y, w, h, 10))
    screen.pen = tint
    screen.shape(shape.rounded_rectangle(x, y, w, h, 10).stroke(2))

    screen.font = body_font
    screen.pen = muted
    screen.text("Poked by", x + 12, y + 14)

    top = y + 38
    pop = 1 + 0.12 * math.sin(min(1.0, ms / 400) * math.pi)
    draw_avatar(login, x + 12, top, AVATAR_PX)
    size = int(32 * pop)
    draw_emoji(kind, x + w - 12 - 32 - (size - 32) / 2, top + 4 - (size - 32) / 2, size)

    inner = w - 24
    name = "@" + login
    screen.font = title_font
    if screen.measure_text(name)[0] > inner:
        screen.font = body_font
    screen.pen = text_color
    screen.text(fit(name, inner), x + 12, top + AVATAR_PX + 16)
    screen.font = body_font
    screen.pen = tint
    screen.text(fit(ACT_LABELS[kind], inner), x + 12, top + AVATAR_PX + 42)


def draw_poke_tally(min_x):
    """Footer, right: the latest pokers' avatars and the running count."""
    screen.font = body_font
    if (POKE_ON and poke_known is not None) or demo_pokes:
        n = poke_count()
        label = "%d poke%s" % (n, "" if n == 1 else "s")
    else:
        label = "< poke"
    x = WIDTH - 8 - screen.measure_text(label)[0]
    if x < min_x:
        return
    screen.pen = muted
    screen.text(label, x, HEIGHT - 17)
    spots = []
    for i, login in enumerate(recent[:3]):
        ax = x - 22 - i * 12
        if ax < min_x:
            break
        spots.append((login, ax))
    for login, ax in reversed(spots):
        draw_avatar(login, ax, HEIGHT - 19, 16)


def build_qr():
    """The issue's QR code, drawn once into a small image (one pixel per module)."""
    global qr_image
    import qr
    # a screen doesn't get scuffed, so the lowest error correction (bigger modules) is fine
    size, rows = qr.encode(POKE_URL, "L")
    del sys.modules["qr"]
    side = size + 2 * QR_QUIET
    try:
        picture = image(side, side)
        picture.pen = color.rgb(255, 255, 255)
        picture.clear()
        picture.pen = color.rgb(0, 0, 0)
        for y, row in enumerate(rows):
            for x, dark in enumerate(row):
                if dark:
                    picture.put(x + QR_QUIET, y + QR_QUIET)
        qr_image = (side, picture, None)
    except Exception:
        qr_image = (side, None, rows)   # drawn module by module instead
    gc.collect()


def draw_qr(x, y, scale):
    side, picture, rows = qr_image
    if picture:
        screen.antialias = image.OFF
        screen.blit(picture, rect(x, y, side * scale, side * scale))
        screen.antialias = image.X2
        return
    screen.pen = color.rgb(255, 255, 255)
    screen.rectangle(x, y, side * scale, side * scale)
    screen.pen = color.rgb(0, 0, 0)
    for my, row in enumerate(rows):
        for mx, dark in enumerate(row):
            if dark:
                screen.rectangle(x + (mx + QR_QUIET) * scale, y + (my + QR_QUIET) * scale,
                                 scale, scale)


def draw_poke_page(reading):
    t = badge.ticks / 1000
    mood = reading["mood"] if reading else None
    bottom = HEIGHT - 22

    screen.pen = background
    screen.rectangle(0, 0, WIDTH, HEIGHT)
    screen.antialias = image.X2
    screen.pen = ACCENTS[mood] if reading else muted
    screen.rectangle(0, 0, WIDTH, 4)

    if POKE_ON:
        if qr_image is None:
            build_qr()
        side = qr_image[0]
        scale = max(1, min(6, (bottom - 12) // side))
        edge = side * scale
        draw_qr(8, (bottom - edge) // 2 + 2, scale)
        right = 8 + edge + 10
    else:
        right = 206
        screen.pen = panel
        screen.shape(shape.rounded_rectangle(8, 12, right - 18, bottom - 22, 8))
        screen.font = title_font
        screen.pen = text_color
        screen.text("Poke is off", 18, 20)
        screen.font = body_font
        y = 46
        for line, ink in (("Turn it on in secrets.py:", muted),
                          ('OCTOPLUSH_REPO = "you/repo"', text_color),
                          ("OCTOPLUSH_ISSUE = 1", text_color),
                          ('OCTOPLUSH_TOKEN = "..."', text_color),
                          ("(a read-only token)", muted),
                          ("", muted),
                          ("Select plays a test poke.", muted)):
            screen.pen = ink
            screen.text(fit(line, right - 36), 18, y)
            y += 15

    width = WIDTH - right - 6
    screen.font = title_font
    screen.pen = color.rgb(*REACTION_RGB[5])
    wobble = math.sin(t * 3) * 1.5
    screen.text("Poke me!", right, 12 + wobble)
    screen.font = body_font
    screen.pen = muted
    y = 36
    for line in wrap("Scan, then react with an emoji", width)[:3]:
        screen.text(line, right, y)
        y += 13
    y = max(y + 6, 74)
    half = width // 2
    for i in range(len(REACTIONS)):
        ex, ey = right + (i % 2) * half, y + (i // 2) * 20
        # the emoji take turns to hop
        lift = 3 if int(t * 4) % len(REACTIONS) == i else 0
        draw_emoji(i, ex, ey - lift, 16)
        if poke_counts:
            screen.pen = text_color
            screen.text(str(poke_counts.get(REACTIONS[i], 0)), ex + 20, ey + 2)
    y += 4 * 20 + 2
    screen.pen = text_color
    n = poke_count()
    screen.text("%d poke%s" % (n, "" if n == 1 else "s"), right, y)
    y += 16
    for i, login in enumerate(recent[:max(1, width // 20)]):
        draw_avatar(login, right + i * 20, y, 18)

    screen.pen = panel
    screen.rectangle(0, bottom, WIDTH, 22)
    screen.pen = muted
    screen.text("< back   select: test poke", 8, HEIGHT - 17)
    if POKE_ON:
        if MISSING:
            note = "needs Wi-Fi"
        elif poke_fault:
            note = poke_fault
        elif poke_known is None:
            note = "connecting..."
        else:
            note = "watching #%d" % POKE_ISSUE
        screen.text(note, WIDTH - 8 - screen.measure_text(note)[0], HEIGHT - 17)

    flash_lights(mood)


def clear_avatars():
    try:
        for name in os.listdir("/state"):
            if name.startswith("octoplush_av_"):
                forget("/state/" + name)
    except OSError:
        pass


def set_backlight_safely(level):
    """Dim or restore the screen; without a working backlight API, stay as is."""
    try:
        display.backlight(level)
    except Exception:
        pass


def enter_ambient():
    global ambient_on, ambient_drawn, saved_backlight, saved_clear
    ambient_on = True
    ambient_drawn = None
    saved_backlight = 1.0
    if get_backlight is not None:
        try:
            saved_backlight = max(0.1, min(1.0, float(get_backlight())))
        except Exception:
            pass
    # keep the last frame between the rare redraws instead of clearing it
    saved_clear = badge.default_clear
    badge.default_clear = None
    set_backlight_safely(AMBIENT_BACKLIGHT)


def leave_ambient():
    global ambient_on
    ambient_on = False
    badge.default_clear = saved_clear
    set_backlight_safely(saved_backlight)


def flash_lights(mood):
    """Flash the case lights for as long as the status is not "none", or along with a poke."""
    global lit
    level = 0.0
    if act:
        level = act_light(REACTIONS[act["kind"]], badge.ticks - act["start"])
    elif mood is not None and LIGHT_FLASH[mood]:
        on, off = LIGHT_FLASH[mood]
        level = 1.0 if badge.ticks % (on + off) < on else 0.0
    if level != lit:
        badge.caselights(level)
        lit = level


def draw_ambient_poke():
    """Ambient mode's poke: a calmer card, redrawn ten times a second while it plays."""
    kind = REACTIONS[act["kind"]]
    dx, hop, sx, sy, face = act_pose(kind, act_time())
    face = HAPPY if face is None else face
    size = SPRITE * 2
    screen.pen = color.rgb(0, 0, 0)
    screen.rectangle(0, 0, WIDTH, HEIGHT)
    screen.antialias = image.OFF
    screen.blit(octoplush.sprite((badge.ticks // 150) % PHASES, face * 2),
                rect(int(24 + dx * 0.5), int((HEIGHT - size) // 2 - 10 - min(hop, 40) * 0.5),
                     size, size))
    screen.antialias = image.X2

    left = 140
    width = WIDTH - left - 8
    draw_avatar(act["login"], left, 54, AVATAR_PX)
    draw_emoji(act["kind"], left + AVATAR_PX + 10, 58, 32)
    screen.font = title_font
    screen.pen = text_color
    screen.text(fit("@" + act["login"], width), left, 104)
    screen.font = body_font
    screen.pen = color.rgb(*REACTION_RGB[act["kind"]])
    screen.text(fit(ACT_LABELS[act["kind"]], width), left, 128)
    screen.pen = muted
    screen.text("Ambient - any button wakes", 8, HEIGHT - 30)


def draw_ambient(reading):
    global ambient_drawn
    mood = reading["mood"] if reading else None
    flash_lights(mood)

    if act:
        frame = ("poke", badge.ticks // 100)
        if ambient_drawn != frame:
            ambient_drawn = frame
            draw_ambient_poke()
        return

    # redraw once a second, or straight away when the mood changes
    face = cheered(mood)
    frame = badge.ticks // AMBIENT_REDRAW_MS
    if ambient_drawn == (face, frame):
        return
    ambient_drawn = (face, frame)

    accent = ACCENTS[mood] if reading else muted
    screen.pen = color.rgb(0, 0, 0)
    screen.rectangle(0, 0, WIDTH, HEIGHT)

    size = SPRITE * 2
    screen.antialias = image.OFF
    screen.blit(octoplush.sprite(frame % PHASES, (HAPPY if face is None else face) * 2),
                rect(24, (HEIGHT - size) // 2 - 10, size, size))
    screen.antialias = image.X2

    left = 140
    width = WIDTH - left - 8
    y = 78
    screen.font = title_font
    screen.pen = accent
    for line in wrap(HEADLINES[mood] if reading else "Checking...", width):
        screen.text(line, left, y)
        y += 20
    if reading:
        screen.font = body_font
        screen.pen = muted
        for line in wrap(reading["description"], width)[:2]:
            screen.text(line, left, y + 2)
            y += 13

    screen.font = body_font
    screen.pen = muted
    screen.text("Ambient - any button wakes", 8, HEIGHT - 30)
    screen.text(footer() if demo_mood is None else "DEMO", 8, HEIGHT - 17)


def update():
    global demo_mood, next_fetch, select_since, history_open, scroll, poke_return
    now = badge.ticks

    if ambient_on:
        if badge.pressed():
            leave_ambient()
    elif poke_open:
        if badge.pressed(BUTTON_LEFT) or badge.pressed(BUTTON_BACK):
            close_poke_page()
        if badge.pressed(BUTTON_SELECT):
            demo_poke()
    elif history_open:
        if badge.pressed(BUTTON_LEFT) or badge.pressed(BUTTON_BACK):
            history_open = False
            poke_return = None
        last = max(0, len(history or ()) - LIST_ROWS)
        if badge.pressed(BUTTON_UP):
            scroll = max(0, scroll - 1)
        if badge.pressed(BUTTON_DOWN):
            scroll = min(last, scroll + 1)
    else:
        if badge.pressed(BUTTON_RIGHT):
            history_open = True
            scroll = 0
            poke_return = None
        elif badge.pressed(BUTTON_LEFT):
            open_poke_page()
        step = 0
        if badge.pressed(BUTTON_UP):
            step -= 1
        if badge.pressed(BUTTON_DOWN):
            step += 1
        if step:
            current = shown()
            base = current["mood"] if current else HAPPY
            demo_mood = (base + step) % len(MOODS)
        if badge.pressed(BUTTON_BACK):
            demo_mood = None
        # a tap checks again; holding Select goes ambient instead
        if badge.pressed(BUTTON_SELECT):
            select_since = now
        if select_since is not None and badge.held(BUTTON_SELECT) and now - select_since >= HOLD_MS:
            select_since = None
            enter_ambient()
        elif select_since is not None and badge.released(BUTTON_SELECT):
            select_since = None
            next_fetch = 0

    step_network()
    step_scan()
    step_poke()

    if ambient_on:
        draw_ambient(shown())
    elif poke_open:
        draw_poke_page(shown())
    elif history_open:
        draw_history_page(shown())
    else:
        draw(shown())


def on_exit():
    badge.caselights(0)
    forget_temp()
    if scanner:
        scanner.close()
    forget(HISTORY_TEMP)
    clear_avatars()
    if ambient_on:
        set_backlight_safely(saved_backlight)


# avatars are only kept while the app runs
clear_avatars()
# the cached history shows straight away; a fresh copy downloads in the background
load_history_cache()

if not MISSING:
    wifi.connect(timeout=WIFI_TIMEOUT, retries=WIFI_RETRIES)

run(update)
