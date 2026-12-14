/**
 * 读取上方投影的原像素证据，使用同一截图的盘内角标校准。
 * < Last Update @ 2026-12-03 01:45:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 同步 component 的首末角标定位、共鸣窗口复读及外沿检查。
 */
import {findAnchors} from "./anchors.js";
import {measureQuality, TILE} from "./cells.js";
import {boxPixels} from "./items.js";
import {readMarker} from "./markers.js";
import {readResonance} from "./numbers.js";
import {cropRgb, median, roundEven} from "./pixels.js";
import {markerTemplate} from "./resources.js";

const COARSE_CELL = 48;
const SIDES = ["left", "top", "right", "bottom"];
const markerKey = (kind, label) => kind + "/" + (label ?? "");

function originalTemplate(resources, label, width, height) {
  const {outsideMarkers: data, kernels} = resources;
  const key = [label, width, height].join("/");
  if (!data.originals.has(key)) {
    const sprite = label === null ? data.badge : data.sprites[label];
    const template = markerTemplate(kernels, sprite, width, height, label, 230, label === null);
    template.positions = [];
    for (let i = 0; i < template.mask.length; i++) {
      if (template.mask[i]) template.positions.push([i % width, Math.floor(i / width), i * 3]);
    }
    data.originals.set(key, template);
  }
  return data.originals.get(key);
}

function locateMarker(image, width, marker, resources, radius) {
  const [left, top, right, bottom] = marker.bounds;
  const w = roundEven(right - left);
  const h = roundEven(bottom - top);
  if (w <= 0 || h <= 0) return [0, marker];
  const {rgb, mask, positions} = originalTemplate(resources, marker.label, w, h);
  const reach = radius ?? Math.max(2, roundEven(w * 0.20));
  const x = Math.max(0, roundEven(left) - reach);
  const y = Math.max(0, roundEven(top) - reach);
  const endX = Math.min(width, roundEven(left) + w + reach);
  const endY = Math.min(image.length / (3 * width), roundEven(top) + h + reach);
  const patchWidth = endX - x, patchHeight = endY - y;
  if (!positions.length || patchWidth < w || patchHeight < h) return [0, marker];
  const pixels = cropRgb(image, width, [x, y, endX, endY]);
  const scores = resources.kernels.squaredDistances(pixels, rgb, mask, patchWidth, patchHeight, w, h);
  const stride = patchWidth - w + 1;
  let best = 0;
  for (let i = 1; i < scores.length; i++) if (scores[i] < scores[best]) best = i;
  const px = x + best % stride, py = y + Math.floor(best / stride);
  return [1 - Math.sqrt(Math.max(0, scores[best]) / (3 * positions.length)) / 255,
    {...marker, bounds: [px, py, px + w, py + h]}];
}

export function frameInset(marker, offsets) {
  return offsets.get(markerKey(marker.kind, marker.label)) ?? offsets.get(markerKey(marker.kind, null)) ?? [0, 0];
}

function measureOffsets(image, width, board, inside, resources) {
  const offsets = new Map();
  const add = (key, value) => {
    if (!offsets.has(key)) offsets.set(key, []);
    offsets.get(key).push(value);
  };
  for (const item of inside.equipment) {
    if (item.equipment_id == null) continue;
    const cells = item.cell_geometry;
    const element = item.metadata.element;
    for (const [kind, label, {bounds}, source, sizes] of [
      ["element", element, cells[0], resources.outsideMarkers.sprites[element], [11, 12, 13, 14]],
      ["resonance", null, cells.at(-1), resources.outsideMarkers.badge, [13, 14, 15]],
    ]) {
      let best = null;
      for (const size of sizes) {
        const w = roundEven(size * board.cell_width / COARSE_CELL);
        const h = roundEven(w * source.height / source.width);
        const x = label === null ? bounds.right - w : bounds.left;
        const y = label === null ? bounds.bottom - h : bounds.top;
        const marker = {kind, label, bounds: [x, y, x + w, y + h]};
        const match = locateMarker(image, width, marker, resources, Math.max(3, roundEven(board.cell_width * 0.10)));
        if (!best || match[0] > best[0]) best = match;
      }
      if (best[0] < 0.82) continue;
      const [left, top, right, bottom] = best[1].bounds;
      const delta = label === null ? [bounds.right - right, bounds.bottom - bottom] : [left - bounds.left, top - bounds.top];
      add(markerKey(kind, label), delta);
      if (label !== null) add(markerKey(kind, null), delta);
    }
  }
  return new Map([...offsets].map(([key, pairs]) =>
    [key, [median(pairs.map(([x]) => x)), median(pairs.map(([, y]) => y))]]));
}

