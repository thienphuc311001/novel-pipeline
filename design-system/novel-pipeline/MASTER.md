# Novel Pipeline — UI design system

The interface is a local production workspace that turns one story file into one MP4. The main tasks are choosing the file, entering the few options a video needs, watching progress, and recovering failed TTS chunks. Preserve the existing import, normalization, TTS, video, YouTube, and session APIs.

## Layout — three screens, one click

- Flow: **Chọn file** (`#input`) → **Tùy chọn video** (`#options`) → **Tạo video** (`#run`). There is no stepper and no per-stage navigation; the backend `make_video` job runs preparation, thumbnail, audio and video in one go. A slim top bar holds the project name, connection state, Phiên and Thiết lập.
- `#input` takes one TXT or ZIP (upload first, absolute path under “Tùy chọn nâng cao”). **Tiếp** runs `load` and moves to options when it completes.
- `#options` asks only for: story title (with title history), three images (thumbnail, page cover, QR), and — only when chapter numbering has gaps or repeats — a confirmation toggle tied to the chapter fingerprint. It previews the session name (`XTTT01-10`) and the output path. The primary **Tạo video** stays disabled with the first blocking reason shown in the footer note.
- `#run` shows four labelled steps (Chuẩn bị TTS, Thumbnail, Âm thanh, Video) parsed from the job's `N/4` progress prefix, a progress bar and **Hủy**. On success it shows the MP4 player, path and a link to the manual YouTube screen. On TTS failure it lists each failed chunk with an editable textarea (**Lưu đoạn**) and **Chạy tiếp**, which re-runs `make_video` and only redoes what is missing.
- YouTube is never automatic: `#youtube` uploads the story's one video when the operator presses **Tải lên**.
- Each screen is one card: a short title, only the choices it needs, and a footer with **Quay lại** and exactly one primary action. Advanced inputs live in a collapsed **Tùy chọn nâng cao** section.
- Jobs show in a bottom progress bar while running, then a persistent result notification above the screen until explicitly closed (closed job IDs persist in browser storage). Logs remain accessible from the Nhật ký button.
- Autosave runs in the background and never disables controls; user actions wait for an in-flight save.
- Main column max 768px; works down to 375px without horizontal scrolling.

## Visual language

Minimal, calm, light neutral surface with restrained green accents. No decorative charts, gradients, or remote image assets.

Semantic tokens live in `frontend/src/index.css`: background `#f4f7f8`, foreground `#202d34`, primary `#176b4d`, muted text `#5d6e78`, danger `#b42f3a`. Components use semantic tokens, not new palette values. Step cards use 16px radii and a soft shadow; inner controls 8–12px.

Use the system sans-serif font stack for Vietnamese text without a required network font request. Monospace and tabular figures are for stage numbers, progress, and logs. Use the existing Lucide SVG icon family with consistent sizes; decorative icons are hidden from assistive technology.

## Behavior and status

- A video is shown as done only when its MP4 is not reported missing. YouTube state describes the saved video ID, not public publication. Backend validation remains authoritative.
- Show queued, running, and stopping labels accurately. Production controls lock while a job is active.
- There is no group selection, chapters-per-group choice or voice choice anywhere: one file is one unit, and the voice is always vi-VN-HoaiMyNeural.
- File upload is the primary import path. Absolute paths and detailed options use progressive disclosure.
- Keep confirmation dialogs for replacing the loaded file, starting a new session, and disconnecting YouTube.
- Keyboard focus follows route changes. Forms have visible labels; status includes text and never depends on color alone.
- Honor reduced motion. Keep visible focus indicators and avoid animation that changes layout bounds.

## Verification

Build and typecheck the frontend. Run `npm --prefix frontend run test` (naming parity with `pipeline/library.py`, blocking reasons, `make_video` options, draft restoration). Exercise choose file → options → run, gap confirmation, a failed TTS chunk with **Chạy tiếp**, and confirmation cancellation in a real browser. Review all routes at 375, 768, 1024, 1440, and 1920px, including empty, error, and active-job states.
