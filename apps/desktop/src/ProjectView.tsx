import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ShotsPanel, TranscriptPanel } from "./AnalysisPanels";
import { api, subscribeEvents, type Analysis, type Job, type LogEntry, type Media, type ProjectSummary, type SearchHit } from "./api";
import FileBrowser from "./FileBrowser";
import { formatBytes, formatDate, formatDuration, JOB_LABELS } from "./format";
import Player from "./Player";
import MontageView from "./MontageView";
import { MusicView, SettingsView, TrendsView } from "./LibraryViews";

type Filter = "all" | "video" | "audio" | "image" | "problems";
type Sort = "imported" | "name" | "duration";

export default function ProjectView({ initial, onClose }: { initial: ProjectSummary; onClose: () => void }) {
  const pid = initial.id;
  const [project, setProject] = useState(initial);
  const [media, setMedia] = useState<Media[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("imported");
  const [search, setSearch] = useState("");
  const [browser, setBrowser] = useState<null | "import" | "relink-folder">(null);
  const [connected, setConnected] = useState(true);
  const [bottomTab, setBottomTab] = useState<"jobs" | "log">("jobs");
  const [log, setLog] = useState<LogEntry[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const refreshTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [seekRequest, setSeekRequest] = useState<{ t: number; n: number } | null>(null);
  const [playhead, setPlayhead] = useState(0);
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [view, setView] = useState<"rushs" | "montage" | "musique" | "tendances" | "reglages">("rushs");

  const refresh = useCallback(() => {
    api.media(pid).then(setMedia);
    api.jobs(pid).then(setJobs);
    api.project(pid).then(setProject);
  }, [pid]);

  useEffect(refresh, [refresh]);

  useEffect(
    () =>
      subscribeEvents(
        (e) => {
          if (e.project_id !== pid) return;
          if (e.event !== "job" && e.event !== "media" && e.event !== "media_removed") return;
          if (e.event === "job") {
            setJobs((prev) => {
              const i = prev.findIndex((j) => j.id === e.job.id);
              if (i === -1) return [e.job, ...prev];
              const next = prev.slice();
              next[i] = e.job;
              return next;
            });
          } else {
            // Regroupe les rafales d'événements en un seul rechargement
            clearTimeout(refreshTimer.current);
            refreshTimer.current = setTimeout(() => {
              api.media(pid).then(setMedia);
              api.project(pid).then(setProject);
            }, 200);
          }
        },
        (ok) => {
          setConnected(ok);
          if (ok) refresh();
        },
      ),
    [pid, refresh],
  );

  useEffect(() => {
    if (bottomTab === "log") api.log(pid).then(setLog);
  }, [bottomTab, pid, jobs.length]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    let list = media.filter((m) => {
      if (filter === "problems" ? m.status === "ok" : filter !== "all" && m.kind !== filter) return false;
      return !q || m.filename.toLowerCase().includes(q) || m.path.toLowerCase().includes(q);
    });
    if (sort === "name") list = [...list].sort((a, b) => a.filename.localeCompare(b.filename, "fr"));
    if (sort === "duration") list = [...list].sort((a, b) => (b.info.duration ?? 0) - (a.info.duration ?? 0));
    return list;
  }, [media, filter, sort, search]);

  const selected = media.find((m) => m.id === selectedId) ?? null;

  // Analyse du rush sélectionné, rechargée quand son état change
  const aState = selected ? `${selected.id}:${selected.assets.analysis}:${selected.assets.transcript}` : "";
  useEffect(() => {
    if (!selectedId) return setAnalysis(null);
    let stale = false;
    api.analysis(pid, selectedId).then((a) => !stale && setAnalysis(a)).catch(() => !stale && setAnalysis(null));
    return () => {
      stale = true;
    };
  }, [pid, selectedId, aState]);

  // Recherche dans ce qui est dit (transcriptions)
  useEffect(() => {
    const q = search.trim();
    if (q.length < 2) return setHits([]);
    const timer = setTimeout(() => api.search(pid, q).then(setHits).catch(() => setHits([])), 250);
    return () => clearTimeout(timer);
  }, [pid, search, media]);

  const seekTo = useCallback((mid: string, t: number) => {
    setSelectedId(mid);
    setSeekRequest({ t, n: Date.now() });
  }, []);
  const active = jobs.filter((j) => j.status === "running" || j.status === "pending");
  const failed = jobs.filter((j) => j.status === "error");
  const totalDuration = media.reduce((s, m) => s + (m.info.duration ?? 0), 0);
  const totalSize = media.reduce((s, m) => s + m.size_bytes, 0);

  const doImport = async (paths: string[]) => {
    setBrowser(null);
    try {
      await api.importPaths(pid, paths);
      setNotice("Import lancé : les rushs apparaissent au fur et à mesure.");
      setBottomTab("jobs");
    } catch (e) {
      setNotice((e as Error).message);
    }
  };

  return (
    <div className="project">
      <header className="topbar">
        <button className="ghost" onClick={onClose} title="Fermer le projet">
          ← Projets
        </button>
        <EditableName value={project.name} onSave={(n) => api.renameProject(pid, n).then(setProject)} />
        <span className="muted small">
          {project.media_count} média(s) · {formatDuration(totalDuration)} · {formatBytes(totalSize)}
        </span>
        <span className="spacer" />
        {!connected && <span className="badge warn">Moteur déconnecté…</span>}
        <span className="badge ok" title="Chaque modification est enregistrée immédiatement">
          Sauvegarde automatique
        </span>
        <button
          onClick={async () => {
            try {
              const r = await api.analyzeAll(pid);
              setNotice(
                r.analyze + r.transcribe === 0
                  ? "Tout est déjà analysé."
                  : `Analyse lancée : ${r.analyze} rush(s) à découper, ${r.transcribe} à transcrire. Tout reste sur ton Mac.`,
              );
            } catch (e) {
              setNotice((e as Error).message);
            }
          }}
          title="Découpe en plans, qualité, doublons, silences et transcription des rushs qui ne l'ont pas encore été"
        >
          Analyser le projet
        </button>
        <button className="primary" onClick={() => setBrowser("import")}>
          + Importer des rushs
        </button>
      </header>

      {notice && (
        <div className="notice" onClick={() => setNotice(null)}>
          {notice} <span className="muted small">(cliquer pour masquer)</span>
        </div>
      )}

      <nav className="views">
        {(
          [
            ["rushs", "Rushs"],
            ["montage", "Montage"],
            ["musique", "Musique"],
            ["tendances", "Tendances"],
            ["reglages", "Réglages IA"],
          ] as const
        ).map(([k, l]) => (
          <button key={k} className={view === k ? "on" : ""} onClick={() => setView(k)}>
            {l}
          </button>
        ))}
      </nav>

      {view === "montage" && <MontageView pid={pid} media={media} jobs={jobs} />}
      {view === "musique" && <MusicView />}
      {view === "tendances" && <TrendsView />}
      {view === "reglages" && <SettingsView />}

      <div className="workspace" hidden={view !== "rushs"}>
        <aside className="library">
          <div className="library-tools">
            <input placeholder="Rechercher un fichier ou une phrase dite…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Rechercher" />
            <div className="chips">
              {(
                [
                  ["all", "Tous"],
                  ["video", "Vidéos"],
                  ["audio", "Audio"],
                  ["image", "Images"],
                  ["problems", "Problèmes"],
                ] as [Filter, string][]
              ).map(([k, label]) => (
                <button key={k} className={`chip ${filter === k ? "on" : ""}`} onClick={() => setFilter(k)}>
                  {label}
                </button>
              ))}
            </div>
            <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Trier">
              <option value="imported">Ordre d'import</option>
              <option value="name">Nom</option>
              <option value="duration">Durée</option>
            </select>
          </div>
          {hits.length > 0 && (
            <div className="hits">
              <p className="muted small">Dans ce qui est dit ({hits.length})</p>
              {hits.slice(0, 30).map((h, i) => (
                <button key={i} className="hit" onClick={() => seekTo(h.media_id, h.start)}>
                  <span className="muted small">
                    {h.filename} · {formatDuration(h.start)}
                  </span>
                  <span className="small">{h.text}</span>
                </button>
              ))}
            </div>
          )}
          {media.length === 0 ? (
            <div className="empty">
              <p>Aucun rush dans ce projet.</p>
              <button className="primary" onClick={() => setBrowser("import")}>
                Importer des rushs
              </button>
            </div>
          ) : (
            <div className="grid">
              {visible.map((m) => (
                <MediaCard key={m.id} pid={pid} m={m} selected={m.id === selectedId} onSelect={() => {
                    setSeekRequest(null);
                    setSelectedId(m.id);
                  }} />
              ))}
            </div>
          )}
        </aside>

        <main className="viewer">
          {selected ? (
            <Player
              key={selected.id}
              pid={pid}
              media={selected}
              onMarks={refresh}
              shots={analysis?.shots}
              seekRequest={seekRequest}
              onTime={setPlayhead}
            />
          ) : (
            <div className="empty muted">Sélectionne un rush pour le visionner.</div>
          )}
        </main>

        <aside className="details">
          {selected ? (
            <Details
              pid={pid}
              m={selected}
              analysis={analysis}
              t={playhead}
              onSeek={(t) => seekTo(selected.id, t)}
              onRelinkFolder={() => setBrowser("relink-folder")}
              onRemoved={() => {
                setSelectedId(null);
                refresh();
              }}
            />
          ) : (
            <p className="muted">Aucun média sélectionné.</p>
          )}
        </aside>
      </div>

      <section className="bottom">
        <div className="tabs">
          <button className={bottomTab === "jobs" ? "on" : ""} onClick={() => setBottomTab("jobs")}>
            Tâches {active.length > 0 && <span className="badge">{active.length} en cours</span>}
            {failed.length > 0 && <span className="badge err">{failed.length} en échec</span>}
          </button>
          <button className={bottomTab === "log" ? "on" : ""} onClick={() => setBottomTab("log")}>
            Journal
          </button>
        </div>
        {bottomTab === "jobs" ? <JobsList pid={pid} jobs={jobs} media={media} /> : <LogList log={log} />}
      </section>

      {browser === "import" && (
        <FileBrowser mode="import" title="Importer des rushs" onCancel={() => setBrowser(null)} onConfirm={doImport} />
      )}
      {browser === "relink-folder" && (
        <FileBrowser
          mode="folder"
          title="Chercher les originaux manquants dans…"
          onCancel={() => setBrowser(null)}
          onConfirm={async ([path]) => {
            setBrowser(null);
            try {
              const r = await api.relinkSearch(pid, path);
              setNotice(`${r.relinked} original(aux) retrouvé(s), ${r.still_missing} encore manquant(s).`);
              refresh();
            } catch (e) {
              setNotice((e as Error).message);
            }
          }}
        />
      )}
    </div>
  );
}

function EditableName({ value, onSave }: { value: string; onSave: (v: string) => Promise<unknown> }) {
  const [editing, setEditing] = useState(false);
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  if (!editing)
    return (
      <h1 className="project-name" title="Cliquer pour renommer" onClick={() => setEditing(true)}>
        {value}
      </h1>
    );
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (v.trim()) onSave(v.trim()).then(() => setEditing(false));
      }}
    >
      <input autoFocus value={v} onChange={(e) => setV(e.target.value)} onBlur={() => setEditing(false)} aria-label="Nom du projet" />
    </form>
  );
}

