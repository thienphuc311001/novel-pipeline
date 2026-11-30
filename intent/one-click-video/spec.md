# Spec: Một file, một lần bấm, một video

**Project:** novel-pipeline-v2

**Status:** Approved — owner duyệt 2026-11-30

**Intent:** `intent/one-click-video/intent.md` (Approved 2026-11-30)

**Evidence:** Đọc tĩnh `origin/main` @ `f861570`. Dòng code dưới đây phải kiểm tra lại khi lập plan.

## 1. Luồng người dùng

Ba màn hình, không còn stepper 5 bước:

| # | Màn hình | Owner làm gì | App làm gì |
| --- | --- | --- | --- |
| 1 | **Chọn bản thảo** | Chọn **một** file TXT hoặc ZIP (kéo thả, hoặc nhập đường dẫn trong "Nâng cao"), rồi bấm **Tiếp** | Chạy job `load`: nhập file, chuẩn hóa, nhận diện chương |
| 2 | **Tùy chọn** | Kiểm tra/sửa tên truyện, chọn ảnh thumbnail, ảnh bìa, ảnh QR, rồi bấm **Tạo video** | Hiện ngay tên session (`XTTT01-10`), số chương và thư mục sẽ lưu. Nếu nhận diện chương không chắc chắn thì hiện ô xác nhận bắt buộc (§4) |
| 3 | **Đang tạo video / Kết quả** | Chờ; có thể **Hủy** | Chạy job `make_video` (§3). Xong thì hiện video để xem/tải và đường dẫn thư mục. Có lỗi thì hiện lỗi và nút **Chạy tiếp** |

- Khi chạy xong, màn hình 3 có link phụ "Upload YouTube (thủ công)" dẫn tới màn hình YouTube hiện có.
- Header giữ nguyên **Phiên** và **Thiết lập**. Mở một phiên sẽ đưa tới màn hình 3 nếu phiên
  đã bắt đầu tạo, ngược lại tới màn hình 2.
- Bỏ các màn hình *Chuẩn hóa & chia nhóm*, *Âm thanh*, *Video* (`frontend/src/screens/text-screens.tsx`
  `NormalizeScreen`, `frontend/src/screens/media-screens.tsx`). Phần sửa chunk TTS lỗi được
  chuyển vào màn hình 3 (§5).

## 2. Đặt tên và nơi lưu

### 2.1 Thư mục thư viện

- Thêm setting `library_dir`, mặc định `/mnt/Kingston/book/Novel`, sửa được trong Thiết lập.
  Có thể ghi đè bằng biến môi trường `NOVEL_PIPELINE_LIBRARY_DIR`, chủ yếu dành cho tests.
- `library_dir` phải đã tồn tại, là thư mục và ghi được. App **không tự tạo** `library_dir`, mà
  chỉ tạo thư mục con bên trong. Nếu không đạt thì `make_video` dừng trước khi ghi bất kỳ file
  nào, với lỗi: *"Không tìm thấy thư mục thư viện `<path>`. Ổ đĩa đã được gắn chưa?"*. Màn hình
  2 cũng hiện cảnh báo này ngay khi mở.
- Thay quy tắc "đầu ra nằm cạnh input" (`media/artifacts.py:57`, `config/settings.py:316`) bằng
  thư mục session ở §2.4.

### 2.2 Tên thư mục truyện (`story_slug`)

Tên truyện → bỏ dấu (Unicode NFD, bỏ dấu kết hợp; `đ/Đ` → `d`) → chữ thường → mọi chuỗi ký tự
không phải `[a-z0-9]` thành một `_` → bỏ `_` ở hai đầu. Nếu kết quả rỗng thì dùng `truyen`.

| Tên truyện | `story_slug` |
| --- | --- |
| Xích Tâm Tuần Thiên | `xich_tam_tuan_thien` |
| Đấu Phá Thương Khung | `dau_pha_thuong_khung` |
| Võ Luyện Đỉnh Phong 2 | `vo_luyen_dinh_phong_2` |

