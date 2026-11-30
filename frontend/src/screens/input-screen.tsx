import { useEffect, useId, useState } from "react";
import { FileText, Upload, X } from "lucide-react";
import { api } from "@/lib/api";
import { isActive } from "@/lib/story";
import type { Workspace } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/workflow";
import { DoneCard, More, NextButton, PathInput, RunButton, StepPage } from "@/components/wizard";

const fileName = (path: string) => path.split(/[\\/]/).pop() ?? path;

/** Screen 1: one story file; "Tiếp" reads it and moves on to the options. */
export function InputScreen({ w }: { w: Workspace }) {
  const [replacing, setReplacing] = useState(false);
  const [loadId, setLoadId] = useState<string | null>(null);
  const dropId = useId();
  const path = w.draft.path.trim();
  const loadJob = w.jobs.find(job => job.id === loadId);
  useEffect(() => {
    if (!loadJob || isActive(loadJob)) return;
    setLoadId(null);
    if (loadJob.status === "completed") location.hash = "#options";
  }, [loadJob]);
  const start = async () => {
    setReplacing(false);
    const job = await w.run("load", { path });
    if (job) setLoadId(job.id);
  };
  const state = w.state!;
  const chapters = state.story.chapters;

  if (state.text && !replacing)
    return (
      <StepPage title="Bản thảo đã sẵn sàng" primary={<NextButton to="options" label="Tiếp" />}>
        <DoneCard
          title={fileName(state.source_path) || state.title || "Bản thảo"}
          detail={[
            chapters?.first != null ? `Chương ${chapters.first}–${chapters.last} · ${chapters.count} chương` : chapters?.error,
            `${state.text.length.toLocaleString("vi-VN")} ký tự`,
          ].filter(Boolean).join(" · ")}
          action={<Button variant="outline" disabled={w.busy} onClick={() => setReplacing(true)}>Đổi file</Button>}
        />
      </StepPage>
    );

  const primary = state.text ? (
    <Confirm variant="default" label="Dùng file này" title="Đổi bản thảo?" description="Truyện đang mở được thay bằng file mới. Phiên đã lưu trong thư viện vẫn còn nguyên." disabled={w.busy || !path} onConfirm={() => void start()} />
  ) : (
    <RunButton w={w} label="Tiếp" disabled={!path} onClick={() => void start()} />
  );
  return (
    <StepPage title="Chọn file truyện" hint="Một file TXT hoặc ZIP. Video được tạo cho toàn bộ chương trong file."
      primary={primary} secondary={replacing ? <Button variant="ghost" onClick={() => setReplacing(false)}>Hủy</Button> : undefined}>
      {path ? (
        <ul className="file-list"><li>
          <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate" title={path}>{fileName(path)}</span>
          <Button variant="ghost" aria-label="Bỏ file" disabled={w.busy} onClick={() => w.setDraft({ path: "" })}><X aria-hidden="true" /></Button>
        </li></ul>
      ) : (
        <label htmlFor={dropId} className="dropzone">
          <Upload aria-hidden="true" />
          <strong>Bấm để chọn file</strong>
          <input id={dropId} type="file" accept=".txt,.zip" disabled={w.busy} onChange={event => {
            const file = event.target.files?.[0];
            if (file) void w.perform(async () => w.setDraft({ path: (await api.upload("inputs", [file])).paths[0] }));
            event.target.value = "";
          }} />
        </label>
      )}
      <More title="Dùng đường dẫn trên máy">
        <PathInput label="Đường dẫn file TXT hoặc ZIP" value={w.draft.path} onChange={value => w.setDraft({ path: value })} w={w} />
      </More>
    </StepPage>
  );
}
