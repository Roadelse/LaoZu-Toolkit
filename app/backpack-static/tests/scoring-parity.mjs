// 对照原生组件的整数矩阵及布局报告。2026-12-02
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createInterface} from "node:readline";
import {compileScoring, loadScene, objectives} from "../src/optimizer/scoring.js";
import {layoutReport} from "../src/optimizer/search.js";

const catalog = JSON.parse(readFileSync(process.argv[2] ?? "assets/catalog.json", "utf8"));
const lines = createInterface({input: process.stdin, crlfDelay: Infinity});
const serialize = (value) => JSON.parse(JSON.stringify(value, (_, entry) => typeof entry === "bigint" ? entry.toString() : entry));
let files = 0;
let cases = 0;
for await (const line of lines) {
  const record = JSON.parse(line);
  for (const test of record.cases) {
    const scene = loadScene(record.recognition, catalog, test.options);
    const models = Object.fromEntries(objectives.map((target) => [target, compileScoring(scene, target)]));
    assert.deepEqual(serialize(scene.items.map((item) => item.placements.map((p) => [p.mask, p.neighbors, p.cells]))),
                     test.masks, record.filename);
    assert.deepEqual(serialize(models), test.scoring, record.filename);
    assert.deepEqual(layoutReport(scene, models, scene.items.map((item) => item.original)), test.before, record.filename);
    assert.deepEqual(scene.teachers, test.teacher_star_estimates, record.filename);
    assert.deepEqual(scene.warnings, test.warnings, record.filename);
    cases++;
  }
  files++;
}
assert(files > 0, "需要原生组件生成的测试基准");
console.log(`${files} 张截图、${cases} 组原布局和编辑条件的整数计分及占格与原生组件一致`);
