# Disc Extras Namer

A Windows desktop app that turns a folder of ripped DVD or Blu-ray titles into a correctly named
Jellyfin movie folder: the main feature (with optional version labels such as Extended Cut), and
the extras sorted into `behind the scenes`, `deleted scenes`, `featurettes`, `interviews`,
`scenes`, `shorts` and `trailers`, with poster and backdrop artwork.

It finds the movie on TMDB, matches extras by runtime against a list you paste from DVDCompare or
Blu-ray.com, and asks your LAN AI router (frames plus a short transcript) about anything runtime
alone cannot settle. You review every name before anything is copied, and you can undo the last run.

It also files **TV shows and miniseries**: episodes go into `Season NN` folders as
`Show (Year) - S01E01 - Title.mkv`, extras that TMDB lists as specials go into `Season 00`, and a
disc title that holds several episodes can be split at chapters with MKVToolNix. An existing movie
or show folder in your library (found by its `[tmdbid-…]` tag or its name and year) is reused
exactly as it is; nothing already in the library is renamed.

Several movies can be in progress at once. Each has its own staging folder and destination, and
appears in the sidebar with its status.

## Install

Requirements: Windows 11, Python 3.12, and ffmpeg/ffprobe on `PATH`. MakeMKV is optional;
MKVToolNix (`winget install MoritzBunkus.MKVToolNix`) is needed only to split episodes.

```powershell
winget install Gyan.FFmpeg            # or any ffmpeg build; restart the terminal afterwards
git clone <this repository> DiscExtrasNamer
cd DiscExtrasNamer
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

The app works on macOS and Linux for development, but disc reading needs Windows.

## First-run setup (File > Settings)

| Tab | What to set |
|---|---|
| AI server | Base URL (default `http://10.0.0.50:4000/v1`), the API key, the model names (`vision`, `transcribe`). Use **Test chat** and **Test transcription**. |
| TMDB | Your TMDB *API Read Access Token* (v4). Use **Test**. |
| Library | The Jellyfin Movies and TV Shows folders, copy or move, artwork options. |
| Discs | Where `makemkvcon64.exe` and `mkvmerge.exe` are if not found automatically; which reader to use; minimum title length. |

The API key and TMDB token are kept in Windows Credential Manager (service `DiscExtrasNamer`),
never in the settings file or the logs. Settings, the project list, caches, undo logs and logs live
in `%APPDATA%\DiscExtrasNamer`. The AI system prompt is `system_prompt.txt` there; edit it freely.
When a newer default ships, the app writes `system_prompt.new.txt` beside it rather than replacing
yours.

### The AI server must be in media mode

The router has to be serving the media models. If Analyze stops with *"The AI server is not in
media mode"*, run this on the server, then press **Retry**:

```
sudo swap-model media
```

Or press **Continue without AI**: files that runtime matching could not settle become rows you
name by hand in Review.

## Walkthrough

1. **Add movie…** (sidebar): choose the staging folder the rip goes into, and the library root
   it should end up in.
2. **Source**: get the titles into staging in one of three ways:
   - **Read disc…** with MakeMKV: pick a drive, scan, tick titles, read. Each drive does one job at
     a time; with two drives, two movies can read at once. A drive busy for another movie shows
     *in use by …*.
   - **Read disc…** with the built-in reader (ffmpeg). This works on **unprotected discs only**
     (home-made DVDs, for example). Commercial discs are copy-protected and give a clear message;
     use MakeMKV for those.
   - **By hand**: rip with the MakeMKV application (or anything else) straight into the staging
     folder. New files appear by themselves, marked *Still copying* until they stop growing.
   To check what a file is, select it and press **Play** (or double-click it): the built-in
   player has play/pause, ±10 s (arrow keys), a seek bar, an audio-track picker (for
   commentaries), and Previous/Next file (Page Up/Down) to step through the whole folder.
   **Open in system player** hands the file to your usual player if one will not play here.
3. **Title**: choose **Movie** or **TV show or miniseries**, then pick the TMDB match (the folder
   name is used as the search), or type the title and year by hand. For a show, tick the seasons
   on this disc (guessed from names like `S2` or `Season 2`). You can edit the title at any time
   from the header.
4. **Extras**: paste the extras list from DVDCompare or Blu-ray.com. Runtimes like `(7:05)`,
   `12m 30s` or `2 min` are understood. TMDB's own videos are added as extra candidates.
