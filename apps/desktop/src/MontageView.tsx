import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  subscribeEvents,
  type AiStatus,
  type Clip,
  type ExportItem,
  type Job,
  type Media,
  type Profile,
  type ShotHit,
  type TimelineFull,
  type TimelineItem,
  type Track,
  type TText,
} from "./api";
import { formatBytes, formatDate, formatDuration } from "./format";

const INTENSITY: Record<string, string> = { minimal: "Minimal", balanced: "Équilibré", creative: "Créatif" };
const TRANS: Record<string, string> = {
  cut: "Coupe franche",
  fade: "Fondu enchaîné",
  fadeblack: "Fondu au noir",
  flash: "Flash blanc",
  zoom: "Zoom",
  whip: "Filé",
  slide: "Glissé",
  circle: "Cercle",
};
const LOOKS: Record<string, string> = {
  naturel: "Naturel",
  chaud: "Chaud",
  froid: "Froid",
  cinema: "Cinéma",
  vif: "Vif",
  pastel: "Pastel",
  noir_et_blanc: "Noir et blanc",
};
const SECTION: Record<string, string> = { intro: "Intro", build: "Montée", climax: "Climax", outro: "Fin" };
const TEXT_STYLES: Record<string, string> = { title: "Titre", section: "Intertitre", lower: "Bas de l'écran", end: "Fin", free: "Libre" };

