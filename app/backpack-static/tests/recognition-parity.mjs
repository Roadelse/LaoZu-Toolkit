// 按原生识别基准校对发布产物中的实际 Worker。2026-12-02
import assert from "node:assert/strict";
import {createReadStream, fstatSync, readFileSync} from "node:fs";
import {createRequire} from "node:module";
import {createServer} from "node:http";
import {once} from "node:events";
import {join, extname, resolve, sep} from "node:path";
import {fileURLToPath} from "node:url";

const [inputs, baseline] = process.argv.slice(2);
if (!inputs || !baseline) throw new Error("用法：node recognition-parity.mjs Screenshot reference.jsonl");
const {chromium} = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || "playwright");
const targets = readFileSync(baseline, "utf8").trim().split("\n").map((line) => JSON.parse(line));
const dist = fileURLToPath(new URL("../dist/", import.meta.url));
const screenshots = resolve(inputs);
const types = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript",
  ".json": "application/json", ".wasm": "application/wasm", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"};
const server = createServer((request, response) => {
  const url = new URL(request.url, "http://localhost");
  const fixtures = url.pathname.startsWith("/fixtures/");
  const root = fixtures ? screenshots : dist;
  const path = resolve(root, decodeURIComponent(url.pathname.slice(fixtures ? 10 : 1)) || "index.html");
  if (!path.startsWith(join(root, sep))) return response.writeHead(404).end();
  const input = createReadStream(path);
  input.on("error", () => response.writeHead(404).end());
  input.once("open", fd => {
    // 与 web-static 预览服务器一致，明确告知浏览器素材包的字节数。
    response.writeHead(200, {"content-type": types[extname(path)] || "application/octet-stream",
      "content-length": fstatSync(fd).size});
    input.pipe(response);
  });
});
server.listen(0, "127.0.0.1");
await once(server, "listening");

const url = `http://127.0.0.1:${server.address().port}`;
const errors = [];
let rounded = 0;
const times = [];
let browser;
try {
  browser = await chromium.launch({executablePath: process.env.LAOZU_CHROMIUM});
  let next = 0;
  await Promise.all(Array.from({length: Math.min(targets.length, 6)}, async () => {
    const page = await browser.newPage();
    await page.goto(url);
    await page.evaluate(() => {
      const worker = new Worker("./worker.js", {type: "module"});
      let id = 0;
      window.readSample = async (name) => {
        const image = await fetch("/fixtures/" + encodeURIComponent(name));
        if (!image.ok) throw new Error("找不到截图 " + name);
        const screenshot = await image.arrayBuffer();
        const request = ++id;
        return new Promise((done, fail) => {
          const timeout = setTimeout(() => fail(new Error("识别超时 " + name)), 90_000);
          worker.onmessage = ({data}) => {
            if (data.id !== request || data.state) return;
            clearTimeout(timeout);
            if (data.error) return fail(new Error(data.error));
            const result = data.result;
            const cells = new Map(result.board.cells.map(({row, col, bounds}) => [String(bounds), [row, col]]));
            const itemFields = (item) => [item.equipment_id, item.awakening];
            const inside = result.items.filter((item) => item.source === "inside").map((item) =>
              [...itemFields(item), item.cells.map((bounds) => cells.get(String(bounds)) ?? null)]);
            const outside = result.items.filter((item) => item.source === "outside").map((item) => ({
              id: item.equipment_id, awakening: item.awakening, shape: item.shape, cells: item.cells,
              art_cells: item.art_cells, method: item.identity_method,
            }));
            done({bounds: result.board.bounds, cells: result.board.cells.map(({state, bounds}) => [state, bounds]),
              inside, outside, outside_status: result.outside_status, awakening_notice: result.board.awakening_notice,
              notice_reason: result.board.awakening_notice?.blocked_cells.length ? result.reason : null,
              inside_recovered: result.items.filter((item) => item.source === "inside" &&
                item.identity_method === "single_cell_recovery").map((item) => item.equipment_id),
              can_optimize: result.can_optimize,
              ms: result.profile.total_ms});
          };
          worker.postMessage({type: "analyze", id: request, screenshot}, [screenshot]);
        });
      };
    });
    const ordered = (list) => list.map((item) => JSON.stringify(item)).sort();
    function comparePixels(actual, expected, label) {
      if (actual == null || expected == null) {
        assert.deepEqual(actual, expected, label);
        return false;
      }
      assert.equal(actual.length, expected.length, label);
      const delta = actual.map((pixel, i) => Math.abs(pixel - expected[i]));
      assert(delta.every((offset) => offset <= 1), `${label}，浏览器 [${actual}]，component [${expected}]`);
      return delta.some(Boolean);
    }
    for (let i; (i = next++) < targets.length;) {
      const {name, ...expected} = targets[i];
      try {
        const actual = await page.evaluate((name) => window.readSample(name), name);
        times.push(actual.ms);
        const inside = (items) => ordered(items.map(([id, awakening, cells]) => [id, awakening, [...cells].sort()]));
        assert.deepEqual(inside(actual.inside), inside(expected.inside), "inside");
        assert.deepEqual(ordered(actual.inside_recovered), ordered(expected.inside_recovered), "盘内原画恢复");
        assert.equal(actual.outside_status, expected.outside_status, "盘外状态");
        const notice = (notice) => notice ? [notice.affected_cells, notice.blocked_cells] : null;
        assert.deepEqual(notice(actual.awakening_notice), notice(expected.awakening_notice), "可觉醒提示覆盖格");
        assert.equal(actual.notice_reason, expected.notice_reason ?? null, "可觉醒提示中止原因");
        const sortOutside = (items) => items.slice().sort((a, b) => a.id - b.id ||
          a.cells[0][1] - b.cells[0][1] || a.cells[0][0] - b.cells[0][0]);
        const found = sortOutside(actual.outside), wanted = sortOutside(expected.outside);
        const fields = (items) => items.map(({cells, ...item}) => item);
        assert.deepEqual(fields(found), fields(wanted), "outside");
        let outsideRounded = false;
        if (expected.awakening_notice) {
          outsideRounded = comparePixels(actual.awakening_notice.bounds, expected.awakening_notice.bounds,
            "可觉醒提示边界");
        }
        for (let index = 0; index < found.length; index++) {
          const expectedCells = wanted[index].cells;
          assert.equal(found[index].cells.length, expectedCells.length, "盘外占格数");
          found[index].cells.forEach((bounds, cell) => {
            outsideRounded = comparePixels(bounds, expectedCells[cell], `盘外装备 ${found[index].id} 第 ${cell + 1} 格边界`) || outsideRounded;
          });
        }
        assert.equal(actual.can_optimize, expected.can_optimize, "一致性校核");
        assert.deepEqual(actual.cells.map(([state]) => state), expected.cells.map(([state]) => state), "格状态");
        const edgeRounded = comparePixels(actual.bounds, expected.bounds, "棋盘外沿");
        const cellRounded = actual.cells.map(([, bounds], index) =>
          comparePixels(bounds, expected.cells[index][1], "单元格边界")).some(Boolean);
        if (edgeRounded || cellRounded || outsideRounded) rounded++;
      } catch (error) {
        errors.push([name, error.message]);
      }
    }
    await page.close();
  }));
} finally {
  await browser?.close();
  server.close();
}
times.sort((a, b) => a - b);
for (const [name, error] of errors) console.error(name, error);
console.log(`${targets.length - errors.length}/${targets.length} 张截图通过，${rounded} 张存在 1 像素坐标差，识别中位耗时 ${times[Math.floor(times.length / 2)] ?? "—"} ms。`);
if (errors.length) process.exitCode = 1;
