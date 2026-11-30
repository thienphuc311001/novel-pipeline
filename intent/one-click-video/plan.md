# Plan: Một file, một lần bấm, một video

**Project:** novel-pipeline-v2

**Status:** Approved — owner duyệt 2026-11-30

**Spec:** `intent/one-click-video/spec.md` (Approved 2026-11-30) · **Intent:** `intent/one-click-video/intent.md` (Approved 2026-11-30)

## 0. Môi trường làm việc

- [ ] `git fetch`. Tạo branch `feat/one-click-video` từ `origin/main` trong một **worktree tạm**
  `/tmp/claude-1000/-home-thienphuc-Projects-phuc/5a02a694-178d-4e7f-a7a0-3159f0352de9/scratchpad/one-click-video`. Không đụng checkout chính
  `novel-pipeline-v2` (branch `codex/lesson9-eval-ci`, 11 file owner đang sửa dở). Không
  stash/reset/commit chúng.
- [ ] Copy 3 tài liệu `intent/one-click-video/*.md` vào worktree và commit trước, kèm commit đầu tiên.
- [ ] Tạo venv riêng trong worktree **không** dùng `--system-site-packages`, cài
  `requirements.txt`, rồi `npm ci --ignore-scripts` trong `frontend/`. Venv sạch thì cũng
  không thấy PyQt6 của hệ thống.
- [ ] Mọi lệnh test chạy với `NOVEL_PIPELINE_CONFIG_DIR` và `NOVEL_PIPELINE_LIBRARY_DIR` là thư
  mục tạm mới. Không bao giờ trỏ vào `/mnt/Kingston` hay `~/.config` thật.
- [ ] Ghi baseline: `python -m pytest -q`, `npm --prefix frontend run test`,
  `npm --prefix frontend run build` trên `origin/main`. Lỗi có sẵn từ trước được ghi lại
  riêng, không tính là lỗi do thay đổi này.

## 1. Đặt tên và thư viện (spec §2) — test trước

- [ ] Test: tạo `tests/test_library_naming.py` cho `story_slug`, `session_name`, `session_id`
  (mọi ví dụ trong spec §2.2–2.3; rỗng; `Đ`; số; độ rộng `095-120`; id hợp lệ/không hợp lệ).
  Chạy để thấy RED.
- [ ] Code: module mới `pipeline/library.py` chứa `story_slug(title)`,
  `session_name(title, first, last)`, `session_dir(library, title, first, last)`,
  `require_library_dir(settings)` (kiểm tra tồn tại / là thư mục / ghi được; không mkdir),
  và `SESSION_ID_RE`. Chạy để thấy GREEN.
- [ ] `config/settings.py`: thêm `library_dir` (mặc định `/mnt/Kingston/book/Novel`, ghi đè
  bằng env `NOVEL_PIPELINE_LIBRARY_DIR`), `last_thumbnail_image`, `last_cover_image`. Bỏ
  `zip_folder_per_range`. Kèm test load/save, và test bỏ qua key lạ trong config cũ.

## 2. Giọng đọc cố định (spec §6)

- [ ] Test RED: TTS và intro kênh dùng `vi-VN-HoaiMyNeural` kể cả khi config có
  `tts_voice: "vi-VN-NamMinhNeural"`; settings không còn xuất `tts_voice` /
  `channel_intro_voice`; `validate_settings` từ chối hai key này.
- [ ] Code: `config/settings.py` bỏ hai field, chỉ giữ hằng số `TTS_VOICE`;
  `pipeline/media_service.py:83` và `media/channel_intro.py:50-54` dùng hằng số.
- [ ] Cập nhật `tests/test_channel_intro.py`, `tests/test_tts_preprocessing.py` và các test khác
  đang gán `tts_voice`.

## 3. Session lưu trong thư viện (spec §2.4)

- [ ] Test RED (`tests/test_sessions.py` viết lại phần liên quan):
  - Lưu vào `<library>/<slug>/<name>/session.json` với id `slug/NAME`.
  - `list_sessions` duyệt `*/*/session.json` và trả `name`, `status`.
  - id sai mẫu bị từ chối.
  - Snapshot cũ có nhiều nhóm thì báo lỗi rõ ràng.
  - Không có gì được ghi vào `config_dir()/sessions`.
