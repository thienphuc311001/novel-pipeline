# Usage Guide

## Local web workspace

Build/install using [INSTALL.md](INSTALL.md). For the built application, run
`python -m backend` and open `http://127.0.0.1:8000`. For development, run
`np run dev` and open `http://127.0.0.1:5173`; the launcher starts its own API
on port 8765 and Vite proxies `/api` there.

One story file becomes one MP4 in three screens:

1. **Chọn file** — upload one TXT or ZIP (or give an absolute path under
   *Tùy chọn nâng cao*) and press **Tiếp**. The file is read and normalized.
2. **Tùy chọn video** — enter the story title (the history list remembers
   earlier titles) and choose three images: the thumbnail background, the square
   page picture and the QR picture. The last images used are filled in for you.
   The screen previews the session name and folder, for example
   `/mnt/Kingston/book/Novel/xich_tam_tuan_thien/XTTT01-10/XTTT01-10.mp4`.
   Only when chapter numbering has gaps or repeats does it ask you to tick
   **Tôi đã kiểm tra, vẫn tạo video**; that confirmation is tied to the current
   text and is cleared when the text changes.
3. **Tạo video** — press once. The `make_video` job prepares TTS, renders the
   thumbnail, generates the audiobook and builds the video without stopping.
   The screen shows the four steps, progress and **Hủy**. When it finishes you
   get the MP4 path and a player.

If some TTS chunks fail, every finished chunk is kept. The run screen lists the
failed chunks; edit a chunk's text and press **Lưu đoạn** (this retries only that
chunk), or leave it unchanged for a network error, then press **Chạy tiếp**.
`make_video` redoes only what is missing. **Hủy** and closing the tab behave the
same way: press **Chạy tiếp** later.

The narration voice and the channel intro voice are always
`vi-VN-HoaiMyNeural`; there is no voice setting. The whole file is one unit:
there is no chapters-per-group choice and no multi-file merge.

YouTube upload is never automatic. From the finished video, **Đăng YouTube
(thủ công)** opens the YouTube screen, where **Tải lên** uploads the story's one
video after you review metadata and connect an account. YouTube tags default to
the current story's confirmed-upload history; editing or clearing tags is an
explicit override. Existing resumable uploads keep their frozen metadata until
the separate metadata-edit action is used.

The dashboard displays actual jobs, live progress and logs. One operation owns
the workspace at a time; conflicting mutations return HTTP 409. Stop requests
cancellation and remains in `stopping` until the worker exits. Completed files
and resume state are preserved.

### Library and sessions

Everything a video needs is stored in the library folder, **Thiết lập → Thư
viện** (`library_dir`, default `/mnt/Kingston/book/Novel`):

```text
<library_dir>/<story_slug>/<SESSION>/
    session.json          # the saved session
    source/<file>         # copy of the file you chose
    final.txt, final.json # normalized text of the whole story
    tts_chunks.json, audio_chunks/, thumbnail.jpg, visuals/, job_state.json, …
    <SESSION>.mp4         # for example XTTT01-10.mp4
```

- `story_slug` is the title without accents in snake case:
  *Xích Tâm Tuần Thiên* → `xich_tam_tuan_thien`.
- `SESSION` is the title's initials plus the chapter range found in the file:
  chapters 1–10 → `XTTT01-10`, chapters 95–120 → `XTTT095-120`.
- A session is written to disk only when **Tạo video** starts, because only then
  is the title known. After **Tiếp** the story lives in memory and autosaves into
  that folder from then on.
- Choosing the same title and chapter range again reopens that session and
  continues it. If the text differs from the saved session, `make_video` stops
  with *"Đã có phiên … với nội dung khác"* instead of overwriting audio or video;
  delete or rename that folder yourself to start over.
- The library drive must be mounted. If it is missing or not writable the
  options screen says so and **Tạo video** stays disabled. Nothing is written to
  another place instead.
- **Phiên** lists `<library_dir>/*/*/session.json` with the session name, title,
  status (*Chưa tạo video*, *Đang chạy*, *Thiếu âm thanh*, *Đã có video*) and
  folder. Opening a session restores the text, options and screen without
  starting a job. Sessions in the old `~/.config/novel-pipeline-v2/sessions/`
  folder are no longer listed; their files are left untouched.

