# Test fixtures

Fixtures written from documentation rather than captured from the real tool or service carry a
`SYNTHETIC` marker (first line for text files, a `"_synthetic"` key for JSON). Replace them with
real captures when available and fix whatever the tests then show.

| Fixture | Origin |
|---|---|
| `tmdb/search_alien.json` | SYNTHETIC: trimmed to the documented `/search/movie` response shape |
| `tmdb/details_348.json` | SYNTHETIC: trimmed to the documented `/movie/{id}` shape with `images`, `videos`, `release_dates` |
| `tmdb/tv_71365*.json`, `tmdb/search_tv_bsg.json` | SYNTHETIC: documented `/tv` shapes, with the real names, numbers and runtimes of the 2003 Battlestar Galactica miniseries read from themoviedb.org |
| `makemkv/info_dvd.txt` | SYNTHETIC: hand-written from the documented robot-mode format and the spec's attribute codes |
| `makemkv/info_bluray.txt` | SYNTHETIC: as above, with segment maps, a play-all title and playlist obfuscation |
| `makemkv/drives.txt` | SYNTHETIC: `DRV:` lines for two drives |
| `ffmpeg/demuxers.txt`, `ffmpeg/protocols.txt` | SYNTHETIC: excerpts in the shape of `ffmpeg -demuxers` / `-protocols` output |
| `system_prompt_v2.txt` | The shipped version 2 system prompt, to test the in-place upgrade of an unedited copy |
| `extras_lists/*.txt` | Typical DVDCompare / Blu-ray.com paste formats |

Fake media (tiny JPEG, WAV, ffprobe JSON) is built in code in `tests/fakes/`.
