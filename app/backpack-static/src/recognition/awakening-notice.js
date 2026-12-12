/**
 * 查找棋盘右侧的可觉醒提示并复核其覆盖范围。
 * < Last Update @ 2026-12-03 13:23:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 通过 APK 字形与可见空格底纹阻止遮挡装备进入求解。
 */
import {TILE} from "./cells.js";
import {boxPixels} from "./items.js";
import {cropRgb, roundEven} from "./pixels.js";

export const BLOCKED_NOTICE = "AWAKENING_NOTICE_OCCLUSION";
const WORD_WIDTH = 68;
const WORD_HEIGHT = 22;

export function prepareNoticeWord({rows}, kernels) {
  const ink = Float32Array.from(rows.join(""), Number);
  const word = kernels.resize(ink, rows[0].length, rows.length, WORD_WIDTH, WORD_HEIGHT, 1, "area");
  const mean = word.reduce((sum, value) => sum + value, 0) / word.length;
  const centered = word.map((value) => value - mean);
  return {centered, energy: centered.reduce((sum, value) => sum + value * value, 0)};
}

function wordPosition(signal, pink, width, height, word, kernels, center, reach) {
  const {centered, energy} = word;
  const products = kernels.correlate(signal, centered, width, height, WORD_WIDTH, WORD_HEIGHT, 1);
  const stride = width + 1;
  const sum = new Float64Array(stride * (height + 1));
  const squares = new Float64Array(sum.length);
  const pinkSum = new Uint32Array(sum.length);
  for (let y = 0; y < height; y++) {
    let row = 0, rowSquares = 0, rowPink = 0;
    for (let x = 0; x < width; x++) {
      const value = signal[y * width + x];
      row += value;
      rowSquares += value * value;
      rowPink += pink[y * width + x];
      const column = y * stride + x + 1;
      sum[column + stride] = sum[column] + row;
      squares[column + stride] = squares[column] + rowSquares;
      pinkSum[column + stride] = pinkSum[column] + rowPink;
    }
  }
  let best = 0.58;
  let point = null;
  const candidateWidth = width - WORD_WIDTH + 1;
  for (let y = 60; y <= height - WORD_HEIGHT; y++) {
    let i = y * candidateWidth;
    for (let x = 0; x <= width - WORD_WIDTH; x++, i++) {
      if (x + 67 > width || Math.abs(x - center) > reach) continue;
      const a = y * stride + x;
      const b = a + WORD_WIDTH;
      const c = a + WORD_HEIGHT * stride;
      const d = c + WORD_WIDTH;
      const total = sum[d] - sum[b] - sum[c] + sum[a];
      if (total < 0.16 * centered.length) continue;
      const panel = (y - 60) * stride + x + 4;
      const panelEnd = panel + 45 * stride;
      if (pinkSum[panelEnd + 63] - pinkSum[panelEnd] - pinkSum[panel + 63] + pinkSum[panel] < 0.08 * 63 * 45) continue;
      const variance = squares[d] - squares[b] - squares[c] + squares[a] - total * total / centered.length;
      if (variance <= 1e-6) continue;
      const score = products[i] / Math.sqrt(variance * energy);
      if (score >= best && (point === null || score > best)) {
        best = score;
        point = [x, y];
      }
    }
  }
  return point;
}

