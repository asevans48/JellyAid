# Disc Extras Namer: build plan

This plan is for the model doing the buildout. Read it together with `SPEC.md` (the build prompt).
The spec says *what* to build. This plan fixes the architecture, settles the points the spec leaves
open, and gives each phase a concrete task list and an exit gate.

If the plan and the spec disagree, the spec wins, except for the items in sections 3, 3a, 3b and 3c,
which are deliberate decisions. Stop and ask the user before deviating from either in any other way.

**Sections 3a, 3b and 3c were added by the user after the spec was written and override it.** The app is a
multi-movie project tracker, not a single-rip wizard: a sidebar lists the movies in progress, and
the spec's six-step workflow runs inside each movie's workspace.

## 1. Ground rules

- **Develop on macOS, ship for Windows 11.** The dev machine is a Mac with `python3.12`, `ffmpeg`
  and `ffprobe` from Homebrew, and no MakeMKV. Every module must import and every test must pass on
  macOS. Windows-only behaviour (`%APPDATA%`, `CREATE_NO_WINDOW`, the `\\?\` prefix, Credential
  Manager) sits behind small helpers that degrade cleanly elsewhere.
- **Core logic is Qt-free.** Only files under `ui/` import PySide6. Everything else is plain Python
  that takes callbacks and a `threading.Event` for cancel, so it is testable without a display.
- **Pure functions take their environment as arguments.** Path building takes a listing of what
  already exists; HTTP clients take an `httpx` transport; nothing reads the clock, disk or network
  at import time. Tests use `httpx.MockTransport` and `tmp_path`. No extra test libraries.
- **One phase at a time.** A phase is finished when its automated gate passes (`pytest` green on
  mocks and fakes, section 5a) and a short note tells the user what was verified. Checks in a gate
  that need a real file, disc, drive, router or the Windows PC are done when that thing is
  available and are otherwise logged as outstanding in `VERIFICATION.md`; they do not block the
  next phase. Commit per phase only if
  the user has asked for commits.
- **Small files.** Aim for under 300 lines per module; 400 is the enforced limit (section 2).
- **Fixed file structure.** Section 2 is mandatory and checked by a test.
- Runtime dependencies are exactly PySide6, httpx, pydantic, keyring. Dev dependency: pytest.

## 2. File structure (mandatory)

Follow this structure exactly. Do not add top-level folders, move modules between folders, or put
code at the root other than `main.py`. If something seems not to fit, ask the user before creating
a new location.

```
main.py                     the only entry point: python main.py
README.md  SPEC.md  PLAN.md  VERIFICATION.md
requirements.txt  requirements-dev.txt  pyproject.toml

disc_extras_namer/          the application package
  __init__.py               version string only
  app.py                    builds QApplication, single-instance guard, logging, main window

  utils/                    generic helpers; know nothing about movies or discs
    paths.py                app data, cache, logs, undo dirs; long-path helper
    proc.py                 the one subprocess helper (run + stream) and the Runner protocol
    logging_setup.py        rotating file log + secret redaction filter
    atomic.py               atomic JSON/text write and read
    text.py                 small string helpers (natural sort, normalise for comparison)

  core/                     domain logic; pure Python, no network, no subprocess
    models.py               shared pydantic models (section 4)
    config.py               Settings load/save, keyring access, prompt file
    session.py              session file load/save
    project.py              registry of movies in progress (projects.json)
    extras_parser.py        pasted extras list -> candidates
    matching.py             runtime matching, junk/duplicate/TV detection, conflicts, hint cleaning
    naming.py               sanitize, folder and file names, versions, series numbering
    library.py              plan building, checks, copy/move, artwork, undo
    folders.py              existing show/movie folders, season folders, typed folders
    nfo.py                  Jellyfin .nfo text (section 3f)
    staging.py              staging-folder safety checks and cleanup

  services/                 everything that talks to an external program or server
    media.py                ffprobe, frames, audio clips
    tmdb.py                 search, details, images, cache
    ai.py                   transcription, vision call, validation, retries, error classes

  discs/                    getting titles off a disc (section 3b)
    disc.py                 drive listing, per-drive locks, DiscReader interface, DiscInfo
    makemkv.py              MakeMKV reader: robot-mode parsing, scan, read, scan analysis
    ffmpeg_disc.py          built-in reader: capability check, scan, read

  workflow/                 orchestration across core, services and discs; still Qt-free
    pipeline.py             Analyze for one movie
    jobs.py                 job queue shared by all movies
    seasons.py              the AI's guess of a TV disc's seasons (section 3f)
    mapping.py              mapping window rows, edits and warnings (section 3f)

  ui/                       the only folder that imports PySide6
    main_window.py  sidebar.py  workspace.py  step_bar.py  project_card.py
    movie_state.py  workers.py
    pages/                  source.py  movie.py  extras.py  analyze.py  review.py  apply.py
    dialogs/                settings.py  about.py  media_mode.py  image_viewer.py
                            add_movie.py  remove_movie.py  read_disc.py  mapping.py
    models/                 movie_list.py  file_table.py  candidate_table.py  review_table.py
                            delegates.py

  resources/                non-code files shipped with the app
    system_prompt.txt       default LLM prompt, copied to app data on first run
    icons/

tests/
  conftest.py               DEN_HOME, in-memory keyring, shared fixtures
  test_structure.py         enforces this section (see below)
  fakes/                    FakeRunner, FakeDiscReader, fake drives, make_fake_rip, tiny JPEG/WAV
  fixtures/                 README.md, tmdb/, makemkv/, ffprobe/, ffmpeg/, extras_lists/
  utils/  core/  services/  discs/  workflow/  ui/    one test file per module: test_<module>.py
  e2e/                      whole-movie runs on fakes

tools/                      developer scripts; never imported by the app
  make_test_media.py        synthetic rip folder generated with ffmpeg lavfi
  fake_ai_server.py         stdlib stand-in for the router
  media_check.py            the Phase 2 command-line check
```

**`main.py`** stays a few lines: it imports `disc_extras_namer.app` and calls `run()`. No logic
lives there.

**Module names from the spec are kept** (`media.py`, `ai.py`, `tmdb.py`, `makemkv.py`,
`matching.py`, `library.py`, `session.py`, `config.py`, `ui/`); they now sit in the folders above.
The other modules are added to keep those small. `naming.py` is split out of `library.py`.
Throughout this plan a bare name such as `library.py` means the file at its path in this tree.

**Dependency direction.** Imports only go downward in this list:

```
main.py -> app.py -> ui -> workflow -> services, discs -> core -> utils
```

- `utils` imports nothing from the package.
- `core` imports only `utils`.
- `services` and `discs` import `core` and `utils`, and do not import each other, with one
  exception: `discs/ffmpeg_disc.py` may use `services/media.py` for probing.
- `workflow` imports `services`, `discs`, `core`, `utils`.
- Only `ui` and `app.py` import PySide6. Only `utils/proc.py` imports `subprocess`. Only
  `services` and `tools` import `httpx`.

**Enforcement.** `tests/test_structure.py` is written in Phase 1 and runs in the default suite.
It walks the package with the stdlib `ast` module and fails when:

- a Python file exists outside the folders listed above, or the root holds any `.py` but `main.py`;
- an import breaks the dependency direction or the PySide6, `subprocess` or `httpx` rules;
- a module in the package has no matching `tests/<folder>/test_<module>.py` (`ui` modules and
  `__init__.py` files are exempt);
- any package file is longer than 400 lines.

A failing structure test is fixed by moving the code, not by editing the test's allow-list. Changes
to the allow-list need the user's agreement.

## 3. Decisions on points the spec leaves open

These are settled. Build to them.

1. **Runtime tolerance** is `max(3 s, 2% of the candidate's listed runtime)`.
2. **Minute-only runtimes** (`Trailer - 2 min`): the parser records `precision = "min"`. Such a
   candidate matches a file whose duration falls in `[m*60 - 30, m*60 + 59]` widened by the
   tolerance, at confidence 0.85 instead of 0.95.
3. **Runtime matching runs to a fixed point.** After unique matches claim their candidates, remove
   the claimed candidates and re-check the tied files. Repeat until nothing changes. Only what is
   still tied or unmatched is "needs AI". The main feature and Skip rows never take part.
4. **Conflict resolution tie-break.** When two files claim one candidate with equal confidence, the
   smaller runtime difference wins; the other is flagged "needs review" and un-approved.
5. **AI cache key** is the spec's (path, size, mtime, prompt version) plus the vision model name,
   the TMDB id (or manual title and year) and a hash of the numbered candidate list. Without these,
   editing the extras list would return a stale `candidate_index`.
6. **Candidate numbering** in the prompt is 1-based: pasted candidates first, TMDB ones after. In
   the session, store each candidate's stable id, never the index.
7. **Applying twice.** A destination that already exists with the same name *and the same size* is
   "already in library" and is skipped. Same name with a different size gets the ` (2)` suffix and
   a visible flag. The ` (2)` rule otherwise applies between rows of the same plan. Collision checks
   are case-insensitive.
8. **Copy is atomic per file.** Write `<name>.partial`, verify size, then rename. Cancel or failure
   deletes the partial. A file with its final name is always complete.
9. **`_processed`** is created inside the rip folder (`<rip>\_processed\`), so the move is a rename
   on the same volume. The Source step ignores that folder. (Open question 1.)
10. **Posters.** Screens show the `w342` image. At movie confirmation, start downloading the
    `original` of the same `poster_path` into the TMDB cache; Apply copies that cached file to
    `poster.jpg`. "Same file" in the acceptance check means the same `poster_path`.
    Backdrop is `backdrop_path`. Logo is the best-voted `.png` logo with language `en` or none.
11. **Thumbnails outlive temp files.** AI working frames and WAV clips live in the per-run temp
    dir. The Review strip uses small copies kept in `cache\thumbs\<file fingerprint>\`, so a
    resumed session still shows them. Files that never go to AI get 3 evenly spaced thumbnails.
12. **Scene detection must not decode whole films.** See Phase 2. It reads keyframes only, has a
    time budget, and falls back to evenly spaced frames.
13. **TV season rule:** four or more titles between 18 and 65 minutes that are within 10% of their
    median, and no title longer than 1.5 times that median. Show the message and block the Movie
    step. Do not offer a "continue anyway".
14. **Three separate retry layers in `ai.py`,** not multiplied carelessly: transport (2 retries,
    5 s then 20 s, on timeouts and 5xx), `response_format` rejection (retry once without it, and
    remember for the rest of the session), validation (retry once with the error appended).
15. **Stale TMDB cache is better than nothing.** Past 30 days an entry is refetched; if the refetch
    fails, serve the stale entry.
16. **Main feature keeps its container extension** (`.mkv`, `.m2ts`, `.vob`). With no year, the
    folder is just the sanitized title.
17. **Session fallback.** If the rip folder is not writable, store the session under
    `%APPDATA%\DiscExtrasNamer\sessions\<hash of folder path>.json` and say so in the status bar.

## 3a. Multi-movie project tracking (overrides the spec)

**Terms.** A *project movie* is one entry in the sidebar. Its *staging folder* is the rip folder
chosen when the movie is added. Its *destination* is the Jellyfin library root.

18. **Registry.** `%APPDATA%\DiscExtrasNamer\projects.json` lists the project movies: id, staging
    folder, destination root, display title, poster path, status, last activity. The full working
    state stays in `disc-extras-session.json` inside the staging folder, as in the spec. The
    registry is only the index and the sidebar summary. Write both atomically.
19. **Adding a movie** asks for the staging folder (or starts a disc scan/rip into a new one) and
    the destination root, which defaults to the library root in Settings and can differ per movie.
    A staging folder can belong to only one project movie; refuse a folder that is already in the
    project, or that contains or sits inside another movie's staging folder. If the folder holds a
    session file, resume it.
20. **Sidebar.** One row per movie: poster thumbnail, title and year, status, and a progress bar
    while a job runs. Statuses: New, Needs movie, Ready to analyze, Queued, Analyzing (n of m),
    Needs review (k left), Ready to apply, Applying, Done, Error. Buttons: Add movie, Remove from
    project. Selecting a row shows that movie's workspace.
21. **One workspace widget, many states.** Each movie has a `MovieState` object (the spec's
    session plus live job status). The workspace (step bar, poster header, six pages) is a single
    widget re-bound to the selected `MovieState`. Background jobs update states, never widgets, so
    switching movies mid-job is safe and memory stays flat however many movies are open.
22. **Jobs across movies.** `jobs.py` holds one queue. At most one Analyze job and one Apply job
    run at a time, and one disc read per optical drive (decision 33); jobs of different kinds may
    overlap. Others wait as "Queued". The AI
    lock already keeps AI calls to one at a time. Each job has its own temp dir and cancel event.
    A media-mode error pauses every waiting AI job and shows one dialog, not one per movie.
23. **"Shows its work."** Each workspace has an Activity panel: what was detected, each proposal's
    source and reason, and a dated history of Apply and Undo runs with file counts. The history is
    stored in the session.
24. **Editable title.** The movie's title and year can be edited at any time from the poster
    header. The edit is stored as an override on top of the TMDB data, keeps the TMDB id, and
    recomputes every destination path. A "Reset to TMDB title" action removes the override.
25. **Removing individual files.** Every file row has "Exclude" (the spec's Skip, renamed in the
    UI). Excluded files are not copied or moved and stay in the staging folder untouched. They can
    be re-included until the movie is removed. Proposed-Skip rows (junk, duplicates) start excluded.
26. **Versions of the main feature.** More than one file may have the role "main". Each then
    carries a version label, chosen from presets (Widescreen, Fullscreen, Theatrical Cut, Extended
    Cut, Director's Cut, Unrated) or typed. Jellyfin's multi-version naming is used: the folder
    name, then space-hyphen-space, then the label:
    ```
    <Library>\Alien (1979) [tmdbid-348]\Alien (1979) [tmdbid-348] - Theatrical Cut.mkv
    <Library>\Alien (1979) [tmdbid-348]\Alien (1979) [tmdbid-348] - Director's Cut.mkv
    ```
    Rules: a single main file may have a label or none; with two or more, every label is required
    and must be unique (block Apply otherwise). Sanitize the label like any name and replace any
    hyphen inside it with a space, since Jellyfin splits on ` - `. Suggest Fullscreen when the
    display aspect ratio is about 4:3 and Widescreen when it is wider, and suggest "Extended Cut"
    for the longer of two mains that differ by more than 2 minutes. When MakeMKV analysis flags
    several near-identical long titles, the user picks which are real versions and the rest are
    excluded. Extras are shared by all versions and are written once.
27. **Remove from project.** Available at any time; it never touches the destination. It opens one
    dialog that shows the staging path, the file count and total size found there, and:
    - a warning if approved files have not yet been applied ("4 files were never moved to the
      library");
    - question 1, "Delete the files in the staging folder?", Yes or No;
    - question 2, "Also remove the staging folder itself?", Yes or No;
    - Remove and Cancel buttons.
    Both answers default to No. Cancel leaves the movie in the project.

    | Delete files | Remove folder | Result |
    |---|---|---|
    | No | No | Registry entry removed. Staging folder and session file untouched; adding the folder again resumes. |
    | Yes | No | Everything inside the staging folder is deleted, including `_processed` and the session file. The empty folder stays. |
    | Yes | Yes | Contents deleted, then the folder removed. |
    | No | Yes | The folder is removed only if it is already empty. Otherwise nothing is deleted and the app says why. |

    A No is never overridden, and nothing is deleted without a Yes in this dialog.
28. **Cleanup is the only code path that deletes user files**, and it lives in `staging.py`. Apply
    still never deletes (the spec's rule stands). Deletion is permanent, not to the Recycle Bin,
    because the point is to free disk space; the dialog says so. `staging.cleanup` refuses when the
    staging path is a drive or share root, the user's home folder, the destination root, or an
    ancestor or descendant of the destination root. It reports files it could not delete (in use)
    and leaves the rest of the result intact.
29. **Undo after cleanup.** Undo logs are kept per movie. Once a movie is removed from the project
    its undo history is dropped, and the dialog says that the library copy can then no longer be
    undone from the app.
30. **Standalone cleanup.** The Apply page also has a "Clean up staging" button that opens the same
    two questions without removing the movie, so a finished movie can be tidied and kept in the list.

## 3b. Getting files into staging (overrides the spec's "Scan disc" and "Rip disc")

Extraction is a separate front end to the same staging folder. However the files arrive, every
later step is identical.

31. **Three ways in, one staging folder.**
    - *Manual (always available).* The user rips with the MakeMKV application themselves, into the
      movie's staging folder. The Source page watches the folder (`QFileSystemWatcher` plus a
      Refresh button) and lists new files. A file whose size is still growing is shown as "still
      copying" and is not probed or analysed until its size has been stable for 5 seconds.
    - *MakeMKV reader.* The app drives `makemkvcon64` (the spec's integration).
    - *Built-in reader.* The app drives ffmpeg (decision 35). No MakeMKV needed.
32. **One flow for both readers.** Source page, "Read disc": pick the drive, scan, then a title
    table (number, duration, size, chapters, audio languages) with a checkbox per title. Titles
    under the minimum length, duplicates and play-all compilations start unchecked with the reason
    shown. "Copy selected to staging" runs the read. Before starting: check free space on the
    staging volume against the selected sizes, and confirm if the folder already holds video files.
    Only the selected titles are read; with MakeMKV that is one `mkv disc:N <title> <folder>` call
    per title, in order.
33. **Each read is locked to one drive.** `disc.py` lists optical drives (letter, device name,
    volume label, loaded or empty). Starting a scan or read takes that drive's lock for that movie;
    the lock is released when the job ends, fails or is cancelled. A locked drive is greyed out in
    the picker with the name of the movie using it. Reads on different drives run in parallel, so
    two drives means two movies can be read at once. The app is single-instance (`QLockFile`) so
    the locks cannot be bypassed by a second window.
34. **A read stays tied to the disc it scanned.** The scan records the drive and the disc's volume
    label on the movie. Before reading, re-check the label; if the disc changed, discard the scan
    and ask for a new one. A movie remembers its drive, but the user can pick another at any time
    the drive is free.
35. **Built-in reader, and its limit.** It uses ffmpeg's own disc support with stream copy to MKV:
    the `dvdvideo` demuxer for DVDs (ffmpeg 7.0 or later built with libdvdnav and libdvdread) and
    the `bluray:` protocol for Blu-rays (built with libbluray). Detect both at startup from
    `ffmpeg -demuxers` and `ffmpeg -protocols`, and offer the built-in reader only for the disc
    types the installed ffmpeg supports. Verify the exact options against the ffmpeg documentation
    for the installed version before coding; do not rely on memory.
    **It reads unprotected discs only.** The app ships no decryption code or keys and does not try
    to work around copy protection. Most commercial DVDs and Blu-rays are protected, so for those
    the read fails and the app says: "This disc is copy-protected and the built-in reader cannot
    read it. Use the MakeMKV reader, or rip it yourself into the staging folder." Detect this from
    the ffmpeg error and from a first-title sanity check (output that will not probe, or is far
    shorter than the scanned duration), and delete the partial output.
36. **Reader choice.** Settings has "Disc reader": MakeMKV, Built-in, or Ask each time. Default is
    MakeMKV when it is installed, otherwise Built-in. With neither usable, the Read disc button is
    hidden and the manual route remains.
37. **Scan data differs by reader.** MakeMKV gives segment maps, so the spec's duplicate, play-all
    and obfuscation analysis applies. The built-in reader gives only durations and sizes, so it
    flags duplicates by equal duration and size and nothing more. Both produce the same `DiscInfo`
    model; the analysis code must accept missing segment maps.
38. **One interface.** `disc.py` defines `DiscReader` with `scan(drive, cancel)` returning
    `DiscInfo`, and `read(drive, title_ids, folder, on_progress, on_log, cancel)`. `makemkv.py` and
    `ffmpeg_disc.py` implement it. The UI and `jobs.py` talk only to the interface. Cancel kills
    the process and deletes the title that was in progress; finished titles are kept.

## 3c. Numbered series of extras (overrides the spec's ` (2)` rule for extras)

A disc often has several extras that continue each other, such as three "making of a scene"
pieces. They share one name and are numbered.

39. **Convention.** Extras in the same category folder with the same title become `Title`,
    `Title 2`, `Title 3`. The first has no number. Example:
    ```
    behind the scenes\Making Of A Scene.mkv
    behind the scenes\Making Of A Scene 2.mkv
    behind the scenes\Making Of A Scene 3.mkv
    ```
    Order within a series is disc order: MakeMKV title number when known, otherwise natural sort
    of the source file names. The user can reorder a series in Review.
40. **Where numbering happens.** Each row stores only the base title. `library.build_plan` adds the
    numbers, so the Review table and the destination preview always show the final names, and
    excluding or renaming a row renumbers the rest. "Same title" is compared after sanitizing,
    case-insensitively. Once a file has been applied, its destination name is recorded in the
    session and never renumbered; later additions continue from the next free number.
    The spec's ` (2)` suffix is now only the fallback for a clash with a different file already in
    the library folder (decision 7).
41. **The AI picks the shared name.** The vision call sees one file at a time, so similar files
    come back with similar but not identical titles. After all files are analysed, and only if two
    or more extras are not matched to distinct candidates, make one text-only call to the `vision`
    model: send each such file's proposed title, category, runtime and reason, and ask which files
    belong to the same series and what the shared base title should be. Validate the reply with
    pydantic (groups of file ids plus a base title, same title rules as the system prompt). Apply
    a group only when its files share a category; set those rows' titles to the base title, keep
    their confidence, and add "part of a series" to the reason. Cache the result by a hash of the
    input. If the call fails or AI is off, skip it: rows keep their own titles, and identical
    titles are still numbered by decision 40.
42. **Several files claiming one candidate.** The spec's conflict rule still decides who keeps the
    candidate at full confidence. The others are no longer left unnamed: they take the same base
    title, are numbered after the winner, and are flagged "needs review" and un-approved.
43. **Prompt changes.** Add one rule to the system prompt and raise its version number: "If the
    file looks like one of several similar pieces, give the shared name without a number or 'Part';
    numbering is added later." Titles from the pasted list that already carry their own numbering
    ("Part 1", "Part 2") are distinct titles and are left as written.

## 3d. TV shows, miniseries and library folder upkeep (added after the build)

Worked example from the user: the 2003 Battlestar Galactica miniseries DVD. TMDB catalogues it as
its own show, tv/71365 (type Miniseries), not as part of the 2004 series (tv/1972). Its Season 1 holds
S01E01 "Part 1" and S01E02 "Part 2", and its Season 0 holds 12 specials, several of them DVD
extras ("The Lowdown", "Deleted Scenes", "Sketches And Art"…). The DVD has the miniseries as one
long title, which the user split at a chapter with MKVToolNix. The result they wanted:

```
TV Shows\BattleStar Galactica (2003) [tmdbid-71365]\Season 01\Battlestar Galactica (2003) - S01E01 - Night.mkv
TV Shows\BattleStar Galactica (2003) [tmdbid-71365]\Season 01\Battlestar Galactica (2003) - S01E02 - Night 2.mkv
```

User decisions (asked 2026-12-06): the app splits files itself; episode titles come from TMDB but
are made safe; extras that match a TMDB special go to Season 00; "maintain" means filing each new
disc correctly into what is already there (no library-wide audit, no renaming of existing files).

44. **Kind.** `Movie` gains `kind` ("movie" or "tv") and, for TV, `seasons` (number, name,
    episodes with number, name, runtime). The Movie step becomes "Title" with a Movie / TV show
    switch. TMDB `/search/tv`, `/tv/{id}` and `/tv/{id}/season/{n}` fill it. The session records
    which seasons the disc holds (`tv_seasons`, guessed from "S2", "Season 2", "Series 2" in the
    folder or volume label, else 1, editable). A disc that looks like a TV season no longer stops
    Analyze in movie mode; it says to switch to TV show.
45. **Destinations.** Settings gains a TV library folder. Switching kind moves the destination
    between the two roots when it was the other root's default.
46. **Reuse what is in the library (also for movies).** Before naming a folder, look in the
    destination root for a folder with the same `[tmdbid-N]` tag, then for one with the same
    name and year (case-insensitive, after sanitizing). If found, use its exact name, as it is
    (e.g. the user's `BattleStar Galactica (2003) [tmdbid-71365]`). Inside a show, reuse an
    existing `Season 1` folder rather than adding `Season 01`. Nothing that exists is renamed.
47. **Episode names.** `<Show> (<year>) - S01E01 - <Episode title>.mkv` in `Season 01`.
    `<Show> (<year>)` comes from TMDB (or the title override), not from a reused folder name, so a
    folder typo is never copied into file names. A file holding two episodes is `S01E01-E02`.
    Specials are `Season 00` and `S00E05`. A version label adds ` - <Label>` as for movies.
48. **Titles Jellyfin could misread.** Jellyfin joins files whose names carry a part marker
    (`cd`, `dvd`, `part`, `pt`, `disc`, `disk` plus a number or a to d) as pieces of one video. An
    episode title with such a marker is rewritten: the marker is dropped and the numbered-series
    rule of section 3c applies (`The Beginning Part 1`, `Part 2` → `The Beginning`,
    `The Beginning 2`). When nothing is left (`Part 1`), the number is spelled out (`Part One`). The
    row is flagged for review with the reason, so the user can type their own (`Night`, `Night 2`).
49. **Matching episodes.** Episode files are matched by runtime and disc order, not by AI: titles
    in disc order are aligned with the chosen seasons' episodes in order. One file may cover
    several consecutive episodes when its length is close to their sum. Alignment is a small
    dynamic program minimising relative runtime error, with a file allowed to stay unmatched
    (it is then treated as an extra). TMDB runtimes are whole minutes, so the tolerance is 10%.
    Ties go to disc order.
50. **Splitting.** A file matched to several episodes gets a split proposal when it has chapters:
    for each episode boundary, the chapter start nearest the running total of TMDB runtimes. In
    Review the user can accept it, move each boundary to another chapter, or keep the file whole
    (`S01E01-E02`). The split runs `mkvmerge --split chapters:N` (MKVToolNix, found on PATH, in
    `C:\Program Files\MKVToolNix`, or in Settings) as a job on the shared queue, writes the
    pieces into staging, records them as episode rows, and marks the original "Split into …"
    (left in staging for cleanup). Without MKVToolNix the button explains what to install.
51. **Extras of a show.** Extras that match a TMDB Season 0 special (by runtime, or chosen by the
    AI from the candidate list, which now includes the specials) become `Season 00` episodes with
    TMDB's name. Other extras go to the show's own extras folders
    (`<Show>\featurettes\…`), numbered as in section 3c.
52. **Episodes already in the library.** A season folder file with the same `SxxEyy` is "already
    in the library" when the size matches, and otherwise a conflict that asks for a version label
    or an Exclude. Nothing is overwritten.
53. **Artwork.** Show poster, backdrop and logo go in the show folder, written only when missing.

## 3e. TMDB links, descriptions, and AI matching of episodes and the movie itself (added after the build)

54. **TMDB link.** The Title step accepts a pasted TMDB address (`https://www.themoviedb.org/tv/71365-battlestar-galactica`,
    `themoviedb.org/movie/348`, or just `tv/71365`). It sets Movie or TV show from the address and
    loads that exact title, which settles look-alikes such as the 2003 miniseries (tv/71365)
    versus the 2004 series (tv/1972). The header shows the title's TMDB address as a link.
55. **Descriptions.** The movie's or show's overview is shown on the Title step. Each TMDB episode
    keeps its overview and air date; Review shows the episode's overview as the title's tooltip.
56. **Episodes for the AI.** For a TV show the AI's numbered candidate list also holds the chosen
    seasons' episodes, each with its code, name, runtime and overview (cut to about 200
    characters, less for long seasons), marked `[TMDB episode]`. The system prompt (version 3)
    says to pick an episode only when the transcript or frames fit its summary. With AI on, every
    single-episode file goes to the AI, including those runtime and disc order already placed:
    - AI agrees with the order: confidence goes up, the row is approved.
    - AI disagrees with confidence 0.8 or more and the order was ambiguous (equal runtimes): the AI
      wins, flagged for review.
    - Otherwise the order wins and the row is flagged, with the AI's pick in the reason.
    - Files the order left out but the AI places become episodes, flagged when below 0.8.
    Two rows claiming one episode keep the more confident one; the other is flagged and
    un-approved. Files holding several episodes keep the runtime match (decision 50).
57. **The movie itself.** When a disc has two or more feature-length titles (80% of TMDB's runtime,
    or an hour when unknown), or the longest title's runtime disagrees with TMDB, and AI is on,
    the candidate list gains "the movie itself" with TMDB's overview, marked `[the movie]`. Each
    feature-length file goes to the AI; those it picks become main-feature rows, the rest are
    extras (a feature-length documentary, for example). With no pick, the longest title is used
    and flagged.
58. **Several versions.** Two or more main-feature rows are versions (Jellyfin multi-version,
    decision 26). Labels are suggested: a cut name the AI read on screen (Director's Cut,
    Extended, Unrated, Theatrical) wins; otherwise the shortest is "Theatrical Cut" and longer ones
    (by more than 2 minutes) "Extended Cut"; equal lengths with different picture shapes are
    "Widescreen" and "Fullscreen". Version rows are flagged for review. Without AI, other
    feature-length titles are flagged "could be another version of the movie".

## 3f. Mapping window, project card, editable titles and descriptions, AI-chosen folders (added after the build)

59. **Mapping window.** Apply opens a mapping window first; files are only written from there. It
    lists every file Apply would write: source, type, folder (relative to the title folder), file
    name, title, description and state. Folder, file name, title and description are editable.
    Folder and file-name edits are kept on the row as overrides (`target_folder`, `target_name`)
    and survive a new Analyze for rows the user touched; "Reset row" drops them. The title folder
    name is editable at the top. Warnings that do not block: a folder Jellyfin does not know (not a
    season or extras folder), an episode name without its `SxxEyy` code, a part marker in a name
    (decision 48). Conflicts and missing numbers still block, as before.
60. **Titles and descriptions.** The project's title, year and description are edited from the
    project card. Each file's description defaults to TMDB's (episode summary, movie or show
    description). Descriptions are given to the AI, and written into Jellyfin `.nfo` files
    (setting "Write .nfo metadata", on by default): `tvshow.nfo` in a show folder, and
    `<file name>.nfo` beside each movie file and episode, holding title, description, year or air
    date, season and episode, and the TMDB id. An existing `.nfo` is never overwritten. They are
    listed in the mapping window and removed by Undo like any other file written.
61. **Folder from the title.** The title folder is `<Title> (<Year>) [tmdbid-N]` built from the
    (possibly edited) title. A folder already in the library with the same TMDB id is still
    reused (decision 46); the card says so, and the mapping window can change it.
62. **AI-chosen subfolders.** Extras already get their Jellyfin folder from the AI's category. For
    a TV show the AI also says whether an extra belongs to the whole show (`<Show>\featurettes`)
    or to one season (`<Show>\Season 02\featurettes`): the reply gains `season` (a number, or
    null for the whole show). System prompt version 4.
63. **Season guess.** For a TV show with AI on, Analyze first asks the AI (one text-only call,
    cached) which seasons the disc holds, from the disc and folder names, the files' count and
    runtimes, and the show's season list with episode counts and years. The answer replaces the
    name-based guess (decision 44) unless the user chose the seasons; missing episode lists are
    fetched from TMDB. The card shows who chose: from the name, by the AI, or by you.
64. **Project card.** Replaces the poster header: poster, title and year, Movie or TV show, the
    TMDB id (selectable, with Copy and a link to the TMDB page), the description, and for a show
    the number of seasons and episodes, and the season(s) on this disc with their episode counts.
    "Edit…" changes title, year, description and (TV) seasons.
65. **Versions of movies and episodes** (e.g. Widescreen and Fullscreen). A movie version is
    `<folder name> - <Label>`, i.e. `<Title> (<Year>) [tmdbid-N] - <Label>` for a new folder.
    Jellyfin requires every version to start with the folder name character for character, so
    a reused or typed folder name is used as it is. An episode version is
    `<Show> (<Year>) - S01E02 - <Title> - <Label>` in the season folder; Jellyfin groups versions
    by season folder and episode code. The show's TMDB id is not put in episode names: Jellyfin
    would read it as the episode's own id. Two or more files of one movie, or of one episode
    code, each need a label, and labels must differ (Apply is blocked otherwise). The mapping
    window has a Version column with the presets; typing `<automatic name> - <Label>` (or `_`,
    `.`, `[Label]`) as a file name sets the label instead of fixing the name. When the user gives
    two Review rows the same episode code, labels are suggested from aspect ratio and length.
    Jellyfin lists versions alphabetically and plays the first by default (Fullscreen before
    Widescreen).

## 4. Shared models (`models.py`)

Pydantic models, all JSON-serialisable, used by every layer.

| Model | Fields |
|---|---|
| `Candidate` | id, title, runtime_seconds (optional), precision (`s`/`min`), source (`pasted`/`tmdb`), category_hint (optional) |
| `ProbeInfo` | duration, width, height, sar, video_codec, audio_languages, subtitle_count, chapter_count |
| `MediaFile` | path, size, mtime, probe (optional), makemkv_title (optional) |
| `Proposal` | role (`main`/`extra`/`skip`), category, title, confidence, source (`runtime`/`ai`/`tmdb`/`manual`), reason, candidate_id, status (`ok`/`needs_ai`/`needs_review`/`ai_failed`), approved |
| `Movie` | tmdb_id (optional), title, year (optional), runtime_minutes, overview, poster_path, backdrop_path, logo_path, videos |
| `AiResult` | candidate_index, title, category, confidence, reason (the spec's schema) |
| `PlanItem` | source, destination, kind (`main`/`extra`/`artwork`), size, state (`new`/`already_present`/`renamed`/`conflict`) |
| `Session` | schema_version, movie, title/year override, destination root, candidates, files, proposals, review edits, activity history, applied runs |
| `ProjectEntry` | id, staging_folder, destination_root, display_title, year, poster_file, status, last_activity |

`Proposal` also carries `version_label` (optional, main files only), and its `skip` role is shown
in the UI as "Excluded".

`CATEGORIES` is one tuple in `models.py`. The JSON schema sent to the server and the pydantic
`Literal` are both generated from it.

## 5. Cross-cutting pieces

- **`paths.py`**: `app_dir()` returns `%APPDATA%\DiscExtrasNamer` on Windows and
  `~/.config/DiscExtrasNamer` elsewhere; the env var `DEN_HOME` overrides it (tests set it).
  `long_path(p)` adds `\\?\` on Windows (and `\\?\UNC\` for network shares, which a Jellyfin
  library often is) and returns the path unchanged elsewhere.
- **`proc.py`**: `run(args, timeout)` returns stdout, stderr and return code. `stream(args,
  on_line, cancel, idle_timeout)` is for rips and long ffmpeg passes; it kills the process on
  cancel. Both pass `creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)` and never use a
  shell. No other module calls `subprocess`. These two functions form the `Runner` protocol that
  callers accept as an argument, so tests can pass a `FakeRunner` (section 5a).
- **Secrets**: keyring service `DiscExtrasNamer`, entries `ai_api_key` and `tmdb_token`. The log
  filter replaces the current secret values and anything matching `Bearer \S+`. Set the `httpx`
  logger to WARNING.
- **Cancel**: every long function takes a `threading.Event`. Backoff sleeps use `event.wait(n)`.
- **Memory**: files are only ever streamed (4 MiB chunks for copy). Frames are 640 px JPEGs.
  Review thumbnails are loaded lazily and scaled to strip height. Nothing holds a video in RAM.

## 5a. Testing

Testing is part of every phase, not a final step. A phase's code and its tests are written
together, and the phase is not finished until its gate passes.

**Layers.**

| Layer | What it covers | How it runs | Where |
|---|---|---|---|
| Unit | Pure logic: parsing, matching, naming, numbering, plan building, validation, registry, cleanup rules, robot-output parsing | pytest, no network, no real media, no display | Mac and Windows |
| HTTP | `tmdb.py` and `ai.py` against canned responses | pytest with `httpx.MockTransport` and JSON fixtures | Mac and Windows |
| Filesystem | Copy, move, undo, cleanup, session and registry files | pytest on `tmp_path`, with tiny dummy files standing in for videos | Mac and Windows |
| Media | `media.py` on real ffmpeg | pytest marked `media`, on clips generated by `tools/make_test_media.py`; skipped when ffmpeg is absent | Mac and Windows |
| UI smoke | Window builds, pages bind to a `MovieState`, switching movies, dialogs return the right answers | pytest marked `ui`, `QT_QPA_PLATFORM=offscreen`, plain `QApplication` (no extra plugin) | Mac and Windows |
| End to end | A whole movie from staging to library with the fake AI server and TMDB fixtures | pytest marked `e2e`, driving `pipeline.py` and `library.py` without the UI | Mac and Windows |
| Manual | Real discs, real drives, the real router, Windows paths, memory | The checklist in each phase gate | Windows mini PC |

**Mocks and fakes.** Real rips, discs, drives, the router and the Windows PC are not available
during most of the build, so the automated suite runs entirely on test doubles. Build them as
shared, reusable pieces in `tests/fakes/`, not as ad-hoc patches inside individual tests.

| Real thing | Stand-in | Notes |
|---|---|---|
| ffprobe, ffmpeg, makemkvcon | `FakeRunner`: maps a command pattern to canned stdout, stderr, return code, and optional line-by-line output with delays | `proc.py` exposes a `Runner` protocol; `media.py`, `makemkv.py` and `ffmpeg_disc.py` take a runner argument that defaults to the real one. Tests assert on the exact argument list sent |
| Video files | `make_fake_rip(tmp_path, spec)`: creates small or sparse files with chosen names and sizes, plus a matching table of canned ffprobe JSON keyed by file name | Sparse files let a "40 GB rip" exist in a test without using disk. No test needs a playable video |
| Frames and audio clips | The fake runner writes a tiny valid JPEG or WAV (built in code) to the requested output path | Lets the pipeline run end to end with no ffmpeg |
| A disc and its titles | `FakeDiscReader` implementing `DiscReader` from a `DiscInfo` literal; its `read` writes dummy files and emits progress | Scenarios: plain DVD, duplicates, play-all, obfuscated Blu-ray, protected disc, disc swapped mid-way |
| Optical drives | `list_drives` takes an injectable provider; tests supply two fake drives | Covers locking and parallel reads without hardware |
| MakeMKV robot output | Text fixtures in `tests/fixtures/makemkv/` | Hand-written from the documented format and labelled synthetic until real output replaces them |
| AI router | `httpx.MockTransport` handlers for unit tests; `tools/fake_ai_server.py` for end-to-end and manual UI runs | Scripted replies per file, plus the failure switches from Phase 4 |
| TMDB | JSON and image fixtures through `httpx.MockTransport` | Fixtures are trimmed copies of the documented response shape with a tiny placeholder poster |
| Free disk space | `check_plan` takes a `disk_usage` function | Tests the "space is short" block |
| Clock and sleeps | Functions that wait or read time take `now` and `sleep` arguments | Backoff, cache expiry and "size stable for 5 seconds" run instantly |
| Keyring and app data | In-memory backend and `DEN_HOME` in `conftest.py` | Automatic for every test |

Design for this from Phase 1: anything that touches a process, the network, the clock or the disk
outside `tmp_path` receives it as an argument. Do not use `unittest.mock.patch` on module internals
where an injected fake would do; patching is a last resort.

**What mocks cannot prove.** The canned makemkvcon and ffmpeg outputs are written from
documentation and from the spec's stated guesses, so tests against them only show that the code
handles what we *believe* those tools emit. The same holds for the router's handling of
`json_schema` and multiple images. So:

- Every fixture written from documentation rather than captured from the real tool carries a
  `SYNTHETIC` marker in its first line, and `tests/fixtures/README.md` lists them.
- Each phase gate has two parts. The **automated gate** (mocks only) must pass before the next
  phase starts. The **real-world checks** (real file, real disc, real router, Windows PC) are
  recorded in `VERIFICATION.md` as done or outstanding, with the date, and do not block the next
  phase when the real thing is unavailable.
- When a real sample does arrive, save its output as a fixture, replace the synthetic one, and fix
  whatever the tests then show. Parsers must tolerate unknown lines and fields so that a mismatch
  degrades gracefully instead of crashing.
- Phase 9 cannot be called complete while `VERIFICATION.md` has outstanding items; report them to
  the user as the remaining risk.

The `media` layer in the table above is the one exception that uses real tools during the build:
ffmpeg is on the dev machine, and `tools/make_test_media.py` generates synthetic clips. It stays
optional and is skipped where ffmpeg is missing.

**Rules.**

- `pytest` with no arguments runs unit, HTTP and filesystem tests and must finish in under a
  minute. `pytest -m "media or ui or e2e"` runs the rest. Markers are declared in `pyproject.toml`.
- Every gate runs the **whole** suite, not only the new phase's tests. A phase that breaks an
  earlier test is not finished.
- No test touches the network, the real `%APPDATA%`, the real keyring or a real library. A
  `conftest.py` fixture points `DEN_HOME` at `tmp_path` and installs an in-memory keyring backend
  for every test automatically.
- Tests that need Windows behaviour (long paths, reserved names on disk, drive listing) are marked
  `windows` and skipped elsewhere; the logic behind them is still unit-tested on any platform
  through `PureWindowsPath` and injected functions.
- Every bug found during a gate or by the user gets a failing test first, then the fix.
- Tests assert behaviour, not implementation: inputs and resulting files, names, requests made.
  Do not weaken or delete a failing test to get a gate to pass; fix the code or raise it with the
  user.
- The destructive paths have the strictest tests. For `staging.cleanup`, `undo_run` and
  `apply_plan`, each test builds a tree containing a decoy sibling folder and a populated
  destination, and asserts both are byte-for-byte unchanged afterwards.

**Coverage that must exist by the end** (the spec's list plus the plan's additions):

- Spec list: extras-list parsing; runtime matching including ties; filename sanitization;
  destination paths with and without the TMDB id; de-duplication; LLM JSON validation and repair;
  TMDB hint cleaning; MakeMKV `info` parsing; duplicate and play-all detection; undo round trip.
- Section 3: fixed-point runtime matching; minute-precision matching; conflict tie-break; AI cache
  key changing when candidates, movie or model change; apply-twice producing no copies; `.partial`
  cleanup on cancel; TV-season rule (positive and negative cases); the three AI retry layers;
  stale TMDB cache served on failure; secrets absent from logs.
- Section 3a: registry round trip; staging overlap refusal; two movies analysed through one job
  queue; title override recomputing paths; exclude and re-include; version labels (one, two,
  duplicate, hyphen in label); all four cleanup combinations plus Cancel; every cleanup safety
  refusal; undo history dropped on removal.
- Section 3b: drive lock lifecycle; disc-changed check; "still copying" detection; reader
  capability parsing; analysis with and without segment maps; cancel removing only the title in
  progress.
- Section 3c: series numbering, renumbering, applied names staying fixed; consolidation reply
  validation and skip-on-failure; several files claiming one candidate.

**Acceptance tests.** The spec's six acceptance checks are each tied to a test or a manual step:

| Acceptance check | Verified by |
|---|---|
| Runtimes in the pasted list, no AI calls | `e2e` test asserting the fake server received zero requests (Phase 6) |
| AI unreachable, name by hand and apply | `e2e` test with the AI transport raising connection errors (Phase 6), manual UI pass (Phase 7) |
| TMDB unreachable, manual title gives correct paths | Unit test on `build_plan` with a manual `Movie` (Phase 1), manual UI pass (Phase 5) |
| Poster shown is the poster written, Undo removes it | `e2e` test comparing the cached file with `poster.jpg`, then undo (Phase 7) |
| Apply twice never overwrites or duplicates | Filesystem test (Phase 1) and `e2e` test (Phase 7) |
| Peak memory under 1.5 GB on a 40 GB rip | Manual, Windows mini PC, Task Manager peak working set (Phase 9) |

**Reporting.** At each gate, give the user: the pytest summary line, which markers were run and on
which machine, the manual checks done with their results, and anything skipped with the reason.
Never report a gate as passed with failing or unrun tests; say what is outstanding.

## 6. Phases

### Phase 1: config, matching, library (no UI)

Tasks:
- The folder skeleton of section 2, `main.py`, and `tests/test_structure.py`.
- `paths.py`, `proc.py`, `logging_setup.py`, `atomic.py`, `text.py`, `models.py`.
- `config.py`: `Settings` model with the spec's defaults, atomic save, keyring get/set, and the
  prompt file (first line `# version: N`, created from the spec's text on first run).
- `extras_parser.py`: one regex pass per line. Strip bullets and numbering, then find a trailing
  runtime in any of `(1:12:44)`, `(7:05)`, `[12:30]`, `- 2 min`, `12 mins`, `1h 12m`. Lines with no
  runtime are kept. Blank lines and obvious headings (ending in `:` with nothing after) are dropped.
- `matching.py`: `clean_hint`, `match_runtimes` (decisions 1-3), `find_junk`, `find_duplicates`
  (same duration and size), `looks_like_tv_season`, `pick_main_feature`, `resolve_conflicts`.
- `naming.py`: `sanitize_name`, `movie_folder_name`, version and series names.
- `library.py`: `build_plan(movie, rows, settings,
  existing)`, `check_plan` (free space, collisions), `apply_plan` (copy/move with progress and
  cancel), `write_undo_log`, `undo_run`. Test path building with `PureWindowsPath` so it passes on
  macOS.

- `naming.py` also builds multi-version main-feature names (decision 26) and validates labels,
  and numbers series of extras (decisions 39 and 40). Test: three same-titled extras; a series
  split across two categories (numbered separately); renumbering after an exclude; applied names
  staying fixed when a fourth file is added.
- `project.py`: load, save, add (with the overlap checks of decision 19), remove, update summary.
- `staging.py`: `inventory(folder)` (count and size), `is_safe_to_clean(folder, destination)`,
  `cleanup(folder, delete_files, remove_folder)` implementing the table in decision 27.

Tests: every item in the spec's test list that belongs to these modules, plus: version naming with
one, two and duplicate labels; registry round trip and overlap refusal; all four cleanup
combinations; every safety refusal in decision 28; cleanup never touching a path outside the
staging folder (assert on a sibling folder and on the destination).

Gate: `pytest` green. A scripted run of `build_plan` then `apply_plan` twice on a `tmp_path` tree
shows the second run copies nothing, and `undo_run` restores the starting state.

### Phase 2: media

Tasks:
- `check_tools()` for ffmpeg and ffprobe, returning a message with a download hint.
- `probe(path)`: `ffprobe -v error -show_format -show_streams -show_chapters -of json`.
- `extract_frames(path, duration, out_dir, count)`:
  1. Scene pass with `-skip_frame nokey`, `-ss 10 -copyts`, filter
     `select='gt(scene,0.4)',showinfo`, output to null, and a time budget (default 90 s of wall
     clock). Parse `pts_time` from stderr.
  2. Split the timeline into `count` buckets. Take the first scene change in each bucket; use the
     bucket midpoint where a bucket is empty. This gives the even-spacing fallback for free and
     stops the frames clustering at the start.
  3. Grab each frame with a fast seek (`-ss` before `-i`, `-frames:v 1`) and the filter
     `scale=iw*sar:ih,setsar=1,scale=640:-2`, `-q:v 4`.
  Count is 3 under 60 s, otherwise 6.
- `extract_audio_clips(path, duration, out_dir)`: `-map 0:a:0 -ac 1 -ar 16000`, 60 s from 10 s and
  from the midpoint, clamped to what exists. Returns an empty list when there is no audio stream.
- `tools/make_test_media.py`: builds a fake rip folder from `testsrc` and `sine` (one 3-minute
  "feature", four extras with exact known durations, one 5 s junk file, one duplicate).
- `tools/media_check.py <file>`: prints the probe and writes frames and clips to a folder.

Gate: `media_check.py` on a generated file and on one real MKV supplied by the user. Confirm an
anamorphic DVD file gives correctly proportioned frames, and time the scene pass on a long file.

### Phase 3: TMDB

Tasks: `TmdbClient(token, language, region, transport=None)` on a sync `httpx.Client`; a semaphore
of 4; 429 handling with `Retry-After`; cache as `sha256(url with sorted params)` files with a
fetch timestamp (decision 15); `search` with the year-less retry; `details` reduced to `Movie`;
`image(path, size)` returning a cached local file; `extra_candidates(movie)` filtered to the six
video types with a category hint; typed errors `TmdbAuthError` and `TmdbUnavailable`.

Tests: fixtures for search and details through `MockTransport`; second call makes zero requests;
year fallback; 429 honoured; 401 mapped.

Gate: `pytest` green, plus one live search and poster download once the user provides a token.

### Phase 4: AI

Tasks:
- One module-level lock so only one AI request is in flight, whatever the caller.
- `transcribe(wav_path)`: multipart with `file` and `model`.
- `identify(frames, context)`: builds the messages, sends `response_format` as
  `{"type": "json_schema", "json_schema": {"name": "extra_identification", "strict": true,
  "schema": ...}}`, `max_tokens`, `temperature` 0.2, and `chat_template_kwargs` only when the
  setting is on.
- `parse_result(text, candidate_count)`: strip code fences, parse, validate, clamp confidence,
  null an out-of-range index.
- Error classes and mapping: connection errors, 404, and 400s whose body says the model is unknown
  or invalid become `MediaModeError`; 401 and 403 become `AiAuthError`; exhausted retries become
  `AiUnavailable`.
- `test_chat()` and `test_transcription()` for the Settings buttons. The transcription test sends
  one second of silence built with the stdlib `wave` module, so it needs no ffmpeg.
- `tools/fake_ai_server.py` with switches for "not in media mode", "reject response_format",
  "return bad JSON once" and "slow".

Tests: validation and repair cases, every error mapping, the three retry layers (with sleeps
patched out), and that the API key never appears in log output.

Gate: `pytest` green; an end-to-end call against the fake server; against the real router if the
dev machine can reach it.

### Phase 5: UI, steps 1 to 3

Tasks:
- `MovieState` (a `QObject` holding one movie's `Session` and job status, emitting change signals,
  saving with a 500 ms debounce). Changing the movie clears everything derived from it and
  recomputes names and paths. Editing the title (decision 24) only recomputes paths.
- `MainWindow`: sidebar on the left (decision 20), the workspace on the right. The workspace holds
  the step bar, poster header (hidden on step 1) and a stacked widget, and re-binds to whichever
  `MovieState` is selected (decision 21). A step is reachable only when the previous one is valid.
- Add-movie dialog (decision 19). An empty project shows a prompt to add the first movie.
- `workers.py`: one generic `QRunnable` that runs a function with a cancel event and reports
  result, error and progress through signals.
- Source page (file table, probe in the background, folder watching and "still copying" from
  decision 31, TV-season block), Movie page
  (hint prefill, results list with `w92` thumbnails, pre-select rule, manual fallback, runtime
  warning), Extras page (paste box, editable table, TMDB rows appended and visually marked).
- Settings dialog with the three test buttons, and the startup check for ffmpeg.

Gate: add two generated rip folders as two movies and walk each from Source to Extras, switching
between them part-way; confirm neither loses state and both survive a restart. Pull the network
and confirm the manual title path still works. One offscreen smoke test that the window constructs
(`QT_QPA_PLATFORM=offscreen`).

### Phase 6: Analyze and Review

Tasks:
- `pipeline.py`: probe (up to 3 at once), classify (main, junk, duplicates), runtime match, then
  for each "needs AI" file in turn: frames, clips, transcribe, identify, cache. Then conflict
  resolution. Reports per-file status through a callback. On `MediaModeError` it pauses and asks
  the caller, which shows the Retry / Continue without AI dialog; "continue" turns the remaining
  files into manual rows.
- Analyze page: progress bar, per-file status, Cancel.
- Review page: `QAbstractTableModel` plus delegates for the category dropdown, the thumbnail strip
  and the confidence colour. Image viewer with arrow keys. "Approve all green", "Play file"
  (`QDesktopServices.openUrl`), "needs review" filter, per-row Exclude, and for main files the
  version-label editor with its suggestions (decision 26).
- Series consolidation call and the claim handling of decisions 41 and 42, with tests for the
  reply validation and for the skip-on-failure path. Review shows final numbered names and lets
  the user reorder a series.
- `jobs.py` and the sidebar status and progress wiring (decision 22). Activity panel (decision 23).

Gate: start Analyze on two movies at once; the second shows Queued, then runs, while the user
reviews the first. Acceptance check 1 (pasted list with runtimes, zero AI requests; verify with the fake
server's request counter). Acceptance check 2 with the fake server stopped. A run with the fake
server answering, then a second Analyze that makes no requests.

### Phase 7: Apply, artwork, undo, resume

Tasks: Apply page with the destination tree, poster, total size and free space; blocking rules;
progress and cancel; artwork written from the TMDB cache; undo log per run under
`%APPDATA%\DiscExtrasNamer\undo\`; "Undo last run" (removes only files this run wrote and whose
size still matches, restores moved sources, removes folders it created if empty); existing movie
folder shown with its current contents; session resume when a folder is added. Remove-from-project
dialog and the "Clean up staging" button (decisions 27 to 30).

Gate: apply a movie with two labelled versions and extras in three categories, and confirm
Jellyfin's folder layout by eye. Remove movies from the project with each of the four answer
combinations and with Cancel; after each, check the staging folder matches the table in decision
27 and the destination is unchanged. Acceptance checks 3, 4 and 5. Close and reopen mid-review and confirm nothing is lost. Test
Move end to end and check the originals land in `_processed` and come back on undo.

### Phase 8: Disc reading (MakeMKV, then built-in)

The manual route of decision 31 (folder watching, "still copying") is built in Phase 5 with the
Source page, not here.

Tasks:
- `disc.py`: `DiscReader` interface, `DiscInfo` and `DiscTitle` models, drive listing, drive
  locks. On Windows list drives with `GetLogicalDrives`/`GetDriveTypeW` (`DRIVE_CDROM`) and
  `GetVolumeInformationW` through `ctypes`; elsewhere return an empty list. Map each drive letter
  to MakeMKV's `disc:N` index from the `DRV:` lines of `makemkvcon64 -r --cache=1 info disc:9999`.
- Read-disc UI: drive picker, title table with checkboxes, progress and log pane (decision 32).
- `ffmpeg_disc.py` (decision 35), after the MakeMKV reader works: capability check, scan by
  probing titles or playlists, read with `-c copy` and `-progress pipe:1` for the progress bar,
  protected-disc detection.
- Single-instance guard.
- Parser first, from text: `CINFO:code,flags,"value"`, `TINFO:title,code,flags,"value"`,
  `MSG:code,flags,count,"message",...`, `PRGV:current,total,max`. Parse the quoted fields with the
  `csv` module. Log unknown codes at debug level.
- Detection of `makemkvcon64.exe` in the spec's order. Hide disc features when absent.
- The MakeMKV `DiscReader`: `scan` and `read` (through `proc.stream`), per decisions 32 and 38.
- Scan-based analysis: expand segment maps (`1,2,5-7`), duplicates, play-all detection (a title's
  segment list equals the concatenation of two or more other titles' lists), obfuscation flag
  (three or more titles over 60 minutes within 1% of the longest, on a Blu-ray source), and
  matching rip files to titles by output file name.

The dev machine has no MakeMKV, so the first fixture is hand-written from the documented format
and marked synthetic. Replace it with real output as soon as the user supplies some (section 7).

Tests: drive lock taken, refused while held, released on success, failure and cancel; the disc
changed check; analysis with and without segment maps; ffmpeg capability parsing from saved
`-demuxers` and `-protocols` output.

Gate: parser and analysis tests green. On the Windows PC with both external drives: a real scan
lists titles correctly; reading only the ticked titles puts exactly those files in staging; two
movies read from the two drives at the same time; a second read on a busy drive is refused;
cancel leaves no partial file. With the built-in reader: an unprotected disc (a home-made DVD)
reads correctly, and a commercial disc produces the copy-protection message and no output. A
folder ripped by hand with the MakeMKV application is picked up and behaves the same as one read
by the app.

### Phase 9: finish

Run the full suite with every marker on both the Mac and the Windows PC, and confirm every row of
the coverage list and the acceptance table in section 5a is met.
README (install, first-run setup, walkthrough, how to run the tests, the `swap-model media` note), About box with the
TMDB notice, a pass over every user-facing error for a clear cause and next step, and the memory
check: analyze the largest available rip on the Windows PC while watching peak working set.

## 7. Needed from the user

None of these block the build: every phase's automated gate runs on mocks. Each item closes
real-world checks that otherwise stay outstanding in `VERIFICATION.md`.

| Item | Needed by |
|---|---|
| TMDB API Read Access Token | Phase 3 gate |
| Whether the Mac can reach `10.0.0.50:4000`, and the API key | Phase 4 gate |
| One real ripped extra (ideally an anamorphic DVD title) | Phase 2 gate |
| Output of `makemkvcon64 -r --cache=1 info disc:0` for a DVD and a Blu-ray | Phase 8 |
| Time on the Windows mini PC for the MakeMKV and memory checks | Phases 8 and 9 |
| Both external drives attached, one unprotected disc and one commercial disc | Phase 8 gate |
| Which ffmpeg build is on the mini PC (`ffmpeg -version`) | Phase 8 |

## 8. Open questions

Defaults are in place; the build does not wait on these.

1. Should `_processed` live inside the rip folder (the default here) or next to it?
2. Is the Jellyfin library a local drive or a network share? It works either way, but a share
   changes how the free-space and long-path checks should be tested.
3. Is running from source (`python main.py`) enough, or is a packaged `.exe` wanted
   later? Packaging is not in this plan.
4. "Remove individual files" is built as Exclude: the file is left out of the library and stays in
   staging until cleanup. Should there also be a "delete this file from staging now" action?
5. Staging cleanup deletes permanently to free space. Is that right, or should it use the Recycle Bin?

## 9. Risks

| Risk | Handling |
|---|---|
| Scene detection is slow on the mini PC | Keyframes only, time budget, bucket fallback (Phase 2) |
| The built-in reader works on few real discs | Stated limit (decision 35), clear message, MakeMKV and manual routes stay first-class |
| The installed ffmpeg lacks DVD or Blu-ray support | Capability check at startup; the reader is offered only for what works |
| MakeMKV attribute codes differ from the spec's guesses | Tolerant parser, unknown codes logged, real fixture requested |
| The router rejects `json_schema` or multi-image requests | Fallback without `response_format`; the fake server exercises it; confirm against the real router in Phase 4 |
| Windows path behaviour untested on macOS | Path logic is pure and tested with `PureWindowsPath`; file operations re-checked on Windows in Phase 7 |
| Staging cleanup deletes the wrong thing | One module does all deletion, behind explicit Yes answers that default to No, with path safety refusals and tests that assert nothing outside the staging folder changes |
| Bugs in copy/undo touch the library | Never overwrite, `.partial` writes, undo removes only what its log lists and only if the size matches |