Settings stay global (`~/.config/novel-pipeline-v2/config.json`). Files uploaded
through the browser are first stored under `~/.config/novel-pipeline-v2/imports/`;
the copy in `source/` is the one the session uses.
Do not run two servers or CLI jobs simultaneously against the same library.

### CLI

```bash
python -m pipeline run story.txt --title "Xích Tâm Tuần Thiên" \
    --thumbnail bg.jpg --cover cover.png --qr qr.png
python -m pipeline sessions
python -m pipeline action export --session xich_tam_tuan_thien/XTTT01-10 --options '{"format":"json"}'
```

`run` is the same as the three web screens: one file to one MP4 in the library.
If chapter numbering has gaps it stops and prints them; review them and rerun
with `--confirm-gaps`. If TTS chunks fail, rerunning the same command continues
the session. `Ctrl+C` requests cooperative cancellation; output includes the
session ID.

### Local API

- `GET /api/state`, `/api/settings`, `/api/jobs`, `/api/sessions`, `/api/outputs`
- `POST /api/jobs` with `{"action":"load","options":{"path":"/abs/story.txt"}}`, then
  `{"action":"make_video","options":{"title":"…","thumbnail_image":"…","cover_image":"…","qr_image":"…"}}`.
  Add `"confirmation_fingerprint"` (from `state.story.chapters.fingerprint`) when
  `state.story.chapters.requires_confirmation` is true. `edit_chunk`
  `{"order":N,"text":"…"}` saves one failed chunk's text and retries it.
- `GET /api/jobs/{id}` and `/api/jobs/{id}/logs?after=N`
- `POST /api/jobs/{id}/stop`
- `GET /api/events`: SSE `update` events always include jobs and `state_revision`;
  full `state` arrives initially/on reconnect and after a workspace commit.
- State includes `story` (chapter range, gaps, suggested title, library status,
  session name) and `youtube_tags.current`/`history`. Upload metadata may omit
  `tags` to use story defaults; `tags: []` explicitly clears them.
- `PUT /api/settings`: validated settings edits
- `POST /api/inputs` or `/api/assets`: multipart `files`; returns durable paths
- `GET /api/outputs/download?path=...`: downloads only registered generated outputs
- `POST /api/sessions` with `{"ui":{}}` (returns `{"id": null}` before the first
  `make_video`), `/api/sessions/{slug}/{NAME}/open`, `/api/sessions/new`

API documentation is available at `/docs`. This unauthenticated, filesystem-
capable API is deliberately loopback-only. Unexpected Host/Origin values are
rejected; it is not a remotely hosted service.

## Workflow stages

The stage descriptions below cover the processing that `make_video` runs in
order. Some control names date from the removed step-by-step screens; in the web
workspace these stages run by themselves. Translation/dictionary features are
not part of the application.

The stage descriptions below cover the shared processing semantics behind the
web screens and CLI actions; some control names date from the removed PyQt6
desktop and may be labelled differently in the browser. Translation/dictionary
features are not part of the application.

## Stage 1: Input & Normalize

### Loading Files

**Supported formats:**
- Plain text files (`.txt`)
- ZIP archives containing text files
- One file at a time; a ZIP's text files are read in natural name order

**What gets loaded:**
- Text files with UTF-8, UTF-16, UTF-32, cp1258 (Vietnamese), cp1252
- Automatic encoding detection with BOM support

**What gets skipped:**
- Directories
- macOS metadata (`__MACOSX`, `._*`)
- Hidden files (`.something`)
- Non-text files

### Normalizing Chapters

Reading the file (**Tiếp**) also normalizes it:

1. **Detect chapters** in Vietnamese, English, Chinese, or numbered formats:
   - `Chương 12`, `Chương 12: Tiêu đề`
   - `Chapter 5`, `Chapter V: The End`
   - `第12章`, `第九十八章 标题`
   - `12.`, `12:`, `#12`

2. **Unwrap JSON** artifacts automatically

3. **Split glued headers** like `Chương 3: Chạy trốnNàng vội...`
   → Header: `Chương 3: Chạy trốn`
   → Body: `Nàng vội vàng bỏ đi.`

4. **Remove duplicates** (keeps Vietnamese over Chinese, longer over shorter)

5. **Normalize spacing** and enforce sentence endings

**Output:** List of normalized chapters with diagnostics

## Stage 2: Detect Chapters

