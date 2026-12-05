import { useEffect, useRef, useState } from "react";
import { api, type FsListing } from "./api";
import { formatBytes } from "./format";

/**
 * Explorateur de fichiers servi par le moteur local.
 * Nécessaire en mode navigateur : un navigateur ne donne pas le chemin réel des
 * fichiers glissés, or on veut RÉFÉRENCER les originaux, pas les copier.
 */
export default function FileBrowser({
  mode,
  title,
  onConfirm,
  onCancel,
}: {
  mode: "import" | "project" | "folder";
  title: string;
  onConfirm: (paths: string[]) => void;
  onCancel: () => void;
}) {
  const [listing, setListing] = useState<FsListing | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [typed, setTyped] = useState("");

  const reqId = useRef(0);
  const go = (path?: string) => {
    setError(null);
    const id = ++reqId.current;
    api
      .fsList(path)
      .then((l) => {
        if (id !== reqId.current) return; // une réponse plus ancienne arrive après la dernière demande
        setListing(l);
        setTyped(l.path);
        if (mode !== "import") setSelected(new Set());
      })
      .catch((e: Error) => id === reqId.current && setError(e.message));
  };
  useEffect(() => go(), []); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (path: string) => {
    const next = new Set(mode === "import" ? selected : []);
    if (next.has(path)) next.delete(path);
    else next.add(path);
    setSelected(next);
  };

  const canConfirm = mode === "folder" ? !!listing : selected.size > 0;
  const confirm = () => {
    if (mode === "folder") onConfirm([selected.values().next().value ?? listing!.path]);
    else onConfirm([...selected]);
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-label={title}>
      <div className="modal">
        <div className="row spread">
          <h2>{title}</h2>
          <button className="ghost" onClick={onCancel} aria-label="Fermer">
            ✕
          </button>
        </div>
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            go(typed);
          }}
        >
          <input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Chemin" />
          <button type="submit">Aller</button>
        </form>
        <div className="browser">
          <nav className="browser-side">
            {listing && (
              <button className="ghost" onClick={() => go(listing.home)}>
                Dossier personnel
              </button>
            )}
            {listing?.shortcuts.map((s) => (
              <button key={s.path} className="ghost" onClick={() => go(s.path)}>
                {s.name}
              </button>
            ))}
          </nav>
          <div className="browser-list">
            {error && <p className="error-text">{error}</p>}
            {listing?.parent && (
              <div className="fs-row parent">
                <button className="link-like" onClick={() => go(listing.parent!)}>
                  ↩ Dossier parent
                </button>
              </div>
            )}
            {listing?.entries.map((e) => {
              const selectable = mode === "import" || (mode === "project" && e.project) || (mode === "folder" && e.dir);
              const isSel = selected.has(e.path);
              return (
                <div
                  key={e.path}
                  className={`fs-row ${isSel ? "selected" : ""}`}
                  onDoubleClick={() => (e.dir && !e.project ? go(e.path) : selectable && onConfirm([e.path]))}
                >
                  {selectable ? (
                    <input type="checkbox" checked={isSel} onChange={() => toggle(e.path)} aria-label={`Sélectionner ${e.name}`} />
                  ) : (
                    <span className="checkbox-spacer" />
                  )}
                  <button className="link-like" onClick={() => (e.dir && !e.project ? go(e.path) : selectable && toggle(e.path))}>
                    {e.project ? "🎬" : e.dir ? "📁" : "🎞️"} {e.name}
                  </button>
                  <span className="muted small">{e.dir ? "" : formatBytes(e.size)}</span>
                </div>
              );
            })}
            {listing && listing.entries.length === 0 && <p className="muted">Aucun média ni dossier ici.</p>}
          </div>
        </div>
        <div className="row spread">
          <span className="muted small">
            {mode === "import" && "Coche des fichiers et/ou des dossiers (les sous-dossiers sont inclus). Les originaux ne sont ni copiés ni modifiés."}
            {mode === "project" && "Sélectionne un dossier de projet .mavs."}
            {mode === "folder" && "Ouvre le dossier où chercher, puis valide."}
          </span>
          <div className="row">
            <button onClick={onCancel}>Annuler</button>
            <button className="primary" disabled={!canConfirm} onClick={confirm}>
              {mode === "import" ? `Importer (${selected.size})` : mode === "folder" ? "Chercher ici" : "Ouvrir"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
