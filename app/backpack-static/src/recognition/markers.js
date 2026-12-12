/**
 * 在固定格内位置比对 APK 属性及类型角标。
 * < Last Update @ 2026-12-03 01:03:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 属性使用带权色差，保留得分接近的候选。
 */
import {TILE} from "./cells.js";
import {elementColorPixels} from "./pixels.js";

const SLOTS = {
  element: {left: 0, top: 0, width: 23, height: 23, threshold: 0.83, margin: 0},
  type: {left: 0, top: 15, width: 22, height: 25, threshold: 0.855, margin: 0.009},
};

export function prepareMarkers(groups) {
  return Object.fromEntries(Object.entries(groups).map(([kind, templates]) =>
    [kind, templates.map(({label, data, mask, width, height}) => {
      const positions = [];
      const colors = [];
      const reference = kind === "element" ? elementColorPixels(data) : data;
      for (let i = 0; i < mask.length; i++) {
        if (!mask[i]) continue;
        positions.push(3 * (Math.floor(i / width) * TILE + i % width));
        colors.push(reference[3 * i], reference[3 * i + 1], reference[3 * i + 2]);
      }
      return {label, width, height, positions: Int16Array.from(positions), colors: Float32Array.from(colors)};
    })]));
}

function distance(tile, {width, height, positions, colors}, slot) {
  let minimum = Infinity;
  for (let y = slot.top; y <= slot.top + slot.height - height; y++) {
    for (let x = slot.left; x <= slot.left + slot.width - width; x++) {
      const offset = 3 * (y * TILE + x);
      let error = 0;
      for (let i = 0; i < positions.length; i++) {
        const a = offset + positions[i];
        const b = 3 * i;
        const red = tile[a] - colors[b];
        const green = tile[a + 1] - colors[b + 1];
        const blue = tile[a + 2] - colors[b + 2];
        error += red * red + green * green + blue * blue;
        if (error >= minimum) break;
      }
      if (error < minimum) minimum = error;
    }
  }
  return minimum;
}

function rank(scores, requiredScore, requiredMargin) {
  const labels = Object.keys(scores).sort((a, b) => scores[b] - scores[a] || (a < b ? -1 : Number(a !== b)));
  const candidate = labels[0] ?? null;
  const score = scores[candidate] ?? 0;
  const margin = score - (scores[labels[1]] ?? 0);
  const value = score >= requiredScore && margin >= requiredMargin ? candidate : null;
  return {value, candidate, score, margin, window: null, scores};
}

export function readMarker(tile, kind, templates) {
  const slot = SLOTS[kind];
  const pixels = kind === "element" ? elementColorPixels(tile.subarray(0, TILE * slot.height * 3)) : tile;
  const scores = {};
  for (const template of templates[kind]) {
    const {label, width, height, positions} = template;
    if (width > slot.width || height > slot.height || !positions.length) continue;
    const loss = distance(pixels, template, slot);
    const score = 1 - Math.sqrt(loss / (3 * positions.length)) / 255;
    scores[label] = Math.max(scores[label] ?? 0, score);
  }
  return rank(scores, slot.threshold, slot.margin);
}
