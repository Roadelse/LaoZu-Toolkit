// 在共鸣末格的原像素上找火苗并读取觉醒字形。2026-12-02
import {cropRgb, roundEven} from "./pixels.js";
import {visitComponents} from "./components.js";

function ranked(scores, threshold, requiredGap, window = null, numeric = false) {
  const ordered = Object.keys(scores).sort((a, b) => scores[b] - scores[a] || a.localeCompare(b));
  const best = ordered[0];
  const score = scores[best] ?? 0;
  const margin = score - (scores[ordered[1]] ?? 0);
  const candidate = best == null ? null : (numeric ? Number(best) : best);
  return {value: score >= threshold && margin >= requiredGap ? candidate : null,
    candidate, score, margin, window, scores};
}

function componentBounds(points, width, height) {
  let left = width;
  let right = 0;
  let top = height;
  let bottom = 0;
  let sumX = 0;
  let sumY = 0;
  for (const point of points) {
    const x = point % width;
    const y = Math.floor(point / width);
    left = Math.min(left, x);
    right = Math.max(right, x);
    top = Math.min(top, y);
    bottom = Math.max(bottom, y);
    sumX += x;
    sumY += y;
  }
  return {left, top, width: right - left + 1, height: bottom - top + 1,
    cx: sumX / points.length, cy: sumY / points.length};
}

export function awakeningReader(kernels, sprites, glyphs) {
  const renderedFlames = new Map();
  const renderedDigits = new Map();
  function flames(width) {
    const result = [];
    const sizes = [...new Set([15, 17, 19, 20.5, 22, 23.5].map((n) => Math.max(2, roundEven(width * n / 64))))];
    for (const [label, {width: w, height: h, data}] of Object.entries(sprites)) {
      for (const tw of sizes) {
        const key = label + "/" + tw;
        if (!renderedFlames.has(key)) {
          const th = roundEven(tw * h / w);
          const rgba = kernels.resize(data, w, h, tw, th, 4, "area");
          const reference = new Uint8Array(tw * th * 3);
          const mask = new Uint8Array(tw * th);
          const visible = [];
          for (let i = 0; i < mask.length; i++) {
            reference.set(rgba.subarray(i * 4, i * 4 + 3), i * 3);
            const x = i % tw;
            const y = Math.floor(i / tw);
            const text = y >= Math.trunc(0.47 * th) && x >= Math.trunc(0.25 * tw) && x < Math.trunc(0.76 * tw);
            if (rgba[i * 4 + 3] < 220 || text) continue;
            mask[i] = 1;
            visible.push(i);
          }
          renderedFlames.set(key, {label, width: tw, height: th, reference, mask, visible});
        }
        result.push(renderedFlames.get(key));
      }
    }
    return result;
  }

  function readFlame(image, width, height) {
    const left = roundEven(width * 38 / 64);
    const top = roundEven(height * 6 / 64);
    const bottom = roundEven(height * 48 / 64);
    const patch = cropRgb(image, width, [left, top, width, bottom]);
    const cols = width - left;
    const rows = bottom - top;
    const matches = {};
    for (const {label, width: w, height: h, reference, mask, visible} of flames(width)) {
      if (w > cols || h > rows || visible.length < 3) continue;
      const distances = kernels.squaredDistances(patch, reference, mask, cols, rows, w, h);
      let best = 0;
      for (let i = 1; i < distances.length; i++) {
        if (distances[i] < distances[best]) best = i;
      }
      const color = 1 - Math.sqrt(Math.max(0, distances[best]) / (3 * visible.length)) / 255;
      if (color < 0.78) continue;
      const outputWidth = cols - w + 1;
      const x = best % outputWidth;
      const y = Math.floor(best / outputWidth);
      const points = visible.map((point) => ((y + Math.floor(point / w)) * cols + x + point % w) * 3);
      let product = 0;
      let energy = 0;
      for (let channel = 0; channel < 3; channel++) {
        let first = 0;
        let second = 0;
        for (let i = 0; i < visible.length; i++) {
          first += patch[points[i] + channel];
          second += reference[visible[i] * 3 + channel];
        }
        first = Math.fround(first / visible.length);
        second = Math.fround(second / visible.length);
        for (let i = 0; i < visible.length; i++) {
          const a = Math.fround(patch[points[i] + channel] - first);
          const b = Math.fround(reference[visible[i] * 3 + channel] - second);
          product += a * b;
          energy += a * a + b * b;
        }
      }
      const pattern = 2 * product / Math.max(energy, 1);
      if (pattern < 0.47) continue;
      const score = color * pattern;
      if (matches[label] === undefined || score > matches[label].score) {
        matches[label] = {score, color_score: color, pattern_score: pattern,
          window: [left + x, top + y, left + x + w, top + y + h]};
      }
    }
    const reading = ranked(Object.fromEntries(Object.entries(matches).map(([label, found]) => [label, found.score])), 0, 0);
    return reading.value == null ? reading : {...reading, ...matches[reading.value]};
  }

  function digits(width, height) {
    const key = width + "/" + height;
    if (!renderedDigits.has(key)) {
      const templates = Object.entries(glyphs).map(([value, glyph]) => {
        const reference = kernels.resize(glyph.data, glyph.width, glyph.height, width, height, 1, "area");
        return {value, reference, mass: reference.reduce((sum, pixel) => sum + pixel, 0),
          ratio: glyph.width / glyph.height};
      });
      renderedDigits.set(key, templates);
    }
    return renderedDigits.get(key);
  }

  function readDigit(image, width, height) {
    const bounds = [roundEven(width * 47 / 64), roundEven(height * 24 / 64),
      roundEven(width * 62 / 64), roundEven(height * 42 / 64)];
    const [left, top, right, bottom] = bounds;
    const patch = cropRgb(image, width, bounds);
    const w = right - left;
    const h = bottom - top;
    const scores = {};
    for (const threshold of [168, 185, 202]) {
      const ink = new Uint8Array(w * h);
      for (let i = 0; i < ink.length; i++) {
        const r = patch[3 * i], g = patch[3 * i + 1], b = patch[3 * i + 2];
        const minimum = Math.min(r, g, b);
        ink[i] = minimum >= threshold && Math.max(r, g, b) - minimum <= 62;
      }
      visitComponents(ink, w, h, (points) => {
        const group = componentBounds(points, w, h);
        const {width: dw, height: dh, cx, cy} = group;
        if (dh < Math.max(3, roundEven(0.08 * height)) || dh > 0.23 * height ||
          cx < 0.24 * w || cx > 0.77 * w || cy < 0.20 * h || cy > 0.80 * h) return;
        const positions = points.map((point) => (Math.floor(point / w) - group.top) * dw + point % w - group.left);
        for (const {value, reference, mass, ratio} of digits(dw, dh)) {
          let shared = 0;
          for (const position of positions) shared += reference[position];
          const overlap = 2 * shared / (points.length + mass);
          const score = overlap - 0.23 * Math.abs(Math.log((dw / dh) / ratio));
          scores[value] = Math.max(scores[value] ?? 0, score);
        }
      });
    }
    return ranked(scores, 0.68, 0.032, bounds, true);
  }

  return function readAwakening(image, width, height) {
    const flame = readFlame(image, width, height);
    const number = flame.value == null ? null : readDigit(image, width, height);
    const status = !number ? "absent" : number.value == null ? "unknown" : "recognized";
    return {level: number ? number.value : 0, status, flame, number, cell_size_px: [width, height]};
  };
}