function MediaCard({ pid, m, selected, onSelect }: { pid: string; m: Media; selected: boolean; onSelect: () => void }) {
  const [hover, setHover] = useState<number | null>(null);
  const hasStrip = m.assets.strip === "done";
  const preparing = ["pending", "running"].includes(m.assets.proxy);
  return (
    <button
      className={`media-card ${selected ? "selected" : ""} ${m.status !== "ok" ? "problem" : ""}`}
      onClick={onSelect}
      onMouseMove={(e) => {
        if (!hasStrip) return;
        const r = e.currentTarget.getBoundingClientRect();
        setHover(Math.min(9, Math.max(0, Math.floor(((e.clientX - r.left) / r.width) * 10))));
      }}
      onMouseLeave={() => setHover(null)}
      title={m.path}
    >
      <div className="thumb">
        {hover !== null && hasStrip ? (
          <div className="strip" style={{ backgroundImage: `url(${api.stripUrl(pid, m.id)})`, backgroundPosition: `${(hover / 9) * 100}% 0` }} />
        ) : m.assets.poster === "done" ? (
          <img src={api.posterUrl(pid, m.id)} alt="" loading="lazy" />
        ) : (
          <div className="thumb-placeholder">{m.kind === "audio" ? "♪" : "…"}</div>
        )}
        {m.info.duration != null && <span className="duration">{formatDuration(m.info.duration)}</span>}
        {m.info.is_hdr && <span className="tag hdr">HDR</span>}
      </div>
      <div className="card-label">
        <span className="filename">{m.filename}</span>
        <span className="muted small">
          {m.status === "missing" ? (
            <span className="error-text">Original introuvable</span>
          ) : m.status === "changed" ? (
            <span className="error-text">Original modifié</span>
          ) : preparing ? (
            "Préparation…"
          ) : m.assets.proxy === "error" ? (
            <span className="error-text">Erreur de proxy</span>
          ) : m.kind === "audio" ? (
            "Audio"
          ) : (
            `${m.info.display_width}×${m.info.display_height}${m.info.fps ? ` · ${m.info.fps} i/s` : ""}`
          )}
        </span>
      </div>
    </button>
  );
}

