import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Media, type Shot } from "./api";
import { formatDuration, timecode } from "./format";

/** Lecteur d'un rush (lit le proxy, jamais l'original). */
export default function Player({
  pid,
  media,
  onMarks,
  shots = [],
  seekRequest,
  onTime,
}: {
  pid: string;
  media: Media;
  onMarks: () => void;
  shots?: Shot[];
  seekRequest?: { t: number; n: number } | null;
  onTime?: (t: number) => void;
}) {
  const ref = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const [markIn, setMarkIn] = useState<number | null>(media.marks.in ?? null);
  const [markOut, setMarkOut] = useState<number | null>(media.marks.out ?? null);
  const [loopSel, setLoopSel] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [peaks, setPeaks] = useState<{ rate: number; peaks: number[] } | null>(null);

  const duration = media.info.duration ?? 0;
  const fps = media.info.fps ?? 30;
  const ready = media.assets.proxy === "done";

  useEffect(() => {
    if (media.assets.waveform === "done") api.waveform(pid, media.id).then(setPeaks).catch(() => setPeaks(null));
  }, [pid, media.id, media.assets.waveform]);

  // Boucle de lecture pour un affichage fluide du timecode
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const el = ref.current;
      if (el) {
        if (loopSel && markIn != null && markOut != null && el.currentTime >= markOut) el.currentTime = markIn;
        setT(el.currentTime);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [loopSel, markIn, markOut]);

  const seek = useCallback(
    (time: number) => {
      const el = ref.current;
      if (el) el.currentTime = Math.max(0, Math.min(duration, time));
    },
    [duration],
  );

  // Demande de positionnement venue d'ailleurs (clic sur un plan, un mot, un résultat de recherche)
  useEffect(() => {
    const el = ref.current;
    if (!seekRequest || !el) return;
    if (el.readyState >= 1) return seek(seekRequest.t);
    // Safari ignore un saut demandé avant le chargement des métadonnées
    const go = () => seek(seekRequest.t);
    el.addEventListener("loadedmetadata", go, { once: true });
    return () => el.removeEventListener("loadedmetadata", go);
  }, [seekRequest, seek, ready]);

  // Position partagée avec le panneau de droite (limitée à ~5 fois par seconde)
  const lastEmit = useRef(-1);
  useEffect(() => {
    if (Math.abs(t - lastEmit.current) >= 0.2) {
      lastEmit.current = t;
      onTime?.(t);
    }
  }, [t, onTime]);

  const toggle = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    if (el.paused) el.play().catch((e: Error) => setError(e.message));
    else el.pause();
  }, []);

  const step = useCallback(
    (frames: number) => {
      const el = ref.current;
      if (!el) return;
      el.pause();
      seek(el.currentTime + frames / fps);
    },
    [fps, seek],
  );

  const saveMarks = useCallback(
    async (i: number | null, o: number | null) => {
      setError(null);
      try {
        const r = await api.setMarks(pid, media.id, i, o);
        setMarkIn(r.in);
        setMarkOut(r.out);
        onMarks();
      } catch (e) {
        setError((e as Error).message);
      }
    },
    [pid, media.id, onMarks],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      if (e.key === " ") {
        e.preventDefault();
        // Sinon le bouton qui a le focus recevrait aussi l'espace et annulerait la lecture
        if (e.target instanceof HTMLButtonElement) e.target.blur();
        toggle();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        step(e.shiftKey ? -Math.round(fps) : -1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        step(e.shiftKey ? Math.round(fps) : 1);
      } else if (e.key === "i" || e.key === "I") saveMarks(ref.current?.currentTime ?? 0, markOut);
      else if (e.key === "o" || e.key === "O") saveMarks(markIn, ref.current?.currentTime ?? 0);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle, step, saveMarks, markIn, markOut, fps]);

  if (media.status !== "ok" && !ready) return <div className="empty error-text">Original introuvable : impossible de préparer la lecture.</div>;
  if (!ready)
    return (
      <div className="empty muted">
        {media.assets.proxy === "error" ? "La préparation de la lecture a échoué (voir Tâches)." : "Préparation du proxy de lecture…"}
      </div>
    );

  const src = api.proxyUrl(pid, media.id);
  const pct = (x: number) => `${duration ? (x / duration) * 100 : 0}%`;

  return (
    <div className="player">
      <div className="screen">
        {media.kind === "image" ? (
          <img src={src} alt={media.filename} />
        ) : media.kind === "audio" ? (
          <>
            <div className="audio-only">♪ {media.filename}</div>
            <audio ref={ref} src={src} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onError={() => setError("Lecture impossible")} />
          </>
        ) : (
          <video
            ref={ref}
            src={src}
            preload="auto"
            playsInline
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onClick={toggle}
            onError={() => setError("Lecture impossible du proxy")}
          />
        )}
      </div>

      {media.kind !== "image" && (
        <>
          <Scrubber duration={duration} t={t} markIn={markIn} markOut={markOut} peaks={peaks} onSeek={seek} pct={pct} shots={shots} />
          <div className="transport">
            <button onClick={() => step(-1)} title="Image précédente (←)">
              ⏮︎
            </button>
            <button className="primary play" onClick={toggle} title="Lecture / pause (espace)">
              {playing ? "❚❚" : "▶"}
            </button>
            <button onClick={() => step(1)} title="Image suivante (→)">
              ⏭︎
            </button>
            <span className="timecode">{timecode(t, fps)}</span>
            <span className="muted small">/ {formatDuration(duration)}</span>
            <span className="spacer" />
            <select
              value={rate}
              onChange={(e) => {
                const r = Number(e.target.value);
                setRate(r);
                if (ref.current) ref.current.playbackRate = r;
              }}
              aria-label="Vitesse"
            >
              {[0.25, 0.5, 1, 1.5, 2].map((r) => (
                <option key={r} value={r}>
                  ×{r}
                </option>
              ))}
            </select>
          </div>
          <div className="marks">
            <button onClick={() => saveMarks(t, markOut)} title="Point d'entrée (I)">
              Entrée [I]
            </button>
            <button onClick={() => saveMarks(markIn, t)} title="Point de sortie (O)">
              Sortie [O]
            </button>
            <span className="small">
              {markIn != null ? timecode(markIn, fps) : "--"} → {markOut != null ? timecode(markOut, fps) : "--"}
              {markIn != null && markOut != null && <span className="muted"> ({formatDuration(markOut - markIn)})</span>}
            </span>
            <label className="small">
              <input
                type="checkbox"
                checked={loopSel}
                disabled={markIn == null || markOut == null}
                onChange={(e) => {
                  setLoopSel(e.target.checked);
                  if (e.target.checked && markIn != null) seek(markIn);
                }}
              />{" "}
              Boucler la sélection
            </label>
            {(markIn != null || markOut != null) && (
              <button className="ghost small" onClick={() => saveMarks(null, null)}>
                Effacer
              </button>
            )}
          </div>
        </>
      )}
      {error && <p className="error-text small">{error}</p>}
      <p className="muted small">Lecture du proxy 720p. Le fichier original n'est jamais lu ni modifié par le lecteur.</p>
    </div>
  );
}