- [ ] Code: `pipeline/sessions.py` (`SessionStore` nhận `library_dir`, `_path` theo id mới,
  `list_sessions` mới, trường `status`); `backend/app.py` đổi route thành
  `/api/sessions/{session_id:path}/open`.

## 4. Đơn vị nội bộ duy nhất và bỏ chia nhóm (spec §3.2, §6)

- [ ] Test RED: `write_single_unit(document, settings, title, confirmation_fingerprint)` tạo
  đúng một đơn vị nội bộ, có thư mục = thư mục session, `slug = session_name`, MP4 tên
  `<session_name>.mp4`. Không cần tham số `size`.
- [ ] Code: trong `media/groups.py` tách phần dùng chung của `write_groups`, thêm
  `write_single_unit`. `size` được tính nội bộ bằng `max(expected_count, len(headings))`. Bỏ
  đường đi `require_artifact_root`/cạnh input cho luồng mới.
- [ ] Bỏ action `group`, `delete_group` (`pipeline/service.py:269-284`, `backend/validation.py:54,59`).
  Bỏ `group_ids` khỏi option của `prepare`/`thumbnail`/`tts`/`video`/`upload`;
  `execute_media` luôn chọn đơn vị duy nhất. `group_id` của `edit_chunk`/`preview`/
  `youtube_*` cũng bị bỏ khỏi option theo cùng cách.
- [ ] `import`: đúng 1 path; bỏ `sort_mode`. Bỏ `web_group_size`, `group_size`, `custom_size`
  khỏi validate UI state (`backend/validation.py:117-126`, `pipeline/sessions.py:101`).
- [ ] Cập nhật/xóa test chia nhóm: viết lại `tests/test_chapter_groups.py` cho đơn vị duy nhất.
  Phần test nhiều nhóm không còn áp dụng thì xóa, và ghi lý do trong commit.
  Sửa `tests/test_headless_media.py`, `tests/test_headless_service.py`,
  `tests/test_web_api.py`, `tests/test_web_business_regressions.py`,
  `tests/test_youtube_title_tags.py`, `tests/test_last_input_folder.py`,
  `tests/web_only_support.py`, `tests/test_web_only_runtime.py` để bỏ `group_ids`/size/sort.

## 5. Job `load` và `make_video` (spec §3, §4, §5)

- [ ] Test RED (`tests/test_make_video.py`, dùng TTS giả và media fixture theo mẫu
  `tests/test_headless_media.py`):
  1. Luồng đầy đủ tạo `XTTT01-10/XTTT01-10.mp4` + `session.json` + `source/`.
  2. `library_dir` không có thì báo lỗi đúng câu chữ và không tạo thư mục.
  3. Chunk lỗi thì `tts_incomplete`, không có MP4. Sau `edit_chunk` và chạy lại thì chỉ
     chunk đó được tạo lại, rồi ra MP4.
  4. Chạy lại phiên đã xong thì bỏ qua (`skipped`), không gọi TTS.
  5. `requires_confirmation` mà thiếu fingerprint thì bị từ chối; có fingerprint đúng thì chạy.
  6. Trùng tên, cùng nội dung thì chạy tiếp; khác nội dung thì báo lỗi, file cũ còn nguyên.
  7. Hủy giữa TTS thì job dừng; chạy lại thì resume.
  8. Ba ảnh được nhớ vào settings.
- [ ] Code: `pipeline/service.py` thêm action `load` (import + normalize + phân tích chương,
  trả `chapters: {first, last, count, expected_count, requires_confirmation, gap_detail,
  fingerprint}` và `suggested_title`) và action `make_video` (thứ tự đúng spec §3; lưu session
  sau mỗi bước; tiến độ theo bước). `backend/validation.py` thêm hai action. CLI
  `pipeline/cli.py run`: 1 path, `--title`, `--thumbnail`, `--cover`, `--qr`; bỏ
  `--group-size`, `--sort`, `--prepare`, `--tts`, `--video`; gọi `make_video`.
