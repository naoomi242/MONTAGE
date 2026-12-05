import { useEffect, useMemo, useRef, useState } from "react";
import { api, type Analysis, type Media, type Marker } from "./api";
import { formatDuration } from "./format";

const STATE_TEXT: Record<string, string> = {
  pending: "En attente (après la préparation du proxy)…",
  running: "Analyse en cours…",
  error: "L'analyse a échoué (voir Tâches → Relancer).",
  cancelled: "Analyse annulée. Bouton « Analyser » en haut pour la relancer.",
  unavailable: "Aucun moteur de transcription installé sur cette machine.",
  none: "Ce média n'a pas de son.",
  "n/a": "Sans objet pour ce type de média.",
};

const FLAG_CLASS: Record<string, string> = {
  flou: "bad",
  sombre: "bad",
  surexpose: "bad",
  tremble: "bad",
  doublon: "warn",
  court: "warn",
  mouvement: "info",
  fixe: "info",
};

export function ShotsPanel({
  pid,
  m,
  a,
  t,
  onSeek,
}: {
  pid: string;
  m: Media;
  a: Analysis | null;
  t: number;
  onSeek: (t: number) => void;
}) {
  const [onlyProblems, setOnlyProblems] = useState(false);
  if (!a || a.state !== "done") return <p className="muted small">{STATE_TEXT[a?.state ?? "pending"] ?? "…"}</p>;
  const bad = (f: string) => FLAG_CLASS[f] === "bad" || f === "doublon";
  const list = a.shots.filter((s) => !onlyProblems || s.flags.some(bad));
  const counts: Record<string, number> = {};
  a.shots.forEach((s) => s.flags.forEach((f) => (counts[f] = (counts[f] ?? 0) + 1)));
  return (
    <div className="shots">
      <p className="small">
        <b>{a.shots.length}</b> plan(s)
        {Object.entries(counts).map(([f, n]) => (
          <span key={f} className={`flag ${FLAG_CLASS[f] ?? ""}`}>
            {a.flag_labels[f] ?? f} ×{n}
          </span>
        ))}
      </p>
      {a.silences.length > 0 && (
        <p className="muted small">
          Silences : {a.silences.length} ({Math.round((a.loudness.silence_ratio ?? 0) * 100)} % du son)
        </p>
      )}
      <label className="muted small">
        <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} /> Seulement les plans à
        problème
      </label>
      {list.map((s) => {
        const current = t >= s.start && t < s.end;
        const kf = s.keyframes[1] ?? s.keyframes[0];
        return (
          <button key={s.id} className={`shot ${current ? "current" : ""}`} onClick={() => onSeek(s.start)} title={metricsTitle(s.metrics)}>
            {kf ? <img src={api.keyframeUrl(pid, m.id, kf.file)} alt="" loading="lazy" /> : <div className="thumb-placeholder" />}
            <span className="shot-info">
              <span className="small">
                Plan {s.idx + 1} · {formatDuration(s.start)} → {formatDuration(s.end)}{" "}
                <span className="muted">({(s.end - s.start).toFixed(1)} s)</span>
              </span>
              <span>
                {s.flags.map((f) => (
                  <span key={f} className={`flag ${FLAG_CLASS[f] ?? ""}`}>
                    {a.flag_labels[f] ?? f}
                  </span>
                ))}
              </span>
            </span>
          </button>
        );
      })}
      <p className="muted small">
        Repérages automatiques, à titre indicatif : rien n'est supprimé. Les seuils seront affinés sur tes vrais rushs.
      </p>
    </div>
  );
}

function metricsTitle(m: Analysis["shots"][number]["metrics"]) {
  return `Netteté ${m.sharpness} · Luminosité ${m.brightness} · Mouvement ${m.motion} · Tremblement ${m.shake}`;
}

const MARKER_LABEL: Record<Marker["type"], string> = { hesitation: "Hésitation", repetition: "Répétition", pause: "Pause" };

export function TranscriptPanel({ a, t, onSeek }: { a: Analysis | null; t: number; onSeek: (t: number) => void }) {
  const [engine, setEngine] = useState<Awaited<ReturnType<typeof api.transcription>> | null>(null);
  const [showMarkers, setShowMarkers] = useState(true);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    api.transcription().then(setEngine);
  }, []);
  const tr = a?.transcript;
  const markerAt = useMemo(() => {
    const map = new Map<number, Marker["type"]>();
    tr?.markers.forEach((mk) => {
      if (mk.type !== "pause") map.set(mk.start, mk.type);
    });
    return map;
  }, [tr]);

  // Garde le mot en cours de lecture visible
  useEffect(() => {
    box.current?.querySelector(".word.now")?.scrollIntoView({ block: "nearest" });
  }, [t]);

  if (!a) return <p className="muted small">…</p>;
  if (a.transcript_state !== "done" || !tr) {
    return (
      <div className="small">
        <p className="muted">{STATE_TEXT[a.transcript_state] ?? "…"}</p>
        {engine && engine.available && engine.downloaded === false && (
          <p className="muted">
            Au premier usage, le modèle Whisper ({engine.model}) est téléchargé une seule fois (≈1,6 Go). Ensuite tout fonctionne hors
            ligne : le son de tes rushs ne quitte jamais ton Mac.
          </p>
        )}
        {engine && !engine.available && <p className="muted">Installe mlx-whisper (Mac M) ou faster-whisper pour activer la transcription.</p>}
      </div>
    );
  }
  if (tr.segments.length === 0) return <p className="muted small">Aucune parole détectée.</p>;
  const counts = { hesitation: 0, repetition: 0, pause: 0 };
  tr.markers.forEach((mk) => counts[mk.type]++);
  return (
    <div className="transcript" ref={box}>
      <p className="muted small">
        {tr.model.split(":")[0]} · {MARKER_LABEL.hesitation} ×{counts.hesitation} · {MARKER_LABEL.repetition} ×{counts.repetition} ·{" "}
        {MARKER_LABEL.pause} ×{counts.pause}{" "}
        <label>
          <input type="checkbox" checked={showMarkers} onChange={(e) => setShowMarkers(e.target.checked)} /> surligner
        </label>
      </p>
      {tr.segments.map((seg, i) => (
        <p key={i} className="segment">
          <button className="ghost tc" onClick={() => onSeek(seg.start)}>
            {formatDuration(seg.start)}
          </button>{" "}
          {seg.words.length > 0
            ? seg.words.map((w, k) => {
                const mk = showMarkers ? markerAt.get(w.s) : undefined;
                const now = t >= w.s && t < w.e;
                return (
                  <span
                    key={k}
                    className={`word ${now ? "now" : ""} ${mk ?? ""} ${w.p < 0.5 ? "unsure" : ""}`}
                    onClick={() => onSeek(w.s)}
                    title={mk ? MARKER_LABEL[mk] : `${formatDuration(w.s)}${w.p < 0.5 ? " · mot incertain" : ""}`}
                  >
                    {w.w}{" "}
                  </span>
                );
              })
            : seg.text}
        </p>
      ))}
      <p className="muted small">Hésitations et répétitions sont seulement signalées : rien n'est coupé automatiquement.</p>
    </div>
  );
}