export default function MontageView({ pid, media, jobs }: { pid: string; media: Media[]; jobs: Job[] }) {
  const [list, setList] = useState<TimelineItem[]>([]);
  const [tid, setTid] = useState<string | null>(null);
  const [data, setData] = useState<TimelineFull | null>(null);
  const [creating, setCreating] = useState(false);
  const [sel, setSel] = useState<{ kind: "clip" | "text"; id: string } | null>(null);
  const [panel, setPanel] = useState<"edit" | "chat" | "versions" | "export">("edit");
  const [error, setError] = useState<string | null>(null);
  const [t, setT] = useState(0);
  const videoRef = useRef<HTMLVideoElement>(null);

  const loadList = useCallback(() => api.timelines(pid).then(setList), [pid]);
  const load = useCallback(() => {
    if (tid) api.timeline(pid, tid).then(setData).catch(() => setData(null));
  }, [pid, tid]);

  useEffect(() => {
    loadList();
  }, [loadList]);
  useEffect(() => {
    if (!tid && list.length) setTid(list[list.length - 1].id);
    if (!list.length) setCreating(true);
  }, [list, tid]);
  useEffect(load, [load]);

  useEffect(
    () =>
      subscribeEvents(
        (e) => {
          if (e.project_id !== pid) return;
          if (e.event === "timeline") {
            loadList().then(() => {
              if (!tid) setTid(e.timeline_id);
            });
            if (e.timeline_id === tid) load();
          } else if (e.event === "preview" && e.timeline_id === tid) load();
        },
        () => undefined,
      ),
    [pid, tid, load, loadList],
  );

  const run = async (p: Promise<unknown>) => {
    setError(null);
    try {
      await p;
      load();
      loadList();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const ops = (o: Record<string, unknown>[], msg: string) => (tid ? run(api.ops(pid, tid, o, msg)) : Promise.resolve());

  // Raccourcis : Suppr, Cmd+Z, Maj+Cmd+Z
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, select") || !tid) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        run(e.shiftKey ? api.redo(pid, tid) : api.undo(pid, tid));
      } else if ((e.key === "Delete" || e.key === "Backspace") && sel) {
        e.preventDefault();
        ops([sel.kind === "clip" ? { op: "delete_clip", clip_id: sel.id } : { op: "delete_text", text_id: sel.id }], "Suppression");
        setSel(null);
      } else if (e.key === " " && videoRef.current) {
        e.preventDefault();
        if (e.target instanceof HTMLButtonElement) e.target.blur();
        if (videoRef.current.paused) videoRef.current.play();
        else videoRef.current.pause();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const version = data?.meta.version ?? 0;
  const previewJob = jobs.find(
    (j) => j.type === "preview" && (j.status === "running" || j.status === "pending") && j.message !== null && tid != null,
  );
  const autoJob = jobs.find((j) => j.type === "autoedit" && (j.status === "running" || j.status === "pending"));
  const lastAutoError = jobs.find((j) => j.type === "autoedit" && j.status === "error");

  return (
    <div className="montage">
      <aside className="tl-list">
        <button className="primary" onClick={() => setCreating(true)}>
          + Nouveau montage
        </button>
        {autoJob && (
          <div className="small notice-inline">
            Montage automatique en cours… {Math.round(autoJob.progress * 100)} %<div className="muted">{autoJob.message}</div>
          </div>
        )}
        {lastAutoError && !autoJob && <div className="small error-text">{lastAutoError.error}</div>}
        {list.map((x) => (
          <button
            key={x.id}
            className={`tl-item ${x.id === tid ? "on" : ""}`}
            onClick={() => {
              setTid(x.id);
              setCreating(false);
              setSel(null);
            }}
          >
            <span>{x.name}</span>
            <span className="muted small">
              {x.ratio} · {formatDuration(x.duration)} · {x.clips} plans · v{x.head}
              {x.variant ? " · variante" : ""}
            </span>
          </button>
        ))}
      </aside>

      {creating ? (
        <NewMontage
          pid={pid}
          media={media}
          onCancel={list.length ? () => setCreating(false) : undefined}
          onStarted={() => setCreating(false)}
        />
      ) : !data || !tid ? (
        <div className="empty muted">Choisis un montage à gauche.</div>
      ) : (
        <>
          <section className="tl-main">
            <div className="tl-toolbar">
              <b>{data.timeline.name}</b>
              <span className="muted small">
                v{version} · {data.timeline.format.ratio} · {formatDuration(data.duration)} · {INTENSITY[data.timeline.intensity]}
              </span>
              <span className="spacer" />
              <button className="ghost small" onClick={() => run(api.undo(pid, tid))} disabled={version <= 1} title="Annuler (Cmd+Z)">
                ↶ Annuler
              </button>
              <button
                className="ghost small"
                onClick={() => run(api.redo(pid, tid))}
                disabled={version >= data.max_version}
                title="Rétablir (Maj+Cmd+Z)"
              >
                ↷ Rétablir
              </button>
              <select
                value=""
                onChange={(e) => e.target.value && run(api.variant(pid, tid, e.target.value).then((r) => setTid(r.timeline_id)))}
                aria-label="Créer une variante"
              >
                <option value="">Variante…</option>
                {["16:9", "9:16", "1:1", "4:5"]
                  .filter((r) => r !== data.timeline.format.ratio)
                  .map((r) => (
                    <option key={r} value={r}>
                      Variante {r} (modifiable à part)
                    </option>
                  ))}
              </select>
              <button
                className="ghost small danger"
                onClick={() => {
                  if (confirm(`Supprimer le montage « ${data.timeline.name} » ? (Les rushs ne sont pas touchés.)`)) {
                    run(api.deleteTimeline(pid, tid));
                    setTid(null);
                    setData(null);
                  }
                }}
              >
                Supprimer
              </button>
            </div>
            {error && (
              <div className="alert small" onClick={() => setError(null)}>
                {error}
              </div>
            )}
            <div className="tl-preview">
              {data.preview ? (
                <video
                  key={`${tid}-${version}`}
                  ref={videoRef}
                  src={api.previewUrl(pid, tid, version)}
                  controls
                  playsInline
                  onTimeUpdate={(e) => setT(e.currentTarget.currentTime)}
                />
              ) : (
                <div className="empty muted">
                  <p>
                    Aperçu de la version {version} pas encore rendu.
                    {previewJob && ` Rendu en cours… ${Math.round(previewJob.progress * 100)} %`}
                  </p>
                  {!previewJob && (
                    <button className="primary" onClick={() => run(api.preview(pid, tid))}>
                      Rendre l'aperçu
                    </button>
                  )}
                  <p className="small">L'aperçu est un vrai rendu basse définition (540p) de la timeline, à partir des proxies.</p>
                </div>
              )}
            </div>
            <TimelineTracks
              pid={pid}
              data={data}
              t={t}
              sel={sel}
              onSelect={setSel}
              onSeek={(x) => {
                if (videoRef.current) videoRef.current.currentTime = x;
                setT(x);
              }}
              onMove={(cid, to) => ops([{ op: "move_clip", clip_id: cid, to_index: to }], "Déplacement d'un plan")}
            />
          </section>
          <aside className="tl-side">
            <div className="tabs details-tabs">
              {(
                [
                  ["edit", sel ? "Inspecteur" : "Réglages"],
                  ["chat", "Chat"],
                  ["versions", "Versions"],
                  ["export", "Export"],
                ] as const
              ).map(([k, l]) => (
                <button key={k} className={panel === k ? "on" : ""} onClick={() => setPanel(k)}>
                  {l}
                </button>
              ))}
            </div>
            {panel === "edit" &&
              (sel?.kind === "clip" ? (
                <ClipInspector pid={pid} data={data} clipId={sel.id} ops={ops} onDone={() => setSel(null)} />
              ) : sel?.kind === "text" ? (
                <TextInspector data={data} textId={sel.id} ops={ops} onDone={() => setSel(null)} />
              ) : (
                <TimelineSettings pid={pid} tid={tid} data={data} ops={ops} />
              ))}
            {panel === "chat" && <ChatPanel pid={pid} tid={tid} onChange={load} />}
            {panel === "versions" && <VersionsPanel pid={pid} tid={tid} data={data} run={run} />}
            {panel === "export" && <ExportPanel pid={pid} tid={tid} data={data} jobs={jobs} />}
          </aside>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------ création
function NewMontage({ pid, media, onCancel, onStarted }: { pid: string; media: Media[]; onCancel?: () => void; onStarted: () => void }) {
  const [form, setForm] = useState({
    name: "Graduation Recap",
    target: 90,
    intensity: "",
    ratio: "16:9",
    profile_id: "",
    music_mode: "auto",
    track_id: "",
    title: "",
    brief: "",
    use_ai: true,
  });
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.profiles().then((p) => {
      setProfiles(p.profiles);
      setForm((f) => ({ ...f, profile_id: f.profile_id || p.default }));
    });
    api.music().then((m) => setTracks(m.tracks));
    api.aiStatus().then(setAi);
  }, []);
  const analysed = media.filter((m) => m.kind === "video" && m.assets.analysis === "done").length;
  const pending = media.filter((m) => m.kind === "video" && ["pending", "running"].includes(m.assets.analysis)).length;
  const set = (k: string, v: unknown) => setForm((f) => ({ ...f, [k]: v }));
  const prof = profiles.find((p) => p.id === form.profile_id);
  return (
    <form
      className="new-montage"
      onSubmit={async (e) => {
        e.preventDefault();
        setError(null);
        try {
          await api.autoEdit(pid, { ...form, intensity: form.intensity || null, track_id: form.track_id || null });
          onStarted();
        } catch (err) {
          setError((err as Error).message);
        }
      }}
    >
      <h2>Nouveau montage automatique</h2>
      <p className="muted small">
        {analysed} vidéo(s) analysée(s){pending ? `, ${pending} en cours d'analyse` : ""}. Le montage utilise les plans, la qualité, les
        visages, ce qui est dit et ta musique.
      </p>
      <label>
        Nom <input value={form.name} onChange={(e) => set("name", e.target.value)} required />
      </label>
      <label>
        Durée visée : <b>{formatDuration(form.target)}</b>
        <input type="range" min={15} max={300} step={5} value={form.target} onChange={(e) => set("target", Number(e.target.value))} />
      </label>
      <div className="row">
        <label>
          Format
          <select value={form.ratio} onChange={(e) => set("ratio", e.target.value)}>
            <option value="16:9">16:9 (YouTube, TV)</option>
            <option value="9:16">9:16 (TikTok, Reels, Shorts)</option>
            <option value="1:1">1:1 (carré)</option>
            <option value="4:5">4:5 (Instagram portrait)</option>
          </select>
        </label>
        <label>
          Style (direction artistique)
          <select value={form.profile_id} onChange={(e) => set("profile_id", e.target.value)}>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="chips">
        {[["", `Selon le style${prof ? ` (${INTENSITY[prof.intensity]})` : ""}`], ...Object.entries(INTENSITY)].map(([k, l]) => (
          <button type="button" key={k} className={`chip ${form.intensity === k ? "on" : ""}`} onClick={() => set("intensity", k)}>
            {l}
          </button>
        ))}
      </div>
      <p className="muted small">
        Minimal : plans longs, coupes franches. Équilibré : fondus aux changements de partie, légers zooms. Créatif : rythme rapide, flash,
        zoom, filé, bruitages, textes animés.
      </p>
      <div className="row">
        <label>
          Musique
          <select value={form.music_mode} onChange={(e) => set("music_mode", e.target.value)}>
            <option value="auto">Automatique (meilleure de ma bibliothèque)</option>
            <option value="manual">Je choisis</option>
            <option value="none">Sans musique (ex. pour ajouter un son TikTok)</option>
          </select>
        </label>
        {form.music_mode === "manual" && (
          <label>
            Morceau
            <select value={form.track_id} onChange={(e) => set("track_id", e.target.value)} required>
              <option value="">—</option>
              {tracks.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.title} ({Math.round(t.bpm)} BPM, {formatDuration(t.duration)})
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {form.music_mode !== "none" && tracks.length === 0 && (
        <p className="small warn-text">Ta bibliothèque musicale est vide : onglet Musique pour ajouter tes morceaux libres de droits.</p>
      )}
      <label>
        Titre à l'écran (facultatif) <input value={form.title} onChange={(e) => set("title", e.target.value)} placeholder="ex. Promo 2026" />
      </label>
      <label>
        Consignes (facultatif)
        <textarea
          rows={3}
          value={form.brief}
          onChange={(e) => set("brief", e.target.value)}
          placeholder="ex. commence par l'arrivée, mets en avant la remise du diplôme de Léa, finis sur les câlins"
        />
      </label>
      <label className="small">
        <input type="checkbox" checked={form.use_ai && !!ai?.text_ready} disabled={!ai?.text_ready} onChange={(e) => set("use_ai", e.target.checked)} />{" "}
        {ai?.text_ready
          ? `Construire le récit avec l'IA locale (${ai.text_model})`
          : "IA locale non installée : le récit sera construit par règles (Réglages IA pour l'installer)"}
      </label>
      {error && <p className="error-text small">{error}</p>}
      <div className="row">
        <button className="primary" type="submit" disabled={analysed === 0}>
          Créer le montage
        </button>
        {onCancel && (
          <button type="button" className="ghost" onClick={onCancel}>
            Annuler
          </button>
        )}
      </div>
      {analysed === 0 && <p className="small muted">Importe des vidéos (onglet Rushs) et attends la fin de leur analyse.</p>}
    </form>
  );
}

// ------------------------------------------------------------ timeline
function thumbUrl(pid: string, c: Clip): string {
  if (c.shot_id && !c.shot_id.startsWith("q_")) {
    const idx = c.shot_id.split("_").pop();
    return api.keyframeUrl(pid, c.media_id, `${idx}_1.jpg`);
  }
  return api.posterUrl(pid, c.media_id);
}

function TimelineTracks({
  pid,
  data,
  t,
  sel,
  onSelect,
  onSeek,
  onMove,
}: {
  pid: string;
  data: TimelineFull;
  t: number;
  sel: { kind: string; id: string } | null;
  onSelect: (s: { kind: "clip" | "text"; id: string } | null) => void;
  onSeek: (t: number) => void;
  onMove: (clipId: string, to: number) => void;
}) {
  const [zoom, setZoom] = useState(1);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth - 90));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const tl = data.timeline;
  const dur = Math.max(1, data.duration);
  const pps = (width / dur) * zoom;
  const x = (s: number) => s * pps;
  const drag = useRef<string | null>(null);
  const ticks = useMemo(() => {
    const step = pps > 60 ? 1 : pps > 20 ? 5 : pps > 6 ? 10 : 30;
    const out = [];
    for (let s = 0; s <= dur; s += step) out.push(s);
    return out;
  }, [pps, dur]);
  const seekFromEvent = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    onSeek(Math.max(0, Math.min(dur, (e.clientX - r.left + e.currentTarget.scrollLeft) / pps)));
  };
  return (
    <div className="tracks" ref={box}>
      <div className="tracks-tools small">
        <span className="muted">Glisse un plan pour le déplacer · clic pour le modifier · Suppr pour l'enlever</span>
        <span className="spacer" />
        Zoom
        <input type="range" min={1} max={8} step={0.5} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} aria-label="Zoom timeline" />
      </div>
      <div className="tracks-body">
        <div className="track-names">
          <div className="ruler-name" />
          <div>Vidéo</div>
          <div>Textes</div>
          <div>Sous-titres</div>
          <div>Musique</div>
        </div>
        <div className="tracks-scroll">
          <div style={{ width: x(dur) + 20, position: "relative" }}>
            <div className="ruler" onClick={seekFromEvent}>
              {ticks.map((s) => (
                <span key={s} style={{ left: x(s) }}>
                  {formatDuration(s)}
                </span>
              ))}
            </div>
            <div className="track video-track">
              {tl.clips.map((c, i) => {
                const l = data.layout[i];
                const tr = c.transition?.type && c.transition.type !== "cut";
                return (
                  <div
                    key={c.id}
                    className={`clip ${sel?.id === c.id ? "on" : ""} ${c.locked ? "locked" : ""} sec-${c.section ?? "none"}`}
                    style={{ left: x(l.start), width: Math.max(4, x(l.end - l.start) - 1), backgroundImage: `url(${thumbUrl(pid, c)})` }}
                    title={`Plan ${i + 1} · ${data.media[c.media_id]?.filename ?? "?"} · ${(l.end - l.start).toFixed(1)} s\n${c.reason ?? ""}`}
                    draggable={!c.locked}
                    onDragStart={() => (drag.current = c.id)}
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={() => {
                      if (drag.current && drag.current !== c.id) onMove(drag.current, i);
                      drag.current = null;
                    }}
                    onClick={() => {
                      onSelect({ kind: "clip", id: c.id });
                      onSeek(l.start + 0.01);
                    }}
                  >
                    <span className="clip-n">
                      {i + 1}
                      {c.locked ? " 🔒" : ""}
                      {c.role === "a-roll" ? " 🗣" : ""}
                    </span>
                    {tr && <span className="clip-tr" title={TRANS[c.transition!.type]} />}
                  </div>
                );
              })}
            </div>
            <div className="track">
              {tl.texts.map((tx) => (
                <div
                  key={tx.id}
                  className={`text-block ${sel?.id === tx.id ? "on" : ""}`}
                  style={{ left: x(tx.start), width: Math.max(10, x(tx.duration)) }}
                  onClick={() => onSelect({ kind: "text", id: tx.id })}
                  title={tx.text}
                >
                  {tx.text}
                </div>
              ))}
            </div>
            <div className="track">
              {tl.captions && <div className="caption-bar" style={{ left: 0, width: x(dur) }}>Sous-titres automatiques (phrases dites)</div>}
            </div>
            <div className="track">
              {tl.music && (
                <div className="music-bar" style={{ left: 0, width: x(dur) }}>
                  ♪ {tl.music.title} · {Math.round(tl.music.bpm ?? 0)} BPM · {Math.round(tl.music.volume * 100)} %
                  {(tl.music.beats ?? [])
                    .filter((b) => b <= dur)
                    .map((b, k) => (
                      <i key={k} style={{ left: x(b) }} />
                    ))}
                </div>
              )}
            </div>
            <div className="tl-playhead" style={{ left: x(t) }} />
          </div>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------ inspecteurs
type OpsFn = (o: Record<string, unknown>[], msg: string) => Promise<unknown>;

function ClipInspector({ pid, data, clipId, ops, onDone }: { pid: string; data: TimelineFull; clipId: string; ops: OpsFn; onDone: () => void }) {
  const i = data.timeline.clips.findIndex((c) => c.id === clipId);
  const c = data.timeline.clips[i];
  const [alts, setAlts] = useState<ShotHit[] | null>(null);
  const [q, setQ] = useState("");
  if (!c) return <p className="muted small">Plan introuvable (supprimé ?).</p>;
  const mediaDur = data.media[c.media_id]?.duration ?? c.src_out;
  const set = (fields: Record<string, unknown>, msg: string) => ops([{ op: "set_clip", clip_id: c.id, fields }], msg);
  const trim = (a: number, b: number) =>
    ops([{ op: "trim_clip", clip_id: c.id, src_in: Math.max(0, a), src_out: Math.min(mediaDur, b) }], "Durée du plan");
  const dis = c.locked;
  return (
    <div className="inspector">
      <img src={thumbUrl(pid, c)} alt="" className="insp-thumb" />
      <p className="small">
        <b>Plan {i + 1}</b> · {data.media[c.media_id]?.filename} · {SECTION[c.section ?? ""] ?? ""}
      </p>
      {c.reason && <p className="muted small">Pourquoi : {c.reason}</p>}
      <label className="small">
        <input type="checkbox" checked={c.locked} onChange={(e) => ops([{ op: "lock", clip_ids: [c.id], locked: e.target.checked }], "Verrouillage")} />{" "}
        Verrouillé (ni l'IA ni les régénérations n'y touchent)
      </label>
      <fieldset disabled={dis}>
        <div className="small">
          Dans le rush : {c.src_in.toFixed(2)} s → {c.src_out.toFixed(2)} s ({((c.src_out - c.src_in) / c.speed).toFixed(2)} s à l'écran)
        </div>
        <div className="row small">
          Début
          <button onClick={() => trim(c.src_in - 0.5, c.src_out)}>−0,5</button>
          <button onClick={() => trim(c.src_in + 0.5, c.src_out)}>+0,5</button>
          Fin
          <button onClick={() => trim(c.src_in, c.src_out - 0.5)}>−0,5</button>
          <button onClick={() => trim(c.src_in, c.src_out + 0.5)}>+0,5</button>
        </div>
        <label className="small">
          Transition d'entrée
          <select
            value={c.transition?.type ?? "cut"}
            disabled={i === 0}
            onChange={(e) =>
              set({ transition: e.target.value === "cut" ? { type: "cut" } : { type: e.target.value, duration: ["flash", "zoom", "whip", "slide"].includes(e.target.value) ? 0.25 : 0.5 } }, "Transition")
            }
          >
            {Object.entries(TRANS).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label className="small">
          Mouvement
          <select
            value={!c.zoom ? "none" : c.zoom.to > c.zoom.from ? "in" : "out"}
            onChange={(e) =>
              set({ zoom: e.target.value === "none" ? null : e.target.value === "in" ? { from: 1, to: 1.12 } : { from: 1.15, to: 1 } }, "Zoom")
            }
          >
            <option value="none">Aucun</option>
            <option value="in">Zoom avant progressif</option>
            <option value="out">Zoom arrière (punch)</option>
          </select>
        </label>
        <label className="small">
          Vitesse
          <select value={c.speed} onChange={(e) => set({ speed: Number(e.target.value) }, "Vitesse")}>
            <option value={1}>Normale</option>
            <option value={0.5}>Ralenti ×0,5 (fluide si filmé en 50/60 i/s)</option>
            <option value={1.5}>Accéléré ×1,5</option>
            <option value={2}>Accéléré ×2</option>
          </select>
        </label>
        <label className="small">
          Son du rush : {Math.round(c.volume * 100)} %
          <input type="range" min={0} max={1.5} step={0.05} defaultValue={c.volume} onMouseUp={(e) => set({ volume: Number(e.currentTarget.value) }, "Volume")} />
        </label>
        <div className="row">
          <button onClick={() => ops([{ op: "split_clip", clip_id: c.id, src_time: (c.src_in + c.src_out) / 2 }], "Coupe en deux")}>Couper en deux</button>
          <button
            className="danger"
            onClick={() => {
              ops([{ op: "delete_clip", clip_id: c.id }], "Suppression d'un plan");
              onDone();
            }}
          >
            Supprimer
          </button>
        </div>
        <details onToggle={(e) => (e.currentTarget.open && !alts ? api.searchShots(pid, q || "plan").then(setAlts).catch(() => setAlts([])) : null)}>
          <summary className="small">Remplacer par un autre plan…</summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              api.searchShots(pid, q).then(setAlts);
            }}
          >
            <input placeholder="ex. foule, portrait, diplôme…" value={q} onChange={(e) => setQ(e.target.value)} />
          </form>
          <div className="alts">
            {(alts ?? []).slice(0, 18).map((h) => (
              <button
                key={h.shot_id}
                title={`${h.filename} · ${h.category}${h.description ? " · " + h.description : ""}`}
                onClick={() =>
                  ops(
                    [{ op: "replace_clip", clip_id: c.id, media_id: h.media_id, shot_id: h.shot_id, src_in: h.start, src_out: Math.min(h.end, h.start + (c.src_out - c.src_in)) }],
                    "Remplacement d'un plan",
                  )
                }
              >
                {h.keyframe && <img src={api.keyframeUrl(pid, h.media_id, h.keyframe)} alt="" />}
                <span className="small">{h.category}</span>
              </button>
            ))}
            {alts && alts.length === 0 && <p className="muted small">Aucun plan trouvé pour cette recherche.</p>}
          </div>
        </details>
      </fieldset>
    </div>
  );
}

function TextInspector({ data, textId, ops, onDone }: { data: TimelineFull; textId: string; ops: OpsFn; onDone: () => void }) {
  const x = data.timeline.texts.find((t) => t.id === textId);
  const [v, setV] = useState<TText | null>(x ?? null);
  useEffect(() => {
    setV(x ?? null);
  }, [x]);
  if (!x || !v) return <p className="muted small">Texte introuvable.</p>;
  return (
    <form
      className="inspector"
      onSubmit={(e) => {
        e.preventDefault();
        ops([{ op: "update_text", text_id: x.id, fields: { text: v.text, start: Number(v.start), duration: Number(v.duration), style: v.style } }], "Texte modifié");
      }}
    >
      <label className="small">
        Texte <input value={v.text} onChange={(e) => setV({ ...v, text: e.target.value })} />
      </label>
      <div className="row">
        <label className="small">
          Début (s) <input type="number" step={0.1} min={0} value={v.start} onChange={(e) => setV({ ...v, start: Number(e.target.value) })} />
        </label>
        <label className="small">
          Durée (s) <input type="number" step={0.1} min={0.3} value={v.duration} onChange={(e) => setV({ ...v, duration: Number(e.target.value) })} />
        </label>
      </div>
      <label className="small">
        Style
        <select value={v.style} onChange={(e) => setV({ ...v, style: e.target.value })}>
          {Object.entries(TEXT_STYLES).map(([k, l]) => (
            <option key={k} value={k}>
              {l}
            </option>
          ))}
        </select>
      </label>
      <div className="row">
        <button className="primary" type="submit">
          Appliquer
        </button>
        <button
          type="button"
          className="danger"
          onClick={() => {
            ops([{ op: "delete_text", text_id: x.id }], "Texte supprimé");
            onDone();
          }}
        >
          Supprimer
        </button>
      </div>
    </form>
  );
}

function TimelineSettings({ pid, tid, data, ops }: { pid: string; tid: string; data: TimelineFull; ops: OpsFn }) {
  const tl = data.timeline;
  const [txt, setTxt] = useState("");
  const [sug, setSug] = useState<Track[] | null>(null);
  const setF = (fields: Record<string, unknown>, msg: string) => ops([{ op: "set", fields }], msg);
  return (
    <div className="inspector">
      <label className="small">
        Nom <input defaultValue={tl.name} onBlur={(e) => e.target.value !== tl.name && setF({ name: e.target.value }, "Renommage")} />
      </label>
      <label className="small">
        Couleurs
        <select value={tl.look} onChange={(e) => setF({ look: e.target.value }, "Couleurs")}>
          {Object.entries(LOOKS).map(([k, l]) => (
            <option key={k} value={k}>
              {l}
            </option>
          ))}
        </select>
      </label>
      <label className="small">
        Grain : {tl.grain}
        <input type="range" min={0} max={20} defaultValue={tl.grain} onMouseUp={(e) => setF({ grain: Number(e.currentTarget.value) }, "Grain")} />
      </label>
      <label className="small">
        Vignettage : {Math.round(tl.vignette * 100)} %
        <input type="range" min={0} max={1} step={0.05} defaultValue={tl.vignette} onMouseUp={(e) => setF({ vignette: Number(e.currentTarget.value) }, "Vignettage")} />
      </label>
      <label className="small">
        <input type="checkbox" checked={tl.captions} onChange={(e) => setF({ captions: e.target.checked }, "Sous-titres")} /> Sous-titres automatiques
        (d'après la transcription)
      </label>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          if (txt.trim()) ops([{ op: "add_text", text: txt.trim(), start: 0.4, duration: 3, style: tl.texts.length ? "free" : "title" }], "Texte ajouté").then(() => setTxt(""));
        }}
      >
        <input placeholder="Ajouter un texte…" value={txt} onChange={(e) => setTxt(e.target.value)} />
        <button type="submit">Ajouter</button>
      </form>
      <h3>Musique</h3>
      {tl.music ? (
        <>
          <p className="small">
            ♪ {tl.music.title} · {Math.round(tl.music.bpm ?? 0)} BPM {tl.music.license ? `· ${tl.music.license}` : "· licence non renseignée"}
          </p>
          <label className="small">
            Volume : {Math.round(tl.music.volume * 100)} %
            <input
              type="range"
              min={0.1}
              max={1.5}
              step={0.05}
              defaultValue={tl.music.volume}
              onMouseUp={(e) => ops([{ op: "set_music", music: { ...tl.music, volume: Number(e.currentTarget.value) } }], "Volume musique")}
            />
          </label>
          <button className="ghost small" onClick={() => ops([{ op: "set_music", music: null }], "Musique retirée")}>
            Retirer la musique
          </button>
        </>
      ) : (
        <p className="muted small">Pas de musique.</p>
      )}
      <button
        className="small"
        onClick={() => api.musicSuggest(tl.intensity, data.duration).then(setSug)}
      >
        Proposer des musiques
      </button>
      {sug && (
        <div className="sug">
          {sug.length === 0 && <p className="muted small">Bibliothèque vide (onglet Musique).</p>}
          {sug.map((s) => (
            <div key={s.id} className="sug-row small">
              <span>
                <b>{s.title}</b> — {s.reasons?.join(", ")}
              </span>
              <button
                className="small"
                onClick={() => api.setMusic(pid, tid, s.id).then(() => setSug(null))}
                title="Remplace la musique ; les plans du montage ne changent pas"
              >
                Utiliser
              </button>
            </div>
          ))}
        </div>
      )}
      {tl.notes.length > 0 && (
        <>
          <h3>Comment ce montage a été construit</h3>
          <ul className="small muted notes">
            {tl.notes.map((n, k) => (
              <li key={k}>{n}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------ chat
function ChatPanel({ pid, tid, onChange }: { pid: string; tid: string; onChange: () => void }) {
  const key = `chat-${tid}`;
  const [msgs, setMsgs] = useState<{ who: "moi" | "ia"; text: string; changes?: string[]; ok?: boolean }[]>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(key) ?? "[]");
    } catch {
      return [];
    }
  });
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    sessionStorage.setItem(key, JSON.stringify(msgs.slice(-60)));
  }, [key, msgs]);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [msgs]);
  const send = async (q: string) => {
    if (!q.trim()) return;
    setMsgs((m) => [...m, { who: "moi", text: q }]);
    setText("");
    setBusy(true);
    try {
      const r = await api.chat(pid, tid, q);
      setMsgs((m) => [...m, { who: "ia", text: r.reply + (r.source === "ia" ? " (IA locale)" : ""), changes: r.changes, ok: r.ok }]);
      if (r.ok) onChange();
    } catch (e) {
      setMsgs((m) => [...m, { who: "ia", text: (e as Error).message, ok: false }]);
    }
    setBusy(false);
  };
  return (
    <div className="chat">
      <div className="chat-msgs" ref={box}>
        {msgs.length === 0 && (
          <div className="muted small">
            Demande une modification en français. Exemples :
            {["supprime le plan 3", "plus dynamique", "change la musique", "refais les 20 premières secondes", "verrouille le plan 2", 'ajoute le titre "Promo 2026"', "passe en noir et blanc", "fondu entre tous les plans"].map((x) => (
              <button key={x} className="chip" onClick={() => send(x)}>
                {x}
              </button>
            ))}
          </div>
        )}
        {msgs.map((m, k) => (
          <div key={k} className={`msg ${m.who} ${m.ok === false ? "ko" : ""}`}>
            <div>{m.text}</div>
            {m.changes && m.changes.length > 0 && (
              <ul className="small">
                {m.changes.map((c, j) => (
                  <li key={j}>{c}</li>
                ))}
              </ul>
            )}
          </div>
        ))}
        {busy && <div className="msg ia muted">…</div>}
      </div>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          send(text);
        }}
      >
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Ta demande…" aria-label="Message au chat" disabled={busy} />
        <button className="primary" type="submit" disabled={busy}>
          Envoyer
        </button>
      </form>
      <button className="ghost small" onClick={() => send("annule")}>
        ↶ Annuler la dernière modification
      </button>
    </div>
  );
}

// ------------------------------------------------------------ versions
function VersionsPanel({ pid, tid, data, run }: { pid: string; tid: string; data: TimelineFull; run: (p: Promise<unknown>) => Promise<void> }) {
  return (
    <div className="versions">
      <p className="muted small">Chaque modification crée une version. Rien n'est jamais écrasé.</p>
      {[...data.versions].reverse().map((v) => (
        <div key={v.n} className={`version ${v.n === data.meta.version ? "on" : ""}`}>
          <div className="small">
            <b>v{v.n}</b> {v.label && <span className="badge ok">{v.label}</span>} <span className="muted">{formatDate(v.created_at)}</span>
          </div>
          <div className="small">{v.message}</div>
          <div className="muted small">par {v.author.startsWith("chat") ? "le chat" : v.author === "ia" ? "l'IA" : "toi"}</div>
          <div className="row">
            {v.n !== data.meta.version && (
              <button className="ghost small" onClick={() => run(api.restore(pid, tid, v.n))}>
                Revenir à cette version
              </button>
            )}
            <button
              className="ghost small"
              onClick={() => {
                const l = prompt("Nom de cette version :", v.label ?? "");
                if (l !== null) run(api.labelVersion(pid, tid, v.n, l));
              }}
            >
              Nommer
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------ export
function ExportPanel({ pid, tid, data, jobs }: { pid: string; tid: string; data: TimelineFull; jobs: Job[] }) {
  const [presets, setPresets] = useState<Record<string, { label: string; ratio: string | null }>>({});
  const [chosen, setChosen] = useState<string[]>([]);
  const [withMusic, setWithMusic] = useState(true);
  const [exps, setExps] = useState<ExportItem[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const ratio = data.timeline.format.ratio;
  const load = useCallback(() => api.exports(pid).then(setExps), [pid]);
  useEffect(() => {
    api.presets().then((p) => {
      setPresets(p);
      setChosen(Object.keys(p).filter((k) => p[k].ratio === ratio).slice(0, 1));
    });
    load();
  }, [load, ratio]);
  useEffect(
    () =>
      subscribeEvents(
        (e) => {
          if (e.event === "export" && e.project_id === pid) load();
        },
        () => undefined,
      ),
    [pid, load],
  );
  const mine = exps.filter((e) => e.timeline_id === tid);
  return (
    <div className="export">
      <p className="small muted">
        Export de la version {data.meta.version}. Un format différent de {ratio} est recadré automatiquement sur les visages ; les textes
        restent dans les zones visibles de chaque plateforme.
      </p>
      {Object.entries(presets).map(([k, p]) => (
        <label key={k} className="small preset">
          <input type="checkbox" checked={chosen.includes(k)} onChange={(e) => setChosen((c) => (e.target.checked ? [...c, k] : c.filter((x) => x !== k)))} />{" "}
          {p.label} {p.ratio && p.ratio !== ratio && <span className="muted">(recadré)</span>}
        </label>
      ))}
      <label className="small">
        <input type="checkbox" checked={withMusic} onChange={(e) => setWithMusic(e.target.checked)} /> Avec la musique (décocher pour TikTok : les
        sons des rushs restent)
      </label>
      <button
        className="primary"
        disabled={!chosen.length}
        onClick={async () => {
          try {
            await api.exportTimeline(pid, tid, chosen, withMusic);
            setMsg(`${chosen.length} export(s) lancé(s). Les fichiers sont créés dans le dossier « exports » du projet.`);
            load();
          } catch (e) {
            setMsg((e as Error).message);
          }
        }}
      >
        Exporter
      </button>
      {msg && <p className="small">{msg}</p>}
      <h3>Exports de ce montage</h3>
      {mine.length === 0 && <p className="muted small">Aucun export.</p>}
      {mine.map((e) => {
        const job = jobs.find((j) => j.id === e.job_id);
        return (
          <div key={e.id} className="export-row small">
            <div>
              <b>{e.label}</b> · v{e.version} {e.with_music ? "" : "· sans musique"}
            </div>
            {e.status === "done" && e.exists ? (
              <>
                <div className={e.qc?.ok ? "ok-text" : "warn-text"}>
                  {e.qc?.ok ? "✓ Contrôle qualité réussi" : "⚠ Contrôle qualité : à vérifier"} · {e.size ? formatBytes(e.size) : ""}
                </div>
                <details>
                  <summary>Détail du contrôle</summary>
                  <ul>
                    {e.qc?.checks.map((c) => (
                      <li key={c.name} className={c.ok ? "" : c.warn ? "warn-text" : "error-text"}>
                        {c.ok ? "✓" : "✗"} {c.name} : {c.detail}
                      </li>
                    ))}
                  </ul>
                </details>
                <div className="row">
                  <a className="button" href={api.exportFileUrl(pid, e.id)} download>
                    Télécharger
                  </a>
                  <button className="ghost small" onClick={() => api.revealExport(pid, e.id).then((r) => !r.ok && setMsg(`Fichier : ${r.path}`))}>
                    Afficher dans le Finder
                  </button>
                  <button className="ghost small" onClick={() => api.deleteExport(pid, e.id).then(load)}>
                    Supprimer
                  </button>
                </div>
              </>
            ) : e.status === "error" ? (
              <div className="error-text">Échec : {job?.error ?? "voir Tâches"}</div>
            ) : (
              <div>
                {e.status === "pending" ? "En attente…" : "Rendu en cours…"} {job ? `${Math.round(job.progress * 100)} % · ${job.message ?? ""}` : ""}
                <div className="progress">
                  <div style={{ width: `${Math.round((job?.progress ?? 0) * 100)}%` }} />
                </div>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
