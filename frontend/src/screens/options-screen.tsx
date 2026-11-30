import { useId, useState } from "react";
import { Check, Copy, FolderOpen } from "lucide-react";
import { sessionFolder, sessionName, storySlug } from "@/lib/naming";
import { blockedReason, chaptersConfirmed, isActive, latestJob, makeVideoOptions } from "@/lib/story";
import type { Workspace } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Field, Toggle } from "@/components/workflow";
import { ImagePick, More, NextButton, PathInput, RunButton, StepPage } from "@/components/wizard";

/** First chapter of the story, ready to copy into an image tool for the thumbnail. */
function FirstChapter({ w }: { w: Workspace }) {
  const [copied, setCopied] = useState(false);
  const first = w.state?.chapters[0] as { header_line?: string; text?: string } | undefined;
  const chapter = [first?.header_line, first?.text].filter(Boolean).join("\n").trim();
  if (!chapter) return null;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(chapter);
    } catch {
      // Fallback for browsers that block the async clipboard API.
      const area = document.createElement("textarea");
      area.value = chapter;
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };
  return (
    <div className="first-chapter">
      <div className="first-chapter-head">
        <span className="field-label">Chương đầu tiên <span className="text-xs font-normal text-muted-foreground">· {chapter.length.toLocaleString("vi-VN")} ký tự · dùng để tạo ảnh thumbnail</span></span>
        <Button variant={copied ? "default" : "outline"} onClick={() => void copy()}>
          {copied ? <><Check aria-hidden="true" />Đã copy</> : <><Copy aria-hidden="true" />Copy</>}
        </Button>
      </div>
      <pre className="first-chapter-text">{chapter}</pre>
    </div>
  );
}

/** Screen 2: the few choices one video needs; then everything runs on its own. */
export function OptionsScreen({ w }: { w: Workspace }) {
  const listId = useId();
  const state = w.state!;
  if (!state.text)
    return <StepPage title="Chưa chọn file" back="input" primary={<NextButton to="input" label="Chọn file" />}><p className="text-muted-foreground">Quay lại để chọn file truyện.</p></StepPage>;

  const { chapters, library } = state.story;
  const title = w.draft.title.trim();
  const range = chapters && chapters.first !== null && chapters.last !== null ? { first: chapters.first, last: chapters.last } : null;
  const name = range && title ? sessionName(title, range.first, range.last) : "";
  const folder = range && title ? sessionFolder(library.path, title, range.first, range.last) : "";
  // Compare by id: the library path may be reached through a symlink.
  const existing = w.sessions.find(session => name && session.id === `${storySlug(title)}/${name}`);
  const history = Array.isArray(w.settings?.title_history) ? (w.settings.title_history as unknown[]).filter((item): item is string => typeof item === "string") : [];
  const running = isActive(latestJob(w.jobs, "make_video"));
  const blocked = blockedReason(state, w.draft);
  const start = async () => {
    const job = await w.run("make_video", makeVideoOptions(state, w.draft));
    if (job) location.hash = "#run";
  };

  return (
    <StepPage title="Tùy chọn video" hint="Bấm Tạo video là xong: chuẩn bị, thumbnail, âm thanh và video chạy liền một mạch." back="input"
      note={running ? undefined : blocked}
      primary={running ? <NextButton to="run" label="Xem tiến độ" /> : <RunButton w={w} label="Tạo video" disabled={Boolean(blocked)} onClick={() => void start()} />}>
      <Field label="Tên truyện" hint="Dùng để đặt tên thư mục, tên phiên và tiêu đề video.">{id => (
        <>
          <Input id={id} list={listId} value={w.draft.title} disabled={w.busy} onChange={event => w.setDraft({ title: event.target.value })} />
          <datalist id={listId}>{history.map(item => <option key={item} value={item} />)}</datalist>
        </>
      )}</Field>

      {range ? (
        <div className="preview-summary">
          <p>Chương <strong>{range.first}–{range.last}</strong> · {chapters!.count} chương</p>
          {name && (
            <div className="space-y-1 text-sm">
              <p className="flex items-center gap-2"><FolderOpen className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />Phiên <strong className="text-base">{name}</strong></p>
              <p className="break-anywhere text-xs text-muted-foreground">{folder}/{name}.mp4</p>
              {existing && <p className="text-xs">Đã có phiên này trong thư viện — chỉ chạy tiếp phần còn thiếu.</p>}
            </div>
          )}
        </div>
      ) : <p role="alert" className="error-box">{chapters?.error || "Không nhận diện được chương nào. Kiểm tra tiêu đề chương trong file hoặc mẫu nhận diện trong Thiết lập."}</p>}

      {!library.ok && (
        <p role="alert" className="error-box">{library.error} Kiểm tra ổ đĩa hoặc đổi “Thư mục thư viện” trong <a className="underline" href="#settings">Thiết lập</a>.</p>
      )}

      {chapters?.requires_confirmation && (
        <div className="warning space-y-2">
          <p>Số chương bị hổng hoặc lặp{chapters.gap_detail ? `: ${chapters.gap_detail}` : "."} Video sẽ chia theo số chương.</p>
          <Toggle label="Tôi đã kiểm tra, vẫn tạo video" checked={chaptersConfirmed(state, w.draft)} disabled={w.busy || !chapters.fingerprint}
            onChange={checked => w.setDraft({ confirmed: checked ? chapters.fingerprint : "" })} />
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-3">
        <ImagePick label="Thumbnail" w={w} value={w.draft.thumbnail} onChange={thumbnail => w.setDraft({ thumbnail })} />
        <ImagePick label="Ảnh bìa" w={w} value={w.draft.cover} onChange={cover => w.setDraft({ cover })} />
        <ImagePick label="Ảnh QR" w={w} value={w.draft.qr} onChange={qr => w.setDraft({ qr })} />
      </div>

      <More>
        <FirstChapter w={w} />
        <div className="grid gap-3">
          <PathInput label="Đường dẫn thumbnail" value={w.draft.thumbnail} onChange={thumbnail => w.setDraft({ thumbnail })} w={w} />
          <PathInput label="Đường dẫn ảnh bìa" value={w.draft.cover} onChange={cover => w.setDraft({ cover })} w={w} />
          <PathInput label="Đường dẫn ảnh QR" value={w.draft.qr} onChange={qr => w.setDraft({ qr })} w={w} />
        </div>
        {!!chapters?.warnings.length && <ul className="warning list-inside list-disc space-y-1">{chapters.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      </More>
    </StepPage>
  );
}
