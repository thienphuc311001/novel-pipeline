import assert from "node:assert/strict";
import test from "node:test";
import { abbreviation, chapterRange, sessionFolder, sessionName, storySlug } from "../src/lib/naming.ts";
import { blockedReason, latestJob, makeVideoOptions, runStep, storyResult } from "../src/lib/story.ts";
import { draftSchema, screenSchema, sessionSchema, snapshotSchema } from "../src/lib/schemas.ts";
import type { Chapters, Draft, Group, Job, Snapshot } from "../src/lib/types.ts";

const chapters = (extra: Partial<Chapters> = {}): Chapters => ({
  first: 29, last: 38, count: 10, expected_count: 10, requires_confirmation: false,
  missing: [], gap_detail: "", warnings: [], error: null, fingerprint: "fp1", ...extra,
});
const snapshot = (extra: Partial<Snapshot> = {}): Snapshot => ({
  title: "XTTT", source_path: "/in/0031-0040.txt", input_directory: "", original_text: "x",
  normalized_text: null, text: "Chương 29 ...", youtube_tags: { current: null, history: {} },
  chapters: [], sources: [], groups: [], stages: {}, diagnostics: [],
  story: { chapters: chapters(), suggested_title: "XTTT", library: { path: "/lib", ok: true, error: "" }, session_name: null },
  outputs: [], session_id: null, ui_state: {}, missing_artifacts: [], ...extra,
});
const draft = (extra: Partial<Draft> = {}): Draft => ({
  screen: "options", path: "", title: "Xích Tâm Tuần Thiên", text: "", thumbnail: "/t.png", cover: "/c.png", qr: "/q.png",
  confirmed: "", tagsText: "", tagsEdited: false, chunkEdits: {}, settings: null, settingsJson: null,
  metadata: { title: "", description: "", tags: [], category_id: "22", privacy: "private", made_for_kids: false,
    contains_synthetic_media: false, playlist_id: null, publish_at: null },
  ...extra,
});
const unit = (state: Group["state"]): Group => ({
  group_id: "story", order: 1, label: "Chương 29–38", range_label: "29–38", title: "XTTT",
  output_dir: "/lib/xich_tam_tuan_thien/XTTT29-38", txt_path: "/lib/x/final.txt", start: 0, end: 1, chapters: [], state,
});
const job = (action: string, created_at: string, status: Job["status"] = "completed"): Job => ({
  id: created_at, action, status, created_at, finished_at: null, progress: { done: 0, total: 0, message: "" }, error: null, result: null,
});

test("library names match pipeline/library.py", () => {
  assert.equal(storySlug("Xích Tâm Tuần Thiên"), "xich_tam_tuan_thien");
  assert.equal(storySlug("Đấu Phá Thương Khung"), "dau_pha_thuong_khung");
  assert.equal(storySlug("  XTTT (Quyển 13) - Nguyên An "), "xttt_quyen_13_nguyen_an");
  assert.equal(storySlug("!!!"), "truyen");
  assert.equal(abbreviation("Đấu Phá"), "DP");
  assert.equal(abbreviation("Võ Luyện Đỉnh Phong 2"), "VLDP2");
  assert.equal(abbreviation(""), "TRUYEN");
  assert.equal(chapterRange(3, 3), "03-03");
  assert.equal(chapterRange(95, 120), "095-120");
  assert.equal(sessionName("Xích Tâm Tuần Thiên", 1, 10), "XTTT01-10");
  assert.equal(sessionFolder("/mnt/Kingston/book/Novel/", "Xích Tâm Tuần Thiên", 29, 38), "/mnt/Kingston/book/Novel/xich_tam_tuan_thien/XTTT29-38");
});