- [ ] Test API: `load`, `make_video` hợp lệ/không hợp lệ; `group`, `delete_group`, `import`
  2 path đều trả 422; `GET /api/sessions` đọc thư viện.

## 6. Frontend (spec §1, §5, §6)

- [ ] Đọc `design-system/novel-pipeline/MASTER.md`; dùng lại `StepPage`, `Field`, `ImagePick`,
  `Toggle`, `DoneCard` có sẵn.
- [ ] `lib/types.ts`, `lib/schemas.ts`, `lib/api.ts`: kiểu mới cho kết quả `load`, phiên
  (`id`, `name`, `status`); bỏ `groupSize`, `sort`, các kiểu nhóm không còn dùng.
- [ ] `hooks/use-workspace.ts`: bỏ draft nhóm/size/sort; thêm `thumbnail`, `cover`, `qr`
  điền sẵn từ settings.
- [ ] Màn hình:
  - `screens/input-screen.tsx`: 1 file, nút **Tiếp** chạy `load`.
  - `screens/options-screen.tsx`: tên truyện, xem trước `XTTT01-10` và đường dẫn thư mục,
    3 ảnh, ô xác nhận khi cần, cảnh báo thư viện không có.
  - `screens/run-screen.tsx`: tiến độ, Hủy, kết quả (video + đường dẫn), lỗi TTS (danh sách
    chunk, sửa, **Chạy tiếp**), link YouTube thủ công.
  - Xóa `NormalizeScreen`, `TtsScreen`, `VideoScreen`, `lib/pipeline.ts` (stepper), và
    stepper trong `App.tsx`. `youtube-screen.tsx` bỏ chọn nhóm.
- [ ] `screens/workspace-screens.tsx`: Thiết lập bỏ `tts_voice`, `channel_intro_voice`,
  `zip_folder_per_range`, thêm `library_dir`; danh sách Phiên hiện `name` + trạng thái.
- [ ] `frontend/tests/pipeline.test.ts` viết lại theo luồng 3 màn hình: Tiếp → load; nút Tạo
  video bị khóa khi thiếu ảnh hoặc chưa xác nhận; màn hình lỗi TTS; không còn chip số chương
  hay giọng đọc.

## 7. Tài liệu

- [ ] Cập nhật `README.md`, `USAGE.md`, `INSTALL.md` (luồng mới, `library_dir`, ổ phải được gắn).
  Cập nhật `CLAUDE.md` nếu có lệnh hoặc lưu ý mới (env `NOVEL_PIPELINE_LIBRARY_DIR` cho tests).

## 8. Kiểm tra, review, PR

- [ ] Chạy đủ: `python -m pytest -q`, `npm --prefix frontend run test`,
  `npm --prefix frontend run build` (gồm typecheck). Sửa lỗi cho tới khi xanh, và so với baseline §0.
- [ ] `grep` để chắc không còn `group_size`, `web_group_size`, `tts_voice`, `channel_intro_voice`,
  `sort_mode`, `delete_group`, `groupSize` ngoài tài liệu lịch sử trong `intent/`.
- [ ] Smoke trên trình duyệt với provider giả (`tests/web_smoke_app.py`): đi hết 3 màn hình.
- [ ] Tự review diff (`/code-review`), sửa các vấn đề thật.
- [ ] Commit theo từng phần, push `feat/one-click-video`, mở PR vào `main` có mô tả + cách kiểm
  tra + phần chưa xác minh. **Không merge.**
- [ ] Gỡ worktree tạm (branch vẫn còn), dừng lại cho owner review.

## 9. Chưa xác minh / cần owner

- Edge-TTS thật và render một truyện dài thật không chạy trong plan này. Nếu owner muốn, sau PR
  có thể chạy thử một file ngắn thật vào `/mnt/Kingston/book/Novel` (cần ổ được gắn và có mạng).
- Plan **không** cập nhật venv trong checkout chính của owner (vấn đề PyQt6 hệ thống ở lượt
  trước). Đó là việc riêng.
