// Client de l'API locale du moteur.

export type AssetState = "pending" | "running" | "done" | "error" | "cancelled" | "n/a" | "unavailable" | "none";

export interface MediaInfo {
  kind: "video" | "audio" | "image";
  container: string | null;
  duration: number | null;
  size_bytes: number;
  width: number | null;
  height: number | null;
  display_width: number | null;
  display_height: number | null;
  rotation: number;
  fps: number | null;
  fps_fraction: string | null;
  video_codec: string | null;
  pix_fmt: string | null;
  bit_rate: number | null;
  color_transfer: string | null;
  is_hdr: boolean;
  has_audio: boolean;
  audio_codec: string | null;
  audio_channels: number | null;
  audio_sample_rate: number | null;
  creation_time: string | null;
  camera: string | null;
}

export interface Media {
  id: string;
  path: string;
  filename: string;
  kind: MediaInfo["kind"];
  status: "ok" | "missing" | "changed";
  size_bytes: number;
  imported_at: number;
  info: MediaInfo;
  marks: { in?: number | null; out?: number | null };
  assets: { proxy: AssetState; poster: AssetState; strip: AssetState; waveform: AssetState; analysis: AssetState; transcript: AssetState };
}

export interface Shot {
  id: string;
  idx: number;
  start: number;
  end: number;
  metrics: { sharpness: number; brightness: number; clipped: number; motion: number; shake: number; change: number };
  flags: string[];
  keyframes: { file: string; t: number }[];
  dup_group: string | null;
}

export interface Word {
  w: string;
  s: number;
  e: number;
  p: number;
}

export interface Segment {
  start: number;
  end: number;
  text: string;
  words: Word[];
}

export interface Marker {
  type: "hesitation" | "repetition" | "pause";
  start: number;
  end: number;
  text: string;
}

export interface Analysis {
  state: AssetState;
  transcript_state: AssetState;
  shots: Shot[];
  silences: [number, number][];
  loudness: { silence_ratio?: number };
  transcript: { language: string; model: string; text: string; segments: Segment[]; markers: Marker[] } | null;
  flag_labels: Record<string, string>;
}

export interface Clip {
  id: string;
  media_id: string;
  src_in: number;
  src_out: number;
  speed: number;
  volume: number;
  transition: { type: string; duration?: number } | null;
  zoom: { from: number; to: number } | null;
  focus: { x: number; y: number } | null;
  locked: boolean;
  role: string;
  section?: string | null;
  shot_id?: string | null;
  reason?: string;
}

export interface TText {
  id: string;
  text: string;
  start: number;
  duration: number;
  style: string;
  locked?: boolean;
}

export interface MusicRef {
  track_id: string;
  title: string;
  path: string;
  offset: number;
  volume: number;
  bpm?: number;
  beats?: number[];
  license?: string;
}

export interface Timeline {
  name: string;
  format: { ratio: string; width: number; height: number; fps: number };
  intensity: string;
  profile_id: string | null;
  look: string;
  grain: number;
  vignette: number;
  captions: boolean;
  clips: Clip[];
  texts: TText[];
  music: MusicRef | null;
  notes: string[];
}

export interface Version {
  n: number;
  message: string;
  author: string;
  label: string | null;
  created_at: number;
}

export interface TimelineFull {
  timeline: Timeline;
  meta: { id: string; name: string; head: number; version: number; parent_id: string | null; variant: string | null };
  layout: { id: string; start: number; end: number }[];
  duration: number;
  versions: Version[];
  max_version: number;
  preview: boolean;
  media: Record<string, { filename: string; duration: number }>;
}

export interface TimelineItem {
  id: string;
  name: string;
  head: number;
  max: number;
  ratio: string;
  duration: number;
  clips: number;
  variant: string | null;
  parent_id: string | null;
  updated_at: number;
}

export interface QcCheck {
  name: string;
  ok: boolean;
  warn: boolean;
  detail: string;
}

export interface ExportItem {
  id: string;
  timeline_id: string;
  timeline: string;
  version: number;
  preset: string;
  label: string;
  with_music: boolean;
  status: string;
  path: string | null;
  exists: boolean;
  size: number | null;
  qc: { ok: boolean; checks: QcCheck[] } | null;
  job_id: string | null;
  created_at: number;
}

