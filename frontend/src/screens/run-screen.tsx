import { Check, Loader2, RotateCw, Square, Youtube } from "lucide-react";
import { api, downloadUrl } from "@/lib/api";
import { blockedReason, isActive, latestJob, makeVideoOptions, runStep, storyResult } from "@/lib/story";
import type { Workspace } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Field, MediaLink } from "@/components/workflow";
import { DoneCard, NextButton, StepPage } from "@/components/wizard";

const stepNames = ["Chuẩn bị TTS", "Thumbnail", "Âm thanh", "Video"];

function Progress({ w }: { w: Workspace }) {
  const job = latestJob(w.jobs, "make_video")!;
  const step = runStep(job.progress.message) ?? 1;
  const percent = job.progress.total > 0 ? Math.round((job.progress.done / job.progress.total) * 100) : 0;
  return (
    <div className="space-y-4">
      <ol className="run-steps">
        {stepNames.map((label, index) => {
          const number = index + 1;
          const state = number < step ? "is-done" : number === step ? "is-current" : "";
          return (
            <li key={label} className={state} aria-current={number === step ? "step" : undefined}>
              <span className="run-dot">{number < step ? <Check className="size-3.5" aria-hidden="true" /> : number === step ? <Loader2 className="size-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" /> : number}</span>
              {label}
            </li>
          );
        })}
      </ol>
      <div className="space-y-1.5">
        <div className="run-bar" role="progressbar" aria-label="Tiến độ bước hiện tại" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div>
        <p className="text-sm text-muted-foreground" aria-live="polite">{job.status === "stopping" ? "Đang dừng an toàn…" : job.progress.message || "Đang bắt đầu…"}</p>
      </div>
    </div>
  );
}

/** Screen 3: progress, then the MP4 — or, after the automatic TTS retries, the chunks that still fail. */
export function RunScreen({ w }: { w: Workspace }) {
  const state = w.state!;
  const job = latestJob(w.jobs, "make_video");
  const running = isActive(job);
  const { unit, video, failures, folder } = storyResult(state);
  const blocked = blockedReason(state, w.draft);
  const resume = () => void w.run("make_video", makeVideoOptions(state, w.draft));
  const resumeButton = (
    <Button size="lg" disabled={w.busy || Boolean(blocked)} onClick={resume}><RotateCw aria-hidden="true" />Chạy tiếp</Button>
  );

  if (!job && !unit)
    return <StepPage title="Chưa tạo video" back="options" primary={<NextButton to="options" label="Tùy chọn video" />}><p className="text-muted-foreground">Chọn tên truyện và ảnh rồi bấm Tạo video.</p></StepPage>;

  if (running)
    return (
      <StepPage title="Đang tạo video" hint={state.story.session_name ?? undefined}
        primary={<Button size="lg" variant="outline" disabled={job!.status === "stopping"} onClick={() => void w.perform(() => api.stop(job!.id), "Đã yêu cầu dừng. Phần đã xong được giữ lại.")}><Square aria-hidden="true" />Hủy</Button>}>
        <Progress w={w} />
        <p className="text-xs text-muted-foreground">Có thể đóng trang; tác vụ vẫn chạy trên máy. Hủy giữa chừng thì lần sau bấm Chạy tiếp sẽ làm tiếp phần còn thiếu.</p>
      </StepPage>
    );

  if (video)
    return (
      <StepPage title="Video đã xong" hint={state.story.session_name ?? undefined}
        primary={<Button asChild size="lg" variant="outline"><a href="#youtube"><Youtube aria-hidden="true" />Đăng YouTube (thủ công)</a></Button>}>
        <DoneCard title={video.split(/[\\/]/).pop() ?? video} detail={folder} action={<MediaLink path={video} label="Tải video" />} />
        <video controls preload="metadata" className="aspect-video w-full rounded-xl bg-muted" src={downloadUrl(video)} aria-label="Video đã tạo" />
      </StepPage>
    );

  const result = job?.result ?? {};
  const error = (typeof result.error === "string" && result.error) || job?.error || unit?.state.last_error || "";
  const cancelled = job?.status === "cancelled";
  const pendingEdits = failures.some(failure => {
    const edit = w.draft.chunkEdits[String(failure.chunk_number)];
    return edit !== undefined && edit !== failure.original_text;
  });
  return (
    <StepPage title={failures.length ? "Có đoạn TTS bị lỗi" : cancelled ? "Đã dừng" : "Chưa xong video"} hint={state.story.session_name ?? undefined}
      back="options" note={blocked ?? (pendingEdits ? "Còn đoạn đã sửa chưa lưu" : undefined)} primary={resumeButton}>
      {cancelled
        ? <p className="text-sm text-muted-foreground">Phần đã xong được giữ lại. Bấm Chạy tiếp để làm tiếp.</p>
        : error && <p role="alert" className="error-box">{error}</p>}
      {failures.length > 0 && (
        <>
          <div className="space-y-2 rounded-xl border border-destructive/30 p-4">
            <p className="text-sm font-medium">{failures.length} đoạn TTS vẫn lỗi sau khi đã tự thử lại.</p>
            <p className="text-sm text-muted-foreground">Các đoạn khác đã có âm thanh và không bị tạo lại. Lỗi mạng thì bấm <strong>Chạy tiếp</strong>; nếu văn bản có vấn đề, mở đoạn bên dưới để sửa — lưu xong sẽ tự chạy tiếp đến video.</p>
          </div>
          <ul className="space-y-2">
            {failures.map(failure => {
              const key = String(failure.chunk_number);
              const text = w.draft.chunkEdits[key] ?? failure.original_text;
              const edited = text !== failure.original_text;
              return (
                <li key={key}>
                  <details className="rounded-lg border border-border">
                    <summary className="flex cursor-pointer items-center gap-2 px-3 py-2 text-sm">
                      <span className="font-medium">Đoạn #{failure.chunk_number}</span>
                      <span className="min-w-0 flex-1 truncate text-destructive">{failure.error_type}: {failure.error_message}</span>
                      {edited && <span className="badge">Đã sửa</span>}
                    </summary>
                    <div className="space-y-3 border-t border-border p-3">
                      <Field label={`Văn bản đoạn #${failure.chunk_number}`} hint="Lưu sẽ tạo lại âm thanh cho riêng đoạn này rồi tự chạy tiếp.">{id => (
                        <Textarea id={id} value={text} disabled={w.busy} onChange={event => w.setDraft({ chunkEdits: { ...w.draft.chunkEdits, [key]: event.target.value } })} />
                      )}</Field>
                      <Button variant="outline" disabled={w.busy || !edited || !text.trim() || Boolean(blocked)}
                        onClick={() => void w.run("edit_chunk", { order: failure.chunk_number, text }, { action: "make_video", options: makeVideoOptions(state, w.draft) })}>Lưu đoạn &amp; chạy tiếp</Button>
                    </div>
                  </details>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </StepPage>
  );
}
