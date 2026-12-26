<p align="center"><img src="assets/logo.png" width="140" alt="kosaksi.co logo"></p>

# kosaksi.co: live activity for Discord

Show the game you're playing on your Discord profile, with its poster and a live timer. Link a game once
and it appears every time you open it.

## Download

Get the latest installers from the **Releases** page (right side of this repository):

| System | File |
|---|---|
| Windows 10/11 | `kosaksi.co-Setup.exe` (installer, recommended) or `kosaksi.co.exe` (no install) |
| Mac with Apple chip (M1 and later) | `kosaksi.co-mac-apple-silicon.dmg` |
| Mac with Intel chip | `kosaksi.co-mac-intel.dmg` |

**Windows:** run `kosaksi.co-Setup.exe`. It installs for your account only (no admin prompt), adds kosaksi.co to the
Start menu, and can be removed from Settings → Apps. If SmartScreen says "Windows protected your PC", click
**More info → Run anyway**: kosaksi.co isn't code-signed yet, so Windows doesn't recognise the publisher.

**Mac:** open the `.dmg` and drag **kosaksi.co** into **Applications**. The first time, open it, then go to
System Settings → Privacy & Security and click **Open Anyway** (macOS asks this for apps that aren't from the
App Store or a paid Apple developer account).

**Is it safe?** Every file is built by GitHub from the code in this repository (see the Actions tab), and each
release lists its SHA-256 checksums in `SHA256SUMS.txt`. To check a download on Windows:
`Get-FileHash kosaksi.co-Setup.exe` · on a Mac: `shasum -a 256 kosaksi.co-mac-apple-silicon.dmg`.
If an antivirus flags it, that's a false alarm common to unsigned Python apps; please report it
(see [SECURITY.md](SECURITY.md)).

kosaksi.co runs in the background. Open it again any time to see the control panel; use **Settings → Quit** to stop it.

### Run from source (any system)
Install Python 3, then run `python app.py`. You can also double-click `Start kosaksi.co.bat` (Windows) or
`Start kosaksi.co.command` (Mac). No extra packages are needed.

## First open: log in with Discord
kosaksi.co opens on a login page. Click **Continue with Discord**: your browser opens Discord's own login page
(discord.com), you click **Authorize**, and you're sent back to kosaksi.co, logged in. Nothing works until you log in.

- You type your password only on discord.com. kosaksi.co never sees it.
- kosaksi.co asks only for the `identify` permission: your name and profile picture.
- The login is renewed automatically. **Settings → Log out** ends it, and Discord cancels it too. You can also
  remove kosaksi.co any time in Discord → User Settings → Authorized Apps.
- Under the hood this is Discord's standard OAuth2 login with PKCE. kosaksi.co is a desktop app, so it ships no
  client secret. The login is saved only in your user folder, readable only by you.

## Link a game
1. Open **My Games** and press **Add game**. Choose the `.exe` on Windows, or the `.app` on a Mac
   (Steam Mac games are in `~/Library/Application Support/Steam/steamapps/common`).
2. kosaksi.co recognizes the game and fetches its poster from the game database. Pick the right poster.
3. Save. Now every time that game runs, your profile shows it with its poster and a timer. It clears when you close the game.

