import { useCallback, useEffect, useState } from "react";
import { api, type ProjectSummary, type RecentProject } from "./api";
import FileBrowser from "./FileBrowser";
import { formatDate } from "./format";

export default function Home({ onOpen }: { onOpen: (p: ProjectSummary) => void }) {
  const [recent, setRecent] = useState<RecentProject[]>([]);
  const [defaultParent, setDefaultParent] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [browsing, setBrowsing] = useState(false);

  const load = useCallback(() => {
    api.projects().then((r) => {
      setRecent(r.recent);
      setDefaultParent(r.default_parent);
    });
  }, []);
  useEffect(load, [load]);

  const run = async (fn: () => Promise<ProjectSummary>) => {
    setBusy(true);
    setError(null);
    try {
      onOpen(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="home">
      <header className="home-header">
        <h1 className="brand">MY AI VIDEO STUDIO</h1>
        <p className="muted">Ton monteur vidéo local. Tes rushs restent sur ton Mac et ne sont jamais modifiés.</p>
      </header>

      <section className="card">
        <h2>Nouveau projet</h2>
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) run(() => api.createProject(name.trim()));
          }}
        >
          <input
            autoFocus
            placeholder="Nom du projet (ex. Graduation Recap)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-label="Nom du projet"
          />
          <button className="primary" disabled={!name.trim() || busy}>
            Créer
          </button>
        </form>
        <p className="muted small">Emplacement : {defaultParent}</p>
      </section>

      <section className="card">
        <div className="row spread">
          <h2>Projets récents</h2>
          <button onClick={() => setBrowsing(true)}>Ouvrir un projet…</button>
        </div>
        {error && <p className="error-text">{error}</p>}
        {recent.length === 0 ? (
          <p className="muted">Aucun projet pour l'instant.</p>
        ) : (
          <ul className="recent-list">
            {recent.map((p) => (
              <li key={p.path} className={p.exists ? "" : "missing"}>
                <button className="link-like" disabled={!p.exists || busy} onClick={() => run(() => api.openProject(p.path))}>
                  <strong>{p.name}</strong>
                  <span className="muted small">{p.path}</span>
                </button>
                <span className="muted small">{p.exists ? `ouvert le ${formatDate(p.opened_at)}` : "dossier introuvable"}</span>
                <button
                  className="ghost small"
                  title="Retirer de la liste (ne supprime rien sur le disque)"
                  onClick={() => api.forgetProject(p.path).then(load)}
                >
                  Retirer de la liste
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {browsing && (
        <FileBrowser
          mode="project"
          title="Ouvrir un projet (.mavs)"
          onCancel={() => setBrowsing(false)}
          onConfirm={(paths) => {
            setBrowsing(false);
            run(() => api.openProject(paths[0]));
          }}
        />
      )}
    </div>
  );
}
