# Build prompt: Disc Extras Namer

Build a Windows desktop app in Python 3.12 + PySide6 called "Disc Extras Namer".
It runs on a low-power Windows 11 mini PC: keep RAM use under about 1.5 GB and run no local AI models.
All AI runs on a LAN server through one OpenAI-compatible router.

Work in the phases listed under "Build order". Finish and test each phase before starting the next.
Keep files small and focused, and prefer targeted edits over rewriting whole files.

## Purpose

After ripping a DVD or Blu-ray with MakeMKV, the user points the app at the rip folder (or scans the
disc directly). The app identifies the movie on TMDB, identifies the main feature and each extra,
proposes Jellyfin names and categories, lets the user review, edit and approve each one, then copies
or moves the files into a Jellyfin library together with the movie's poster.

Scope: movies only. If the disc looks like a TV season (many titles of similar 20-60 minute length),
say so and stop; do not guess.

## Dependencies

- ffmpeg and ffprobe on PATH. Check at startup; show a clear error with a download hint if missing.
- MakeMKV (optional). Look for `makemkvcon64.exe` in `C:\Program Files (x86)\MakeMKV\`, then on PATH,
  then at a path set in Settings. If it is missing, hide the disc features and keep everything else working.
- Python packages: PySide6, httpx, pydantic, keyring. Nothing heavy.
- Deliver `requirements.txt` and a `README.md` covering install, first-run setup, and a walkthrough.

## The AI server (read this before writing ai.py)

One base URL serves everything: `http://10.0.0.50:4000/v1` (a LiteLLM router), with a Bearer API key.

| Purpose | Endpoint | Model name |
|---|---|---|
| Vision + reasoning | `POST /chat/completions` | `vision` |
| Speech to text | `POST /audio/transcriptions` | `transcribe` |

- The server only serves these two names while it is in "media mode". If a call fails with a
  connection error, 404 or "model not found", show: "The AI server is not in media mode. On the
  server run: sudo swap-model media" with Retry and "Continue without AI" buttons.
- The vision model handles one request at a time. Use concurrency 1 for all AI calls, a 180 s
  timeout, and up to 2 retries with backoff (5 s, 20 s) on timeouts and 5xx errors.
- Thinking is already disabled for `vision` on the server. Do not rely on `chat_template_kwargs`;
  add a Settings checkbox "Send enable_thinking=false" (off by default) that includes
  `"chat_template_kwargs": {"enable_thinking": false}` in the request body.
- Ask for structured output with `response_format` of type `json_schema` using the schema in the
  "LLM output" section. If the server rejects `response_format`, retry once without it and rely on
  validation.
- Always send `max_tokens` (default 600) and `temperature` 0.2.

## Settings dialog

Persist to `%APPDATA%\DiscExtrasNamer\config.json`. Store the two API keys with `keyring`
(Windows Credential Manager), never in the JSON file or the logs.

- AI base URL (default `http://10.0.0.50:4000/v1`), AI API key
- Vision model name (default `vision`), transcription model name (default `transcribe`)
- TMDB API Read Access Token (v4 bearer token), language (default `en-US`), region (default `US`)
- MakeMKV path (auto-detected), minimum title length for rips (default 30 s)
- Jellyfin Movies library root path
- Copy vs Move (default Copy)
- Runtime match tolerance (default: within 3 s or 2%, whichever is larger)
- Save artwork into the movie folder (default on): poster, and optionally backdrop and logo
- Add the TMDB id to folder and file names (default on)
- "Test connection" buttons for: AI chat, AI transcription, TMDB. Each shows a specific result
  (OK with model name / unauthorized / unreachable / wrong model name).

## TMDB integration (tmdb.py)

Auth: header `Authorization: Bearer <token>`. Base `https://api.themoviedb.org/3`.

- Search: `GET /search/movie?query=<title>&year=<year>&language=<lang>&include_adult=false`.
  If a year was given and nothing matches, retry without the year.
- Details: `GET /movie/{id}?append_to_response=images,videos,release_dates&include_image_language=en,null`.
  Keep: id, title, original_title, release_date (year), runtime (minutes), overview, poster_path,
  backdrop_path, logos, and the `videos` list (name and type).
- Images: `https://image.tmdb.org/t/p/<size><file_path>`. Use `w342` for on-screen posters, `w92`
  for result lists, and `original` when saving artwork to the library.
