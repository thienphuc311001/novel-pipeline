import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type {
  Draft,
  Job,
  JsonObject,
  Screen,
  Settings,
  Snapshot,
  Workspace,
  Session,
} from "@/lib/types";
import { draftSchema, eventSchema, screenSchema } from "@/lib/schemas";

export const screens: Screen[] = [
  "input",
  "options",
  "run",
  "youtube",
  "sessions",
  "settings",
];
const defaultDraft: Draft = {
  screen: "input",
  path: "",
  title: "",
  text: "",
  thumbnail: "",
  cover: "",
  qr: "",
  confirmed: "",
  metadata: {
    title: "",
    description: "",
    tags: [],
    category_id: "22",
    privacy: "private",
    made_for_kids: false,
    contains_synthetic_media: false,
    playlist_id: null,
    publish_at: null,
  },
  tagsText: "",
  tagsEdited: false,
  chunkEdits: {},
  settings: null,
  settingsJson: null,
};
/** Where a story opens when nothing names a screen: the furthest step it has reached. */
export function startScreen(state: Snapshot): Screen {
  if (state.groups.length) return "run";
  return state.text ? "options" : "input";
}
export function restoreDraft(
  state: Snapshot,
  settings: Settings,
  useHash = true,
): Draft {
  const ui = state.ui_state;
  const parsed = draftSchema.safeParse(
    ui.web_draft ?? {
      cover: ui.cover_image ?? undefined,
      qr: ui.qr_image ?? undefined,
      metadata: ui.group_upload_metadata ?? ui.upload_metadata,
    },
  );
  if (!parsed.success)
    throw new Error(
      "Bản nháp phiên không đúng cấu trúc. Dữ liệu pipeline vẫn còn trên máy chủ.",
    );
  const draft = parsed.data;
  const hash = screenSchema.safeParse(location.hash.slice(1));
  const tagsEdited = draft.tagsEdited ?? Boolean(draft.metadata?.tags.length);
  const tags = tagsEdited
    ? (draft.metadata?.tags ?? [])
    : (state.youtube_tags.current ?? []);
  // The three images default to the last ones used (spec §5): one story after another.
  const remembered = (key: string) => String(settings[key] ?? "");
  return {
    ...defaultDraft,
    title: state.session_id ? state.title : state.story.suggested_title || state.title,
    text: state.text,
    ...draft,
    thumbnail: draft.thumbnail || remembered("last_thumbnail_image"),
    cover: draft.cover || remembered("last_cover_image"),
    qr: draft.qr || remembered("qr_image_path"),
    tagsText: tagsEdited
      ? (draft.tagsText ?? tags.join(", "))
      : tags.join(", "),
    tagsEdited,
    screen: useHash && hash.success ? hash.data : (draft.screen ?? startScreen(state)),
    metadata: { ...defaultDraft.metadata, ...draft.metadata, tags },
    settings: draft.settings ?? settings,
  };
}
export function useWorkspace(): Workspace {
  const [state, setState] = useState<Snapshot | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [draft, updateDraft] = useState<Draft>(defaultDraft);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [connection, setConnection] =
    useState<Workspace["connection"]>("connecting");
  const actionLock = useRef(false);
  const autosave = useRef<Promise<void> | null>(null);
  const draftRef = useRef(draft);
  const stateRef = useRef(state);
  const initialized = useRef(false);
  const dirty = useRef(false);
  const mounted = useRef(true);
  draftRef.current = draft;
  stateRef.current = state;
  const active = jobs.find((job) =>
    ["queued", "running", "stopping"].includes(job.status),
  );
  const busy = Boolean(active) || pending;
  const applyState = useCallback((next: Snapshot) => {
    const previous = stateRef.current;
    setState(next);
    if (previous) {
      updateDraft((old) => {
        const changedStory = next.title !== previous.title;
        // A newly loaded file proposes its own title; the confirmation belongs to the old text.
        const newFile = next.source_path !== previous.source_path || (!next.session_id && next.text !== previous.text);
        const automaticTags = changedStory || !old.tagsEdited;
        const tags = automaticTags
          ? (next.youtube_tags.current ?? [])
          : old.metadata.tags;
        return {
          ...old,
          text: next.text !== previous.text ? next.text : old.text,
          title: newFile ? next.story.suggested_title || next.title || old.title
            : changedStory && next.title ? next.title : old.title,
          confirmed: newFile ? "" : old.confirmed,
          tagsEdited: changedStory ? false : old.tagsEdited,
          metadata: { ...old.metadata, tags },
          tagsText: automaticTags ? tags.join(", ") : old.tagsText,
        };
      });
    }
  }, []);
  const perform = useCallback(
    async <T>(
      operation: () => Promise<T>,
      success?: string,
    ): Promise<T | undefined> => {
      if (actionLock.current) {
        setError("Một yêu cầu đang được xử lý. Vui lòng chờ.");
        return;
      }
      actionLock.current = true;
      setPending(true);
      setError("");
      if (success) setNotice("");
      try {
        if (autosave.current) await autosave.current;
        const result = await operation();
        if (success) setNotice(success);
        return result;
      } catch (cause) {
        setNotice("");
        setError(cause instanceof Error ? cause.message : String(cause));
        return undefined;
      } finally {
        actionLock.current = false;
        if (mounted.current) setPending(false);
      }
    },
    [],
  );
  const refresh = useCallback(async () => {
    await perform(async () => {
      const [next, config, history, stored] = await Promise.all([
        api.state(),
        api.settings(),
        api.jobs(),
        api.sessions(),
      ]);
      applyState(next);
      setSettings(config);
      setJobs(history);
      setSessions(stored);
      if (!initialized.current) {
        updateDraft(restoreDraft(next, config));
        initialized.current = true;
      }
    });
  }, [applyState, perform]);
  const uiPayload = useCallback((): JsonObject => {
    const { web_group_size: _size, group_size: _legacy, custom_size: _custom, ...ui } =
      stateRef.current?.ui_state ?? {};
    return { ...ui, web_draft: draftRef.current };
  }, []);
  const save = useCallback(async () => {
    await perform(async () => {
      const saved = await api.save(uiPayload());
      dirty.current = false;
      const [next, stored] = await Promise.all([api.state(), api.sessions()]);
      applyState({ ...next, session_id: saved.id });
      setSessions(stored);
    }, "Đã lưu phiên và toàn bộ bản nháp.");
  }, [perform, uiPayload, applyState]);
  const followUp = useRef<{ after: string; action: string; options: JsonObject } | null>(null);
  const run = useCallback(
    async (
      action: string,
      options: JsonObject = {},
      then?: { action: string; options: JsonObject },
    ) =>
      perform(async () => {
        if (
          stateRef.current?.text ||
          !["youtube_connect", "youtube_disconnect"].includes(action)
        ) {
          await api.save(uiPayload());
          dirty.current = false;
        }
        const job = await api.run(action, options);
        followUp.current = then ? { after: job.id, ...then } : null;
        setJobs((old) => [job, ...old.filter((row) => row.id !== job.id)]);
        return job;
      }),
    [perform, uiPayload],
  );
  useEffect(() => {
    const next = followUp.current;
    if (!next || pending) return;
    const job = jobs.find((row) => row.id === next.after);
    if (!job || ["queued", "running", "stopping"].includes(job.status)) return;
    followUp.current = null;
    // A fixed chunk was re-synthesized (even if others still fail): continue to the video.
    // A rejected edit or a cancel leaves the screen for the user to decide.
    const synthesized = Array.isArray(job.result?.groups);
    if (job.status === "completed" || (job.status === "failed" && synthesized))
      void run(next.action, next.options);
  }, [jobs, pending, run]);
  const dismissNotice = useCallback(() => setNotice(""), []);
  const open = useCallback(
    async (id?: string) => {
      await perform(
        async () => {
          if (dirty.current && stateRef.current) await api.save(uiPayload());
          const next = await api.open(id);
          const config = await api.settings();
          setState(next);
          setSettings(config);
          const restored = restoreDraft(next, config, false);
          updateDraft(restored);
          history.replaceState(null, "", `#${restored.screen}`);
          window.scrollTo(0, 0);
          dirty.current = false;
          setSessions(await api.sessions());
        },
        id ? "Đã khôi phục phiên và bản nháp." : "Đã tạo phiên mới.",
      );
    },
    [perform, uiPayload],
  );
  // make_video keeps the three images inside the session folder; adopt those copies so
  // the draft no longer points at staged uploads that may be cleaned away.
  // Only jobs this page saw running: an old finished job must not undo a newer choice.
  const watchedVideos = useRef(new Set<string>());
  useEffect(() => {
    for (const job of jobs) {
      if (job.action !== "make_video") continue;
      if (["queued", "running", "stopping"].includes(job.status)) {
        watchedVideos.current.add(job.id);
        continue;
      }
      if (!watchedVideos.current.delete(job.id)) continue;
      const images = job.result?.images;
      if (!images || typeof images !== "object" || Array.isArray(images)) continue;
      const path = (key: string) => {
        const value = (images as Record<string, unknown>)[key];
        return typeof value === "string" && value ? value : undefined;
      };
      const update: Partial<Draft> = {};
      const thumbnail = path("thumbnail_image");
      const cover = path("cover_image");
      const qr = path("qr_image");
      if (thumbnail && thumbnail !== draftRef.current.thumbnail) update.thumbnail = thumbnail;
      if (cover && cover !== draftRef.current.cover) update.cover = cover;
      if (qr && qr !== draftRef.current.qr) update.qr = qr;
      if (Object.keys(update).length) {
        dirty.current = true;
        updateDraft((old) => ({ ...old, ...update }));
      }
    }
  }, [jobs]);
  const remove = useCallback(
    async (id: string) => {
      await perform(async () => {
        if (dirty.current && stateRef.current && stateRef.current.session_id !== id)
          await api.save(uiPayload());
        const deleted = await api.deleteSession(id);
        if (deleted.current) {
          const [next, config] = await Promise.all([api.state(), api.settings()]);
          setState(next);
          setSettings(config);
          updateDraft({ ...restoreDraft(next, config, false), screen: "sessions" });
          dirty.current = false;
        }
        setSessions(await api.sessions());
      }, "Đã xóa phiên và thư mục của phiên.");
    },
    [perform, uiPayload],
  );
  const setDraft = useCallback((update: Partial<Draft>) => {
    dirty.current = true;
    updateDraft((old) => ({ ...old, ...update }));
  }, []);
  useEffect(() => {
    mounted.current = true;
    void refresh();
    const events = new EventSource("/api/events");
    events.onopen = () => {
      setConnection("connected");
      if (!initialized.current && !actionLock.current) void refresh();
    };
    events.onerror = () => setConnection("reconnecting");
    const receive = (event: MessageEvent) => {
      try {
        const payload = eventSchema.parse(JSON.parse(event.data));
        if (payload.state) applyState(payload.state);
        setJobs(payload.jobs);
        setConnection("connected");
      } catch {
        setError(
          "Dữ liệu cập nhật từ máy chủ không hợp lệ. Hãy tải lại trạng thái.",
        );
      }
    };
    events.addEventListener("update", receive);
    return () => {
      mounted.current = false;
      events.removeEventListener("update", receive);
      events.close();
    };
  }, [refresh, applyState]);
  useEffect(() => {
    const onHash = () => {
      const screen = screenSchema.safeParse(location.hash.slice(1));
      if (screen.success) {
        setDraft({ screen: screen.data });
        window.scrollTo(0, 0);
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [setDraft]);
  useEffect(() => {
    if (
      !initialized.current ||
      !dirty.current ||
      busy ||
      error ||
      connection !== "connected"
    )
      return;
    const timeout = window.setTimeout(() => {
      // Background save: does not set `pending`, so controls stay enabled; perform() waits for it.
      if (actionLock.current || autosave.current) return;
      const revision = draftRef.current;
      autosave.current = (async () => {
        try {
          const saved = await api.save(uiPayload());
          if (revision === draftRef.current) dirty.current = false;
          setState((old) => (old ? { ...old, session_id: saved.id } : old));
          setSessions(await api.sessions());
        } catch (cause) {
          setError(cause instanceof Error ? cause.message : String(cause));
        } finally {
          autosave.current = null;
        }
      })();
    }, 1500);
    return () => window.clearTimeout(timeout);
  }, [draft, busy, error, connection, perform, uiPayload]);
  return {
    state,
    jobs,
    settings,
    sessions,
    draft,
    setDraft,
    busy,
    pending,
    error,
    notice,
    dismissNotice,
    connection,
    run,
    perform,
    refresh,
    save,
    open,
    remove,
  };
}
