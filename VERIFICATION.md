# Verification log

Real-world checks from each phase gate (PLAN.md section 5a). Automated gates run on mocks and
must pass before the next phase; the items below need real files, discs, drives, the AI router or
the Windows mini PC. Status: DONE (with date) or OUTSTANDING.

Dev machine: macOS, Python 3.12, ffmpeg 8.1.1 (Homebrew; built without libdvdnav/libbluray).

## Phase 1: config, matching, library

| Check | Status |
|---|---|
| `build_plan` then `apply_plan` twice on a tmp tree copies nothing the second time; `undo_run` restores the start (`tests/core/test_library.py::test_apply_twice_then_undo_restores_start`) | DONE 2026-12-06 (Mac) |
| File operations with real Windows paths, `\\?\` prefix and reserved names on NTFS | OUTSTANDING (Windows PC) |

## Phase 2: media

| Check | Status |
|---|---|
| `tools/media_check.py` on a generated file (frames, clips, probe) | DONE 2026-12-06 (Mac) |
| Anamorphic generated clip (720x480, SAR 32:27) gives 640x360 frames | DONE 2026-12-06 (Mac, `-m media`) |
| `tools/media_check.py` on one real ripped MKV, ideally an anamorphic DVD title | OUTSTANDING (needs a real file) |
| Scene-pass time on a long real file on the mini PC | OUTSTANDING (Windows PC) |

## Phase 3: TMDB

| Check | Status |
|---|---|
| Search, details, cache (second call makes zero requests), year fallback, 429 `Retry-After`, 401 mapping, stale-cache fallback, all through `httpx.MockTransport` | DONE 2026-12-06 (Mac) |
| One live search and poster download with a real token | OUTSTANDING (needs the TMDB API Read Access Token) |
| Replace the SYNTHETIC `tmdb/*.json` fixtures with real captures | OUTSTANDING (needs the token) |

## Phase 4: AI

| Check | Status |
|---|---|
| Retry layers (transport, `response_format` rejection, validation), error mapping, key never in logs, one request in flight, against the fake server | DONE 2026-12-06 (Mac) |
| Router at `10.0.0.50:4000` reachable from the Mac (TCP connect) | DONE 2026-12-06 (Mac) |
| Settings > Test chat and Test transcription against the real router | OUTSTANDING (needs the API key) |
| Real router accepts `json_schema` `response_format` and several images in one message | OUTSTANDING (needs the API key) |

## Phase 5: UI, steps 1 to 3

| Check | Status |
|---|---|
| Two generated rip folders as two movies, walked Source to Extras, switching part-way; state survives a restart (`tests/ui/test_app.py`, offscreen) | DONE 2026-12-06 (Mac) |
| Manual title path with no token or network | DONE 2026-12-06 (Mac, offscreen) |
| Screenshots of Source, Movie, Analyze and Review checked by eye | DONE 2026-12-06 (Mac) |
| Same walk-through on the Windows PC at its display scaling | OUTSTANDING (Windows PC) |

## Phase 6: Analyze and Review

| Check | Status |
|---|---|
| Two Analyze jobs: the second is Queued, then runs (`tests/workflow/test_jobs.py`, UI tests) | DONE 2026-12-06 (Mac) |
| Acceptance check 1: pasted runtimes, zero AI requests (fake server request counter) | DONE 2026-12-06 (Mac) |
| Acceptance check 2: AI server down, files become manual rows | DONE 2026-12-06 (Mac) |
| Second Analyze makes no requests (AI cache) | DONE 2026-12-06 (Mac) |
| Identification quality on real extras with the real router | OUTSTANDING (needs real rips and the API key) |

## Phase 7: Apply, artwork, undo, resume

| Check | Status |
|---|---|
| Apply two versions plus extras in three categories, Undo, Move to `_processed` and back, on tmp trees | DONE 2026-12-06 (Mac) |
| Remove-from-project with all four answer combinations and Cancel; destination unchanged | DONE 2026-12-06 (Mac, `tests/ui/test_apply_remove.py`, `tests/core/test_staging.py`) |
| Jellyfin picks up the folder layout, versions and extras categories | OUTSTANDING (needs the Jellyfin server) |
| Apply to the real library location (local drive or network share; open question 2) | OUTSTANDING (Windows PC) |

## Phase 8: Disc reading

| Check | Status |
|---|---|
| MakeMKV robot parser, drive list, scan/read through a fake runner, cancel removes only the title in progress | DONE 2026-12-06 (Mac, SYNTHETIC fixtures) |
| Built-in reader: capability parsing, DVD title probing, Blu-ray playlists, `-c copy` read, protected-disc message, never overwrites | DONE 2026-12-06 (Mac, fake runner) |
| Drive lock lifecycle, disc-changed check, two movies on two drives, busy drive greyed out (`tests/ui/test_read_disc.py`) | DONE 2026-12-06 (Mac, fake drives) |
| Replace `makemkv/*.txt` fixtures with real `makemkvcon64 -r --cache=1 info disc:0` output for a DVD and a Blu-ray | OUTSTANDING (Windows PC with MakeMKV) |
| Real scan lists titles; reading only ticked titles puts exactly those in staging | OUTSTANDING (Windows PC, drives) |
| Two movies read from the two external drives at once; a second read on a busy drive is refused; cancel leaves no partial file | OUTSTANDING (Windows PC, both drives) |
| Built-in reader on an unprotected (home-made) DVD reads correctly | OUTSTANDING (needs an ffmpeg build with libdvdnav; the Mac's has none) |
| Built-in reader on a commercial disc shows the copy-protection message and leaves no output | OUTSTANDING (Windows PC) |
| `ffmpeg -version` / `-demuxers` / `-protocols` on the mini PC: which disc readers it offers | OUTSTANDING (Windows PC) |
| Windows drive listing (`GetLogicalDrives`, `GetVolumeInformationW`) finds both slim drives | OUTSTANDING (Windows PC) |

## Phase 9: finish

| Check | Status |
|---|---|
| Full suite: `pytest` (292) and `pytest -m "media or ui or e2e"` (31), all passing (after section 3d) | DONE 2026-12-06 (Mac) |
| Full suite on the Windows PC | OUTSTANDING (Windows PC) |
| Memory: analyze the largest available rip while watching peak working set | OUTSTANDING (Windows PC, real rip) |

## Section 3d: TV shows, miniseries, folder reuse (added 2026-12-06)

| Check | Status |
|---|---|
| BSG miniseries on fakes: one 185-min title matched to S01E01-E02, split proposed at the right chapter, split pieces named, Apply plan reuses `BattleStar Galactica (2003) [tmdbid-71365]` and gives the user's exact paths (`tests/workflow/test_tv.py`, `tests/ui/test_tv.py`) | DONE 2026-12-06 (Mac) |
| TMDB `/search/tv`, `/tv/{id}`, `/tv/{id}/season/{n}` parsing (SYNTHETIC fixtures with tv/71365's real names and runtimes) | DONE 2026-12-06 (Mac) |
| Live TMDB TV search and season fetch with a real token | OUTSTANDING (needs the token) |
| Real `mkvmerge --split chapters:N` on a real MKV: pieces named `-001`, `-002`, exit codes, `#GUI#progress` lines | OUTSTANDING (needs MKVToolNix and a real rip; the Mac has no mkvmerge) |
| Jellyfin scans the result: episodes in `Season 01`, specials in `Season 00`, no two episodes joined, the reused `[tmdbid-71365]` folder identified | OUTSTANDING (needs the Jellyfin server) |
| Episode alignment on a real multi-episode season disc | OUTSTANDING (needs a real season disc) |

## Section 3e: TMDB links, descriptions, AI matching of episodes and the movie (added 2026-12-06)

| Check | Status |
|---|---|
| TMDB address parsing, episode overviews and air dates, header link, Title-step description, Review tooltips | DONE 2026-12-06 (Mac, fakes) |
| AI places disc-2 episodes by plot summary where runtimes are all equal; agreement approves; AI failure keeps disc order (`tests/workflow/test_reference.py`, fake AI) | DONE 2026-12-06 (Mac) |
| AI tells the theatrical cut, a director's cut and a feature-length documentary apart; labels suggested (fake AI) | DONE 2026-12-06 (Mac) |
| Unedited v2 system prompt upgraded in place to v3; edited prompts kept | DONE 2026-12-06 (Mac) |
| The real `vision` model picks the right episode from summaries plus transcript on a real season disc | OUTSTANDING (needs the API key and a real season disc) |
| The real model reads cut names ("Director's Cut") from title cards on a real two-version disc | OUTSTANDING (needs a real disc) |
| Request size with a 20+ episode season's summaries stays within the router's context limit | OUTSTANDING (needs the router) |

## Section 3f: mapping window, project card, editable titles and descriptions, AI-chosen folders (added 2026-12-06)

| Check | Status |
|---|---|
| Mapping window: folder, name, title and description edits, Season/extras folders set season and type, warnings, Reset row, title folder, Cancel leaves the session untouched, only changed fields merged back (`tests/workflow/test_mapping.py`, `tests/ui/test_mapping.py`) | DONE 2026-12-06 (Mac, fakes) |
| Writing from the mapping window: typed folder and name used, `.nfo` holds the edited title and description (`tests/ui/test_mapping.py`) | DONE 2026-12-06 (Mac) |
| `.nfo` files: movie, tvshow, episode; never over an existing one; never moved to `_processed`; removed by Undo; setting off writes none (`tests/core/test_nfo.py`, `tests/core/test_library.py`) | DONE 2026-12-06 (Mac) |
| Season-level extras under `Season NN/<category>` for TV only; the AI's `season` ignored for movies (fake AI) | DONE 2026-12-06 (Mac) |
| AI season guess: used and cached, missing episode lists fetched, a choice the user made never replaced, bad answers ignored (`tests/workflow/test_seasons.py`, fake AI) | DONE 2026-12-06 (Mac) |
| Project card: TMDB id and Copy, link, description, season and episode counts, who chose the season, reused folder; Edit dialog (`tests/ui/test_mapping.py`) | DONE 2026-12-06 (Mac) |
| Unedited v3 system prompt upgraded in place to v4 | DONE 2026-12-06 (Mac) |
| Jellyfin reads the `.nfo` files: edited titles and descriptions shown, the movie and show still matched by the TMDB id, season extras shown under their season | OUTSTANDING (needs the Jellyfin server) |
| The real `vision` model fills `season` sensibly for season featurettes, and the season guess is right on real disc names | OUTSTANDING (needs the API key and real discs) |
| The mapping window on Windows 11 at 125–150 % scaling: column widths, cell editing, the ✎ mark | OUTSTANDING (needs the Windows PC) |
| Versions: `Title (Year) [tmdbid-N] - Label` for movies, `… - S01E01 - Title - Label` for episodes, a label required for each copy, the Version column and typed names in the mapping window, suggested labels for two copies of one episode (`tests/workflow/test_transfer.py`, `test_mapping.py`, `test_tv.py`, `tests/ui/test_mapping.py`) | DONE 2026-12-06 (Mac) |
| Jellyfin groups the movie and episode versions into one item with a version picker | OUTSTANDING (needs the Jellyfin server) |
