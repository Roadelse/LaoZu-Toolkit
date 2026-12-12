// 静态版棋盘阶段，在原图上定位、分类并输出格缝。2026-12-02
import {inspectNotice} from "./awakening-notice.js";
import {inspectCell, finishCell, TILE} from "./cells.js";
import {recognizeBoard} from "./geometry.js";
import {readResonance} from "./numbers.js";
import {cropRgb, pixelBox} from "./pixels.js";

function makeGapSegments(cells, rows, cols) {
  const segments = [];
  for (let i = 0; i < cells.length; i++) {
    const {row, col, bounds} = cells[i];
    const right = col < cols ? cells[i + 1].bounds : null;
    const below = row < rows ? cells[i + cols].bounds : null;
    if (right) segments.push({kind: "vertical", row, col,
      bounds: {...bounds, left: bounds.right, right: right.left}});
    if (below) segments.push({kind: "horizontal", row, col,
      bounds: {...bounds, top: bounds.bottom, bottom: below.top}});
    if (right && below) segments.push({kind: "intersection", row, col,
      bounds: {left: bounds.right, right: right.left, top: bounds.bottom, bottom: below.top}});
  }
  return segments;
}

export function recognizeBoardScene(image, width, height, config, templates, digits, kernels) {
  const started = performance.now();
  const document = recognizeBoard(image, width, height, config);
  const located = performance.now();
  document.profile_ms = {geometry: Math.round((located - started) * 100) / 100};
  document.cell_state_version = 2;
  if (document.status !== "ok") return document;
  for (const cell of document.cells) {
    const bounds = cell.bounds;
    const box = pixelBox([bounds.left, bounds.top, bounds.right, bounds.bottom]);
    const pixels = kernels.resizeTile(cropRgb(image, width, box), box[2] - box[0], box[3] - box[1], TILE);
    const result = inspectCell(pixels, templates);
    const badge = result.badge_needed ? readResonance(pixels, digits) : null;
    Object.assign(cell, finishCell(result, badge));
  }
  const notice = inspectNotice(image, width, height, document, templates);
  if (notice) document.awakening_notice = notice;
  const classified = performance.now();
  document.gap_segments = makeGapSegments(document.cells, document.board.rows, document.board.cols);
  document.geometry_status = "ok";
  document.profile_ms.classification = Math.round((classified - located) * 100) / 100;
  document.profile_ms.gap_segments = Math.round((performance.now() - classified) * 100) / 100;
  return document;
}