function findNotice(image, width, height, board, {noticeWord, kernels}) {
  const {bounds, cell_width: cellWidth, cell_height: cellHeight} = board;
  let sx = 105 / cellWidth, sy = 105 / cellHeight;
  const x = Math.max(0, roundEven(bounds.right - 0.76 * cellWidth));
  const y = Math.max(0, roundEven(bounds.top + 0.8 * cellHeight));
  const right = Math.min(width, roundEven(bounds.right + 0.54 * cellWidth));
  const bottom = Math.min(height, roundEven(bounds.bottom + 0.1 * cellHeight));
  const w = roundEven((right - x) * sx), h = roundEven((bottom - y) * sy);
  if (w < WORD_WIDTH || h < WORD_HEIGHT) return null;
  sx = w / (right - x);
  sy = h / (bottom - y);
  const crop = cropRgb(image, width, [x, y, right, bottom]);
  const pixels = kernels.resize(crop, right - x, bottom - y, w, h, 3, "area");
  const signal = new Float32Array(w * h);
  const pink = new Uint8Array(signal.length);
  for (let i = 0; i < signal.length; i++) {
    const r = pixels[3 * i], g = pixels[3 * i + 1], b = pixels[3 * i + 2];
    if (r - b > 20) signal[i] = Math.max(0, Math.min(1, (r - 120) / 100, (g - 115) / 87));
    pink[i] = Number(r >= 148 && r <= 240 && r - g >= 25 && r - g <= 105 && b - g >= -5 && b - g <= 51);
  }
  const found = wordPosition(signal, pink, w, h, noticeWord, kernels, (bounds.right - 0.48 * cellWidth - x) * sx,
    0.20 * cellWidth * sx);
  if (!found) return null;
  const [px, py] = found;
  return [Math.max(0, roundEven(x + (px - 12) / sx)), Math.max(0, roundEven(y + (py - 67) / sy)),
    Math.min(width, roundEven(x + (px + 77) / sx)), Math.min(height, roundEven(y + (py + 25) / sy))];
}

function visibleEmptyEvidence(image, imageWidth, [x, y, right, bottom], [l, t, r, b], {kernels, empty}) {
  const width = right - x, height = bottom - y;
  const mask = new Float32Array(width * height).fill(1);
  for (let row = t - y; row < b - y; row++) mask.fill(0, row * width + l - x, row * width + r - x);
  const visible = kernels.resize(mask, width, height, TILE, TILE, 1, "area");
  const indices = [];
  for (let row = 5; row < TILE - 5; row++) {
    for (let col = 5; col < TILE - 5; col++) {
      const i = row * TILE + col;
      if (visible[i] > 0.95) indices.push(3 * i);
    }
  }
  if (indices.length * 3 < (TILE - 10) ** 2) return null;
  const pixels = kernels.resizeTile(cropRgb(image, imageWidth, [x, y, right, bottom]), width, height, TILE);
  const scores = Object.entries(empty).map(([kind, template]) => {
    let sum = 0;
    for (const i of indices) {
      for (let c = 0; c < 3; c++) sum += (pixels[i + c] - template[i + c]) ** 2;
    }
    return [kind, Math.sqrt(sum / (3 * indices.length))];
  }).sort((a, b) => a[1] - b[1]);
  const [[subtype, best], [, runner]] = scores;
  if (best >= 13 || runner - best <= 8) return null;
  const available = subtype === "available_empty";
  return {state: available ? "available_empty" : "unavailable", subtype, available,
    state_low_confidence: false, state_template_rmse: Object.fromEntries(scores), state_badge_reading: null};
}

export function inspectNotice(image, width, height, document, resources) {
  const bounds = findNotice(image, width, height, document.board, resources);
  if (!bounds) return null;
  const [left, top, right, bottom] = bounds;
  const affected = [], blocked = [], cellResults = [];
  for (const cell of document.cells) {
    const box = boxPixels(cell.bounds);
    const [x, y, endX, endY] = box;
    const l = Math.max(x, left), t = Math.max(y, top);
    const r = Math.min(endX, right), b = Math.min(endY, bottom);
    if (l >= r || t >= b) continue;
    const coord = [cell.row, cell.col];
    affected.push(coord);
    const evidence = visibleEmptyEvidence(image, width, box, [l, t, r, b], resources);
    cellResults.push({row: cell.row, col: cell.col, state: evidence?.state ?? null,
      observed_state: cell.state, subtype: evidence?.subtype ?? null});
    if (evidence) Object.assign(cell, evidence);
    else {
      cell.state_low_confidence = true;
      blocked.push(coord);
    }
  }
  return affected.length ? {bounds, affected_cells: affected, blocked_cells: blocked, cell_results: cellResults} : null;
}

export function blockedNoticeMessage(notice) {
  if (!notice?.blocked_cells.length) return null;
  const cells = notice.blocked_cells.map(([row, col]) => `第 ${row} 行第 ${col} 列`).join("、");
  return `「可觉醒」提醒遮挡了${cells}，无法确认格内装备。请处理提醒，待它消失后重新截图。`;
}