function Scrubber({
  duration,
  t,
  markIn,
  markOut,
  peaks,
  onSeek,
  pct,
  shots,
}: {
  duration: number;
  t: number;
  markIn: number | null;
  markOut: number | null;
  peaks: { rate: number; peaks: number[] } | null;
  onSeek: (t: number) => void;
  pct: (x: number) => string;
  shots: Shot[];
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const dragging = useRef(false);

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth;
    const h = c.clientHeight;
    c.width = w * dpr;
    c.height = h * dpr;
    const ctx = c.getContext("2d")!;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, w, h);
    if (!peaks || peaks.peaks.length === 0) return;
    ctx.fillStyle = "rgba(180, 160, 255, 0.55)";
    const n = peaks.peaks.length;
    for (let x = 0; x < w; x++) {
      const a = Math.floor((x / w) * n);
      const b = Math.max(a + 1, Math.floor(((x + 1) / w) * n));
      let m = 0;
      for (let k = a; k < b && k < n; k++) m = Math.max(m, peaks.peaks[k]);
      const bar = (m / 255) * h;
      ctx.fillRect(x, (h - bar) / 2, 1, Math.max(1, bar));
    }
  }, [peaks]);

  const fromEvent = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    onSeek(((e.clientX - r.left) / r.width) * duration);
  };

  return (
    <div
      className="scrubber"
      onPointerDown={(e) => {
        dragging.current = true;
        e.currentTarget.setPointerCapture(e.pointerId);
        fromEvent(e);
      }}
      onPointerMove={(e) => dragging.current && fromEvent(e)}
      onPointerUp={() => (dragging.current = false)}
      role="slider"
      aria-label="Position de lecture"
      aria-valuemin={0}
      aria-valuemax={duration}
      aria-valuenow={t}
    >
      <canvas ref={canvas} />
      {shots.slice(1).map((s) => (
        <div key={s.id} className="shot-tick" style={{ left: pct(s.start) }} title={`Plan ${s.idx + 1}`} />
      ))}
      {markIn != null && markOut != null && <div className="sel" style={{ left: pct(markIn), width: pct(markOut - markIn) }} />}
      {markIn != null && <div className="mark in" style={{ left: pct(markIn) }} />}
      {markOut != null && <div className="mark out" style={{ left: pct(markOut) }} />}
      <div className="playhead" style={{ left: pct(t) }} />
    </div>
  );
}