The normalized text is used directly. Chinese content is preserved as-is; there
is no Chinese residue scan, dictionary review, or translation gate. Chinese
chapter headers and numerals remain supported when recognizing chapter
structure.

After the file is read, the options screen shows the first and last chapter
numbers and the count. Numbering gaps, repeats, and resets are reported but not
changed, and `Quyển` headings count as flat entries, not a volume hierarchy.
The whole file is one unit, so the range only names the session; it never
splits the story. When numbers are missing or repeated the video still covers
every chapter in the file, but `make_video` refuses to start until you confirm
the gaps for the current text.

`make_video` writes exact UTF-8 `final.txt` and `final.json` for the whole story
into the session folder. They are not cleaned or TTS-chunked.

## Stage 3: Thumbnail & Audiobook

The thumbnail background you chose becomes a 1280×720 `thumbnail.jpg` labeled
with the chapter range (for example `Chương 1-10`). The cover stays sharp and
full-bleed (never blurred or dimmed) while the still reuses the video-style neon
frame and title/chapter typography, with the labels in a dark band across the
bottom 20%. The options screen's *Tùy chọn nâng cao* shows the exact first
chapter, with a Copy button, for making that background.

TTS cleans a working copy and creates chapter-safe layout-aware chunks in
`tts_chunks.json`. `final.txt`/`final.json` remain unchanged. Numbered audio and
the resume manifest live in `audio_chunks/`. The narration and channel intro
always use `vi-VN-HoaiMyNeural`.

An incomplete audiobook is never published as partial and never reaches the
video stage. The failed chunks appear on the run screen. Editing affects only
one failed chunk, is non-empty and bounded by the chunk limit, and persists in
`tts_overrides.json`. Unchanged valid audio is reused by **Chạy tiếp**.

## Stage 4: Create Video

The video uses the thumbnail and audiobook from Stage 3. It detects the
installed GPU, drivers, FFmpeg hardware backends, and H.264 encoders, then
performs a real short encode before selecting an encoder. A failed hardware
encoder falls back to another verified option and finally to `libx264`.

The result is one 1920×1080 H.264 MP4, `<SESSION>.mp4`, in the session folder.
Every page names only the chapter it narrates (for example `Chương 7`); the
thumbnail keeps the range. A valid current video is verified and skipped when
`make_video` runs again. The image is preserved without stretching, and
**Hủy** stops only the partial render.

Body text renders at a fixed 36px inside a fixed 1150px column, so chunks grow
until the page reaches roughly 90–98% of its measured body band while the frame
keeps the full 95% of the picture. The square page picture (left slot) and the
QR picture (right slot) are required. Each picture is copied byte-identically
into `<session>/visuals/` with its sha256 recorded in `visuals.json`; pages draw
it resized (aspect preserved, never cropped, filtered, rounded, backgrounded, or
overprinted) inside a fixed 305×305 square flush in the frame's top corners
(corners rounded like the frame), and the QR picture keeps its own pixels with
no white card. Changing either picture invalidates cached pages and the recorded
video. A chunk that would need more than the available band is reported with its
measured height; short chapter headings and chapter tails simply show fewer
lines.

## Stage 5: YouTube Upload (manual)

Nothing is uploaded until you press **Tải lên** on the YouTube screen. It uses
the session's MP4 and thumbnail; it never selects a separate video or renders
another MP4.

