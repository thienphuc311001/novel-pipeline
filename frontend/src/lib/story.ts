/** The one-click flow: what make_video needs and why it cannot start yet (spec §3–§5). */
import type { Draft, Group, Job, JsonObject, Snapshot } from "./types";

export const activeStatuses: Job["status"][] = ["queued", "running", "stopping"];
export const isActive = (job?: Job) => Boolean(job && activeStatuses.includes(job.status));

/** Newest job of an action; job lists are not guaranteed to be ordered. */
export function latestJob(jobs: Job[], action: string): Job | undefined {
  return jobs
    .filter(job => job.action === action)
    .reduce<Job | undefined>((newest, job) => (!newest || job.created_at > newest.created_at ? job : newest), undefined);
}

/** True when numbering gaps were confirmed for exactly the text shown now. */
export function chaptersConfirmed(state: Snapshot, draft: Draft) {
  const chapters = state.story.chapters;
  return Boolean(chapters?.requires_confirmation && chapters.fingerprint && draft.confirmed === chapters.fingerprint);
}

export function makeVideoOptions(state: Snapshot, draft: Draft): JsonObject {
  const fingerprint = state.story.chapters?.fingerprint ?? "";
  return {
    title: draft.title.trim(),
    thumbnail_image: draft.thumbnail.trim(),
    cover_image: draft.cover.trim(),
    qr_image: draft.qr.trim(),
    ...(chaptersConfirmed(state, draft) ? { confirmation_fingerprint: fingerprint } : {}),
  };
}

/** First reason the video cannot be started, in the order the screen shows the fields. */
export function blockedReason(state: Snapshot, draft: Draft): string | undefined {
  const chapters = state.story.chapters;
  if (!state.text) return "Chưa chọn file bản thảo";
  if (!chapters || chapters.first === null || chapters.last === null)
    return chapters?.error || "Không nhận diện được chương nào";
  if (!draft.title.trim()) return "Nhập tên truyện";
  if (!state.story.library.ok) return "Thư mục thư viện chưa sẵn sàng";
  if (chapters.requires_confirmation && !chaptersConfirmed(state, draft)) return "Xác nhận số chương bị hổng";
  if (!draft.thumbnail.trim()) return "Chọn ảnh thumbnail";
  if (!draft.cover.trim()) return "Chọn ảnh bìa";
  if (!draft.qr.trim()) return "Chọn ảnh QR";
  return undefined;
}

const exists = (state: Snapshot, path?: string) => Boolean(path && !state.missing_artifacts.includes(path));

/** The story's one media unit and what it has produced so far. */
export function storyResult(state: Snapshot) {
  const unit: Group | undefined = state.groups[0];
  const video = unit?.state.video?.path;
  return {
    unit,
    video: exists(state, video) ? video : undefined,
    audio: exists(state, unit?.state.audiobook?.path) ? unit?.state.audiobook?.path : undefined,
    failures: unit?.state.failures ?? [],
    folder: unit?.output_dir ?? "",
  };
}

/** "3/4 Âm thanh: 12/40" → the step number the backend reports in each progress message. */
export function runStep(message: string): number | undefined {
  const match = /^([1-4])\/4\b/.exec(message);
  return match ? Number(match[1]) : undefined;
}
