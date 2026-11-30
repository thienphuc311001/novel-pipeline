# Novel Pipeline v2

A local novel-processing application with a Qt-free Python core, FastAPI job manager, and React + Vite + shadcn/ui workspace. The former PyQt6 desktop interface has been removed; the browser workspace and the internal `python -m pipeline` CLI are the supported entry points.

## Purpose

Process raw Chinese/Vietnamese web-novel files into clean, reviewable, chunked output suitable for reading and text-to-speech. Intended for translators, editors, and audiobook/TTS producers.

## Features

### Complete Workflow

```
One TXT / ZIP  →  Tiếp  →  title + 3 images  →  Tạo video
  → Chapter Normalize, Detect & Remove Duplicate Chapters
  → Exact TXT / JSON for the whole story
  → Clean and TTS-chunk, thumbnail, resumable audiobook (vi-VN-HoaiMyNeural)
  → Hardware-accelerated MP4: <library>/<story_slug>/<SESSION>/<SESSION>.mp4
  → (optional, manual) YouTube upload
```

### One click, one video

- Three screens: **Chọn file** (one TXT or ZIP) → **Tùy chọn video** (title, thumbnail background, page picture, QR picture) → **Tạo video**. The `make_video` job runs every stage without stopping.
- It pauses only when chapter numbering has gaps or repeats: the options screen shows them and asks for one confirmation tied to the current text.
- A failed TTS chunk never loses finished work. The run screen lists failed chunks; fix the text if needed and press **Chạy tiếp**.
- The narration and channel intro voice is always `vi-VN-HoaiMyNeural`. There is no chapters-per-group choice, no multi-file merge, and no automatic YouTube upload.

### Library sessions

- Each video has its own folder: `<library_dir>/<story_slug>/<SESSION>/`, with `library_dir` defaulting to `/mnt/Kingston/book/Novel`. *Xích Tâm Tuần Thiên*, chapters 1–10 → `xich_tam_tuan_thien/XTTT01-10/XTTT01-10.mp4`.
- The folder holds `session.json`, a copy of the source file in `source/`, the text, audio chunks, thumbnail and video. The session is written when **Tạo video** starts and autosaves afterwards.
- The same title and chapter range reopen and continue that session; different text under the same name is refused instead of overwriting.
- The library drive must be mounted; otherwise **Tạo video** stays disabled with the reason.
- **Phiên** lists every session in the library with its name, status and folder. Reopening restores text, options and screen without starting a job. Google credentials remain in the OS keyring.

### Stage 1: Chapter Normalization

