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
  waveform: (pid: string, mid: string) => call<{ rate: number; peaks: number[] }>("GET", `${P(pid)}/media/${mid}/waveform`),
};

export type EngineEvent =
  | { event: "job"; project_id: string; job: Job }
  | { event: "media"; project_id: string; media_id: string }
  | { event: "media_removed"; project_id: string; media_id: string };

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