### 2.3 Tên session (`session_name`)

`session_name = viết_tắt + khoảng_chương`

- **Viết tắt:** tách tên đã bỏ dấu thành các từ (chuỗi chữ hoặc chuỗi số liền nhau). Từ là
  chữ thì lấy chữ cái đầu viết hoa; từ là số thì giữ nguyên cả số. Ví dụ: "Xích Tâm Tuần Thiên"
  → `XTTT`, "Võ Luyện Đỉnh Phong 2" → `VLDP2`. Nếu rỗng thì dùng `TRUYEN`.
- **Khoảng chương:** lấy số của tiêu đề chương đầu và chương cuối do `scan_headings` nhận diện
  (`media/groups.py:168`). Độ rộng `w = max(2, số chữ số của số cuối)`, hai đầu đều thêm số 0
  ở đầu cho đủ `w`. Ví dụ: `01-10`, `095-120`, `101-150`.
- Nếu không nhận diện được tiêu đề chương nào thì giữ nguyên hành vi hiện tại: job `load` báo
  lỗi "No chapter headings detected" và không tạo session.
  (Trường hợp "tiêu đề không có số" trong intent thực tế không xảy ra, vì heading luôn có
  `number`. Nếu có heading thì luôn có khoảng chương.)
- Ví dụ: Xích Tâm Tuần Thiên, chương 1–10 → `XTTT01-10`.

### 2.4 Cấu trúc thư mục

```
<library_dir>/<story_slug>/<session_name>/
├── session.json            # snapshot phiên (thay cho ~/.config/.../sessions/<uuid>.json)
├── source/<tên file gốc>   # bản sao file owner đã chọn
├── final.txt, final.json   # văn bản đã chuẩn hóa của cả truyện
├── audio_chunks/…          # như hiện tại
├── thumbnail.jpg, visuals.json, job_state.json, …
└── <session_name>.mp4      # ví dụ XTTT01-10.mp4
```

- **Session id** = `<story_slug>/<session_name>`, ví dụ `xich_tam_tuan_thien/XTTT01-10`. Id phải
  khớp `^[a-z0-9_]{1,80}/[A-Z0-9]{1,40}[0-9]+-[0-9]+$`; id không khớp bị từ chối như hiện tại
  (`pipeline/sessions.py:75`).
- `GET /api/sessions` duyệt `<library_dir>/*/*/session.json` và trả về `id`, `title`,
  `name`, `updated_at`, `status` (`ready` / `running` / `tts_incomplete` / `video_done`).
  Không còn đọc `~/.config/novel-pipeline-v2/sessions/`.
- Phiên chỉ được ghi xuống đĩa khi `make_video` bắt đầu, vì lúc đó mới biết tên truyện. Sau
  `load`, phiên chỉ nằm trong bộ nhớ.
- **Trùng tên:** nếu `session.json` đã tồn tại ở đúng thư mục đó thì `make_video` mở lại phiên
  này và chạy tiếp (§3, resume) thay vì tạo mới. Nếu văn bản đã chuẩn hóa khác với phiên cũ
  (khác `source_sha256`) thì `make_video` dừng với lỗi *"Đã có phiên XTTT01-10 với nội dung
  khác"*, để không ghi đè audio/video cũ. Muốn tạo lại thì owner tự xóa thư mục đó.
- File tải lên qua trình duyệt vẫn được đặt tạm trong `~/.config/novel-pipeline-v2/imports/`
  như hiện tại. Bản dùng chính thức là bản sao trong `source/`.

## 3. Job `make_video`

Là một job duy nhất trong `JobManager` hiện có (`backend/jobs.py`), nên vẫn có tiến độ, log,
SSE và hủy như các job khác.

**Input:** `title` (bắt buộc, không rỗng), `thumbnail_image`, `cover_image`, `qr_image`
(đường dẫn file ảnh, cả ba đều bắt buộc vì video cần cả ba:
`pipeline/media_service.py:337,557-559`, `pipeline/document.py:794-797`), và
`confirmation_fingerprint` (chỉ bắt buộc ở §4).