- Cache every response and every downloaded image under `%APPDATA%\DiscExtrasNamer\cache\tmdb\`
  keyed by URL, with a 30-day lifetime, so repeat sessions make no network calls.
- Be polite: at most 4 requests in flight, honour `Retry-After` on HTTP 429.
- Show this line in the About box, as TMDB requires: "This product uses the TMDB API but is not
  endorsed or certified by TMDB." Include the TMDB logo only if you add the official asset.

How TMDB is used:

1. **Finding the movie.** Pre-fill the search box from the best available hint, in this order:
   the MakeMKV disc name, the rip folder name, the common prefix of the file names. Clean the hint
   first: replace `_` and `.` with spaces, drop tokens such as DISC1, D1, BD, DVD, WS, UHD,
   SPECIAL EDITION, and split CamelCase. Show results as a list with poster thumbnail, title,
   year and a one-line overview. The user picks one, or types a different query. Never auto-accept
   a match without the user clicking it, unless there is exactly one result whose title matches
   the cleaned hint exactly, in which case pre-select it and still show it for confirmation.
2. **Checking the main feature.** Compare the TMDB runtime with the longest file. If they differ
   by more than 5 minutes, show a warning ("TMDB says 117 min, longest title is 142 min; this may
   be an extended cut or the wrong movie") but allow the user to continue.
3. **Extra candidates.** Add the TMDB `videos` names (types Trailer, Teaser, Featurette, Behind the
   Scenes, Clip, Bloopers) to the candidate list as title-only candidates with no runtime, marked
   source "TMDB". They help the AI name things; they are never matched by runtime.
4. **Carrying the poster through.** Once a movie is confirmed, its poster stays visible in a header
   strip on every later screen (with title, year and TMDB id), appears in the destination preview,
   and is saved into the library folder on Apply. If the user changes the movie, everything that
   depended on it (names, paths, artwork) is recomputed.

If TMDB is unreachable or no token is set, fall back to manual title and year fields and continue.

## MakeMKV integration (makemkv.py, optional)

All calls use robot mode (`-r`) and parse the line-based output. Run them in a worker with a cancel
button; never block the UI.

- **Scan disc:** `makemkvcon64 -r --cache=1 info disc:0`. Parse `CINFO:` lines for the disc name and
  volume label, and `TINFO:<title>,<code>,...` lines for each title. The codes of interest are
  believed to be: 2 name, 8 chapter count, 9 duration, 10 size text, 11 size in bytes, 16 source
  file name, 26 segment map, 27 output file name. Verify these against real output while building;
  log any code you do not recognise instead of failing.
- **Rip (optional button):** `makemkvcon64 -r --progress=-same --minlength=<seconds> mkv disc:0 all "<folder>"`.
  Parse `PRGV:` lines for the progress bar and `MSG:` lines for the log pane. Refuse to rip into a
  folder that already contains .mkv files without confirmation.
- **Using the scan with an existing rip:** match ripped files to scanned titles by output file name
  (code 27). Use the scan data to improve analysis:
  - Titles with identical segment maps, or the same duration and byte size, are duplicates:
    propose Skip for all but the first.
  - A title whose segment map is the concatenation of several other titles is a "play all"
    compilation: propose Skip and say why.
  - Several near-identical long titles on a Blu-ray usually means playlist obfuscation: flag them
    and ask the user to pick the main feature rather than guessing.

## Workflow (main window)

A step bar across the top: Source, Movie, Extras list, Analyze, Review, Apply. The poster header
appears from step 2 onward.

1. **Source.** "Open rip folder" lists all video files (.mkv, .m2ts, .vob) in a table with size and,
   once probed, duration. "Scan disc" and "Rip disc" appear when MakeMKV is available. Offer to
   resume if the folder contains a saved session file.
2. **Movie.** TMDB search as described above, or manual title and year.
3. **Extras list.** A large text box, "Paste extras list" (the user copies from DVDCompare or
   Blu-ray.com). Parse lines such as `The Beast Within: Making Alien (1:12:44)`,
   `Deleted scenes (7:05)`, `Trailer - 2 min`, `Featurette [12:30]` and bulleted or numbered
   variants into `{title, runtime_seconds}`. Runtime is optional. Show the parsed list in an
   editable table so the user can fix, add or delete rows. TMDB video names are appended below.
4. **Analyze.** Runs in QThreadPool workers; the UI never blocks; progress bar, per-file status and
   Cancel.
   a. ffprobe each file: duration, resolution, sample aspect ratio, video codec, audio track count
      and languages, subtitle track count, chapter count.
   b. Main feature: the longest file, unless MakeMKV or TMDB runtime data suggests otherwise (see above).
   c. Junk: files under the minimum length, and duplicates, get a Skip proposal with a reason.
   d. Runtime match: if exactly one listed extra is within tolerance, propose it (source "runtime",
      confidence 0.95). Ties and no-match files are marked "needs AI".
   e. For "needs AI" files:
      - Frames: 6 JPEGs. Skip the first 10 s. Select by scene change (`gt(scene,0.4)`), falling back
        to evenly spaced timestamps if fewer than 6 are found. Apply `scale=iw*sar:ih,setsar=1`,
        then scale to 640 px wide, JPEG quality about 4. For files shorter than 60 s take 3 frames.
      - Audio: map `0:a:0`, 16 kHz mono WAV, two 60 s clips (from 10 s and from the midpoint). For
        short files take what exists. Skip audio entirely if there is no audio track. POST each clip
        to `/audio/transcriptions` (multipart; fields `file` and `model`), join the text, and cap it
        at 4,000 characters.
      - Call `/chat/completions` with the system prompt below, the frames as base64 `image_url`
        parts (`data:image/jpeg;base64,...`), and a user message containing: movie title and year,
        this file's runtime, chapter count, audio languages, the transcript, and the numbered
        candidate list with runtimes where known.
      - Validate the reply with pydantic. On invalid JSON or a schema failure, retry once with the
        error message appended. If it still fails, mark the row "AI failed" for manual naming.
   f. Cache each file's AI result keyed by path, size, modified time and prompt version, so
      re-running Analyze costs nothing for unchanged files.
   g. After all files: resolve conflicts. If two files claim the same candidate, keep the one with
      the higher confidence and flag the other "needs review".
5. **Review.** One row per file: thumbnail strip (click to enlarge, arrow keys to step), runtime,
   proposed category (dropdown), proposed title (editable), confidence (coloured: green at 0.8 and
   above, amber 0.5 to 0.8, red below), source (runtime / AI / TMDB / manual), the model's one-line
   reason, and an Approve checkbox. Also a Skip option per row. Rows below 0.8 confidence are not
   pre-approved. Provide "Approve all green", "Play file" (opens the default player) and a filter
   for "needs review". Save the session automatically after every change.
6. **Apply.** Show the exact destination tree first, with the poster, total size and free space on
   the target drive. Block Apply if space is short or two rows resolve to the same path. Then copy
   or move with a progress bar. Verify each copied file by size. Write an undo log (JSON) per run,
   including artwork files written, plus an "Undo last run" action. Never delete source files; a
   Move is a copy, verify, then move of the original to a `_processed` folder beside the rip.

## Jellyfin output layout

With "Add the TMDB id" on (id 348 as the example):

```
<Library>\Alien (1979) [tmdbid-348]\Alien (1979) [tmdbid-348].mkv
<Library>\Alien (1979) [tmdbid-348]\poster.jpg
<Library>\Alien (1979) [tmdbid-348]\backdrop.jpg            (optional)
<Library>\Alien (1979) [tmdbid-348]\logo.png                (optional)
<Library>\Alien (1979) [tmdbid-348]\behind the scenes\The Beast Within - Making Alien.mkv
<Library>\Alien (1979) [tmdbid-348]\trailers\Theatrical Trailer.mkv
```

With it off, drop the ` [tmdbid-348]` suffix.

- Category folders, exact lowercase names: behind the scenes, deleted scenes, interviews, scenes,
  samples, shorts, featurettes, clips, other, extras, trailers.
- Do not put the movie title in extra file names.
- Sanitize for Windows: replace `:` with ` -`; strip `<>"/\|?*`; collapse whitespace; strip trailing
  dots and spaces; avoid reserved names (CON, PRN, AUX, NUL, COM1-9, LPT1-9); cap each name at 150
  characters. Use the `\\?\` long-path prefix for file operations.
- De-duplicate within a folder with ` (2)`, ` (3)`.
- Never overwrite an existing file. If the movie folder already exists, show what is there and add
  only new files.

## LLM system prompt

Store as an editable text file next to the config, with a version number at the top that feeds the
AI cache key.

```
You identify bonus features ripped from a movie disc for a Jellyfin library.