test("video waits for title, library, images and gap confirmation in screen order", () => {
  const state = snapshot();
  assert.equal(blockedReason(state, draft()), undefined);
  assert.equal(blockedReason(snapshot({ text: "" }), draft()), "Chưa chọn file bản thảo");
  assert.equal(blockedReason(snapshot({ story: { ...state.story, chapters: chapters({ first: null, last: null, error: "Không có chương" }) } }), draft()), "Không có chương");
  assert.equal(blockedReason(state, draft({ title: "  " })), "Nhập tên truyện");
  assert.equal(blockedReason(snapshot({ story: { ...state.story, library: { path: "/mnt/x", ok: false, error: "Ổ chưa gắn" } } }), draft()), "Thư mục thư viện chưa sẵn sàng");
  assert.equal(blockedReason(state, draft({ thumbnail: "" })), "Chọn ảnh thumbnail");
  assert.equal(blockedReason(state, draft({ cover: "" })), "Chọn ảnh bìa");
  assert.equal(blockedReason(state, draft({ qr: "" })), "Chọn ảnh QR");
  const gaps = snapshot({ story: { ...state.story, chapters: chapters({ requires_confirmation: true, gap_detail: "thiếu 33" }) } });
  assert.equal(blockedReason(gaps, draft()), "Xác nhận số chương bị hổng");
  assert.equal(blockedReason(gaps, draft({ confirmed: "stale" })), "Xác nhận số chương bị hổng");
  assert.equal(blockedReason(gaps, draft({ confirmed: "fp1" })), undefined);
});

test("make_video sends the fingerprint only when gaps were confirmed", () => {
  const plain = makeVideoOptions(snapshot(), draft({ title: " XTTT ", confirmed: "fp1" }));
  assert.deepEqual(plain, { title: "XTTT", thumbnail_image: "/t.png", cover_image: "/c.png", qr_image: "/q.png" });
  const gaps = snapshot({ story: { ...snapshot().story, chapters: chapters({ requires_confirmation: true }) } });
  assert.equal(makeVideoOptions(gaps, draft({ confirmed: "fp1" })).confirmation_fingerprint, "fp1");
  assert.equal("confirmation_fingerprint" in makeVideoOptions(gaps, draft()), false);
  for (const key of ["group_id", "group_ids", "voice", "tts_voice", "group_size"]) assert.equal(key in plain, false);
});

test("result hides missing files and keeps TTS failures", () => {
  const failure = { chunk_number: 7, original_text: "abc", error_type: "Timeout", error_message: "net" };
  const state = snapshot({ groups: [unit({ video: { path: "/v.mp4" }, audiobook: { path: "/a.mp3" }, failures: [failure] })] });
  assert.equal(storyResult(state).video, "/v.mp4");
  assert.deepEqual(storyResult(state).failures, [failure]);
  state.missing_artifacts = ["/v.mp4"];
  assert.equal(storyResult(state).video, undefined);
  assert.equal(storyResult(snapshot()).unit, undefined);
});

test("progress step and latest job", () => {
  assert.equal(runStep("3/4 Âm thanh: 12/40"), 3);
  assert.equal(runStep("Đang chờ"), undefined);
  const jobs = [job("make_video", "2026-01-02"), job("load", "2026-01-03"), job("make_video", "2026-01-01")];
  assert.equal(latestJob(jobs, "make_video")?.created_at, "2026-01-02");
  assert.equal(latestJob(jobs, "upload"), undefined);
});

test("drafts from the old step-by-step wizard still restore", () => {
  assert.deepEqual(screenSchema.options, ["input", "options", "run", "youtube", "sessions", "settings"]);
  const old = draftSchema.parse({ screen: "normalize", paths: ["/a.txt"], groupSize: 5, selected: ["g1"], titles: { g1: "x" }, cover: "/c.png" });
  assert.equal(old.screen, undefined);
  assert.equal(old.cover, "/c.png");
  for (const key of ["paths", "groupSize", "selected", "titles"]) assert.equal(key in old, false);
  assert.equal(draftSchema.parse({ screen: "youtube" }).screen, "youtube");
  assert.equal(draftSchema.safeParse({ metadata: { tags: "not a list" } }).success, false);
});

test("snapshot carries the story summary and sessions carry library status", () => {
  const { story, ...rest } = snapshot();
  const parsed = snapshotSchema.parse({ ...rest, story: { ...story, chapters: { ...story.chapters, size: 1234 } } });
  assert.equal(parsed.story.chapters?.first, 29);
  assert.equal(parsed.story.library.ok, true);
  const row = { id: "xich_tam_tuan_thien/XTTT29-38", name: "XTTT29-38", title: "XTTT", updated_at: "2026-11-30T00:00:00", status: "tts_incomplete", folder: "/lib/xich_tam_tuan_thien/XTTT29-38" };
  assert.equal(sessionSchema.parse(row).status, "tts_incomplete");
  assert.equal(sessionSchema.safeParse({ ...row, status: "grouped" }).success, false);
});