function Details({
  pid,
  m,
  analysis,
  t,
  onSeek,
  onRelinkFolder,
  onRemoved,
}: {
  pid: string;
  m: Media;
  analysis: Analysis | null;
  t: number;
  onSeek: (t: number) => void;
  onRelinkFolder: () => void;
  onRemoved: () => void;
}) {
  const [tab, setTab] = useState<"info" | "shots" | "transcript">("info");
  const head = (
    <>
      <h2 className="filename">{m.filename}</h2>
      <div className="tabs details-tabs">
        <button className={tab === "info" ? "on" : ""} onClick={() => setTab("info")}>
          Infos
        </button>
        <button className={tab === "shots" ? "on" : ""} onClick={() => setTab("shots")} disabled={m.kind === "image"}>
          Plans{analysis?.shots.length ? ` (${analysis.shots.length})` : ""}
        </button>
        <button className={tab === "transcript" ? "on" : ""} onClick={() => setTab("transcript")} disabled={!m.info.has_audio}>
          Transcription
        </button>
      </div>
    </>
  );
  if (tab === "shots")
    return (
      <div className="details-inner">
        {head}
        <ShotsPanel pid={pid} m={m} a={analysis} t={t} onSeek={onSeek} />
      </div>
    );
  if (tab === "transcript")
    return (
      <div className="details-inner">
        {head}
        <TranscriptPanel a={analysis} t={t} onSeek={onSeek} />
      </div>
    );
  const i = m.info;
  const rows: [string, string][] = [
    ["Type", { video: "Vidéo", audio: "Audio", image: "Image" }[m.kind]],
    ["Durée", formatDuration(i.duration)],
    ["Taille", formatBytes(m.size_bytes)],
    ["Dimensions", i.width ? `${i.display_width}×${i.display_height}${i.rotation ? ` (rotation ${i.rotation}°)` : ""}` : "—"],
    ["Cadence", i.fps ? `${i.fps} i/s (${i.fps_fraction})` : "—"],
    ["Codec vidéo", i.video_codec ? `${i.video_codec}${i.pix_fmt ? ` · ${i.pix_fmt}` : ""}` : "—"],
    ["Couleur", i.is_hdr ? `HDR (${i.color_transfer})` : i.color_transfer ?? "SDR"],
    ["Audio", i.has_audio ? `${i.audio_codec} · ${i.audio_channels} canal(aux) · ${i.audio_sample_rate} Hz` : "Aucun"],
    ["Débit", i.bit_rate ? `${(i.bit_rate / 1e6).toFixed(1)} Mb/s` : "—"],
    ["Format", m.filename.includes(".") ? m.filename.split(".").pop()!.toUpperCase() : (i.container ?? "—")],
    ["Appareil", i.camera ?? "—"],
    ["Date de tournage", i.creation_time ?? "—"],
    ["Importé le", formatDate(m.imported_at)],
  ];
  return (
    <div className="details-inner">
      {head}
      {m.status !== "ok" && (
        <div className="alert">
          <p>{m.status === "missing" ? "Le fichier original n'est plus à cet emplacement (disque débranché, fichier déplacé ?)." : "Le fichier original a changé depuis l'import."}</p>
          <button onClick={onRelinkFolder}>Chercher dans un dossier…</button>
        </div>
      )}
      <dl>
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <p className="muted small path">{m.path}</p>
      <h3>Fichiers de travail</h3>
      <ul className="assets">
        {(Object.entries(m.assets) as [string, string][]).map(([k, s]) => (
          <li key={k}>
            <span>{
                {
                  proxy: "Proxy de lecture",
                  poster: "Vignette",
                  strip: "Planche",
                  waveform: "Forme d'onde",
                  analysis: "Analyse des plans",
                  transcript: "Transcription",
                }[k]
              }</span>
            <span className={`state ${s}`}>{STATE_LABELS[s] ?? s}</span>
          </li>
        ))}
      </ul>
      <button
        className="danger ghost"
        onClick={async () => {
          if (confirm(`Retirer « ${m.filename} » du projet ?\n\nLe fichier original sur ton disque n'est PAS supprimé.`)) {
            await api.removeMedia(pid, m.id);
            onRemoved();
          }
        }}
      >
        Retirer du projet
      </button>
    </div>
  );
}

