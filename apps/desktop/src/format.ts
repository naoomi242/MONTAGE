export function formatBytes(n: number | null | undefined): string {
  if (n == null) return "—";
  const units = ["o", "Ko", "Mo", "Go", "To"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
}

export function formatDuration(s: number | null | undefined): string {
  if (s == null || !isFinite(s)) return "—";
  const total = Math.max(0, s);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = Math.floor(total % 60);
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
}

/** Timecode HH:MM:SS:FF à la cadence du média. */
export function timecode(t: number, fps: number | null | undefined): string {
  const f = fps && fps > 0 ? fps : 30;
  const frames = Math.round(Math.max(0, t) * f);
  const nominal = Math.round(f);
  const ff = frames % nominal;
  const totalSec = Math.floor(frames / nominal);
  const hh = Math.floor(totalSec / 3600);
  const mm = Math.floor((totalSec % 3600) / 60);
  const ss = totalSec % 60;
  const p = (x: number) => String(x).padStart(2, "0");
  return `${p(hh)}:${p(mm)}:${p(ss)}:${p(ff)}`;
}

export function formatDate(ts: number): string {
  return new Date(ts * 1000).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
}

export const JOB_LABELS: Record<string, string> = {
  import: "Import",
  poster: "Vignette",
  proxy: "Proxy",
  strip: "Planche de vignettes",
  waveform: "Forme d'onde",
  analyze: "Analyse des plans",
  transcribe: "Transcription",
  describe: "Description des plans",
  autoedit: "Montage automatique",
  preview: "Aperçu du montage",
  export: "Export",
};
