import { useEffect, useState } from "react";
import { api, type ProjectSummary } from "./api";
import Home from "./Home";
import ProjectView from "./ProjectView";

export default function App() {
  const [engine, setEngine] = useState<"checking" | "ok" | "down">("checking");
  const [project, setProject] = useState<ProjectSummary | null>(null);

  useEffect(() => {
    let alive = true;
    const check = () =>
      api
        .health()
        .then(() => alive && setEngine("ok"))
        .catch(() => alive && setEngine("down"));
    check();
    const t = setInterval(check, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  if (engine === "down") {
    return (
      <div className="center-screen">
        <div className="card narrow">
          <h1 className="brand">MY AI VIDEO STUDIO</h1>
          <p className="error-text">Le moteur local ne répond pas.</p>
          <p className="muted">
            Lance-le avec <code>./scripts/start.sh</code> depuis le dossier du projet, puis recharge cette page.
          </p>
        </div>
      </div>
    );
  }
  if (engine === "checking") return <div className="center-screen muted">Connexion au moteur…</div>;

  return project ? (
    <ProjectView
      key={project.id}
      initial={project}
      onClose={async () => {
        await api.closeProject(project.id).catch(() => undefined);
        setProject(null);
      }}
    />
  ) : (
    <Home onOpen={setProject} />
  );
}
