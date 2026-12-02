# Octoplush Status

Octoplush Status shows GitHub's live service status with a happy, worried, or sad Octoplush mascot.

![Octoplush moods: happy, worried and sad](assets/octoplush.png)

## Usage

The app checks [githubstatus.com](https://www.githubstatus.com) every minute
using the public Statuspage API (no account or token needed). Each check
downloads only the tiny `status.json` in the background, so the Octoplush keeps
animating on slow Wi-Fi and the footer says "checking..." meanwhile. Incident
and component details are only downloaded while GitHub has trouble.

| Status indicator | Octoplush | Case lights |
| --- | --- | --- |
| `none` (all operational) | Happy: hops, with sparkles and hearts | Off |
| `minor` or maintenance | Worried: shivers, with sweat drops | Slow flash |
| `major` or `critical` | Sad: rain cloud and tears | Fast flash |

The case lights flash the same way on the full screen and in ambient mode. In
demo mode they follow the mood being shown.

The Octoplush is animated: its tentacles wiggle, it blinks, a spotlight glows
in the mood's colour, and it springs with a burst of particles whenever the
status changes.

The screen also shows the status description, the current incident (or
in-progress maintenance) and up to three affected components.

Controls:

- **Select**: check again now.
- **Hold Select**: ambient mode (see below).
- **Up / Down**: demo mode, step through the happy, worried and sad faces.
- **Back**: leave demo mode and return to the live status.
- **Right**: open the history page.
- **Left**: open the poke page (see [Poke the Octoplush](#poke-the-octoplush)).

## Recent history

Under the incident text, a strip of 14 day cells shows the last two weeks,
today on the right, coloured by each day's worst incident: green for none,
yellow for minor, orange for major, red for critical, blue for maintenance and
grey where there's no data. Today's cell pulses while an incident is unresolved.
Days are in UTC.

Press **Right** for the history page. It has a 30-day strip, the days since the
last major or critical outage, and the most recent incidents with when they
started and how long they lasted. **Up / Down** scroll the list there, and
**Left** or **Back** return to the main screen.

History loads in the background, so the app opens straight away. The last
history is cached in `/state` and shows instantly on the next launch. Fresh
history (`incidents.json`, about 320 KB, the latest 50 incidents) downloads at
most every 30 minutes, never alongside a status check and not while people are
poking (see below), and is read in small
pieces that take at most about 4 ms of each frame (smaller on a slower badge),
so the Octoplush never stalls. A failed download is retried after 5
minutes and leaves a grey strip until then.

## Poke the Octoplush

People nearby can poke your Octoplush from their phones, with nothing to
install. Press **Left** for the poke page. Its QR code opens the GitHub issue
[dworzycp/octoplush-badge#1](https://github.com/dworzycp/octoplush-badge/issues/1),
and every emoji reaction added there pops up the reactor's avatar and
@username while the Octoplush acts the emoji out and the case lights flash
along:

| Reaction | Octoplush |
| --- | --- |
| 👍 | nods along, then a happy hop |
| 👎 | shakes its head |
| 😄 | giggles |
| 🎉 | party time: hops in a shower of confetti |
| 😕 | sulks under a little rain cloud |
| ❤️ | floats hearts, and cheers up a worried or sad Octoplush for 20 seconds |
| 🚀 | blasts off and lands again |
| 👀 | looks around |

A ❤️ only changes the face: the headline and lights keep showing GitHub's real
status. Bursts of pokes queue up and play one after another, a poke interrupts
the history or poke page and then returns to it, and pokes play in ambient mode
too. Reactions that were already on the issue when the app started aren't
replayed. GitHub allows one of each emoji per person, so removing a reaction and
adding it again counts as a new poke.

The poke page also shows each emoji's count, the total, and the latest pokers'
avatars; the main screen's footer shows the total and the last three avatars.
**Select** on the poke page plays a test poke (nothing is sent to GitHub), and
**Left** or **Back** returns to the main screen.

Only emoji, GitHub usernames and avatars are shown, never comment text.
Avatars come as small 40-pixel PNGs through [wsrv.nl](https://wsrv.nl), like
the stock badge app's, and are deleted when the app closes.

### Poke settings

All are optional, in the badge's `secrets.py`:

| Key | Use |
| --- | --- |
| `OCTOPLUSH_REPO` | Another issue's repository, as `"owner/repo"`. |
| `OCTOPLUSH_ISSUE` | Its issue number. `0` turns Poke off. |
| `OCTOPLUSH_TOKEN` | A read-only GitHub token (falls back to `GITHUB_TOKEN`). |

For the token, create a
[fine-grained personal access token](https://github.com/settings/personal-access-tokens/new)
with **Repository access: Public repositories** and no permissions; it can only
read public data. Never commit a `secrets.py` with a token in it.

With a token, the badge checks the issue every 8 seconds, so a poke usually
plays 5 to 15 seconds after the reaction: up to 8 seconds until the next check,
a second or two for the request, and up to 4 seconds waiting for a new poker's
avatar (the poke plays anyway after that, and the avatar pops in when it
arrives). Without a token it checks only every 90 seconds, because GitHub allows
60 anonymous requests an hour per IP address and conference Wi-Fi puts many
people behind one address. While the poke page is open, and for 3 minutes after
it closes or after the last poke, the large history download waits so it never
holds up a poke.

## Ambient mode

Hold **Select** to leave the badge watching GitHub in the background. The
screen dims to about 5% brightness and redraws only once a second, while the
app keeps checking every minute and the case lights keep flashing as above.
Press any button to wake the full
display. If the badge's firmware can't dim the screen, ambient mode still runs
at full brightness.

Ambient mode only runs while this app is open: leaving the app restarts the
badge, so nothing keeps checking from the menu or other apps.

## Wi-Fi

The badge needs Wi-Fi. Fill in `WIFI_SSID` and `WIFI_PASSWORD` in the badge's
own `secrets.py` (never commit a filled-in copy). Without them the app shows a
demo instead. A download is only treated as failed after 45 seconds, so slow
Wi-Fi isn't mistaken for an outage. If the network keeps failing before the first reading, it also
falls back to the demo and keeps retrying; once it has a reading it keeps
showing the last status and says it is offline.

In the badger.github.io simulator, requests go through the browser, so the live
status usually works there too.