const STATE_LABELS: Record<string, string> = {
  pending: "en attente",
  running: "en cours",
  done: "prêt",
  error: "erreur",
  cancelled: "annulé",
  "n/a": "sans objet",
  unavailable: "indisponible",
  none: "pas de son",
};

const JOB_STATUS: Record<Job["status"], string> = {
  pending: "En attente",
  running: "En cours",
  done: "Terminé",
  error: "Échec",
  cancelled: "Annulé",
};

function JobsList({ pid, jobs, media }: { pid: string; jobs: Job[]; media: Media[] }) {
  const names = useMemo(() => Object.fromEntries(media.map((m) => [m.id, m.filename])), [media]);
  const [showDone, setShowDone] = useState(false);
  const order = { running: 0, error: 1, pending: 2, cancelled: 3, done: 4 } as const;
  const list = jobs.filter((j) => showDone || j.status !== "done").sort((a, b) => order[a.status] - order[b.status] || b.created_at - a.created_at);
  return (
    <div className="jobs">
      <label className="muted small">
        <input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} /> Afficher les tâches terminées
      </label>
      {list.length === 0 && <p className="muted small">Aucune tâche en cours.</p>}
      {list.slice(0, 200).map((j) => (
        <div key={j.id} className={`job ${j.status}`}>
          <span className="job-type">{JOB_LABELS[j.type] ?? j.type}</span>
          <span className="job-target muted small">{j.media_id ? names[j.media_id] ?? "" : j.message ?? ""}</span>
          <div className="progress">
            <div style={{ width: `${Math.round(j.progress * 100)}%` }} />
          </div>
          <span className="small">{j.status === "running" ? `${Math.round(j.progress * 100)} %` : JOB_STATUS[j.status]}</span>
          {j.error && <span className="error-text small job-error" title={j.error}>{j.error}</span>}
          {(j.status === "pending" || j.status === "running") && (
            <button className="ghost small" onClick={() => api.cancelJob(pid, j.id)}>
              Annuler
            </button>
          )}
          {(j.status === "error" || j.status === "cancelled") && (
            <button className="ghost small" onClick={() => api.retryJob(pid, j.id)}>
              Relancer
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

function LogList({ log }: { log: LogEntry[] }) {
  return (
    <div className="log">
      {log.length === 0 && <p className="muted small">Journal vide.</p>}
      {log.map((e) => (
        <div key={e.id} className={`log-row ${e.level}`}>
          <span className="muted small">{formatDate(e.ts)}</span>
          <span className="small">{e.message}</span>
        </div>
      ))}
    </div>
  );
}
