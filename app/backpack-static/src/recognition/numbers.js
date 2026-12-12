// 从固定角落的亮色笔画读取共鸣，显示次序保留候选得分。2026-12-02
import {TILE} from "./cells.js";
import {roundEven} from "./pixels.js";
import {visitComponents} from "./components.js";

const GLYPH_SIZE = 24;
const WINDOW = 19;
const SATURATION = Int32Array.from({length: 256}, (_, i) => i ? roundEven((255 << 12) / i) : 0);
const HUE = Int32Array.from({length: 256}, (_, i) => i ? roundEven((180 << 12) / (6 * i)) : 0);

function inkMask(minimum, maximum, threshold) {
  const ink = new Uint8Array(WINDOW * WINDOW);
  const labels = new Uint8Array(ink.length);
  for (let i = 0; i < ink.length; i++) {
    ink[i] = minimum[i] >= threshold && maximum[i] - minimum[i] <= 62;
  }
  visitComponents(ink, WINDOW, WINDOW, (points) => {
    let sumY = 0;
    let top = WINDOW;
    let bottom = -1;
    for (const point of points) {
      const y = Math.floor(point / WINDOW);
      sumY += y;
      top = Math.min(top, y);
      bottom = Math.max(bottom, y);
    }
    const center = sumY / points.length;
    if (points.length >= 3 && bottom - top + 1 >= 4 && center >= WINDOW * 0.22 && center < WINDOW * 0.85) {
      for (const point of points) labels[point] = 1;
    }
  });
  let left = WINDOW;
  let top = WINDOW;
  let right = -1;
  let bottom = -1;
  for (let i = 0; i < labels.length; i++) {
    if (labels[i] !== 1) continue;
    const x = i % WINDOW;
    const y = Math.floor(i / WINDOW);
    left = Math.min(left, x);
    right = Math.max(right, x);
    top = Math.min(top, y);
    bottom = Math.max(bottom, y);
  }
  const width = right - left + 1;
  const height = bottom - top + 1;
  if (width < 3 || width > 19 || height < 6 || height > 16) return null;
  const data = new Float32Array(width * height);
  for (let y = 0; y < height; y++) {
    const start = (top + y) * WINDOW + left;
    data.set(labels.subarray(start, start + width), y * width);
  }
  return {data, width, height};
}

function alignGrid(length, size) {
  return Array.from({length: size}, (_, i) => {
    const position = Math.fround((i + 0.5) * (length / size) - 0.5);
    const first = Math.floor(position);
    const weight = Math.fround(position - first);
    return [Math.max(0, first), Math.min(length - 1, first + 1), Math.fround(1 - weight), weight];
  });
}

function scaleMask({data, width, height}) {
  const scaled = new Float32Array(GLYPH_SIZE * GLYPH_SIZE);
  const xs = alignGrid(width, GLYPH_SIZE);
  const ys = alignGrid(height, GLYPH_SIZE);
  const round = Math.fround;
  let total = 0;
  for (let y = 0; y < GLYPH_SIZE; y++) {
    const [top, bottom, wa, wb] = ys[y];
    for (let x = 0; x < GLYPH_SIZE; x++) {
      const [left, right, wl, wr] = xs[x];
      const a = round(round(data[top * width + left] * wl) + round(data[top * width + right] * wr));
      const b = round(round(data[bottom * width + left] * wl) + round(data[bottom * width + right] * wr));
      const value = round(round(a * wa) + round(b * wb));
      scaled[y * GLYPH_SIZE + x] = value;
      total += value;
    }
  }
  return {scaled, mass: round(total), ratio: width / height};
}

export function digitsByNumber(glyphs) {
  return Object.entries(glyphs).map(([value, glyph]) => [Number(value), scaleMask(glyph)]);
}

function rank(scores, top, backdrop) {
  const values = Object.keys(scores).map(Number).sort((a, b) => scores[b] - scores[a] || a - b);
  const candidate = values[0] ?? null;
  const score = scores[candidate] ?? 0;
  const margin = score - (scores[values[1]] ?? 0);
  const value = (score >= 0.68 && margin >= 0.032)
    || (backdrop >= 0.30 && score >= 0.64 && margin >= 0.075) ? candidate : null;
  return {value, candidate, score, margin, window: [45, top, 64, top + WINDOW],
    scores, backdrop_fraction: backdrop};
}

function windowReading(tile, top, digits, checkBackdrop) {
  const minimum = new Uint8Array(WINDOW * WINDOW);
  const maximum = new Uint8Array(minimum.length);
  let tint = 0;
  for (let y = 0; y < WINDOW; y++) {
    for (let x = 0; x < WINDOW; x++) {
      const source = 3 * ((y + top) * TILE + x + 45);
      const i = y * WINDOW + x;
      const red = tile[source];
      const green = tile[source + 1];
      const blue = tile[source + 2];
      const low = Math.min(red, green, blue);
      const high = Math.max(red, green, blue);
      const delta = high - low;
      minimum[i] = low;
      maximum[i] = high;
      if (high > 156 || ((delta * SATURATION[high] + 2048) >> 12) < 55) continue;
      const sector = high === red ? green - blue : (high === green ? blue - red + 2 * delta : red - green + 4 * delta);
      const hue = (sector * HUE[delta] + 2048) >> 12;
      if (hue >= 7 && hue <= 34) tint++;
    }
  }
  const backdrop = tint / minimum.length;
  const scores = {};
  if (!checkBackdrop || backdrop >= 0.16) {
    for (const threshold of [168, 185, 202]) {
      const mask = inkMask(minimum, maximum, threshold);
      if (mask == null) continue;
      const sample = scaleMask(mask);
      for (const [value, reference] of digits) {
        let shared = 0;
        for (let i = 0; i < sample.scaled.length; i++) shared += Math.min(sample.scaled[i], reference.scaled[i]);
        const overlap = 2 * Math.fround(shared) / Math.fround(sample.mass + reference.mass);
        const score = overlap - 0.23 * Math.abs(Math.log(sample.ratio / reference.ratio));
        scores[value] = Math.max(scores[value] ?? 0, score);
      }
    }
  }
  return rank(scores, top, backdrop);
}

export function readResonance(tile, digits, checkBackdrop = true) {
  const bottom = windowReading(tile, 45, digits, checkBackdrop);
  if (checkBackdrop && bottom.value != null) return bottom;
  const top = windowReading(tile, 0, digits, checkBackdrop);
  if (checkBackdrop && top.value != null) return top;
  return bottom.score >= top.score ? bottom : top;
}
