# Octoplush 🐙 for the GitHub Universe 2026 badge

Octoplush is a GitHub status mascot for your conference badge. The pixel-art
Octoplush is **happy** when GitHub is fine, **worried** during minor issues and
**sad** in an outage. People nearby can **poke** it from their phones by
reacting to an issue, and it acts their emoji out on your badge.

![Poke sequence: the QR page, then pokes from @hubot, @defunkt and @mojombo](docs/poke-sequence.gif)

| Live status | History | Poke page | A poke |
| --- | --- | --- | --- |
| ![Main screen](docs/main.png) | ![History page](docs/history.png) | ![Poke page with QR code](docs/poke.png) | ![@hubot's rocket poke](docs/act.png) |

## What it does

- **Live GitHub status.** Every minute it checks
  [githubstatus.com](https://www.githubstatus.com). Each check is a tiny
  download that runs in the background, so the Octoplush never freezes, even
  on slow Wi-Fi.

  | GitHub status | Octoplush | Case lights |
  | --- | --- | --- |
  | All operational | Happy: hops, with sparkles and hearts | Off |
  | Minor issue or maintenance | Worried: shivers, with sweat drops | Slow flash |
  | Major or critical outage | Sad: rain cloud and tears | Fast flash |

  During an incident it also shows the incident name and up to three affected
  components.
- **Recent history.** A 14-day strip on the main screen, coloured by each
  day's worst incident. Press **Right** for a history page with a 30-day strip,
  the days since the last major outage, and the latest incidents with how long
  they lasted.
- **Ambient mode.** Hold **Select** to dim the screen while it keeps watching
  GitHub and flashing the lights.
- **Poke the Octoplush.** See below.

## Poke the Octoplush

Press **Left** on the badge to show a QR code. It opens
[issue #1 in this repo, "Say hi to Octoplush 🐙"](https://github.com/dworzycp/octoplush-badge/issues/1).
Anyone who adds an emoji reaction there makes the Octoplush show their avatar
and @username and act the emoji out, while the case lights flash along:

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

- Nobody needs to install anything on their own badge; a GitHub account and a
  phone are enough.
- Bursts of pokes queue up and play one after another, including in ambient
  mode. Reactions that were already there when the app started aren't replayed.
- GitHub allows one of each emoji per person, so removing a reaction and adding
  it again pokes again.
- The poke page shows each emoji's count and the latest pokers. **Select** there
  plays a test poke without touching GitHub.
- A ❤️ only changes the face. The headline and lights always show GitHub's
  real status.
- **Privacy:** the badge only shows emoji, GitHub usernames and avatars, never
  any typed text. Avatars are fetched as small images through
  [wsrv.nl](https://wsrv.nl), like the stock badge app does, and deleted when
  the app closes.

**How fast?** With a read-only token (see [Settings](#settings)), the badge
checks the issue every 8 seconds, so a poke usually plays 5 to 15 seconds after
the reaction. Without a token it can only check every 90 seconds, because
GitHub allows 60 anonymous requests an hour per IP address and conference Wi-Fi
puts many people behind one address.

## Controls

| Button | Main screen | History page | Poke page |
| --- | --- | --- | --- |
| **Select** | Check now | | Test poke |
| **Hold Select** | Ambient mode | | |
| **Up / Down** | Demo the moods | Scroll the list | |
| **Back** | Leave demo mode | Return | Return |
| **Right** | History page | | |
| **Left** | Poke page | Return | Return |
| **HOME** | Leave the app | Leave the app | Leave the app |

In ambient mode, any button wakes the screen.

## Install

You need:

- a GitHub Universe 2026 badge;
- a **USB-C data cable**. Some cables only charge: with those the badge
  charges but its drive never appears;
- [`octoplush_github_status.zip`](https://github.com/dworzycp/octoplush-badge/releases/latest/download/octoplush_github_status.zip)
  from the [latest release](https://github.com/dworzycp/octoplush-badge/releases/latest),
  or the [`octoplush_github_status`](octoplush_github_status) folder from this
  repo.

The app goes in the badge's `apps` folder as
`apps/octoplush_github_status/`, containing `__init__.py`, `qr.py`, `icon.png`,
`README.md` and `assets/` (`octoplush.png` and `emoji.png`).

### From a computer

1. Put the badge in **disk mode**: open the **Mass Storage** app on the badge,
   or **double-tap RESET** quickly. A drive called **BADGER** appears.
2. Copy the `octoplush_github_status` folder into **`BADGER/apps`**. If BADGER
   has no `apps` folder but has `system/apps`, use that instead. When
   updating, delete the old folder first.
3. Optionally add your Wi-Fi and token to `secrets.py` (see
   [Settings](#settings)).
4. Eject BADGER, then unplug. The badge restarts to the menu; if it doesn't,
   press **RESET** once.

⚠️ A drive called **RP2350** is the firmware bootloader. Don't copy anything
there. Unplug, press RESET once and try again.

### From an Android phone

This works with no computer. It was tested on a Pixel.

1. Download the zip on the phone.
2. Put the badge in **disk mode** (Mass Storage app, or double-tap RESET) and
   connect it to the phone with the data cable. If Android asks, choose file
   transfer. **BADGER** appears in the Files app or in a USB notification.
   - Nothing appears? Try another data cable first. Then try flipping the plug
     at the phone end, or use a USB-C OTG adapter with a USB-A to USB-C cable.
     Android's "USB controlled by" setting won't help ("Couldn't switch"),
     because the badge can only be a USB device.
3. In Files, open **Downloads**, tap the zip and **Extract**. Files may put the
   app files straight into Downloads with no folder around them. If you can't
   see them, browse **Internal storage → Download**.
4. On BADGER, open `apps` and create a folder named exactly
   **`octoplush_github_status`**. Copy `__init__.py`, `qr.py`, `icon.png`,
   `README.md` and the `assets` folder into it.
   - Files by Google stuck in an "Allow file access" loop? Use the free
     **Material Files** app: copy the files, then ☰ → **Add storage** →
     **External storage**, pick the **BADGER** drive at its top level → **Use
     this folder** → **Allow**, and paste into your folder in `apps`.
5. Optionally add your Wi-Fi and token to `secrets.py` with a text editor app
   (see [Settings](#settings)).
6. **Eject** BADGER in Files or the USB notification, then unplug.

### First launch

Open **Octoplush** from the menu. The first Wi-Fi connection can take a
minute, so leave it on "connecting to wifi..." for a while before
troubleshooting. Without Wi-Fi it runs a demo of the moods instead.

### The menu icon

Stock badge menus ignore custom app icons, so the tile shows the default icon.
The app still works. To show the Octoplush icon, run the menu icon patch from a
computer once, with the badge in disk mode:
[`patch_menu_icons.py --write`](https://github.com/badger/home/blob/main/.github/skills/hyb26-skill/scripts/patch_menu_icons.py)
from the [badger/home](https://github.com/badger/home) repo. Phones can't do
this.

## Settings

Settings live in `secrets.py` in the **top level of BADGER** (next to `apps`,
not inside it). Edit it in disk mode, keep the quotes and every other line,
and **never share, upload or commit this file**.

```python
WIFI_SSID = "YourNetworkName"
WIFI_PASSWORD = "YourPassword"

# Optional, for 8-second poke checks instead of 90 seconds:
OCTOPLUSH_TOKEN = "github_pat_..."
```

| Key | Needed? | Use |
| --- | --- | --- |
| `WIFI_SSID`, `WIFI_PASSWORD` | For live status | Your Wi-Fi. The badge only uses **2.4 GHz** networks; phone hotspots need their 2.4 GHz / extended compatibility option. Some badges can also set these in their **Settings** app. |
| `OCTOPLUSH_TOKEN` | Optional | A read-only GitHub token for faster pokes. Falls back to `GITHUB_TOKEN` if you already have one. |
| `OCTOPLUSH_REPO` | Optional | Watch another repo's issue, as `"owner/repo"`. Default `"dworzycp/octoplush-badge"`. |
| `OCTOPLUSH_ISSUE` | Optional | That issue's number. Default `1`. `0` turns Poke off. |

To create the token:

1. Go to GitHub → **Settings** → **Developer settings** →
   [**Fine-grained tokens**](https://github.com/settings/personal-access-tokens/new)
   → **Generate new token**.
2. Set **Repository access: Public repositories** and add **no permissions**.
   That token can only read public data.
3. Paste it into `OCTOPLUSH_TOKEN`.

## More detail

The app's own [README](octoplush_github_status/README.md) covers the details:
download sizes and timeouts, the history cache, ambient mode and offline
behaviour.

## License

[MIT](LICENSE)
