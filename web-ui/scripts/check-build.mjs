import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const webUiRoot = resolve(import.meta.dirname, "..");
const committedDir = resolve(webUiRoot, "../h_ui/surfaces/web/static");
const files = ["index.html", "app.css", "app.js"];

const before = new Map(files.map((f) => [f, readFileSync(join(committedDir, f))]));
const tmpOut = mkdtempSync(join(tmpdir(), "h-ui-build-check-"));

try {
  execFileSync("npx", ["vite", "build", "--outDir", tmpOut], {
    cwd: webUiRoot,
    stdio: "inherit",
  });
  let mismatches = 0;
  for (const f of files) {
    const fresh = readFileSync(join(tmpOut, f));
    if (!fresh.equals(before.get(f))) {
      console.error(`Mismatch: h_ui/surfaces/web/static/${f} differs from fresh build.`);
      mismatches += 1;
    }
  }
  if (mismatches > 0) {
    process.exitCode = 1;
  } else {
    console.log("OK: committed h_ui/surfaces/web/static/ matches fresh build.");
  }
} finally {
  rmSync(tmpOut, { recursive: true, force: true });
}
