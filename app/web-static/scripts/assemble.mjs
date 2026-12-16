// 将两个独立应用组装为一个可静态托管的站点。
// < Last Update @ 2026-12-12 14:39:49 >
//
// CHANGELOG
//   - 2026-12-12 仅在组装时添加双向导航。
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {cp, mkdtemp, readFile, readdir, rename, rm, stat, writeFile} from "node:fs/promises";
import {basename, join, relative} from "node:path";
import {fileURLToPath} from "node:url";

const host = fileURLToPath(new URL("../", import.meta.url));
const repo = join(host, "../..");
const backpack = join(host, "../backpack-static/dist");
const backpackSource = join(host, "../backpack-static/src");
const acoppo = join(host, "../acoppo-static");
const localBadges = join(acoppo, "img", "badges");
const dist = join(host, "dist");
const androidDemo = "material/android-app-demo.mp4";
const marker = "<!-- site-navigation -->";
const cached = process.argv.includes("--if-changed");
const stamp = ".assembly.json";
const prepare = join(acoppo, "vendor-build/prepare.mjs");
const python = process.env.LAOZU_PYTHON || (process.platform === "win32" ? "python" : "python3");
const includeAcoppo = path => !basename(path).startsWith(".")
  && path !== join(acoppo, "img/icon-laozu-toolbox.png") && path !== localBadges && !/^citiaodi_.*\.png$/.test(basename(path));

// 两种启动脚本共用这份检查。页面源码由组装步骤直接复制。
async function needsBackpackBuild() {
  const app = join(backpack, "..");
  const outputs = ["data/catalog.bin", "data/board.zip", "data/cells.zip", "data/equipment.json",
    "data/icons.json", "data/images", "data/thumbs", "bitboard.mjs", "bitboard.wasm",
    "image-kernels.mjs", "image-kernels.wasm", "opencv-LICENSE.txt"];
  const inputs = ["assets/catalog.json", "assets/images.zip", "component/common/catalog.py",
    "component/common/asset_images.py", "component/common/equipment_groups.py", "component/common/evidence.py",
    "component/board_recognition/awakening_notice_glyphs.json", "component/optimizer/bitboard.cpp"]
    .map(name => join(repo, name));
  inputs.push(join(app, "requirements-build.txt"));
  for (const [dir, suffix] of [["src", ".cpp"], ["scripts", ".py"]]) {
    for (const name of await readdir(join(app, dir))) {
      if (name.endsWith(suffix)) inputs.push(join(app, dir, name));
    }
  }
  try {
    const [catalog] = await Promise.all(outputs.map(name => stat(join(backpack, name), {bigint: true})));
    const sources = await Promise.all(inputs.map(path => stat(path, {bigint: true})));
    return sources.some(file => file.mtimeNs > catalog.mtimeNs);
  } catch (error) {
    if (error.code === "ENOENT") return true;
    throw error;
  }
}

if (process.argv.includes("--ensure-backpack") && await needsBackpackBuild()) {
  const options = {cwd: repo, stdio: "inherit"};
  if (process.platform === "win32") {
    execFileSync(python, ["-X", "utf8", "app/backpack-static/scripts/build.py"], options);
  } else {
    execFileSync("bash", ["app/backpack-static/start.sh", "--build-only"], options);
  }
}

async function acoppoSources() {
  return (await readdir(acoppo))
    .filter(name => /\.(?:html|css|js)$/.test(name) || name === "img" || name === "vendor")
    .map(name => join(acoppo, name))
    .filter(includeAcoppo);
}

async function files(directory, include = () => true) {
  const entries = await readdir(directory, {withFileTypes: true});
  return (await Promise.all(entries.map(entry => {
    const path = join(directory, entry.name);
    if (!include(path)) return [];
    return entry.isDirectory() ? files(path, include) : [path];
  }))).flat();
}

