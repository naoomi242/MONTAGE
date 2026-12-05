import { useCallback, useEffect, useState } from "react";
import { api, subscribeEvents, type AiStatus, type Profile, type Track, type Trend } from "./api";
import FileBrowser from "./FileBrowser";
import { formatDuration } from "./format";

// =============================================================== Musique
export function MusicView() {
  const [tracks, setTracks] = useState<Track[]>([]);
  const [busy, setBusy] = useState(false);
  const [browser, setBrowser] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const load = useCallback(
    () =>
      api.music().then((m) => {
        setTracks(m.tracks);
        setBusy(m.busy);
      }),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  useEffect(
    () =>
      subscribeEvents(
        (e) => {
          if (e.event !== "music") return;
          if (e.state === "running") {
            setBusy(true);
            setStatus(`${e.message ?? "Analyse…"} ${e.progress != null ? Math.round(e.progress * 100) + " %" : ""}`);
          } else {
            setBusy(false);
            setStatus(`${e.added ?? 0} morceau(x) ajouté(s)${e.skipped ? `, ${e.skipped} déjà présent(s)` : ""}${e.failed ? `, ${e.failed} illisible(s)` : ""}.`);
            load();
          }
        },
        () => undefined,
      ),
    [load],
  );
  const shown = tracks.filter((t) => !q || `${t.title} ${t.artist}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="page">
      <div className="page-head">
        <h2>Ma bibliothèque musicale</h2>
        <span className="spacer" />
        <input placeholder="Rechercher…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Rechercher une musique" />
        <button className="primary" disabled={busy} onClick={() => setBrowser(true)}>
          + Ajouter des musiques
        </button>
      </div>
      <p className="muted small">
        Ajoute ici tes morceaux (MP3, WAV, M4A, AAC, FLAC, OGG) : ils sont analysés sur ton Mac (tempo, temps forts, énergie) pour que le
        montage coupe en rythme. Les fichiers restent où ils sont. <b>Les droits d'utilisation sont sous ta responsabilité</b> : utilise des
        musiques libres de droits ou dont tu as la licence (ex. bibliothèque audio de YouTube Studio, Pixabay Music, Free Music Archive) et
        note la licence pour t'en souvenir. Pour TikTok, exporte « sans musique » et ajoute le son dans l'appli.
      </p>
      {status && <div className="notice small">{status}</div>}
      {tracks.length === 0 && !busy && <div className="empty muted">Aucune musique. Clique sur « Ajouter des musiques » et choisis un dossier ou des fichiers.</div>}
      <div className="music-list">
        {shown.map((t) => (
          <div key={t.id} className={`track-row ${t.exists ? "" : "missing"}`}>
            <button
              className={`fav ${t.favorite ? "on" : ""}`}
              title="Favori (privilégié par le montage automatique)"
              onClick={() => api.musicEdit(t.id, { favorite: !t.favorite }).then(load)}
            >
              {t.favorite ? "★" : "☆"}
            </button>
            <div className="track-main">
              <div>
                <b>{t.title}</b> {t.artist && <span className="muted">— {t.artist}</span>}
              </div>
              <div className="muted small">
                {formatDuration(t.duration)} · {Math.round(t.bpm)} BPM · énergie {Math.round(t.energy * 100)} % · {t.n_beats} temps
                {t.uses ? ` · utilisé ${t.uses} fois` : ""} · {t.license ? `licence : ${t.license}` : <span className="warn-text">licence non renseignée</span>}
                {!t.exists && <span className="error-text"> · fichier introuvable</span>}
              </div>
              {playing === t.id && <audio src={api.musicAudioUrl(t.id)} controls autoPlay onEnded={() => setPlaying(null)} />}
              {edit === t.id && <TrackEdit t={t} onDone={() => (setEdit(null), load())} />}
            </div>
            <button className="ghost small" disabled={!t.exists} onClick={() => setPlaying(playing === t.id ? null : t.id)}>
              {playing === t.id ? "■ Stop" : "▶ Écouter"}
            </button>
            <button className="ghost small" onClick={() => setEdit(edit === t.id ? null : t.id)}>
              Infos
            </button>
            <button
              className="ghost small"
              title="Retire de la bibliothèque (le fichier n'est pas supprimé)"
              onClick={() => confirm(`Retirer « ${t.title} » de la bibliothèque ? Le fichier reste sur ton Mac.`) && api.musicDelete(t.id).then(load)}
            >
              Retirer
            </button>
          </div>
        ))}
      </div>
      {browser && (
        <FileBrowser
          mode="import"
          title="Ajouter des musiques (fichiers ou dossiers)"
          onCancel={() => setBrowser(false)}
          onConfirm={(paths) => {
            setBrowser(false);
            api.musicAdd(paths).then(() => setStatus("Analyse des musiques lancée…"), (e: Error) => setStatus(e.message));
          }}
        />
      )}
    </div>
  );
}

function TrackEdit({ t, onDone }: { t: Track; onDone: () => void }) {
  const [v, setV] = useState({ title: t.title, artist: t.artist, license: t.license, source_url: t.source_url });
  return (
    <form
      className="track-edit"
      onSubmit={(e) => {
        e.preventDefault();
        api.musicEdit(t.id, v).then(onDone);
      }}
    >
      <input value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} placeholder="Titre" aria-label="Titre" />
      <input value={v.artist} onChange={(e) => setV({ ...v, artist: e.target.value })} placeholder="Artiste" aria-label="Artiste" />
      <input value={v.license} onChange={(e) => setV({ ...v, license: e.target.value })} placeholder="Licence (ex. CC BY 4.0, YouTube Audio Library)" aria-label="Licence" />
      <input value={v.source_url} onChange={(e) => setV({ ...v, source_url: e.target.value })} placeholder="Lien d'origine" aria-label="Lien d'origine" />
      <div className="muted small">Fichier : {t.path}</div>
      <button className="primary small" type="submit">
        Enregistrer
      </button>
    </form>
  );
}

// =============================================================== Tendances
export function TrendsView() {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.trends>> | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [pid, setPid] = useState("");
  const [form, setForm] = useState({ platform: "tiktok", kind: "format", title: "", source_url: "", notes: "", tags: "" });
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [filter, setFilter] = useState("all");
  const load = useCallback(() => api.trends(pid || undefined).then(setData), [pid]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    api.profiles().then((p) => {
      setProfiles(p.profiles);
      setPid((x) => x || p.default);
    });
  }, []);
  if (!data) return <div className="page muted">Chargement…</div>;
  const items = data.trends.filter((t) => filter === "all" || t.platform === filter);
  return (
    <div className="page">
      <div className="page-head">
        <h2>Tendances</h2>
        <span className="spacer" />
        <label className="small">
          Compatibilité avec le style{" "}
          <select value={pid} onChange={(e) => setPid(e.target.value)}>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="muted small">
        Chaque tendance a obligatoirement une source vérifiable (lien). Rien n'est inventé ici.
        <br />
        <b>YouTube</b> : récupération automatique des vidéos populaires du moment via l'API officielle YouTube Data v3 (gratuite, nécessite ta
        propre clé, quota de 10 000 unités/jour).
        <br />
        <b>TikTok</b> : TikTok ne propose pas d'API publique gratuite pour les tendances ; l'outil ne les récupère donc pas tout seul. Colle
        ici les liens que tu repères (Creative Center de TikTok, ta page « Pour toi »…).
      </p>
      {msg && (
        <div className="notice small" onClick={() => setMsg(null)}>
          {msg}
        </div>
      )}
      <div className="trend-cols">
        <div>
          <div className="chips">
            {[["all", "Toutes"], ...Object.entries(data.platforms)].map(([k, l]) => (
              <button key={k} className={`chip ${filter === k ? "on" : ""}`} onClick={() => setFilter(k)}>
                {l}
              </button>
            ))}
          </div>
          {items.length === 0 && <div className="empty muted">Aucune tendance enregistrée.</div>}
          {items.map((t: Trend) => (
            <div key={t.id} className="trend">
              <div>
                <span className="badge">{data.platforms[t.platform]}</span> <span className="badge">{data.kinds[t.kind]}</span>{" "}
                <b>{t.title}</b>
              </div>
              <div className="small">
                Source :{" "}
                <a href={t.source_url} target="_blank" rel="noreferrer noopener">
                  {t.source_url}
                </a>
              </div>
              <div className="muted small">
                Relevée le {t.observed_on} · {t.origin}
                {t.stats?.vues ? ` · ${t.stats.vues.toLocaleString("fr-FR")} vues` : ""}
                {t.tags.length > 0 && ` · #${t.tags.join(" #")}`}
              </div>
              {t.notes && <div className="small">{t.notes}</div>}
              <div className="small">
                Compatibilité avec ton style : <b>{t.compat.score} %</b>
                {t.compat.common.length > 0 && <span className="muted"> (mots communs : {t.compat.common.join(", ")})</span>}
              </div>
              <button className="ghost small" onClick={() => api.trendDelete(t.id).then(load)}>
                Supprimer
              </button>
            </div>
          ))}
        </div>
        <div>
          <form
            className="card-form"
            onSubmit={(e) => {
              e.preventDefault();
              api
                .trendAdd({ ...form, tags: form.tags.split(/[,#\s]+/).filter(Boolean) })
                .then(() => {
                  setForm({ ...form, title: "", source_url: "", notes: "", tags: "" });
                  load();
                })
                .catch((err: Error) => setMsg(err.message));
            }}
          >
            <h3>Ajouter une tendance</h3>
            <div className="row">
              <select value={form.platform} onChange={(e) => setForm({ ...form, platform: e.target.value })} aria-label="Plateforme">
                {Object.entries(data.platforms).map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
              <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} aria-label="Type">
                {Object.entries(data.kinds).map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
            </div>
            <input required placeholder="Titre (ex. transition « main devant l'objectif »)" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            <input required type="url" placeholder="Lien source (obligatoire) https://…" value={form.source_url} onChange={(e) => setForm({ ...form, source_url: e.target.value })} />
            <input placeholder="Mots-clés (ex. graduation, émotion)" value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} />
            <textarea rows={2} placeholder="Notes" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            <button className="primary" type="submit">
              Ajouter
            </button>
          </form>
          <div className="card-form">
            <h3>YouTube (automatique)</h3>
            <p className="small muted">
              {data.settings.youtube_key_set ? "✓ Clé enregistrée sur ce Mac." : "Aucune clé. "}
              Pour en obtenir une gratuitement : console.cloud.google.com → créer un projet → activer « YouTube Data API v3 » → Identifiants →
              Créer une clé API. La clé reste sur ton Mac et n'est envoyée qu'à Google.
            </p>
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                api.trendSettings(key || null, "FR").then(() => {
                  setKey("");
                  load();
                });
              }}
            >
              <input type="password" placeholder="Clé API YouTube" value={key} onChange={(e) => setKey(e.target.value)} aria-label="Clé API YouTube" />
              <button type="submit">Enregistrer</button>
            </form>
            <button
              disabled={!data.settings.youtube_key_set}
              onClick={() =>
                api
                  .trendYoutube()
                  .then((r) => setMsg(`${r.added} vidéo(s) populaire(s) ajoutée(s) depuis YouTube (France).`))
                  .then(load)
                  .catch((err: Error) => setMsg(err.message))
              }
            >
              Récupérer les vidéos populaires YouTube
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

// =============================================================== Réglages IA
export function SettingsView() {
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [pulls, setPulls] = useState<Record<string, { state: string; progress: number; message: string }>>({});
  const [prof, setProf] = useState<Awaited<ReturnType<typeof api.profiles>> | null>(null);
  const [tr, setTr] = useState<Awaited<ReturnType<typeof api.transcription>> | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => {
    api.aiStatus().then((s) => {
      setAi(s);
      setPulls(s.pulls);
    });
    api.profiles().then(setProf);
    api.transcription().then(setTr);
  }, []);
  useEffect(load, [load]);
  useEffect(
    () =>
      subscribeEvents(
        (e) => {
          if (e.event !== "model") return;
          setPulls((p) => ({ ...p, [e.model]: { state: e.state, progress: e.progress, message: e.message } }));
          if (e.state === "done" || e.state === "error") api.aiStatus().then(setAi);
        },
        () => undefined,
      ),
    [],
  );
  return (
    <div className="page">
      <h2>Réglages IA</h2>
      {msg && (
        <div className="notice small" onClick={() => setMsg(null)}>
          {msg}
        </div>
      )}
      <section className="card-form">
        <h3>Confidentialité</h3>
        <p className="small">
          Tout tourne sur ton Mac : analyse des plans, transcription (Whisper), description des images et chat (Ollama). Tes vidéos ne sont
          envoyées à aucun service. Seules exceptions, et seulement si tu les utilises : le téléchargement des modèles d'IA (une fois) et la
          récupération des tendances YouTube (aucune vidéo envoyée, seulement ta clé). Tes rushs originaux ne sont jamais modifiés.
        </p>
      </section>
      <section className="card-form">
        <h3>Transcription</h3>
        <p className="small">
          {tr?.available ? `✓ ${tr.engine} · modèle ${tr.model}${tr.downloaded === false ? " (téléchargé au premier usage, ~1,6 Go)" : ""}` : "Moteur de transcription non disponible."}
        </p>
      </section>
      <section className="card-form">
        <h3>IA locale (Ollama)</h3>
        {!ai ? (
          <p className="muted small">…</p>
        ) : !ai.ollama ? (
          <p className="small warn-text">
            Ollama n'est pas lancé. Il s'installe et démarre tout seul quand tu relances l'app MY AI VIDEO STUDIO (double-clic sur l'icône du Bureau). Sans lui, tout fonctionne quand même : le récit et le chat utilisent des règles, les catégories de plans sont
            estimées.
          </p>
        ) : (
          <p className="small ok-text">✓ Ollama est lancé.</p>
        )}
        {ai &&
          [
            [ai.text_model, ai.text_ready, "Récit du montage et chat en langage libre"],
            [ai.vision_model, ai.vision_ready, "Description de chaque plan (qui, quoi, où) pour mieux choisir"],
          ].map(([m, ready, role]) => {
            const p = pulls[m as string];
            return (
              <div key={m as string} className="model-row small">
                <div>
                  <b>{m as string}</b> · {ai.sizes[m as string] ?? ""} · {role as string}
                </div>
                {ready ? (
                  <span className="ok-text">✓ Installé</span>
                ) : p && p.state === "running" ? (
                  <div>
                    {p.message} {Math.round(p.progress * 100)} %
                    <div className="progress">
                      <div style={{ width: `${Math.round(p.progress * 100)}%` }} />
                    </div>
                  </div>
                ) : (
                  <>
                    {p?.state === "error" && <span className="error-text">{p.message} </span>}
                    <button disabled={!ai.ollama} onClick={() => api.aiPull(m as string).catch((e: Error) => setMsg(e.message))}>
                      Télécharger (une fois)
                    </button>
                  </>
                )}
              </div>
            );
          })}
        <p className="muted small">
          Avec 16 Go de RAM, les deux modèles fonctionnent mais un seul est chargé à la fois ; ils se libèrent après 3 minutes sans usage.
          Ferme les applis gourmandes pendant les analyses.
        </p>
      </section>
      {prof && <ProfilesEditor data={prof} reload={load} setMsg={setMsg} />}
    </div>
  );
}

