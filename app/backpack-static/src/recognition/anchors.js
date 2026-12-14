/**
 * 用 APK 官方圆标在棋盘上方搜索独立装备起点。
 * < Last Update @ 2026-12-03 01:03:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 属性粗搜采用与格内读数相同的色差权重。
 */
import {measureQuality, TILE} from "./cells.js";
import {readResonance} from "./numbers.js";
import {cropRgb, elementColorPixels, pixelBox, roundEven} from "./pixels.js";
import {visitComponents} from "./components.js";

const COARSE_CELL = 48;
const MAX_ANCHORS = 72;

export function prepareAnchors(data) {
  return {
    details: data.details, sprites: data.sprites, badge: data.badge,
    originals: new Map(),
    templates: data.templates.map(({label, width, height, rgb, mask}) => {
      const reference = new Float32Array(rgb.length);
      const values = label === null ? rgb : elementColorPixels(rgb);
      let mass = 0;
      let energy = 0;
      for (let i = 0; i < mask.length; i++) {
        if (!mask[i]) continue;
        mass++;
        for (let channel = 0; channel < 3; channel++) {
          const position = i * 3 + channel;
          reference[position] = values[position];
          energy += values[position] ** 2;
        }
      }
      return {label, width, height, reference, energy: Math.fround(energy), mass,
        mask: Float32Array.from(mask), maskKey: (label === null ? "resonance/" : "element/") + width + "/" + mask.join("")};
    }),
  };
}

function measureWindows(rgb, elementPixels, width, height) {
  const energy = new Float32Array(width * height);
  const elementEnergy = new Float32Array(width * height);
  const stride = width + 1;
  const integral = new Uint32Array(stride * (height + 1));
  for (let y = 0, i = 0; y < height; y++) {
    let bright = 0;
    for (let x = 0; x < width; x++, i++) {
      const red = rgb[i * 3];
      const green = rgb[i * 3 + 1];
      const blue = rgb[i * 3 + 2];
      energy[i] = red * red + green * green + blue * blue;
      const index = i * 3;
      elementEnergy[i] = elementPixels[index] ** 2 + elementPixels[index + 1] ** 2 + elementPixels[index + 2] ** 2;
      bright += Number(Math.min(red, green, blue) >= 162);
      integral[(y + 1) * stride + x + 1] = integral[y * stride + x + 1] + bright;
    }
  }
  return {energy, elementEnergy, integral};
}

// 只有过阈值的点才可能入选，直接检查这些点的 15×15 邻域，避免整图膨胀。
function peaks(response, width, height, threshold) {
  const selected = new Uint8Array(response.length);
  let any = false;
  next: for (let i = 0; i < response.length; i++) {
    if (response[i] < threshold) continue;
    const x = i % width, y = Math.floor(i / width);
    const left = Math.max(0, x - 7), right = Math.min(width - 1, x + 7);
    const bottom = Math.min(height - 1, y + 7);
    for (let r = Math.max(0, y - 7); r <= bottom; r++) {
      for (let j = r * width + left; j <= r * width + right; j++) {
        if (response[i] < response[j] - 1e-7) continue next;
      }
    }
    selected[i] = 1;
    any = true;
  }
  if (!any) return [];
  const found = [];
  visitComponents(selected, width, height, (points) => {
    let best = points[0];
    for (const position of points) {
      if (response[position] > response[best] || (response[position] === response[best] && position < best)) best = position;
    }
    found.push([response[best], best % width, Math.floor(best / width)]);
  });
  found.sort((a, b) => b[0] - a[0] || b[1] - a[1] || b[2] - a[2]);
  return found.slice(0, MAX_ANCHORS);
}

function responses(kernels, rgb, coarseWidth, coarseHeight, factor, top, templates) {
  const values = Float32Array.from(rgb);
  const elementPixels = elementColorPixels(rgb);
  const {energy, elementEnergy, integral} = measureWindows(rgb, elementPixels, coarseWidth, coarseHeight);
  const stride = coarseWidth + 1;
  const cached = new Map();
  const proposals = [];
  for (const {label, width, height, reference, mask, energy: referenceEnergy, mass, maskKey} of templates) {
    if (width > coarseWidth || height > coarseHeight || !mass) continue;
    if (!cached.has(maskKey)) {
      cached.set(maskKey, kernels.correlate(label === null ? energy : elementEnergy, mask, coarseWidth, coarseHeight, width, height, 1));
    }
    const windowEnergy = cached.get(maskKey);
    const correlation = kernels.correlate(label === null ? values : elementPixels, reference, coarseWidth, coarseHeight, width, height, 3);
    const cols = coarseWidth - width + 1;
    const rows = coarseHeight - height + 1;
    const response = new Float64Array(cols * rows);
    const [x0, x1] = [Math.floor(width / 5), Math.floor(4 * width / 5)];
    const [y0, y1] = [Math.floor(height / 4), Math.floor(3 * height / 4)];
    for (let y = 0, i = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++, i++) {
        const distance = Math.fround(Math.fround(windowEnergy[i] + referenceEnergy) - Math.fround(2 * correlation[i]));
        let score = Number.isFinite(distance) ? 1 - Math.sqrt(Math.max(0, distance) / (3 * mass)) / 255 : -1;
        if (label === null) {
          const lo = (y + y0) * stride + x;
          const hi = (y + y1) * stride + x;
          const ink = integral[hi + x1] - integral[lo + x1] - integral[hi + x0] + integral[lo + x0];
          if (ink < 3 || ink > (x1 - x0) * (y1 - y0) * 0.8) score = -1;
        }
        response[i] = score;
      }
    }
    for (const [score, x, y] of peaks(response, cols, rows, label === null ? 0.887 : 0.845)) {
      proposals.push({kind: label === null ? "resonance" : "element", label, score,
        bounds: [x / factor, top + y / factor, (x + width) / factor, top + (y + height) / factor]});
    }
  }
  return proposals.sort((a, b) => b.score - a.score);
}