You receive: the movie title and year; a numbered candidate list of the disc's extras, some with
runtimes; one file's runtime, chapter count and audio languages; several still frames from that
file; and a speech transcript that may be empty or inaccurate.

Decide what this one file is.

Evidence, strongest first:
1. An on-screen title card or caption that names the feature.
2. A spoken title or introduction in the transcript.
3. Runtime within a few seconds of a candidate's runtime.
4. What the frames show.

Rules:
- Prefer a candidate from the list. Set candidate_index to its number and use its title, cleaned up.
- If nothing fits, set candidate_index to null and write a short descriptive title from what you
  see and hear, 2 to 6 words, in Title Case. Never invent the name of a real featurette that you
  cannot see or hear.
- Do not include the movie title in the title unless it is part of the feature's own name.
- category must be exactly one of: behind the scenes, deleted scenes, interviews, scenes, samples,
  shorts, featurettes, clips, other, extras, trailers.
- Category guide: a person talking to camera or an interviewer = interviews. Crew, sets, cameras,
  rehearsals, production footage = behind the scenes. Finished film footage that is not in the
  movie, alternate takes, extended scenes = deleted scenes. Trailers, teasers, TV spots = trailers.
  A self-contained short film = shorts. A documentary-style piece mixing interviews and clips =
  featurettes. Galleries, storyboards, menus, logos, test patterns or unclear content = other.