**Các bước, theo thứ tự.** Mỗi bước có thể resume, và bước nào đã xong với input hiện tại thì
được bỏ qua:

1. Kiểm tra `library_dir` (§2.1), tính `story_slug` và `session_name`, xử lý trùng tên (§2.4).
2. Tạo **một đơn vị nội bộ duy nhất** chứa toàn bộ chương, bằng `write_groups` với
   `size = số chương mong đợi` và thư mục = thư mục session. "Nhóm" vẫn tồn tại bên trong
   code, nhưng không bao giờ có quá một.
3. Lưu `session.json`.
4. Chuẩn bị TTS (`prepare`).
5. Tạo thumbnail từ `thumbnail_image` (`thumbnail`).
6. TTS và ghép audio (`tts`). Nếu còn chunk lỗi thì job kết thúc với `status: "tts_incomplete"`,
   kèm danh sách chunk lỗi, và **không** dựng video (§5).
7. Dựng video (`video`) với `cover_image`, `qr_image`, ra file `<session_name>.mp4`.
8. Lưu `session.json`, trả về `{status: "completed", video_path}`.

- Tiến độ hiện tên bước và số chunk TTS (`Âm thanh 37/120`), dùng `progress` hiện có.
- Sau mỗi bước 4–7, session được lưu, nên đóng app giữa chừng rồi mở lại phiên thì
  **Chạy tiếp** sẽ bỏ qua phần đã xong.
- Ba đường dẫn ảnh cuối cùng đã dùng được nhớ vào settings (`last_thumbnail_image`,
  `last_cover_image`, và `qr_image_path` đã có), để lần sau màn hình 2 điền sẵn.

## 4. Nhận diện chương không chắc chắn (Decision 2)

- Job `load` trả về kết quả phân tích chương: `first`, `last`, `count`, `expected_count`,
  `requires_confirmation` (= `requires_numeric_boundaries`, `media/groups.py:174`), mô tả
  chỗ hổng, và `numeric_identity_fingerprint`.
- Nếu `requires_confirmation` thì màn hình 2 hiện mô tả các chương bị thiếu, kèm một ô
  *"Tôi đã kiểm tra, chia theo số chương"*. Nút **Tạo video** bị khóa cho tới khi ô này được
  tích. `make_video` từ chối chạy nếu thiếu `confirmation_fingerprint` hợp lệ, giống ràng
  buộc hiện tại ở `media/groups.py:270`.
- Mọi trường hợp khác đều không hỏi gì thêm.

## 5. Lỗi TTS (Decision 3)

- Màn hình 3 liệt kê các chunk lỗi (số thứ tự, lỗi, văn bản), cho sửa văn bản chunk
  (action `edit_chunk` hiện có), và có nút **Chạy tiếp**. Nút này chạy lại `make_video`: chỉ
  tạo lại chunk lỗi/chưa xong, rồi ghép audio và dựng video.
- Lỗi ở bước dựng video cũng hiện lỗi và nút **Chạy tiếp**, giữ nguyên audio đã có.
- Bỏ "Ghép âm thanh thiếu chunk" (`merge_partial`) khỏi UI, vì audio không đầy đủ thì không
  dựng được video (`pipeline/media_service.py:335`).

## 6. Bỏ chia nhóm, nhiều file, giọng đọc