export interface Track {
  id: string;
  path: string;
  title: string;
  artist: string;
  license: string;
  source_url: string;
  favorite: boolean;
  duration: number;
  bpm: number;
  energy: number;
  n_beats: number;
  exists: boolean;
  uses: number;
  score?: number;
  reasons?: string[];
}

export interface Profile {
  id: string;
  name: string;
  look: string;
  grain: number;
  vignette: number;
  font: string;
  title_color: string;
  accent_color: string;
  intensity: string;
  transitions: string[];
  captions: boolean;
  keywords: string[];
  builtin?: boolean;
  learned: { deleted_flags: Record<string, number>; deleted_categories: Record<string, number>; kept_categories: Record<string, number>; length_factor: number; edits: number };
}

export interface Trend {
  id: string;
  platform: string;
  kind: string;
  title: string;
  source_url: string;
  notes: string;
  tags: string[];
  observed_on: string;
  origin: string;
  stats: Record<string, number>;
  compat: { score: number; common: string[] };
}

export interface AiStatus {
  ollama: boolean;
  models: string[];
  text_model: string;
  text_ready: boolean;
  vision_model: string;
  vision_ready: boolean;
  sizes: Record<string, string>;
  pulls: Record<string, { state: string; progress: number; message: string }>;
}

export interface ShotHit {
  media_id: string;
  filename: string;
  shot_id: string;
  idx: number;
  start: number;
  end: number;
  category: string;
  description: string | null;
  score: number;
  keyframe: string | null;
}

export interface SearchHit {
  media_id: string;
  filename: string;
  start: number;
  end: number;
  text: string;
}

export interface ProjectSummary {
  id: string;
  name: string;
  path: string;
  created_at: number;
  updated_at: number;
  media_count: number;
  media_problems: number;
}

export interface RecentProject {
  id: string;
  name: string;
  path: string;
  opened_at: number;
  exists: boolean;
  open: boolean;
}

export interface Job {
  id: string;
  type: string;
  media_id: string | null;
  status: "pending" | "running" | "done" | "error" | "cancelled";
  progress: number;
  message: string | null;
  error: string | null;
  attempts: number;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
}

export interface FsEntry {
  name: string;
  path: string;
  dir: boolean;
  project: boolean;
  size: number | null;
}

export interface FsListing {
  path: string;
  parent: string | null;
  entries: FsEntry[];
  home: string;
  shortcuts: { name: string; path: string }[];
}

export interface LogEntry {
  id: number;
  ts: number;
  level: string;
  action: string;
  message: string;
}

export class ApiError extends Error {}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* corps non JSON */
    }
    throw new ApiError(detail);
  }
  return res.json() as Promise<T>;
}

const P = (pid: string) => `/api/projects/${pid}`;