Choose the downloaded Google **Desktop app** OAuth client JSON once on the YouTube screen; see [installation setup](INSTALL.md#youtube-desktop-oauth). Press **Kết nối** and authorize in your system browser. **Ngắt kết nối** removes the local saved credentials; it does not remove previously uploaded videos or job records.

Review the default `Novel Title | Chapter range` title, description, comma-separated tags, category, Private/Unlisted/Public visibility, made-for-kids setting, and optional playlist. Scheduled publication requires **Private** and a future publishing time. Enter the time in your local time zone; the API receives UTC. The app validates metadata before starting network upload.

Tick **Có sử dụng AI** to disclose synthetic or AI-altered content to YouTube; untick it to send `false`. It starts unticked and is saved with upload metadata and the session draft. Resuming an upload retains the choice accepted when that upload started. The uploaded-video metadata editor can also change this choice.

`youtube_upload.json` persists video ID/URL, metadata, byte position, and independent video/thumbnail/playlist outcomes. Resumable URLs and OAuth tokens remain in the OS credential store. Uploading again queries an existing session rather than creating a new video; uncertain uploads never automatically create duplicates. **Gửi lại thumbnail** and **Thêm lại playlist** retry those steps using the saved video ID.

## Common Workflows

### One story file to one video

```
1. Chọn file → Tiếp
2. Title, three images (confirm chapter gaps if asked)
3. Tạo video → <library_dir>/<story_slug>/<SESSION>/<SESSION>.mp4
4. Optional: Đăng YouTube (thủ công)
```

### A TTS chunk failed

```
1. Run screen lists the failed chunks
2. Edit a chunk and press Lưu đoạn, or leave it for a network error
3. Chạy tiếp — finished audio is reused
```

## Settings

Settings are auto-saved to:
- Linux/macOS: `~/.config/novel-pipeline-v2/config.json`
- Windows: `%APPDATA%\novel-pipeline-v2\config.json`

**Key settings:**
- Chapter prefix format: `Chương {n}`, `Chapter {n}`, etc.
- TTS chunk planning: layout-aware pages measured against the real page band (96% fill target, 90% normal minimum); the 700-character value is only the initial search estimate
- Encoding chain: Order of encoding attempts
- TTS cleaning rules: What to remove/convert
- Library folder (`library_dir`): where sessions and videos are stored
- Edge-TTS: concurrency, timeout, and retry counts (the voice is fixed to vi-VN-HoaiMyNeural)

## Diagnostics

**Nhật ký** opens the job panel with each job's result and live log:
- Stage completion status
- Warnings (missing chapters, duplicates)
- Errors (encoding issues, parse failures)
- Info (chapters detected, chunks created)

The panel is shared by all screens: logs stay available after a job
finishes, when you close and reopen the panel, or switch steps, and opening it
never blocks or interrupts a running job. **Tự cuộn nhật ký** follows new lines,
and the retained line count follows **Max log lines** in Settings. The same
lines are available from `GET /api/jobs/{id}/logs`.

**Example:**
```
✓ Loaded 3 sources
✓ Detected 50 chapters
⚠ Chương 12 bị trùng 2 bản; đã loại 3500 ký tự
✓ Created 180 chunks
```

## Tips

### Best Practices

1. **One file per video** - Inside a ZIP, use natural naming (ch001, ch002)

2. **Check diagnostics** - Review warnings before exporting

3. **Save often** - Settings auto-save; generated output remains available in the job folder

4. **Test chunks** - Export a small range first to verify formatting

5. **Backup the library** - Each session folder holds its source copy, text, audio, video, and upload record

### Performance

- **Large files:** The app handles 1000+ chapters without issues
- **Chunking:** Near-instant for typical novels (50-200 chapters)

### Troubleshooting

**"No chapters detected"**
- Check if text has chapter headers
- Try custom regex in settings
- Enable auto-insert headers for headerless files

**"Encoding errors"**
- Try different encodings in settings
- Check BOM markers
- Re-save source files as UTF-8

**"Hard split warnings"**
- Increase chunk size limit
- Check for very long sentences
- Review those chunks manually

**"Chinese chapter headers are not recognized"**
- Check the decoded text and encoding
- Verify the header pattern or Chinese numeral is supported by chapter settings
- Check the chapter range and warnings on the options screen

The session folder layout is described in [Library and sessions](#library-and-sessions).
Job folders made by earlier versions beside input files remain untouched; they
are not migrated or deleted.

## Advanced Features

### Custom Chapter Regex

Define your own chapter pattern:
```regex
^(?P<number>\d+)\s*[-–]\s*(?P<title>.*)$
```

**Requirements:**
- Must have `(?P<number>...)` group
- Number can be Arabic or Chinese numerals

### Custom Cleaning Rules

Add replacement patterns in settings:
```json
{
  "pattern": "\\[.*?\\]",
  "replacement": "",
  "regex": true
}
```

## Data Safety

**What's persistent:**
- Settings (`config.json`)
- Sessions, source copies, audio and video in `<library_dir>/<story_slug>/<SESSION>/`

**What's temporary:**
- Loaded text (in-memory only)
- Normalized chapters (until exported)
- Chunks (until exported)

**What's never lost:**
- Source files (never modified)
- Finished TTS chunks, audio and video in the session folder

**No data loss guarantee:**
- Vietnamese text never treated as artifact
- Duplicate removal reports what was discarded
- Text cleaning shows before/after counts
- Hard splits are flagged for review