| Mục | UI | API / backend | CLI |
| --- | --- | --- | --- |
| Chọn nhiều file, thứ tự ghép | Bỏ multi-select, danh sách file, chip "Thứ tự ghép" | `import`/`load` chỉ nhận đúng 1 path (một file TXT/ZIP); `sort_mode` bị bỏ | `run` nhận đúng 1 path; bỏ `--sort` |
| Chia nhóm | Bỏ chip số chương, xem trước nhóm, danh sách nhóm, xóa nhóm, chọn nhóm | Bỏ action `group`, `delete_group` khỏi API; bỏ `group_ids` khỏi option các action media (luôn là đơn vị duy nhất); bỏ `web_group_size` khỏi UI state | Bỏ `--group-size`; `run` dùng `make_video` |
| Giọng đọc | Bỏ `tts_voice`, `channel_intro_voice` khỏi Thiết lập | Hằng số `TTS_VOICE = "vi-VN-HoaiMyNeural"` cho cả truyện và intro; giá trị trong `config.json` cũ bị bỏ qua khi đọc, và không ghi lại nữa | Không có option giọng |
| Màn hình Thiết lập | Thêm `library_dir`; bỏ `zip_folder_per_range` (theo nhóm) | — | — |

- Phiên/snapshot cũ có nhiều nhóm không được hỗ trợ: mở thì báo lỗi rõ ràng. Thư mục
  `sessions/` hiện tại trống (đã kiểm tra 2026-11-30).
- Các action `prepare`, `thumbnail`, `tts`, `video`, `edit_chunk`, `preview` và YouTube vẫn còn
  trong API (YouTube vẫn dùng), nhưng luôn chạy trên đơn vị duy nhất.

## 7. Tiêu chí chấp nhận

1. Chọn một file TXT có chương 1–10 của "Xích Tâm Tuần Thiên", chọn 3 ảnh, bấm **Tạo video**.
   Không cần bấm thêm gì, kết quả là
   `<library_dir>/xich_tam_tuan_thien/XTTT01-10/XTTT01-10.mp4` và `session.json` trong cùng thư
   mục. Không có file mới nào trong `~/.config/novel-pipeline-v2/sessions/`.
2. UI, API và CLI không còn chỗ nào chọn số chương mỗi nhóm, giọng đọc hay nhiều file. Gửi
   `group`/`delete_group`, hoặc `import` với 2 path, đều bị API từ chối (422).
3. TTS chỉ gọi giọng `vi-VN-HoaiMyNeural`, kể cả khi `config.json` cũ có giọng khác.
4. `library_dir` không tồn tại thì `make_video` lỗi với thông báo §2.1, và không có thư mục
   nào được tạo.
5. Một chunk TTS lỗi thì job dừng với `tts_incomplete` và không có MP4. Sửa chunk, bấm
   **Chạy tiếp**, thì chỉ chunk đó được tạo lại và video được dựng.
6. Chạy `make_video` lại cho một phiên đã xong thì không tạo lại audio/video (skipped).
7. Chương bị hổng số thì **Tạo video** bị khóa cho tới khi tích xác nhận.
8. Hàm đặt tên đúng với các ví dụ trong §2.2–2.3.
9. Bộ test Python, test frontend và build đều xanh. Test web-only/Qt-free hiện có vẫn xanh.

## 8. Kiểm thử

- **Unit:** `story_slug`, `session_name` (gồm dấu, `Đ`, số, rỗng, độ rộng số), kiểm tra
  `library_dir`, id session hợp lệ/không hợp lệ.
- **Service/headless:** `make_video` với TTS giả và media fixture (như `tests/test_headless_media.py`
  đang làm): chạy hết luồng, resume, `tts_incomplete`, xác nhận số chương, trùng tên cùng nội
  dung và khác nội dung, giọng cố định.
- **API:** validation của action mới/bị bỏ; `GET /api/sessions` đọc từ thư viện.
- **Frontend (vitest):** 3 màn hình, khóa nút khi cần xác nhận, màn hình lỗi TTS.
- Mọi test dùng `NOVEL_PIPELINE_CONFIG_DIR` và `NOVEL_PIPELINE_LIBRARY_DIR` tạm, không bao giờ
  ghi vào `/mnt/Kingston` hay `~/.config` thật.
- **Không xác minh được bằng tests:** Edge-TTS thật và thời gian chạy với truyện dài. Sẽ báo cáo
  là chưa xác minh, trừ khi owner muốn chạy thử thật một file ngắn.