function ProfilesEditor({
  data,
  reload,
  setMsg,
}: {
  data: Awaited<ReturnType<typeof api.profiles>>;
  reload: () => void;
  setMsg: (m: string) => void;
}) {
  const [id, setId] = useState(data.default);
  const p = data.profiles.find((x) => x.id === id) ?? data.profiles[0];
  const [v, setV] = useState<Profile>(p);
  useEffect(() => {
    setV(p);
  }, [p]);
  if (!p) return null;
  const L = p.learned;
  const top = (o: Record<string, number>) =>
    Object.entries(o)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4)
      .map(([k, n]) => `${k} (${n})`)
      .join(", ") || "—";
  return (
    <section className="card-form">
      <h3>Styles (directions artistiques)</h3>
      <div className="chips">
        {data.profiles.map((x) => (
          <button key={x.id} className={`chip ${x.id === id ? "on" : ""}`} onClick={() => setId(x.id)}>
            {x.name}
            {x.id === data.default ? " ★" : ""}
          </button>
        ))}
        <button
          className="chip"
          onClick={() => {
            const name = prompt("Nom du nouveau style :");
            if (name) api.createProfile({ ...p, id: undefined, builtin: undefined, name }).then((n) => (setId(n.id), reload()), (e: Error) => setMsg(e.message));
          }}
        >
          + Nouveau (copie)
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          api.saveProfile(p.id, { ...v, keywords: v.keywords }).then(() => (setMsg("Style enregistré."), reload()), (er: Error) => setMsg(er.message));
        }}
      >
        <div className="row">
          <label className="small">
            Nom <input value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
          </label>
          <label className="small">
            Intensité
            <select value={v.intensity} onChange={(e) => setV({ ...v, intensity: e.target.value })}>
              {Object.entries(data.intensities).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <label className="small">
            Couleurs
            <select value={v.look} onChange={(e) => setV({ ...v, look: e.target.value })}>
              {Object.entries(data.looks).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="row">
          <label className="small">
            Grain {v.grain}
            <input type="range" min={0} max={20} value={v.grain} onChange={(e) => setV({ ...v, grain: Number(e.target.value) })} />
          </label>
          <label className="small">
            Vignettage {Math.round(v.vignette * 100)} %
            <input type="range" min={0} max={1} step={0.05} value={v.vignette} onChange={(e) => setV({ ...v, vignette: Number(e.target.value) })} />
          </label>
          <label className="small">
            Couleur des titres <input type="color" value={v.title_color} onChange={(e) => setV({ ...v, title_color: e.target.value })} />
          </label>
          <label className="small">
            Couleur d'accent <input type="color" value={v.accent_color} onChange={(e) => setV({ ...v, accent_color: e.target.value })} />
          </label>
        </div>
        <div className="small">Transitions autorisées :</div>
        <div className="chips">
          {Object.entries(data.transitions).map(([k, l]) => (
            <label key={k} className="chip small">
              <input
                type="checkbox"
                checked={v.transitions.includes(k)}
                onChange={(e) => setV({ ...v, transitions: e.target.checked ? [...v.transitions, k] : v.transitions.filter((x) => x !== k) })}
              />{" "}
              {l}
            </label>
          ))}
        </div>
        <label className="small">
          <input type="checkbox" checked={v.captions} onChange={(e) => setV({ ...v, captions: e.target.checked })} /> Sous-titres automatiques par
          défaut
        </label>
        <label className="small">
          Mots-clés (pour la compatibilité avec les tendances)
          <input value={v.keywords.join(", ")} onChange={(e) => setV({ ...v, keywords: e.target.value.split(/,\s*/).filter(Boolean) })} />
        </label>
        <div className="row">
          <button className="primary" type="submit">
            Enregistrer
          </button>
          {data.default !== p.id && (
            <button type="button" onClick={() => api.defaultProfile(p.id).then(reload)}>
              Utiliser par défaut
            </button>
          )}
          {!p.builtin && (
            <button type="button" className="danger" onClick={() => confirm(`Supprimer le style « ${p.name} » ?`) && api.deleteProfile(p.id).then(() => (setId(data.default), reload()))}>
              Supprimer
            </button>
          )}
        </div>
      </form>
      <h3>Ce que l'outil a appris de tes corrections</h3>
      <p className="small">
        {L.edits} correction(s) enregistrée(s). Plans que tu supprimes souvent : {top(L.deleted_categories)}. Défauts que tu enlèves : {top(L.deleted_flags)}.
        Plans que tu gardes : {top(L.kept_categories)}. Durée des plans : ×{L.length_factor.toFixed(2)}.
      </p>
      <p className="muted small">Ces préférences sont utilisées au prochain montage automatique avec ce style.</p>
      <button className="ghost small" onClick={() => confirm("Oublier tout ce qui a été appris pour ce style ?") && api.resetLearning(p.id).then(reload)}>
        Réinitialiser l'apprentissage
      </button>
    </section>
  );
}
