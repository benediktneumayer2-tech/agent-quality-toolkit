// Regenerate the app and tray icons from the SVG masters in icons-src/ (run `npm ci` once, then `npm run icons`).
// The Tauri CLI renders every picture (resvg). Below 48 px each size comes from the drawing made for its pixel grid,
// so this script takes the pictures from the right render and packs the .ico and .icns itself; no other tool is needed:
//   app-icon.svg (Windows and Linux, full bleed) and app-icon-16|24|32.svg
//     -> src-tauri/icons/ 32x32.png (the 32 px drawing), 128x128.png, 128x128@2x.png, icon.png, and icon.ico
//        (16, 24 and 32 px from the small drawings, 48, 64 and 256 px from the master)
//   app-icon-macos.svg (Apple's icon grid: margin and shadow) and app-icon-macos-16|32.svg
//     -> src-tauri/icons/icon.icns (16 px, 32 px and 16 pt @2x from the small drawings, 64 px and up from the master)
//   tray/<s>.svg -> src-tauri/icons/tray/ <s>.png (16 px) and <s>@2x.png (32 px), in colour, for Linux and Windows;
//                   <s>-template.png (18 px) and <s>-template@2x.png (36 px), black on transparent with 1 px of air,
//                   for the macOS menu bar (drawn at 18 pt).
import { execFileSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(ROOT, "icons-src");
const ICONS = join(ROOT, "src-tauri", "icons");
const TAURI = join(ROOT, "node_modules", "@tauri-apps", "cli", "tauri.js");
// macOS template images carry only shape: both halves and the state mark black, the keyline gone.
const TEMPLATE_STYLE = "<style>.line{fill:none;stroke:none}.half,.calm,.fault{fill:#000}.edge,.ring{fill:none;stroke:#000}.led{fill:#000;stroke:#000}</style>";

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

/** One picture of an .ico by its size: [the 12 bytes of its directory entry before the offset, its data]. */
function icoPicture(file, px) {
  const ico = readFileSync(file);
  for (let i = 0; i < ico.readUInt16LE(4); i++) {
    const entry = ico.subarray(6 + 16 * i, 22 + 16 * i);
    const at = entry.readUInt32LE(12);
    if ((entry[0] || 256) === px) return [entry.subarray(0, 12), ico.subarray(at, at + entry.readUInt32LE(8))];
  }
  throw new Error(`${file}: no ${px} px picture`);
}

function writeIco(file, pictures) {
  const head = Buffer.alloc(6 + 16 * pictures.length);
  head.writeUInt16LE(1, 2);
  head.writeUInt16LE(pictures.length, 4);
  let at = head.length;
  pictures.forEach(([entry, data], i) => {
    entry.copy(head, 6 + 16 * i);
    head.writeUInt32LE(at, 18 + 16 * i);
    at += data.length;
  });
  writeFileSync(file, Buffer.concat([head, ...pictures.map(([, data]) => data)]));
}

/** The chunks of an .icns with the given types (is32, ic07, ...), each with its 8-byte header. */
function icnsChunks(file, types) {
  const icns = readFileSync(file);
  const chunks = new Map();
  for (let at = 8; at < icns.length; at += icns.readUInt32BE(at + 4)) {
    chunks.set(icns.toString("latin1", at, at + 4), icns.subarray(at, at + icns.readUInt32BE(at + 4)));
  }
  return types.map((type) => {
    if (!chunks.has(type)) throw new Error(`${file}: no ${type} chunk`);
    return chunks.get(type);
  });
}

function writeIcns(file, chunks) {
  const head = Buffer.alloc(8);
  head.write("icns", 0, "latin1");
  head.writeUInt32BE(8 + chunks.reduce((sum, chunk) => sum + chunk.length, 0), 4);
  writeFileSync(file, Buffer.concat([head, ...chunks]));
}

try {
  const app = render(join(SRC, "app-icon.svg"));
  const small = Object.fromEntries([16, 24, 32].map((px) => [px, render(join(SRC, `app-icon-${px}.svg`))]));
  for (const name of ["128x128.png", "128x128@2x.png", "icon.png"]) copyFileSync(join(app, name), join(ICONS, name));
  copyFileSync(join(small[32], "32x32.png"), join(ICONS, "32x32.png"));
  writeIco(join(ICONS, "icon.ico"), [
    ...[16, 24, 32].map((px) => icoPicture(join(small[px], "icon.ico"), px)),
    ...[48, 64, 256].map((px) => icoPicture(join(app, "icon.ico"), px)),
  ]);

  const mac = render(join(SRC, "app-icon-macos.svg"));
  const mac16 = render(join(SRC, "app-icon-macos-16.svg"));
  const mac32 = render(join(SRC, "app-icon-macos-32.svg"));
  writeIcns(join(ICONS, "icon.icns"), [
    ...icnsChunks(join(mac16, "icon.icns"), ["is32", "s8mk"]),                 // 16 px
    ...icnsChunks(join(mac32, "icon.icns"), ["il32", "l8mk", "ic11"]),         // 32 px, and 16 pt @2x
    ...icnsChunks(join(mac, "icon.icns"), ["ic12", "ic07", "ic13", "ic08", "ic14", "ic09", "ic10"]), // 64 to 1024 px
  ]);
  console.log("app icons: 32x32.png, 128x128.png, 128x128@2x.png, icon.png, icon.ico, icon.icns");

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
} finally {
  rmSync(work, { recursive: true, force: true });
}