Turn on **Settings → Start with Windows / Start at login** so it works without opening the window.
Keep the **Discord desktop app** open. In Discord, turn on Settings → Activity Privacy → "Share your detected activities with others".
For posters of console and unreleased games, add a free RAWG key (https://rawg.io/apidocs) in Settings.

## Features
- **Discover**: search any game on any platform (PC, PlayStation, Xbox, Nintendo, mobile) as you type, like a search
  engine. Nicknames work (*gta 5*, *BGMI*). Results come from Wikidata (no key needed) with year, platforms, genres and
  the official cover, plus Steam (and RAWG with a key) for PC art. Nothing found? Add it as a custom game.
- **Customize**: status line presets; poster, wide art, slideshow (rotates through screenshots) or your own image;
  a badge icon; an elapsed timer, a countdown or no timer; up to 2 buttons (Get on Steam, Watch trailer, Twitch, and more).
  Make the card clickable (Steam page, SteamDB, the game's page or your own link) and show a live Steam player count
  under the name ("Playing with 412k others").
- **Diary and Friends** (like Letterboxd, for games): rate every game you've played (half a star to 5), heart it,
  review it and pin your top 4. Join Friends with your Discord login to follow people, see what they play, rate and
  review, like their reviews and visit their profiles. The server is in `server/` (see `server/README.md`).
- **The game's logo next to your name**: the card goes through the game's own Discord app when Discord knows the
  game (from Discord's public game list, no key), so its logo shows beside your name in the member list.
  Not an official Discord feature: Settings has a switch to turn it off.
- **Milestone moments**: 10, 50, 100 hours in a game, a new longest session or a play streak shows in the app and,
  if you like, on your Discord card for a few minutes. Worked out on your computer from your play journal.
- **About the game**: each game's page shows its synopsis, developer, publisher, year and platforms (Wikipedia,
  then Steam), plus a row of poster choices, including covers from other countries' Wikipedias.
- **Live preview** of your profile card and member-list line, in the Discord style.
- **Library**: save styled games. If you add the program name (e.g. `GTA6.exe`), it goes live when the game
  starts and clears when it closes.
- **Themes**: Vice City, Blurple, Toxic, Crimson, Gold, Ice, Mono.
- **Letterboxd-style customization**: every game has a **•••** menu with **Change poster…**, **Change backdrop…**
  and **Reset**. The picker shows the game's header, tabs (All · Official · Community · kosaksi.co designs · Your own),
  a grid with **CURRENT** and **DEFAULT** badges, and a live preview of your Discord card. Nothing changes until you
  press **Save**, and **Reset to default** brings back the official poster. The **backdrop** is the wide banner
  behind the game page and your profile preview (it stays in the app; Discord only shows the poster). Customized
  games get a ✦ badge and their own **✦ Customized** filter in My Games. Your own images are uploaded to
  catbox.moe for a public link, because Discord can only show images from the web. If the game is live, your
  Discord card updates at once.
- **Official posters**: search a game by name (e.g. *Grand Theft Auto VI*) and kosaksi.co shows its real cover art
  first, from Wikipedia (no key needed, works for games that aren't on Steam), Steam box art, and SteamGridDB.
  The images are shown from where they live; kosaksi.co doesn't copy publishers' artwork into the app.
- **Made from the game's own art**: kosaksi.co designs six posters (Cinematic, Spotlight, Split, Duotone, Triptych,
  Neon Frame) from the game's official art and screenshots, with its name in Bold, Neon or Retro style.
- **Built-in posters**: the **✦ kosaksi.co designs** tab in Change poster has 16 original designs that come with the app
  (Synthwave, Neon City, Nebula, Pixel Pal, Dark Fantasy, Blood Moon, Full Throttle, Tactical, Stadium Lights,
  Cozy Days, Circuit, Sunset Tide, Peaks, kosaksi.co, Aurora, Glitch). Tick **Put the game's name on it** to add your
  game's title in Bold, Neon or Retro style. Plain designs are shown from this repository's public link; a titled
  poster is uploaded to catbox.moe like your own images. Re-draw them with `python tools/make_posters.py`.
- **Custom games**: **✎ Add custom game** for anything that isn't in a database (indie builds, mods, emulators,
  servers). Give it a name, a picture and, if you like, the program that starts it.

## Notes
- The "Playing on PlayStation" header only appears for real console connections. Discord doesn't let apps set it.
  This app shows "Playing", followed by your card.
- Discord hides your own buttons from you. Other people can see and click them.
- Slideshow frames change every 20 seconds or more, because Discord limits how often the card can update.
- Settings and your library are saved in `%APPDATA%\\kosaksi.co` (Windows) or `~/Library/Application Support/kosaksi.co` (Mac).

## Tests
`python -m unittest discover tests -v` runs 101 automated tests with a stand-in Discord (no network needed).
`python tests/ui_check.py` clicks through the control panel in a browser (needs `pip install playwright`).
GitHub runs both before building the installers.

## For the developer
In the Discord developer portal, the kosaksi.co application needs, under **OAuth2**: **Public Client** turned on, and
the redirect `http://127.0.0.1:7878/auth/callback` added. kosaksi.co's own Discord Application ID is set as
`KOSAKSI_APP_ID` at the top of `app.py`. Every game shows its own
name on the card through that one application (tested on a real Mac with real Discord), so users never create or
paste an Application ID. A different Application can still be set per game in Customize → Advanced.

## Updates

Everyone who has kosaksi.co 1.2.0 or newer gets your updates by themselves. The app checks a minute after it
starts and then every 6 hours, downloads the right file for that computer, checks it against the release, installs
it and restarts in a few seconds. It never does this while a game is showing on the person's Discord profile: it
waits for the game to close. People can turn off **Install updates automatically** on the Updates page; they then
see a dot on **Updates**, a banner on My Games and an **Update now** button instead. Games, posters and the Discord login are kept. After updating,
a "What's new" note shows once. Updates work even when logged out, so a fix for a login problem still arrives.

Updates come from this repository's GitHub **Releases** (`updater.py`, `UPDATE_REPO`).

### Publishing an update (for you)

1. Make your changes.
2. In `app.py`, raise `APP_VERSION` (for example `1.2.0` to `1.3.0`).
3. In `CHANGELOG.md`, add a `## 1.3.0` section at the top with short lines for your users. This becomes the
   release text and the "What's new" note.
4. Push, then tag the version:
   ```
   git commit -am "kosaksi.co 1.3.0"
   git push
   git tag v1.3.0
   git push origin v1.3.0
   ```
5. GitHub Actions checks that the tag matches `APP_VERSION` and the changelog has notes, runs the tests, builds
   `kosaksi.co.exe` and both Mac `.dmg` files, checks that each packaged app can reach the internet, and publishes
   the release. Every kosaksi.co sees it within 6 hours, or straight away with **Check for updates**.

Drafts and pre-releases (for example `v1.3.0-beta`) are never offered to users.

Without GitHub Actions: build with `Build Mac dmg.command` (it names the file `kosaksi.co-mac-apple-silicon.dmg`
or `kosaksi.co-mac-intel.dmg`), create a release on GitHub by hand with the tag, notes and files.

`tools/test_update.command` tests a real update on a Mac in a throwaway folder (installs the previous build from
`dist/kosaksi.co-mac.dmg`, updates it to the new one, then runs the app's `--selftest`).