export function scanOutside(image, width, height, location, inside, resources, full) {
  const {board} = location;
  const {outsideMarkers, backgrounds, digits, kernels} = resources;
  const top = roundEven(height * 0.10);
  const bottom = Math.min(roundEven(height * 0.40), Math.trunc(board.bounds.top));
  const start = performance.now();
  const [found, truncated] = findAnchors(image, width, top, bottom, board, outsideMarkers, backgrounds, digits, kernels, full);
  const searched = performance.now();
  const offsets = found.length ? measureOffsets(image, width, board, inside, resources) : new Map();
  const calibrated = performance.now();
  const anchors = found.map((marker) => locateMarker(image, width, marker, resources)[1]);
  return {top, bottom, anchors, truncated, offsets, searchMs: searched - start, calibrationMs: calibrated - searched};
}

function ringFit(pixel, imageWidth, x, y, {rgb, positions}) {
  const means = [0, 0, 0];
  let energy = 0, error = 0;
  for (const [dx, dy, reference] of positions) {
    const index = 3 * ((y + dy) * imageWidth + x + dx);
    for (let channel = 0; channel < 3; channel++) {
      const value = pixel[index + channel];
      means[channel] += value;
      energy += value * value;
      error += (value - rgb[reference + channel]) ** 2;
    }
  }
  return [error, energy - means.reduce((sum, value) => sum + value * value, 0) / positions.length];
}

function hasRing(image, width, bounds, resources, wide) {
  const w = bounds.right - bounds.left, h = bounds.bottom - bounds.top;
  const {right, bottom} = bounds;
  const source = resources.outsideMarkers.badge;
  for (const size of wide ? [12, 13, 14, 15] : [13, 14, 15]) {
    const tw = roundEven(size * w / COARSE_CELL);
    const th = roundEven(tw * source.height / source.width);
    if (Math.min(tw, th) < 4) continue;
    const template = originalTemplate(resources, null, tw, th);
    if (!template.positions.length) continue;
    if (!wide) {
      const seed = {label: null, bounds: [right - tw, bottom - th, right, bottom]};
      const [score, marker] = locateMarker(image, width, seed, resources);
      if (score <= 0) continue;
      const [error, flat] = ringFit(image, width, marker.bounds[0], marker.bounds[1], template);
      if (flat > error) return true;
      continue;
    }
    const left = Math.max(0, roundEven(right - 0.48 * w));
    const top = Math.max(0, roundEven(bottom - 0.48 * h));
    const xMax = Math.min(width, roundEven(right + 0.08 * w)) - tw;
    const yMax = Math.min(image.length / (3 * width), roundEven(bottom + 0.08 * h)) - th;
    if (xMax < left || yMax < top) continue;
    const patchWidth = xMax - left + tw, patchHeight = yMax - top + th;
    const patch = cropRgb(image, width, [left, top, left + patchWidth, top + patchHeight]);
    const distances = resources.kernels.squaredDistances(patch, template.rgb, template.mask, patchWidth, patchHeight, tw, th);
    for (let y = top, i = 0; y <= yMax; y++) {
      for (let x = left; x <= xMax; x++, i++) {
        // 高残差也可以胜过纯色模型，只跳过同一窗口中不可能胜出的情况。
        if (distances[i] > 3 * template.positions.length * 127.5 ** 2) continue;
        const [, flat] = ringFit(image, width, x, y, template);
        if (flat > Math.max(0, distances[i])) return true;
      }
    }
  }
  return false;
}

