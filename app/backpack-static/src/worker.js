// 在浏览器内识别截图，用 JavaScript 计分、位板 WASM 求解、Canvas 出图。2026-12-02

import makeBitboard from "./bitboard.mjs";
import makeImageKernels from "./image-kernels.mjs";
import {prepareNoticeWord} from "./recognition/awakening-notice.js";
import {imageKernels} from "./recognition/kernels.js";
import {loadScene} from "./optimizer/scoring.js";
import {optimize} from "./optimizer/search.js";
import {createBoardRenderer} from "./optimizer/render.js";
import {awakeningReader} from "./recognition/awakening.js";
import {prepareAnchors} from "./recognition/anchors.js";
import {decodeScreenshot} from "./recognition/decode.js";
import {digitsByNumber} from "./recognition/numbers.js";
import {recognizeScene} from "./recognition/pipeline.js";
import {artworkReader, indexCatalog, recognitionResources, storedSprites} from "./recognition/resources.js";
import {prepareMarkers} from "./recognition/markers.js";

let runtime;
let current;
let queue = Promise.resolve();
const sprites = new Map();

async function data(url, format = "arrayBuffer") {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`无法加载静态资源 ${url}（${response.status}）`);
  return response[format]();
}

async function initialize(id) {
  postMessage({id, state: "正在加载本地识别引擎…"});
  const [solver, imageModule, catalogBytes, board, cells, equipment] = await Promise.all([
    makeBitboard(),
    makeImageKernels(),
    data("./data/catalog.bin"),
    data("./data/board.zip"),
    data("./data/cells.zip"),
    data("./data/equipment.json", "json"),
  ]);
  const kernels = imageKernels(imageModule);
  const catalogContent = new Uint8Array(catalogBytes);
  const length = new DataView(catalogBytes).getUint32(0, true);
  const document = JSON.parse(new TextDecoder().decode(kernels.inflate(catalogContent.subarray(4), length)));
  const catalog = indexCatalog(document);
  const templates = recognitionResources(document, storedSprites(board), kernels);
  const resources = {kernels, noticeWord: prepareNoticeWord(document.awakening_notice_glyphs, kernels), empty: templates.empty, backgrounds: templates.backgrounds,
    digits: digitsByNumber(templates.resonance), markers: prepareMarkers(templates.normalizedMarkers),
    outsideMarkers: prepareAnchors(templates.outsideMarkers)};
  const getArt = artworkReader(catalog, storedSprites(cells), templates.backgrounds, kernels);
  const readAwakening = awakeningReader(kernels, templates.flames, templates.awakening);
  const recognitionEngine = {catalog, resources, getArt, readAwakening, palette: templates.palette};
  return {recognitionEngine, solver, catalog: document, palette: templates.palette,
    equipment: new Map(equipment.map((item) => [item.equipment_id, item]))};
}

async function execute({id, type, screenshot, scene, options}) {
  runtime ??= initialize(id).catch((error) => {
    runtime = undefined;
    throw error;
  });
  const {recognitionEngine, solver, catalog, palette, equipment} = await runtime;
  if (type === "analyze") {
    postMessage({id, state: "引擎就绪"});
    current?.original.close();
    for (const {bitmap} of sprites.values()) bitmap.close();
    sprites.clear();
    current = undefined;
    const bytes = screenshot instanceof ImageData ? screenshot : new Uint8Array(screenshot);
    const decoding = performance.now();
    const {bitmap, rgb, width, height} = await decodeScreenshot(bytes);
    let analysis;
    try {
      analysis = recognizeScene(rgb, width, height, id, recognitionEngine, performance.now() - decoding);
    } catch (error) {
      bitmap.close();
      throw error;
    }
    const {summary, recognition} = analysis;
    const started = performance.now();
    let reason = null;
    try {
      loadScene(recognition, catalog);
    } catch (error) {
      reason = summary.board.bounds ? error.message : "未能定位棋盘，请上传包含完整背包区域的原截图。";
    }
    const validation = Math.round((performance.now() - started) * 100) / 100;
    summary.profile.stages.push({label: "求解输入校验", ms: validation});
    summary.profile.total_ms = Math.round((summary.profile.total_ms + validation) * 100) / 100;
    if (!reason) {
      current = {id: summary.id, original: bitmap, recognition};
    } else {
      bitmap.close();
    }
    postMessage({id, result: {...summary, can_optimize: reason === null, reason}});
    return;
  }
  if (type !== "solve") throw new Error("无法执行该浏览器操作。");
  if (scene !== current?.id) throw new Error("截图会话已更换，请重新识别。");
  const required = new Set(options.additions.filter((row) => row.source_id == null).map((row) => row.equipment_id));
  await Promise.all([...required].filter((identifier) => !sprites.has(identifier)).map(async (identifier) => {
    const item = equipment.get(identifier);
    if (!item) throw new Error("新增装备不在当前目录中。");
    const webp = await data("./data/" + item.main, "blob");
    sprites.set(identifier, {bitmap: await createImageBitmap(webp), grade: item.grade});
  }));
  const render = createBoardRenderer(current.recognition, current.original, palette, options.additions, sprites);
  const publish = (result, progress = false) => {
    const image = render(result.after);
    postMessage({id, result, image, progress}, [image]);
  };
  const result = optimize(solver, current.recognition, catalog, options, (preview) => publish(preview, true));
  publish(result);
}

self.onmessage = ({data: request}) => {
  queue = queue.then(() => execute(request)).catch((error) => {
    console.error(error);
    const details = String(error.message ?? error).trim().split("\n").at(-1);
    postMessage({id: request.id, error: details.replace(/^(?:ValueError|KeyError):\s*/, "")});
  });
};
