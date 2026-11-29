// Regenerate the app and tray icons from the SVG masters in icons-src/ (run `npm ci` once, then `npm run icons`).
// The Tauri CLI renders them (resvg), so no other tool is needed:
//   icons-src/app-icon.svg   -> src-tauri/icons/ 32x32.png, 128x128.png, 128x128@2x.png, icon.png, icon.icns, icon.ico
//   icons-src/tray/<s>.svg   -> src-tauri/icons/tray/ <s>.png (16 px) and <s>@2x.png (32 px), in colour, for
//                               Linux and Windows; <s>-template.png (18 px) and <s>-template@2x.png (36 px), black
//                               on transparent with 1 px of air, for the macOS menu bar (drawn at 18 pt).
import { execFileSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "icons-src");
const ICONS = join(ROOT, "src-tauri", "icons");
const TAURI = join(ROOT, "node_modules", "@tauri-apps", "cli", "tauri.js");
const APP_FILES = ["32x32.png", "128x128.png", "128x128@2x.png", "icon.png", "icon.icns", "icon.ico"];
// macOS template images carry only shape: every part black, the cap's face left open.
const TEMPLATE_STYLE = "<style>.cap,.cap-fault,.ink{fill:none;stroke:#000}.led-off,.calm,.fault{fill:#000}.led-on{fill:#000;stroke:#000}</style>";

const work = mkdtempSync(join(tmpdir(), "aqt-icons-"));
let runs = 0;

/** Render an SVG file with `tauri icon`; with sizes, only those PNGs (`<n>x<n>.png`). Returns the output folder. */
function render(svg, sizes) {
  const out = join(work, String(runs++));
  const args = [TAURI, "icon", svg, "-o", out];
  if (sizes) args.push("--png", sizes.join(","));
  execFileSync(process.execPath, args, { stdio: "pipe" }); // its stderr comes with the error if it fails
  return out;
}

try {
  const app = render(join(SRC, "app-icon.svg"));
  for (const name of APP_FILES) copyFileSync(join(app, name), join(ICONS, name));

  const tray = join(ICONS, "tray");
  mkdirSync(tray, { recursive: true });
  for (const file of readdirSync(join(SRC, "tray")).filter((f) => f.endsWith(".svg")).sort()) {
    const state = file.slice(0, -4);
    const svg = readFileSync(join(SRC, "tray", file), "utf8");
    if (!/<style>[^<]*<\/style>/.test(svg)) throw new Error(`${file}: no <style> block to swap for the template`);
    const colour = render(join(SRC, "tray", file), [16, 32]);
    copyFileSync(join(colour, "16x16.png"), join(tray, `${state}.png`));
    copyFileSync(join(colour, "32x32.png"), join(tray, `${state}@2x.png`));
    if (!svg.includes('viewBox="0 0 16 16" width="16" height="16"')) throw new Error(`${file}: not on the 16 px grid`);
    const templateSvg = join(work, `${state}-template.svg`);
    writeFileSync(templateSvg, svg
      .replace(/<style>[^<]*<\/style>/, TEMPLATE_STYLE)
      .replace('viewBox="0 0 16 16" width="16" height="16"', 'viewBox="-1 -1 18 18" width="18" height="18"'));
    const template = render(templateSvg, [18, 36]);
    copyFileSync(join(template, "18x18.png"), join(tray, `${state}-template.png`));
    copyFileSync(join(template, "36x36.png"), join(tray, `${state}-template@2x.png`));
    console.log(`tray ${state}`);
  }
  console.log(`app icons: ${APP_FILES.join(", ")}`);
} finally {
  rmSync(work, { recursive: true, force: true });
}