function measureOutline(image, width, cells, reference) {
  const occupied = new Set(cells.map(({row, col}) => row * 8 + col));
  const height = image.length / (3 * width);
  let boundary = 0, interior = 0, contrast = 0, count = 0;
  const distance = (index) => Math.hypot(image[index] - reference[0], image[index + 1] - reference[1],
    image[index + 2] - reference[2]);
  for (const {row, col, bounds: box} of cells) {
    const w = box.right - box.left, h = box.bottom - box.top;
    for (const [dr, dc, side] of [[0, -1, "left"], [0, 1, "right"], [-1, 0, "top"], [1, 0, "bottom"]]) {
      const r = row + dr, c = col + dc;
      if (c >= 1 && c <= 7 && occupied.has(r * 8 + c)) continue;
      const direction = dr > 0 || dc > 0 ? -1 : 1;
      const bands = [-0.06, 0.06, 0.18].map((offset) => roundEven(box[side] + offset * direction * (dc ? w : h)));
      if (Math.min(...bands) < 0 || Math.max(...bands) >= (dc ? width : height)) continue;
      const outer = [], inner = [];
      for (let i = 0; i < 24; i++) {
        const fraction = 0.20 + (0.80 - 0.20) / 23 * i;
        const axis = roundEven(dc ? box.top + fraction * h : box.left + fraction * w);
        const [a, b, d] = bands.map((band) => 3 * (dc ? axis * width + band : band * width + axis));
        outer.push(distance(a) - distance(b));
        inner.push(distance(b) - distance(d));
        contrast += Number(Math.hypot(image[a] - image[b], image[a + 1] - image[b + 1], image[a + 2] - image[b + 2]) > 15);
      }
      boundary += median(outer);
      interior += median(inner);
      count++;
    }
  }
  return count ? [boundary / count, interior / count, contrast / (24 * count)] : [0, 0, 0];
}

export function tileSampler(image, width, resources, offsets = new Map()) {
  const {backgrounds, digits, markers, kernels} = resources;
  const height = image.length / (3 * width);
  const tiles = new Map(), readings = new Map(), rings = new Map(), local = new Map(), digitsByCell = new Map(), outlines = new Map();
  const references = new Map();
  const boundsKey = (bounds) => SIDES.map((side) => bounds[side]).join(",");
  function resize(box) {
    return kernels.resizeTile(cropRgb(image, width, box), box[2] - box[0], box[3] - box[1], TILE);
  }
  function reading(cell, kind) {
    const box = boxPixels(cell.bounds);
    const tileKey = box.join(",");
    const id = tileKey + "/" + kind;
    if (!readings.has(id)) {
      const pixels = tiles.get(tileKey)?.pixel ?? resize(box);
      readings.set(id, kind === "resonance" ? readResonance(pixels, digits) : readMarker(pixels, kind, markers));
    }
    return readings.get(id);
  }
  return {
    offsets, reading,
    tile(cell) {
      const box = boxPixels(cell.bounds);
      const id = box.join(",");
      if (!tiles.has(id)) {
        const pixel = resize(box);
        tiles.set(id, {pixel, quality: measureQuality(pixel, backgrounds)});
      }
      return tiles.get(id);
    },
    resonancePresent(cell) {
      const id = boundsKey(cell.bounds);
      if (!rings.has(id)) {
        const direct = reading(cell, "resonance");
        rings.set(id, (direct.value !== null && direct.window[1] !== 0) || hasRing(image, width, cell.bounds, resources, true));
      }
      return rings.get(id);
    },
    localRing(cell) {
      const id = boundsKey(cell.bounds);
      if (!local.has(id)) local.set(id, hasRing(image, width, cell.bounds, resources, false));
      return local.get(id);
    },
    resonanceScores(cell) {
      const bounds = cell.bounds;
      const id = boundsKey(bounds);
      if (!digitsByCell.has(id)) {
        const w = bounds.right - bounds.left, h = bounds.bottom - bounds.top;
        const scores = {};
        const shifts = [0, -0.03, 0.03, -0.06, 0.06];
        for (const dx of shifts) {
          for (const dy of shifts) {
            const box = {left: bounds.left + dx * w, top: bounds.top + dy * h,
              right: bounds.right + dx * w, bottom: bounds.bottom + dy * h};
            const [l, t, r, b] = boxPixels(box);
            if (!(0 <= l && l < r && r <= width && 0 <= t && t < b && b <= height)) continue;
            const direct = reading({bounds: box}, "resonance");
            if (direct.window[1] !== 45) continue;
            for (const [number, score] of Object.entries(direct.scores)) scores[number] = Math.max(scores[number] ?? 0, score);
          }
        }
        digitsByCell.set(id, scores);
      }
      return digitsByCell.get(id);
    },
    outline(cells, grade) {
      const id = grade + "/" + cells.map(({row, col, bounds}) => [row, col, boundsKey(bounds)].join(",")).join("/");
      if (!outlines.has(id)) {
        if (!references.has(grade)) {
          const colors = [[], [], []];
          for (let y = 12; y < 52; y++) {
            for (let x = 14; x < 50; x++) {
              for (let c = 0; c < 3; c++) colors[c].push(backgrounds[grade][3 * (y * TILE + x) + c]);
            }
          }
          references.set(grade, colors.map(median));
        }
        outlines.set(id, measureOutline(image, width, cells, references.get(grade)));
      }
      return outlines.get(id);
    },
  };
}