export const api = {
  health: () => call<{ ok: boolean; version: string; projects_dir: string; capabilities: Record<string, boolean> }>("GET", "/api/health"),
  projects: () => call<{ recent: RecentProject[]; default_parent: string }>("GET", "/api/projects"),
  createProject: (name: string, parent?: string) => call<ProjectSummary>("POST", "/api/projects", { name, parent }),
  openProject: (path: string) => call<ProjectSummary>("POST", "/api/projects/open", { path }),
  forgetProject: (path: string) => call<{ ok: boolean }>("POST", "/api/projects/forget", { path }),
  project: (pid: string) => call<ProjectSummary>("GET", P(pid)),
  renameProject: (pid: string, name: string) => call<ProjectSummary>("PATCH", P(pid), { name }),
  closeProject: (pid: string) => call<{ ok: boolean }>("POST", `${P(pid)}/close`),
  log: (pid: string) => call<LogEntry[]>("GET", `${P(pid)}/log`),
  media: (pid: string) => call<Media[]>("GET", `${P(pid)}/media`),
  mediaOne: (pid: string, mid: string) => call<Media>("GET", `${P(pid)}/media/${mid}`),
  importPaths: (pid: string, paths: string[]) => call<{ job_id: string }>("POST", `${P(pid)}/import`, { paths, recursive: true }),
  removeMedia: (pid: string, mid: string) => call<{ ok: boolean }>("DELETE", `${P(pid)}/media/${mid}`),
  relink: (pid: string, mid: string, path: string) => call<{ relinked: number }>("POST", `${P(pid)}/media/${mid}/relink`, { path }),
  relinkSearch: (pid: string, path: string) => call<{ relinked: number; still_missing: number }>("POST", `${P(pid)}/relink-search`, { path }),
  setMarks: (pid: string, mid: string, mark_in: number | null, mark_out: number | null) =>
    call<{ in: number | null; out: number | null }>("PUT", `${P(pid)}/media/${mid}/marks`, { mark_in, mark_out }),
  jobs: (pid: string) => call<Job[]>("GET", `${P(pid)}/jobs`),
  cancelJob: (pid: string, jid: string) => call<{ ok: boolean }>("POST", `${P(pid)}/jobs/${jid}/cancel`),
  retryJob: (pid: string, jid: string) => call<{ ok: boolean }>("POST", `${P(pid)}/jobs/${jid}/retry`),
  fsList: (path?: string) => call<FsListing>("GET", `/api/fs/list${path ? `?path=${encodeURIComponent(path)}` : ""}`),
  proxyUrl: (pid: string, mid: string) => `${P(pid)}/media/${mid}/proxy`,
  posterUrl: (pid: string, mid: string) => `${P(pid)}/media/${mid}/poster`,
  stripUrl: (pid: string, mid: string) => `${P(pid)}/media/${mid}/strip`,
  analysis: (pid: string, mid: string) => call<Analysis>("GET", `${P(pid)}/media/${mid}/analysis`),
  keyframeUrl: (pid: string, mid: string, file: string) => `${P(pid)}/media/${mid}/keyframes/${file}`,
  analyzeAll: (pid: string) => call<{ analyze: number; transcribe: number }>("POST", `${P(pid)}/analyze`),
  search: (pid: string, q: string) => call<SearchHit[]>("GET", `${P(pid)}/search?q=${encodeURIComponent(q)}`),
  transcription: () => call<{ available: boolean; engine: string | null; model: string | null; downloaded?: boolean }>("GET", "/api/transcription"),
  searchShots: (pid: string, q: string) => call<ShotHit[]>("GET", `${P(pid)}/search/shots?q=${encodeURIComponent(q)}`),
  aiStatus: () => call<AiStatus>("GET", "/api/ai/status"),
  aiPull: (model: string) => call<{ started: boolean }>("POST", "/api/ai/pull", { model }),
  profiles: () =>
    call<{ profiles: Profile[]; default: string; looks: Record<string, string>; transitions: Record<string, string>; intensities: Record<string, string> }>(
      "GET",
      "/api/profiles",
    ),
  createProfile: (fields: Partial<Profile>) => call<Profile>("POST", "/api/profiles", fields),
  saveProfile: (id: string, fields: Partial<Profile>) => call<Profile>("PATCH", `/api/profiles/${id}`, fields),
  deleteProfile: (id: string) => call<{ ok: boolean }>("DELETE", `/api/profiles/${id}`),
  defaultProfile: (id: string) => call<{ ok: boolean }>("POST", `/api/profiles/${id}/default`),
  resetLearning: (id: string) => call<{ ok: boolean }>("POST", `/api/profiles/${id}/reset-learning`),
  music: () => call<{ tracks: Track[]; busy: boolean }>("GET", "/api/music"),
  musicAdd: (paths: string[]) => call<{ started: boolean }>("POST", "/api/music/add", { paths }),
  musicEdit: (id: string, fields: Partial<Track>) => call<Track>("PATCH", `/api/music/${id}`, fields),
  musicDelete: (id: string) => call<{ ok: boolean }>("DELETE", `/api/music/${id}`),
  musicAudioUrl: (id: string) => `/api/music/${id}/audio`,
  musicSuggest: (intensity: string, duration: number) => call<Track[]>("GET", `/api/music/suggest?intensity=${intensity}&duration=${duration}`),
  trends: (profileId?: string) =>
    call<{ trends: Trend[]; settings: { youtube_key_set: boolean; region: string }; platforms: Record<string, string>; kinds: Record<string, string> }>(
      "GET",
      `/api/trends${profileId ? `?profile_id=${profileId}` : ""}`,
    ),
  trendAdd: (fields: Partial<Trend>) => call<Trend>("POST", "/api/trends", fields),
  trendDelete: (id: string) => call<{ ok: boolean }>("DELETE", `/api/trends/${id}`),
  trendSettings: (key: string | null, region: string) => call<{ youtube_key_set: boolean }>("PUT", "/api/trends/settings", { key, region }),
  trendYoutube: () => call<{ added: number }>("POST", "/api/trends/youtube"),
  presets: () => call<Record<string, { label: string; ratio: string | null }>>("GET", "/api/presets"),
  timelines: (pid: string) => call<TimelineItem[]>("GET", `${P(pid)}/timelines`),
  autoEdit: (pid: string, body: Record<string, unknown>) => call<{ job_id: string }>("POST", `${P(pid)}/timelines/auto`, body),
  timeline: (pid: string, tid: string, version?: number) =>
    call<TimelineFull>("GET", `${P(pid)}/timelines/${tid}${version ? `?version=${version}` : ""}`),
  deleteTimeline: (pid: string, tid: string) => call<{ ok: boolean }>("DELETE", `${P(pid)}/timelines/${tid}`),
  ops: (pid: string, tid: string, ops: Record<string, unknown>[], message: string) =>
    call<{ version: number; changes: string[] }>("POST", `${P(pid)}/timelines/${tid}/ops`, { ops, message }),
  undo: (pid: string, tid: string) => call<{ version: number }>("POST", `${P(pid)}/timelines/${tid}/undo`),
  redo: (pid: string, tid: string) => call<{ version: number }>("POST", `${P(pid)}/timelines/${tid}/redo`),
  restore: (pid: string, tid: string, n: number) => call<{ version: number }>("POST", `${P(pid)}/timelines/${tid}/restore`, { n }),
  labelVersion: (pid: string, tid: string, n: number, label: string) => call<{ ok: boolean }>("POST", `${P(pid)}/timelines/${tid}/label`, { n, label }),
  chat: (pid: string, tid: string, text: string) =>
    call<{ ok: boolean; reply: string; changes?: string[]; version?: number; source?: string }>("POST", `${P(pid)}/timelines/${tid}/chat`, { text }),
  setMusic: (pid: string, tid: string, track_id: string) => call<{ version: number }>("POST", `${P(pid)}/timelines/${tid}/music`, { track_id }),
  variant: (pid: string, tid: string, ratio: string) => call<{ timeline_id: string }>("POST", `${P(pid)}/timelines/${tid}/variant`, { ratio }),
  preview: (pid: string, tid: string) => call<{ ready?: boolean; job_id?: string }>("POST", `${P(pid)}/timelines/${tid}/preview`),
  previewUrl: (pid: string, tid: string, version: number) => `${P(pid)}/timelines/${tid}/preview.mp4?version=${version}`,
  exportTimeline: (pid: string, tid: string, presets: string[], with_music: boolean) =>
    call<{ export_ids: string[] }>("POST", `${P(pid)}/timelines/${tid}/export`, { presets, with_music }),
  exports: (pid: string) => call<ExportItem[]>("GET", `${P(pid)}/exports`),
  exportFileUrl: (pid: string, eid: string) => `${P(pid)}/exports/${eid}/file`,
  revealExport: (pid: string, eid: string) => call<{ ok: boolean; path?: string }>("POST", `${P(pid)}/exports/${eid}/reveal`),
  deleteExport: (pid: string, eid: string) => call<{ ok: boolean }>("DELETE", `${P(pid)}/exports/${eid}`),
  waveform: (pid: string, mid: string) => call<{ rate: number; peaks: number[] }>("GET", `${P(pid)}/media/${mid}/waveform`),
};

export type EngineEvent =
  | { event: "job"; project_id: string; job: Job }
  | { event: "media"; project_id: string; media_id: string }
  | { event: "media_removed"; project_id: string; media_id: string }
  | { event: "timeline"; project_id: string; timeline_id: string }
  | { event: "preview"; project_id: string; timeline_id: string; version: number }
  | { event: "export"; project_id: string; export_id: string }
  | { event: "music"; project_id?: undefined; state: string; progress?: number; message?: string; added?: number; failed?: number; skipped?: number }
  | { event: "model"; project_id?: undefined; model: string; state: string; progress: number; message: string };

/** Connexion WebSocket aux événements du moteur, avec reconnexion automatique. */
export function subscribeEvents(onEvent: (e: EngineEvent) => void, onStatus: (connected: boolean) => void): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let retry: ReturnType<typeof setTimeout> | undefined;
  const connect = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/api/events`);
    ws.onopen = () => onStatus(true);
    ws.onmessage = (m) => onEvent(JSON.parse(m.data));
    ws.onclose = () => {
      onStatus(false);
      if (!closed) retry = setTimeout(connect, 1500);
    };
  };
  connect();
  return () => {
    closed = true;
    clearTimeout(retry);
    ws?.close();
  };
}