- Studio logos, FBI warnings, menus and black frames are not evidence of the feature's subject.
  If the file is only logos, warnings or a menu, say so in the reason and use category other with
  confidence at most 0.3.
- confidence: 0.9 or more only with a title card or spoken title that matches. About 0.7 for a
  runtime match supported by the frames. 0.5 or less when you are describing rather than identifying.
- reason: at most 20 words, naming the evidence you used.

Respond with JSON only, no other text.
```

## LLM output

Schema for `response_format` and for the pydantic model:

```json
{
  "type": "object",
  "properties": {
    "candidate_index": {"type": ["integer", "null"]},
    "title": {"type": "string", "minLength": 1, "maxLength": 120},
    "category": {"type": "string", "enum": ["behind the scenes", "deleted scenes", "interviews",
      "scenes", "samples", "shorts", "featurettes", "clips", "other", "extras", "trailers"]},
    "confidence": {"type": "number"},
    "reason": {"type": "string", "maxLength": 200}
  },
  "required": ["candidate_index", "title", "category", "confidence", "reason"],
  "additionalProperties": false
}
```

After validation: clamp confidence to 0-1; reject a candidate_index outside the list (treat as
null); strip any Markdown code fences before parsing.

## Quality

- Temp files (frames, audio clips) in a per-run temp directory, cleaned on exit and on cancel.
- Logging to `%APPDATA%\DiscExtrasNamer\logs`, rotating, with API keys and tokens redacted.
- Session file `disc-extras-session.json` in the rip folder: movie choice, parsed extras, AI
  results and review edits, so closing the app loses nothing.
- Every ffmpeg, ffprobe and makemkvcon call goes through one helper that captures stderr, enforces a
  timeout, and hides the console window (`CREATE_NO_WINDOW`).
- pytest unit tests, with no network and no real media, for: extras-list parsing; runtime matching
  including ties; filename sanitization; destination path building with and without the TMDB id;
  de-duplication; LLM JSON validation and repair; TMDB hint cleaning; MakeMKV `info` output parsing
  (from a saved sample); duplicate and play-all detection; undo log round trip.
- Modules: `ui/` (windows, dialogs, models), `media.py` (ffmpeg/ffprobe), `ai.py` (HTTP clients),
  `tmdb.py`, `makemkv.py`, `matching.py`, `library.py` (paths, copy/move, artwork, undo),
  `session.py`, `config.py`.

## Build order

1. `config.py`, `matching.py`, `library.py` with their tests. No UI yet.
2. `media.py` (probe, frames, audio clips) with a small command-line check.
3. `tmdb.py` with caching and tests against saved JSON fixtures.
4. `ai.py`: transcription, vision call, validation, retries, the media-mode error.
5. UI: Source, Movie and Extras list steps.
6. Analyze workers and the Review table.
7. Apply, artwork, undo, session resume.
8. `makemkv.py`: scan first, then rip.
9. README, About box with the TMDB notice, final pass over error messages.

## Acceptance checks

- A folder with one long file and four extras, with a pasted list that includes runtimes, is fully
  proposed with no AI calls.
- With the AI server unreachable, the app still lets the user name everything by hand and apply.
- With TMDB unreachable, manual title and year still produce correct paths.
- The poster shown at the Movie step is the same file written as `poster.jpg`, and Undo removes it.
- Running Apply twice never overwrites or duplicates a file.
- Peak memory stays under 1.5 GB while analyzing a 40 GB rip.
