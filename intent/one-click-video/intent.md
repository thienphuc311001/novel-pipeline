# Intent: Một file, một lần bấm, một video

**Project:** novel-pipeline-v2

**Status:** Approved — owner duyệt 2026-11-30

**Source:** Yêu cầu của owner ngày 2026-11-30 (hội thoại với Claude Code).

**Evidence:** Đọc tĩnh `origin/main` @ `f861570` (đã gồm PR #4 web-only, PR #5 CI). Chưa chạy app trong lượt này.

## 1. Problem — Vấn đề

Web app hiện có 5 bước (Bản thảo → Chuẩn hóa & chia nhóm → Âm thanh → Video → YouTube).
Mỗi bước owner phải tự bấm chạy rồi bấm "Tiếp tục". Owner phải chọn nhiều file và sắp
thứ tự ghép, chia truyện thành nhiều nhóm chương (mỗi nhóm thành một audio và một video),
rồi chọn giọng đọc. Owner từng cần những thứ này để xử lý nhiều file cùng lúc, nhưng giờ
mỗi lần chỉ xử lý **một file → một video**, nên chúng chỉ còn gây rườm rà.

File đầu ra đang nằm cạnh file input. Với file tải lên qua trình duyệt, chỗ đó là
`~/.config/novel-pipeline-v2/imports/upload-*/`, nên rất khó tìm.

| Thông tin | Bằng chứng |
| --- | --- |
| Stepper 5 bước, mỗi bước một nút chạy + `NextButton` | `frontend/src/App.tsx`, `frontend/src/components/wizard.tsx:37`, `frontend/src/screens/*.tsx` |
| Chọn nhiều file + thứ tự ghép | `frontend/src/screens/text-screens.tsx:47-80` |
| Chia nhóm, chọn số chương mỗi nhóm, xóa/chia lại nhóm | `frontend/src/screens/text-screens.tsx:85-180`; `backend/validation.py:54,101`; `pipeline/service.py:269-284`; `pipeline/cli.py:66-69`; `media/groups.py:261-310` |
| TTS/thumbnail/video chạy theo từng nhóm (`group_ids`) | `pipeline/media_service.py:540-600` |
| Chọn giọng đọc trong Thiết lập; mặc định `vi-VN-HoaiMyNeural` | `frontend/src/screens/workspace-screens.tsx:72,78`; `config/settings.py:20,167,178` |
| Thư mục đầu ra = thư mục của input | `media/artifacts.py:57-66`, `config/settings.py:316-320`, `media/groups.py:273-275` |
| Session JSON ở `~/.config/novel-pipeline-v2/sessions/<uuid>.json` | `pipeline/sessions.py:72` |

## 2. Outcome — Kết quả mong muốn

- Owner chỉ cần **chọn 1 file → Tiếp → điền vài tùy chọn → "Tạo video"**. Sau đó app tự chạy
  chuẩn hóa, chuẩn bị TTS, thumbnail, TTS, ghép audio và dựng video.
  Kết quả là **một file MP4 cho cả truyện**.
- Không còn **chia nhóm** ở UI, API, CLI: bỏ số chương mỗi nhóm, danh sách nhóm, xóa/chia lại
  nhóm, chọn nhóm để chạy. Mỗi lần chỉ nhận **một file** TXT, hoặc một ZIP coi như một bản
  thảo. Bỏ chọn nhiều file và thứ tự ghép.
- Không còn chọn **giọng đọc**. Giọng luôn là `vi-VN-HoaiMyNeural`, kể cả giọng intro kênh.
- Mỗi truyện có một thư mục `/mnt/Kingston/book/Novel/<ten_truyen>/`. Tên thư mục là tên truyện
  dạng snake_case không dấu, ví dụ "Xích Tâm Tuần Thiên" → `xich_tam_tuan_thien`.
- Session không còn dùng mã ngẫu nhiên. **Tên session = viết tắt tên truyện + khoảng chương
  trong file**, ví dụ `XTTT01-10` là file chứa chương 01 đến chương 10 của Xích Tâm Tuần Thiên.
  - Viết tắt: chữ cái đầu của mỗi từ, bỏ dấu, viết hoa (`Đ` → `D`).
  - Khoảng chương: số của chương đầu và chương cuối nhận diện được trong file. Số được thêm
    số 0 ở đầu tới ít nhất 2 chữ số, hai đầu cùng độ dài: `01-10`, `101-150`. Nếu tiêu đề
    chương không có số thì dùng `01-<tổng số chương>`.
- Mỗi file (mỗi session) có một thư mục con trong thư mục truyện, chứa văn bản, audio,
  thumbnail, MP4 và session JSON:

  ```
  /mnt/Kingston/book/Novel/xich_tam_tuan_thien/
  ├── XTTT01-10/
  │   ├── session.json
  │   ├── XTTT01-10.mp4
  │   ├── audio_chunks/ …
  │   └── …
  └── XTTT11-20/
  ```

  Không lưu session hay media vào `~/.config/novel-pipeline-v2` nữa. Danh sách "Phiên"
  trong app đọc từ thư mục thư viện này.
- Nếu tạo lại đúng một session đã có (cùng truyện, cùng khoảng chương), app mở session đó
  và chạy tiếp, bỏ qua phần đã xong, chứ không tạo bản trùng.
- Luồng tự động **dừng ở video**. Màn hình YouTube vẫn còn để upload tay.

## 3. Decisions đã chốt với owner (2026-11-30)

1. Dừng ở video, không tự upload YouTube.
2. Nếu không nhận diện chắc chắn được tiêu đề chương, app dừng lại cho owner xác nhận.
   Mọi trường hợp khác đều tự chạy.
3. Lỗi ở chunk TTS không làm mất phần đã xong. App báo lỗi, owner sửa chunk đó rồi chạy
   tiếp; những gì đã hoàn tất sẽ được bỏ qua. (Quyết định ban đầu "nhóm lỗi thì nhóm khác
   chạy tiếp" chuyển thành ý này, vì giờ chỉ còn một video.)
4. Bỏ hoàn toàn tính năng chia nhóm và chọn nhiều file.
5. Tên thư mục truyện: snake_case, bỏ dấu, chữ thường (`đ` → `d`).
6. Tên session: viết tắt tên truyện + khoảng chương, ví dụ `XTTT01-10`.

## 4. Cách tiếp cận (đề xuất)

Bên trong, TTS/thumbnail/video đang dùng "nhóm chương" làm đơn vị, và đường xử lý đó đã có
tests (`media/groups.py`, `pipeline/media_service.py`). Đề xuất của Claude là **giữ đơn vị
nội bộ đó nhưng luôn chỉ có đúng một đơn vị gồm cả truyện**, và bỏ mọi khái niệm "nhóm" khỏi
UI/API/CLI. Viết lại media pipeline để bỏ hẳn lớp này là rủi ro lớn hơn nhiều mà người dùng
không thấy khác gì. Có thể dọn dẹp tiếp ở việc khác nếu muốn.

## 5. Scope

**Trong phạm vi:** wizard 3 màn hình (Chọn file → Tùy chọn → Đang tạo/Kết quả); action
tự động ở backend; bỏ chia nhóm, chọn nhiều file, chọn giọng đọc; thư mục thư viện truyện;
cập nhật tests và tài liệu liên quan.

**Ngoài phạm vi:** đổi thuật toán chuẩn hóa/TTS/render video; tự upload YouTube; chuyển dữ
liệu cũ (thư mục `sessions/` hiện trống; output cũ trong `imports/` để nguyên); 11 file owner
đang sửa dở trên `codex/lesson9-eval-ci`.

## 6. Rủi ro cần lưu ý

- Một video cho cả truyện có thể dài nhiều giờ. TTS và render lâu hơn, file MP4 lớn hơn.
  Resume (bỏ qua chunk/video đã xong) là bắt buộc. Cơ chế này đã có sẵn và sẽ được giữ.
- Nếu ổ `/mnt/Kingston` chưa được gắn, app phải báo lỗi rõ ràng và không tự tạo thư mục
  trên ổ hệ thống.
- Session hoặc kết quả cũ có nhiều nhóm sẽ không mở được trong UI mới. Hiện không có
  session nào cần giữ.
