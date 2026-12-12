// 在纯静态 HTTP 服务和浏览器中验证真实截图。2026-12-04
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {once} from "node:events";
import {readFileSync} from "node:fs";
import {createRequire} from "node:module";
import {dirname, resolve} from "node:path";
import {fileURLToPath} from "node:url";

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const [locked, unlocked, baseline] = process.argv.slice(2);
if (!locked || !unlocked) throw new Error("提供一张有锁格的截图和一张无锁格的截图，可选提供原生识别摘要 JSON");
const app = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const local = spawn(process.env.PYTHON || "python", ["-u", "-c", `
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import os
os.chdir(os.path.dirname(os.getcwd()))
with ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler) as server:
    print(server.server_port, flush=True)
    server.serve_forever()
`], {cwd: app, stdio: ["ignore", "pipe", "ignore"]});

let browser;
try {
  const [port] = await once(local.stdout, "data");
  const host = "http://127.0.0.1:" + String(port).trim();
  const url = host + "/backpack-static/dist/";
  browser = await chromium.launch({executablePath: process.env.LAOZU_CHROMIUM});
  const page = await browser.newPage({viewport: {width: 1400, height: 960}});
  const unexpected = [];
  const displayRequests = [];
  page.on("request", (request) => {
    if (!request.url().startsWith(url) || request.method() !== "GET" ||
        /(?:runtime\/|pyodide|\.whl$|core\.zip$)/i.test(request.url())) unexpected.push(request.url());
    if (request.url().endsWith(".webp")) displayRequests.push(request.url());
  });
  page.on("pageerror", (error) => unexpected.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") console.error(message.text());
  });
  await page.addInitScript(() => {
    const BrowserWorker = window.Worker;
    window.previewFrames = 0;
    window.Worker = class extends BrowserWorker {
      constructor(...args) {
        super(...args);
        this.addEventListener("message", ({data}) => {
          if (data.progress && data.image?.width > 0) window.previewFrames++;
        });
      }
    };
  });
  await page.route("**/app.js", async (route) => {
    const response = await route.fetch();
    await route.fulfill({response, body: (await response.text()) + "\nwindow.testState = state;"});
  });
  await page.goto(url);
  assert.equal(await page.locator("#source-canvas").isVisible(), false);
  assert.equal(await page.locator("#optimize-button").isDisabled(), true);
  const scan = async (file, paste = false) => {
    const started = performance.now();
    if (paste) {
      await page.evaluate(({encoded, name}) => {
        const content = Uint8Array.from(atob(encoded), (character) => character.charCodeAt(0));
        const transfer = new DataTransfer();
        transfer.items.add(new File([content], name, {type: "image/jpeg"}));
        document.dispatchEvent(new ClipboardEvent("paste", {clipboardData: transfer, cancelable: true}));
      }, {encoded: readFileSync(file).toString("base64"), name: file.split("/").at(-1)});
    } else {
      await page.locator("#file-input").setInputFiles(file);
    }
    await page.waitForFunction(() => !testState.phase && (testState.scene || testState.scanError), null,
                               {timeout: 90_000});
    const scene = await page.evaluate(() => {
      if (testState.scanError) throw new Error(testState.scanError);
      if (!testState.scene?.can_optimize) throw new Error(testState.scene?.reason);
      return testState.scene;
    });
    console.log(file, "总交互", Math.round(performance.now() - started), "ms，识别", scene.profile.total_ms, "ms");
    return scene;
  };
  const solve = async () => {
    await page.locator("#optimize-button").click();
    await page.waitForFunction(() => !testState.phase && (testState.result || testState.solveError), null,
                               {timeout: 30_000});
    if (!await page.evaluate(() => testState.solveError)) await picture.evaluate((image) => image.decode());
    return page.evaluate(() => {
      if (testState.solveError) throw new Error(testState.solveError);
      return testState.result;
    });
  };
  const scene = await scan(locked, locked.endsWith(".jpg"));
  assert(scene.board.cells.some((cell) => cell.state === "unavailable"));
  assert.equal(await page.getByRole("checkbox", {name: "允许扩格"}).isVisible(), true);
  const availability = page.locator("#board-availability");
  const picture = page.locator("#result-image");
  assert(await availability.isVisible());
  assert.equal(await availability.locator(".blocked").count(),
    scene.board.cells.filter(({state}) => state === "unavailable").length);
  if (baseline) {
    const expected = JSON.parse(readFileSync(baseline));
    const signature = (value) => value.items.map((item) =>
      [item.id, item.equipment_id, item.awakening, item.cell_count]);
    assert.deepEqual(signature(scene), signature(expected));
    assert.deepEqual(scene.board.cells.map((cell) => cell.state), expected.board.cells.map((cell) => cell.state));
  }
  const first = page.locator(".item-row").first();
  await first.click();
  await page.keyboard.press("Space");
  assert(await first.evaluate((row) => row.classList.contains("excluded")));
  await page.keyboard.press("Space");
  assert(!(await first.evaluate((row) => row.classList.contains("excluded"))));
  const packed = await solve();
  assert.equal(packed.mode, "pack");
  assert.equal(packed.search.status, "packing_complete");
  assert.equal(packed.after.equipment_count, scene.items.length);
  assert.equal(packed.after.expanded_cells.length, 0);
  assert.equal(await page.locator("#result-image").getAttribute("src").then((src) => src.startsWith("blob:")), true);
  const pixels = await page.evaluate(async (encoded) => {
    const {board} = testState.scene;
    const image = document.querySelector("#result-image");
    const [left, top, right, bottom] = board.bounds;
    const locked = board.cells.find((cell) => cell.state === "unavailable");
    const [x, y, r, b] = locked.bounds;
    const cx = Math.floor((x + r) / 2);
    const cy = Math.floor((y + b) / 2);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d", {willReadFrequently: true});
    const sample = (source, px, py) => {
      context.drawImage(source, px, py, 1, 1, 0, 0, 1, 1);
      return context.getImageData(0, 0, 1, 1).data.join(",");
    };
    // 用 Worker 的解码设置比较像素，避免浏览器预览应用 JPEG 色彩配置。
    const {decodeScreenshot} = await import("./recognition/decode.js");
    const bytes = Uint8Array.from(atob(encoded), (character) => character.charCodeAt(0));
    const {bitmap} = await decodeScreenshot(bytes);
    try {
      return {matches: sample(bitmap, cx, cy) === sample(image, cx-left, cy-top),
        dimensions: [image.naturalWidth, image.naturalHeight, right-left, bottom-top]};
    } finally {
      bitmap.close();
    }
  }, readFileSync(locked).toString("base64"));
  assert(pixels.matches, "原截图的锁格像素应保留在 Canvas 结果中");
  assert.deepEqual(pixels.dimensions.slice(0, 2), pixels.dimensions.slice(2));
  assert(await availability.isHidden());
  assert(await picture.isVisible());
  assert.equal(await page.getByRole("button", {name: "占格结构"}).count(), 0);

  await page.locator("#add-equipment").click();
  await page.locator("#equipment-query").fill("蕴金戒");
  const thumbnail = page.locator("#equipment-options img").first();
  await thumbnail.evaluate((image) => image.decode());
  assert.match(await thumbnail.getAttribute("src"), /\.webp$/);
  assert(await thumbnail.evaluate((image) => Math.max(image.naturalWidth, image.naturalHeight)) <= 40);
  await page.locator("#equipment-options button").first().click();
  await page.locator('#equipment-grade label:has(input[value="110101"])').click();
  await page.getByRole("button", {name: "加入清单"}).click();
  const full = packed.after.occupied_cells === packed.board.available_cells;
  if (full) await page.getByRole("checkbox", {name: "允许扩格"}).check();
  const expanded = await solve();
  assert.equal(expanded.search.status, "packing_complete");
  assert.equal(expanded.after.equipment_count, scene.items.length + 1);
  assert.equal(expanded.after.expanded_cells.length, full ? 1 : 0);
  assert.equal(await page.locator("#expansion-highlight span").count(), full ? 1 : 0);
  assert(displayRequests.some((path) => path.includes("/data/images/")), "新增装备出图应加载 WebP 主图");

  const grade = page.locator('#added-items [data-action="grade"]');
  await page.locator("#result-title").hover();
  assert(await grade.isVisible());
  assert.equal(await grade.textContent(), "绿");
  await grade.click();
  await page.locator("#equipment-grade").getByRole("button", {name: "橙阶"}).click();
  assert(await page.locator("#equipment-dialog").isHidden());
  assert.equal(await grade.textContent(), "橙");
  assert(await picture.isHidden());
  assert(await availability.isVisible());
  const edited = await solve();
  const added = edited.after.placements.find((item) => item.source === "added");
  assert.equal(added.instance_id, expanded.after.placements.find((item) => item.source === "added").instance_id);
  assert.equal(added.equipment_id, 140101);

  const open = await scan(unlocked);
  assert(open.board.cells.every((cell) => cell.state !== "unavailable"));
  assert.equal(await page.locator("#mode-controls").isVisible(), true);
  assert.equal(await page.getByRole("checkbox", {name: "允许扩格"}).isVisible(), false);
  await page.locator('label:has(input[name="mode"][value="deep"])').click();
  await page.locator('label:has(input[name="objective"][value="attack"])').click();
  await page.selectOption("#budget", "5");
  await page.evaluate(() => {
    document.querySelector("#optimization-form").requestSubmit();
    if (!testState.solveRequest) throw new Error("未启动可取消的求解");
    testState.solveRequest.abort();
  });
  await page.waitForFunction(() => !testState.phase);
  const deep = await solve();
  assert.equal(deep.mode, "deep");
  assert.equal(deep.objective, "attack");
  assert(["optimal", "time_limit"].includes(deep.search.status));
  for (const objective of ["resonance", "health", "defense"]) {
    await page.locator(`label:has(input[name="objective"][value="${objective}"])`).click();
    const initialFrames = await page.evaluate(() => window.previewFrames);
    const result = await solve();
    assert.equal(result.mode, "deep");
    assert.equal(result.objective, objective);
    if (result.search.status === "time_limit") {
      assert(await page.evaluate(() => window.previewFrames) > initialFrames, "限时任务应推送摆放预览");
    }
  }
  assert.deepEqual(unexpected, []);
  console.log("静态子路径、原生识别摘要、快速装入、四项优化、进度出图与请求检查通过");
} finally {
  await browser?.close();
  local.kill();
}