async function fingerprint(sources) {
  const inputs = [
    fileURLToPath(import.meta.url), join(repo, androidDemo),
    ...["../tool-nav.css", "../acoppo_assets.py", "../../assets/catalog.json",
      "../../assets/images.zip", "../../assets/icon-laozu-toolbox.png", "../../component/common/asset_images.py"].map(path => join(host, path)),
    ...await files(backpack),
    ...await files(backpackSource),
    ...await files(join(acoppo, "vendor-build"), path => includeAcoppo(path) && basename(path) !== "node_modules"),
    ...(await Promise.all(sources.map(path =>
      ["img", "vendor"].includes(basename(path)) ? files(path, includeAcoppo) : [path]))).flat(),
  ];
  const metadata = await Promise.all(inputs.sort().map(async path => {
    const {size, mtimeNs} = await stat(path, {bigint: true});
    return [relative(repo, path), String(size), String(mtimeNs)];
  }));
  return createHash("sha256").update(JSON.stringify([python, metadata])).digest("hex");
}

async function inventory(root) {
  return (await readdir(root, {recursive: true, withFileTypes: true}))
    .filter(entry => !entry.isDirectory() && entry.name !== stamp)
    .map(entry => join(entry.parentPath, entry.name).slice(root.length + 1))
    .sort();
}

if (cached) {
  try {
    const previous = JSON.parse(await readFile(join(dist, stamp), "utf8"));
    if (previous.input === await fingerprint(await acoppoSources())
        && JSON.stringify(previous.files) === JSON.stringify(await inventory(dist))) {
      console.log(`静态站点产物未变更，复用 ${dist}`);
      process.exit(0);
    }
  } catch (error) {
    if (error.code !== "ENOENT" && !(error instanceof SyntaxError)) throw error;
  }
}

execFileSync(process.execPath, [prepare], {stdio: "inherit"});
const sources = await acoppoSources();
const input = cached ? await fingerprint(sources) : null;

const workspace = await mkdtemp(join(host, ".local-site-"));
const site = join(workspace, "site");
const previous = join(workspace, "previous");
let keepPrevious = false;
try {
  await cp(backpack, site, {recursive: true, filter: path =>
    path === backpack || !["optimizer", "recognition"].includes(basename(path))});
  await cp(backpackSource, site, {recursive: true, filter: path =>
    path === backpackSource || ["optimizer", "recognition"].includes(basename(path)) || /\.(html|css|js)$/.test(path)});

  await cp(join(repo, "assets/icon-laozu-toolbox.png"), join(site, "img/icon-laozu-toolbox.png"));
  await cp(join(repo, androidDemo), join(site, androidDemo));
  const acoppoTarget = join(site, "acoppo");
  for (const source of sources) {
    await cp(source, join(acoppoTarget, basename(source)), {recursive: true, filter: includeAcoppo});
  }
  execFileSync(python, ["-m", "app.acoppo_assets", "--output", acoppoTarget], {
    cwd: repo,
    stdio: "inherit",
  });
  for (const [page, prefix, targets, active] of [
    [site, "./", ["./", "./acoppo/"], 0],
    [acoppoTarget, "../", ["../", "./"], 1],
  ]) {
    const path = join(page, "index.html");
    const html = await readFile(path, "utf8");
    if (!html.includes(marker)) throw new Error(`缺少站点导航插入点，请更新 ${path}`);
    const links = ["背包优化", "前辈机缘"].map((label, index) =>
      `<a href="${targets[index]}"${index === active ? ' aria-current="page"' : ""}>${label}</a>`);
    const nav = `<nav class="tool-nav" aria-label="工具导航">${links.join("")}</nav>`;
    await writeFile(path, html.replace(marker, nav)
      .replace("</head>", `  <link rel="stylesheet" href="${prefix}tool-nav.css">\n</head>`));
  }
  await cp(join(host, "../tool-nav.css"), join(site, "tool-nav.css"));
  await cp(join(acoppo, "tool-shell.css"), join(site, "tool-shell.css"));
  await writeFile(join(site, ".nojekyll"), "");
  if (cached) await writeFile(join(site, stamp), JSON.stringify({input, files: await inventory(site)}));
  try {
    await rename(dist, previous);
    keepPrevious = true;
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
  try {
    await rename(site, dist);
    keepPrevious = false;
  } catch (error) {
    if (keepPrevious) {
      await rename(previous, dist);
      keepPrevious = false;
    }
    throw error;
  }
  console.log(`静态站点已组装到 ${dist}`);
} finally {
  if (!keepPrevious) await rm(workspace, {recursive: true, force: true});
}