5. **Analyze**: runs in the background through a shared queue (one Analyze at a time across
   movies, so the AI server is never overloaded). You can review another movie meanwhile.
6. **Review**: every file gets a category and a name, with a confidence colour and thumbnails.
   **Play** (or double-clicking a file name) opens the same player, with each file's library
   name shown while you step through them. Change anything, **Exclude** files you do not want (previews, warnings), set version labels on
   the main feature (Widescreen, Fullscreen, Extended Cut…), and approve. Parts of one series are
   numbered: *Making Of A Scene*, *Making Of A Scene 2*, *Making Of A Scene 3*.

   For a TV show, files are matched to episodes by runtime and disc order, and the episode code
   (`S01E03`, or `S01E01-E02` for a file holding two) can be typed in the Category / Episode
   column. TMDB names that Jellyfin would read as pieces of one split video (`Part 1`, `Part 2`,
   `Disc 2`…) are renamed (`Part One`, `Part Two`) and flagged so you can type your own. A file
   that holds several episodes shows the chapter to cut at; **Split episodes…** cuts it with
   MKVToolNix and the pieces become separate episodes. The original stays in staging.

   Example, the 2003 Battlestar Galactica miniseries (TMDB tv/71365):
   ```
   TV Shows\BattleStar Galactica (2003) [tmdbid-71365]\Season 01\Battlestar Galactica (2003) - S01E01 - Night.mkv
   TV Shows\BattleStar Galactica (2003) [tmdbid-71365]\Season 01\Battlestar Galactica (2003) - S01E02 - Night 2.mkv
   TV Shows\BattleStar Galactica (2003) [tmdbid-71365]\Season 00\Battlestar Galactica (2003) - S00E01 - The Lowdown.mkv
   ```
7. **Apply**: shows the destination tree, size and free space, then copies (or moves) the files.
   Nothing in the library is ever overwritten. **Undo last run** removes exactly what that run
   wrote. **Clean up staging** frees the space afterwards.
8. **Remove from project…** (sidebar): asks two questions, *delete the staging files?* and
   *remove the staging folder?* A No is always respected, and the library folder is never touched.

## Running the tests

```bash
pip install -r requirements-dev.txt
pytest                                   # fast suite: mocks and fakes only, no Qt windows
pytest -m "media or ui or e2e"           # real ffmpeg on generated clips, offscreen Qt, end to end
```

On Windows, the real-hardware checks are listed in `VERIFICATION.md`. No real discs, rips, TMDB account or AI router are needed: tests use a fake process runner, httpx
mock transports, a fake AI server and synthetic fixtures (see `tests/fixtures/README.md`). A few
helpers are useful by hand:

```bash
python tools/make_test_media.py <folder>       # generate small fake rips with ffmpeg
python tools/media_check.py <file.mkv>         # probe, frames and audio clips for one file
python tools/fake_ai_server.py --port 4000     # a local stand-in for the AI router
```

`tests/test_structure.py` enforces the layout in PLAN.md section 2 (which layer may import which,
one test module per source module, files under 400 lines).

## Layout

```
main.py                     entry point
disc_extras_namer/
  app.py                    QApplication, single-instance lock, startup checks
  utils/                    paths, subprocess runner, logging with secret redaction, atomic files
  core/                     models, settings, extras parsing, matching, naming, library plan/apply/undo,
                            project registry, staging cleanup, session files
  services/                 ffmpeg/ffprobe, TMDB, AI router
  discs/                    drives and locks, MakeMKV reader, built-in ffmpeg reader
  workflow/                 job queue, analyze pipeline, series naming, transfer, disc reading
  ui/                       main window, sidebar, step pages, dialogs, table models
  resources/                default AI system prompt
tests/                      mirrors the package; fakes/ and fixtures/ hold the mocks
tools/                      helper scripts above
```

## Limits

- The built-in disc reader has no decryption code and never will; protected discs need MakeMKV.
- Episodes are matched by runtime and disc order. When every episode has the same length (disc 2
  of a season), the numbering cannot be told from runtimes alone: those rows are flagged and start
  at episode 1 until you correct them.
- MakeMKV's robot output codes are partly guessed and the test fixtures are synthetic until real
  output is captured (see `VERIFICATION.md`).

This product uses the TMDB API but is not endorsed or certified by TMDB.