- **JSON artifact unwrapping** - Detects and unwraps structured JSON artifacts
- **Escaped newline restoration** - Converts literal `\n` to real line breaks
- **Multilingual chapter detection** - Vietnamese, English, Chinese (plain numbered `1.`/`12:` is opt-in via `detect_plain_numbered`, OFF by default so in-body enumerated lists don't become phantom chapters)
- **Countdown stamps ignored** - Clock lines such as `【4:59:50】`, `【00:18】` or `【12:09:57 — rương báu】` stay inside the chapter body instead of becoming phantom chapters
- **Chinese numeral conversion** - Supports full range (零一二两...千万亿)
- **Glued header splitting** - Separates headers from narrative when no line break
- **Duplicate chapter detection** - Vietnamese over Chinese, longer over shorter
- **Automatic period enforcement** - Adds periods to prose lines missing punctuation
- **Spacing normalization** - Collapses repeated spaces, fixes punctuation spacing
- **Encoding detection** - UTF-8/16/32 BOM, cp1258 (Vietnamese), cp1252, latin-1

### Stage 2: Detect Chapters

- Detects configured headings losslessly, including Chương, Chuong, Chapter, Hồi, and Quyển.
- Uses the same clock/countdown guard as Stage 1, so stamps such as `【4:59:50】` never count as headings.
- Shows the first/last chapter numbers, count, and numbering gaps/repetitions/resets; never sorts/renumbers.
- The chapter range names the session (`XTTT01-10`); the whole file is one video.
- Saves `final.txt` and `final.json` for the whole story; they exactly reproduce the normalized text.
- Does **not** clean text or create TTS chunks. Title history remains available.

### Stage 3: Thumbnail & Audiobook

- The chosen background becomes `thumbnail.jpg`. The 1280×720 still reuses the video page's neon frame, panel palette, and bold title/chapter typography over an unblurred, full-bleed cover, with the labels in a dark band across the bottom 20%; it keeps the chapter range (for example `Chương 1-10`) while video pages name only their own chapter.
- Cleans only a TTS working copy, then writes separate ordered `tts_chunks.json` plans (layout-aware pages measured against the real page band, with a 700-character soft search estimate).
- Bounded concurrency, full-chunk retries and fingerprinted resume; the voice is fixed to `vi-VN-HoaiMyNeural`.
- An incomplete audiobook retains detailed failures and successful audio, and never reaches the video stage.
- Exact effective text and MP3 hashes live in `audio_chunks/manifest.json`; final merges record their ordered inputs. The merge rebuilds continuous decoded audio timestamps to prevent MP3 padding from shifting page timing.
- Session outputs include `final.txt`, `final.json`, `thumbnail.jpg`, `audio_chunks/`, `audiobook.mp3`, `render_pages/`, `video_timeline.json`, and `<SESSION>.mp4`.
- Failed-chunk editing persists separate overrides.
- Visible step and progress; Cancel preserves completed files.

### Stage 4: Create Video

- **Automatic inputs** - Uses the Stage 3 thumbnail and audiobook without another upload
- **Verified acceleration** - Detects the GPU and performs a real test encode before selecting VA-API, Quick Sync, NVENC, AMF, or VideoToolbox
- **Reliable fallback** - Retries with the next verified encoder and always keeps `libx264` as the CPU fallback
- **Exact text pages** - One 1920×1080 minimal neon-theater page per TTS chunk, with a centered 95% frame over the blurred thumbnail. Only the title, that page's own chapter label (for example `Chương 7`, never the whole range), divider, and exact spoken text appear. Body text renders at a fixed 36px inside a fixed 1150px column; each page fills roughly 90–98% of the measured body band (dense prose packs more characters than dialogue), a page that would need more than the available band is reported with the affected chunk so Step 3 can re-split it, while short chapter headings/tails simply show fewer lines.
- **Two required page pictures** - A 1:1 image (left slot) and a QR scan image (right slot) are chosen on the options screen; both are copied byte-identically into the session folder and the video refuses to render without them. Pages draw each picture resized only (aspect preserved, never cropped/filtered/overprinted/backgrounded) inside a fixed 305×305 square flush in the frame's top corners with corners rounded like the frame. Changing either picture re-renders the pages.
- **Measured VFR timing** - FFprobe reads each MP3 duration; cached pages form a static-duration timeline muxed with the final audiobook. Partial audiobooks are blocked, and a page that cannot fit even after gap compression reports the affected chunk together with its line count and required pixels.
- **YouTube-ready MP4** - Creates H.264 video with live progress, VFR timing validation, and clean cancellation
- **Library folder** - Output always goes to the session folder in `library_dir`, never a temporary folder; a valid current MP4 is skipped on rerun.

### Stage 5: YouTube Upload (manual)

- Never automatic: opened from the finished video, uploads only when you press **Tải lên**.
- Uses the session's MP4 and thumbnail.
- Connects through the system browser; credentials and resumable session URLs live in the OS credential store.
- Reviews editable title, description, tags, category, visibility, made-for-kids, AI content disclosure, playlist, and optional publication time.
- Remembers the tags of successfully uploaded videos by story title. When the same story is selected again, tags load automatically; the uploaded-story picker can reuse tags from another story without changing the video title. Saved tags stay available across work sessions and app restarts.
- Shows transferred bytes, percentage, and speed, with bounded retries and saved-session recovery.
- Stores `youtube_upload.json` in the job folder; another video upload requires explicit action.
- Retries thumbnail and playlist failures independently using the saved video ID.
- A completed upload is not repeated; started uploads use frozen metadata, with a separate post-upload metadata editor.
- Uncertain uploads never automatically create another video.

See [YouTube setup and recovery](USAGE.md#step-5-youtube-upload) before first use.

## Installation

### Requirements

- Python 3.11+
- Node.js 22.12+ and npm (to develop/build the React interface)
- FFmpeg and FFprobe (for joining MP3 chunks and creating/validating video)

### Local web setup

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m backend
```

Open `http://127.0.0.1:8000` for the built application. For development, start both servers in one terminal:

```bash
npm ci
npm link
np run dev
```

Open `http://127.0.0.1:5173`; Vite proxies `/api` to the dedicated dev FastAPI server on port 8765, not the shared port 8000.
The launcher uses `.venv` automatically and stops both servers on Ctrl+C or
when either exits. `npm run dev` is the equivalent without global registration.

### Headless CLI

```bash
python -m pipeline run /path/story.txt --title "My story" --thumbnail bg.jpg --cover cover.png --qr qr.png
python -m pipeline sessions
```

See [installation](INSTALL.md) and [web/CLI usage](USAGE.md#local-web-workspace) for sessions, API calls, cancellation, and output placement.

## Usage

### Quick Start

1. **Chọn file** - One TXT or ZIP, then **Tiếp**
2. **Tùy chọn video** - Story title and three images; confirm chapter gaps only if asked
3. **Tạo video** - Watch progress; the MP4 lands in `<library_dir>/<story_slug>/<SESSION>/`
4. **Đăng YouTube (thủ công)** - Optional, from the finished video

Open **Nhật ký** at any time: the job panel keeps finished results and the
live log for every step, without interrupting a running job.

### Configuration

Settings are stored in `~/.config/novel-pipeline-v2/config.json` (or `XDG_CONFIG_HOME`). Sessions and videos are stored in the library folder (**Thiết lập → Thư viện**, `library_dir`, default `/mnt/Kingston/book/Novel`), or in `NOVEL_PIPELINE_LIBRARY_DIR` when that is set.

## Project Structure

```
novel-pipeline-v2/
├── backend/                    # Loopback FastAPI, jobs, SSE, uploads/downloads
├── frontend/                   # React + Vite + shadcn/ui workspace
├── config/
│   ├── settings.py             # Settings and configuration
│   └── validation.py           # Shared settings edit validation
├── pipeline/
│   ├── service.py              # Shared workspace actions
│   ├── media_service.py        # TTS/video/YouTube orchestration
│   ├── cli.py                  # python -m pipeline
│   ├── sessions.py             # Existing versioned session store
│   ├── document.py             # In-memory pipeline document
│   └── loader.py               # TXT/ZIP input loading
├── chapters/
│   ├── numerals.py             # Chinese numeral conversion
│   ├── patterns.py             # Chapter header patterns
│   ├── detector.py             # Multilingual chapter detection
│   ├── duplicates.py           # Duplicate resolution
│   └── normalizer.py           # Chapter assembly & normalization
├── cleaning/
│   ├── encodings.py            # Encoding detection
│   ├── json_artifacts.py       # JSON unwrapping
│   └── textclean.py            # TTS cleaning rules
├── chunking/
│   ├── splitter.py             # Sentence-aware chunking
│   └── stats.py                # Chunk statistics
├── filtering/
│   ├── ranges.py               # Range parsing & filtering
│   └── repair.py               # Renumber & repair actions
└── tests/                      # Offline pytest/unittest suite
```

## Algorithms

### Chinese Numeral Conversion

Supports full range including 零, 两, 十百千万亿. Rejects malformed forms (一二, 十十) rather than guessing.

### Duplicate Chapter Resolution

Priority order:
1. Vietnamese text over Chinese text
2. Copy with title over copy without title
3. Longer text over shorter text
4. First occurrence on full tie

### Sentence-Aware Chunking

Break preference cascade:
1. Paragraph boundaries (`\n\n`)
2. Sentence endings (`.!?。！？`)
3. Clause boundaries (`,;:，；：`)
4. Word boundaries (spaces)
5. Hard slice (only when unavoidable)

## Technology

- **Python 3.11+** - Modern Python with type hints
- **React + Vite + shadcn/ui** - Local web workspace
- **FastAPI** - Serial job lifecycle, cooperative cancellation and SSE monitoring
- **No database** - In-memory pipeline, existing versioned JSON sessions and job provenance
- **Offline text processing** - Edge-TTS and YouTube require network services when invoked

## License

See BUILD_PROMPT.md for project requirements and design decisions.

## Credits

Unifies and preserves the behavior of three existing novel-processing tools:
- Novel Chapter Auditor & Cleaner
- Text & Novel Data Processor

## TTS text preprocessing

Audiobook preparation now runs **safe clean → deterministic TTS sanitization → sentence-aware chunking → Edge TTS**. Original TXT and the canonical `final.txt`/`final.json` are preserved. The TTS profile keeps quotes, brackets, numbers and symbols instead of applying the older global symbol-to-word map.

Settings → **TTS & UI** exposes preprocessing enablement, URL/email policy, decorative emoji removal and one-sentence-per-line. Advanced JSON supports abbreviation lists and explicit boilerplate/footnote patterns. URL policy defaults to `remove`; email defaults to `keep`. CJK, encoding damage and replacement characters are diagnosed, not guessed or translated. Chinese chapter headers and numerals remain supported as structural input.

Preprocessing runs before chunking, including failed-chunk replacement preparation. Plans include versions/configuration so stale text plans are rebuilt; audio resumes only when chunk text and voice match. Changed plans retain old override files and report that they were not applied. Large inputs and TTS preparation run on workers with cancellation.

See [implementation plan](TTS_PREPROCESSING_PLAN.md) and [validation report](TTS_PREPROCESSING_REPORT.md). Offline benchmark:

```bash
.venv/bin/python scripts/benchmark_tts_preprocessing.py --size-mb 10
```
