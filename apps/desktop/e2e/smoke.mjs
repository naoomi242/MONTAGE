// Test de bout en bout : moteur réel + interface construite + navigateur réel.
// Usage : npm run build && npm run e2e   (depuis apps/desktop)
import { spawn, execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../../..");
const engine = join(root, "engine");
const py = join(engine, ".venv/bin/python");
const work = mkdtempSync(join(tmpdir(), "mavs-e2e-"));
const rushs = join(work, "rushs");
const out = process.env.E2E_OUT ?? join(root, "e2e-output");
mkdirSync(out, { recursive: true });
const port = 8799;
const base = `http://127.0.0.1:${port}`;

console.log("→ Génération des rushs synthétiques…");
execFileSync(py, ["-c", `import sys; sys.path.insert(0, 'tests'); from conftest import build_fixtures; from pathlib import Path; build_fixtures(Path(${JSON.stringify(rushs)}))`], { cwd: engine, stdio: "inherit" });

console.log("→ Démarrage du moteur…");
const proc = spawn(py, [join(here, "engine_fake_whisper.py")], {
  cwd: engine,
  env: { ...process.env, MAVS_PORT: String(port), MAVS_DATA_DIR: join(work, "data"), MAVS_PROJECTS_DIR: join(work, "projects"), MAVS_UI_DIR: join(root, "apps/desktop/dist") },
  stdio: ["ignore", "inherit", "inherit"],
});
const stop = () => proc.kill("SIGTERM");
process.on("exit", stop);

async function waitHealth() {
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${base}/api/health`)).ok) return;
    } catch {}
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("moteur injoignable");
}

const check = (cond, msg) => {
  if (!cond) throw new Error("ÉCHEC : " + msg);
  console.log("  ✓ " + msg);
};

let browser;
try {
  await waitHealth();
  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const consoleErrors = [];
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
  page.on("pageerror", (e) => consoleErrors.push(String(e)));

  await page.goto(base);
  await page.getByLabel("Nom du projet").fill("Graduation Recap");
  await page.getByRole("button", { name: "Créer" }).click();
  await page.getByRole("heading", { name: "Graduation Recap" }).waitFor();
  check(true, "projet créé et ouvert");

  await page.getByRole("button", { name: "+ Importer des rushs" }).click();
  await page.getByLabel("Chemin").fill(rushs);
  await page.getByRole("button", { name: "Aller" }).click();
  await page.getByLabel("Sélectionner jour1").check();
  await page.screenshot({ path: join(out, "1-import.png") });
  await page.getByRole("button", { name: /^Importer \(1\)/ }).click();

  try {
    await page.waitForFunction(() => document.querySelectorAll(".media-card").length === 5, null, { timeout: 60000 });
  } catch (e) {
    const diag = await page.evaluate(async () => {
      const r = await (await fetch("/api/projects")).json();
      const pid = r.recent[0].id;
      const jobs = await (await fetch(`/api/projects/${pid}/jobs`)).json();
      const media = await (await fetch(`/api/projects/${pid}/media`)).json();
      return { cards: document.querySelectorAll(".media-card").length, jobs: jobs.map((j) => [j.type, j.status, j.message, j.error]), media: media.map((m) => m.filename) };
    });
    console.log(JSON.stringify(diag, null, 1));
    await page.screenshot({ path: join(out, "fail.png") });
    throw e;
  }
  check(true, "5 rushs importés (fichier corrompu et .txt écartés)");
  await page.waitForFunction(() => !document.body.innerText.includes("Préparation…"), null, { timeout: 120000 });
  check(true, "proxies générés pour tous les médias");

  await page.locator(".media-card", { hasText: "arrivee_1080p30.mp4" }).click();
  const video = page.locator(".screen video");
  await video.waitFor();
  await page.waitForFunction(() => document.querySelector(".screen video")?.readyState >= 2, null, { timeout: 20000 });
  await page.getByTitle("Lecture / pause (espace)").click();
  await page.waitForTimeout(1200);
  const t = await video.evaluate((v) => v.currentTime);
  check(t > 0.5, `la vidéo se lit (t=${t.toFixed(2)} s)`);
  await page.keyboard.press("Space");
  await video.evaluate((v) => (v.currentTime = 1));
  await page.waitForTimeout(200);
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(200);
  const t2 = await video.evaluate((v) => v.currentTime);
  check(Math.abs(t2 - (1 + 1 / 30)) < 0.02, `avance d'une image (t=${t2.toFixed(3)})`);
  await page.keyboard.press("i");
  await video.evaluate((v) => (v.currentTime = 3));
  await page.waitForTimeout(200);
  await page.keyboard.press("o");
  await page.waitForTimeout(400);
  const marksText = (await page.locator(".marks").innerText()) + " | erreurs: " + (await page.locator(".player").innerText()).split("\n").filter((l) => l.includes("doit") || l.includes("rror")).join(";") + " | t=" + (await video.evaluate((v) => v.currentTime + " paused=" + v.paused));
  check(marksText.includes("00:00:01:01") && marksText.includes("00:00:03:00"), `points d'entrée/sortie enregistrés (${marksText.replace(/\n/g, " ")})`);
  await page.screenshot({ path: join(out, "2-projet.png") });

  await page.locator(".media-card", { hasText: "selfie_portrait.mov" }).click();
  await page.waitForFunction(() => document.querySelector(".screen video")?.videoHeight === 1280, null, { timeout: 20000 });
  check(true, "vidéo portrait affichée dans le bon sens (720×1280)");

  // Phase 2 : plans, transcription, recherche dans ce qui est dit
  await page.locator(".media-card", { hasText: "arrivee_1080p30.mp4" }).click();
  await page.locator(".screen video").waitFor();
  await page.getByRole("button", { name: /^Plans/ }).click();
  await page.locator(".shot").first().waitFor({ timeout: 120000 });
  const shotImgOk = await page.locator(".shot img").first().evaluate((img) => img.complete && img.naturalWidth > 0);
  check(shotImgOk, `plans détectés avec images-clés (${await page.locator(".shot").count()} plan(s))`);
  await page.getByRole("button", { name: "Transcription" }).click();
  await page.locator(".word", { hasText: "diplômes" }).waitFor({ timeout: 120000 });
  check((await page.locator(".word.hesitation").count()) >= 1 && (await page.locator(".word.repetition").count()) >= 1, "transcription avec hésitations et répétitions surlignées");
  await page.locator(".word", { hasText: "diplômes" }).click();
  await page.waitForTimeout(300);
  const tw = await page.locator(".screen video").evaluate((v) => v.currentTime);
  check(Math.abs(tw - 3.1) < 0.1, `clic sur un mot → lecture à cet instant (t=${tw.toFixed(2)})`);
  await page.screenshot({ path: join(out, "4-transcription.png") });
  await page.getByLabel("Rechercher").fill("diplomes");
  await page.locator(".hit").first().waitFor();
  const nHits = await page.locator(".hit").count();
  await page.locator(".hit", { hasText: "ambiance_25fps.mp4" }).click();
  await page.waitForFunction(() => document.querySelector(".details h2")?.textContent === "ambiance_25fps.mp4");
  check(nHits >= 3, `recherche « diplomes » dans ce qui est dit : ${nHits} passage(s), clic → bon rush`);
  await page.screenshot({ path: join(out, "5-recherche.png") });
  await page.getByLabel("Rechercher").fill("");
  await page.getByRole("button", { name: "Plans" }).first().waitFor();

  await page.getByRole("button", { name: "Journal" }).click();
  await page.locator(".log-row").first().waitFor();
  const logText = await page.locator(".log").innerText();
  check(logText.includes("5 importé(s)"), "journal des opérations");
  await page.screenshot({ path: join(out, "3-journal.png") });

  // Persistance : fermer, revenir, rouvrir
  await page.getByRole("button", { name: "← Projets" }).click();
  await page.getByRole("button", { name: /Graduation Recap/ }).first().click();
  await page.waitForFunction(() => document.querySelectorAll(".media-card").length === 5);
  await page.locator(".media-card", { hasText: "arrivee_1080p30.mp4" }).click();
  await page.locator(".marks").waitFor();
  check((await page.locator(".marks").innerText()).includes("00:00:03:00"), "projet rouvert avec ses repères");

  check(consoleErrors.length === 0, `aucune erreur console${consoleErrors.length ? " : " + consoleErrors.join(" | ") : ""}`);
  console.log(`\nOK — captures dans ${out}`);
} finally {
  await browser?.close();
  stop();
}