export function elementDetail(image, imageWidth, rectangle, detail, kernels) {
  const {channel, regions} = detail;
  const box = pixelBox(rectangle);
  const source = cropRgb(image, imageWidth, box, channel);
  const sample = kernels.resize(source, box[2] - box[0], box[3] - box[1], 24, 24, 1, "linear");
  return regions.map(({positions, reference, energy}) => {
    let total = 0;
    for (const position of positions) total += sample[position];
    const mean = Math.fround(total / positions.length);
    let product = 0;
    let measuredEnergy = 0;
    for (let i = 0; i < positions.length; i++) {
      const value = Math.fround(sample[positions[i]] - mean);
      product += value * reference[i];
      measuredEnergy += value * value;
    }
    return 2 * Math.fround(product) / (Math.fround(measuredEnergy) + energy + 1e-6);
  });
}

// 盘外装备按包围盒居中。685 件样本中线距棋盘上沿约 4.27 个格距。
// 首格属性、末格共鸣分居两侧，每增加一格高度，角标外移半格。
// 模板本身宽高约 12～15 像素，加上下各 5 像素余量后相邻行几乎相接，
// 合并为每种角标一条搜索带，避免多次调用 WASM，也保留行间候选。
function centeredResponses(kernels, coarse, width, height, factor, top, templates, board) {
  const pitch = board.pitch_y * factor;
  const center = (board.bounds.top - top) * factor - 4.27 * pitch;
  const proposals = [];
  for (const element of [true, false]) {
    const first = Math.max(0, Math.floor(center + (element ? -2 : 0) * pitch - 5));
    const end = Math.min(height, Math.ceil(center + (element ? 0 : 2) * pitch + 5));
    if (first >= end) continue;
    const strip = coarse.subarray(first * width * 3, end * width * 3);
    proposals.push(...responses(kernels, strip, width, end - first, factor, top + first / factor,
      templates.filter(({label}) => (label !== null) === element)));
  }
  return proposals.sort((a, b) => b.score - a.score);
}

export function findAnchors(image, width, top, bottom, board, templates, backgrounds, digits, kernels, full = false) {
  if (bottom <= top) return [[], false];
  const {cell_width: cellWidth, cell_height: cellHeight} = board;
  const factor = COARSE_CELL / cellWidth;
  const coarseWidth = roundEven(width * factor);
  const coarseHeight = roundEven((bottom - top) * factor);
  const source = image.subarray(top * width * 3, bottom * width * 3);
  const coarse = kernels.resize(source, width, bottom - top, coarseWidth, coarseHeight, 3, "area", factor);
  const search = full ? responses : centeredResponses;
  const proposals = search(kernels, coarse, coarseWidth, coarseHeight, factor, top, templates.templates, board);
  const anchors = [];
  for (const proposal of proposals) {
    const [left, y, right, end] = proposal.bounds;
    if (anchors.some((other) => other.kind === proposal.kind && Math.abs(other.bounds[0] - left) <= 0.17 * cellWidth
      && Math.abs(other.bounds[1] - y) <= 0.17 * cellHeight)) continue;
    const element = proposal.kind === "element";
    const seedX = element ? left : right - cellWidth;
    const seedY = element ? y : end - cellHeight;
    const box = pixelBox([seedX, seedY, seedX + cellWidth, seedY + cellHeight]);
    if (box[0] < 0 || box[2] > width || box[1] < top || box[3] > bottom || box[0] >= box[2] || box[1] >= box[3]) continue;
    let clear = false;
    if (element) {
      const [glyph, rim] = elementDetail(image, width, proposal.bounds, templates.details[proposal.label], kernels);
      if (glyph < 0.22 || 0.7 * glyph + 0.3 * rim < 0.32) continue;
      proposal.glyph_score = glyph;
      proposal.rim_score = rim;
      clear = glyph >= 0.55 && rim >= 0.35;
    }
    if (!clear || !element) {
      const tile = kernels.resizeTile(cropRgb(image, width, box), box[2] - box[0], box[3] - box[1], TILE);
      if (!clear && Math.max(...Object.values(measureQuality(tile, backgrounds))) < 0.19) continue;
      if (!element && readResonance(tile, digits).value === null) continue;
    }
    anchors.push(proposal);
  }
  return [anchors.slice(0, MAX_ANCHORS), anchors.length > MAX_ANCHORS];
}
