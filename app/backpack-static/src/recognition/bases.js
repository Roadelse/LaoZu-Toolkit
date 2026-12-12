// 复核上方未被装备占格覆盖的矩形品阶底板。2026-12-02
import {visitComponents} from "./components.js";
import {TILE} from "./cells.js";
import {median, pixelBox, roundEven} from "./pixels.js";

const COARSE_CELL = 48;
const MAX_DISTANCE = 14;
const EDGES = [[0.20, 0.04, 0.80, 0.13], [0.20, 0.87, 0.80, 0.96],
  [0.04, 0.20, 0.13, 0.80], [0.87, 0.20, 0.96, 0.80]];
const rounded = (value) => Math.round(value * 1e6) / 1e6;

function distance(colors, first, second, other = colors) {
  const red = Math.fround(colors[first] - other[second]);
  const green = Math.fround(colors[first + 1] - other[second + 1]);
  const blue = Math.fround(colors[first + 2] - other[second + 2]);
  const squared = Math.fround(Math.fround(Math.fround(red * red) + Math.fround(green * green)) + Math.fround(blue * blue));
  return Math.fround(Math.sqrt(squared));
}

function closing(mask, width, height, radius) {
  function pass(input, initial, output, combine) {
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        let value = initial;
        for (let row = Math.max(0, y - radius); row <= Math.min(height - 1, y + radius); row++) {
          for (let col = Math.max(0, x - radius); col <= Math.min(width - 1, x + radius); col++) {
            value = combine(value, input[row * width + col]);
          }
        }
        output[y * width + x] = value;
      }
    }
  }
  const dilated = new Uint8Array(mask.length);
  pass(mask, 0, dilated, Math.max);
  pass(dilated, 1, mask, Math.min);
  return mask;
}

function supportFor(distances, columns, rows, [left, top, width, height]) {
  const sides = EDGES.map(([u, v, s, t]) => {
    const [x0, y0, x1, y1] = pixelBox([left + u * width, top + v * height, left + s * width, top + t * height]);
    const l = Math.max(0, x0), r = Math.min(columns, x1);
    const t0 = Math.max(0, y0), b = Math.min(rows, y1);
    if (l >= r || t0 >= b) return 0;
    let count = 0;
    for (let y = t0; y < b; y++) {
      for (let x = l; x < r; x++) count += Number(distances[y * columns + x] <= MAX_DISTANCE);
    }
    return count / ((r - l) * (b - t0));
  });
  return rounded(sides.reduce((a, b) => a + b, 0) / sides.length);
}

function exterior(lab, columns, rows, [left, top, width, height]) {
  let count = 0;
  let contrasting = 0;
  const sample = (x, y, x2, y2) => {
    if (x < 0 || x2 < 0 || x >= columns || x2 >= columns || y < 0 || y2 < 0 || y >= rows || y2 >= rows) return;
    count++;
    if (distance(lab, 3 * (y * columns + x), 3 * (y2 * columns + x2)) >= 6) contrasting++;
  };
  for (let i = 0; i < 24; i++) {
    const tangent = i === 23 ? 0.80 : 0.20 + i * ((0.80 - 0.20) / 23);
    const x = roundEven(left + tangent * width);
    const y = roundEven(top + tangent * height);
    const dx = width * 0.035;
    const dy = height * 0.035;
    sample(roundEven(left + dx), y, roundEven(left - dx), y);
    sample(roundEven(left + width - dx), y, roundEven(left + width + dx), y);
    sample(x, roundEven(top + dy), x, roundEven(top - dy));
    sample(x, roundEven(top + height - dy), x, roundEven(top + height + dy));
  }
  return count ? rounded(contrasting / count) : 0;
}

export function remainingBases(image, imageWidth, top, bottom, board, cells, backgrounds, kernels) {
  if (bottom <= top) return [];
  const factor = COARSE_CELL / board.cell_width;
  const columns = roundEven(imageWidth * factor);
  const rows = roundEven((bottom - top) * factor);
  const raw = image.subarray(top * imageWidth * 3, bottom * imageWidth * 3);
  const roi = kernels.resize(raw, imageWidth, bottom - top, columns, rows, 3, "area", factor);
  const lab = kernels.rgbLab(Float32Array.from(roi, (value) => value / 255), columns, rows);
  const mask = new Uint8Array(columns * rows);
  const distances = Object.fromEntries(Object.entries(backgrounds).map(([grade, template]) => {
    const channels = [[], [], []];
    for (let y = 12; y < 52; y++) {
      for (let x = 14; x < 50; x++) {
        const i = 3 * (y * TILE + x);
        for (let c = 0; c < 3; c++) channels[c].push(template[i + c]);
      }
    }
    const color = Float32Array.from(channels, (values) => Math.fround(median(values)) / 255);
    const reference = kernels.rgbLab(color, 1, 1);
    const delta = new Float32Array(mask.length);
    for (let i = 0; i < delta.length; i++) {
      delta[i] = distance(lab, 3 * i, 0, reference);
      if (delta[i] <= MAX_DISTANCE) mask[i] = 1;
    }
    return [grade, delta];
  }));

  const width = COARSE_CELL;
  const height = board.cell_height * factor;
  closing(mask, columns, rows, Math.max(1, roundEven(Math.min(width, height) * 0.015)));
  const owned = new Uint8Array(mask.length);
  for (const {bounds} of cells) {
    const [left, y, right, end] = pixelBox([bounds.left * factor, (bounds.top - top) * factor,
      bounds.right * factor, (bounds.bottom - top) * factor]);
    for (let row = Math.max(0, y); row < Math.min(rows, end); row++) {
      const start = row * columns + Math.max(0, left);
      owned.fill(1, start, row * columns + Math.min(columns, right));
    }
  }

  const found = [];
  const margin = Math.max(1, roundEven(Math.min(width, height) * 0.035));
  visitComponents(mask, columns, rows, (points) => {
    if (points.length < width * height * 0.25) return;
    let left = columns, y = rows, right = -1, end = -1, uncovered = 0;
    for (const p of points) {
      const c = p % columns;
      const r = Math.floor(p / columns);
      left = Math.min(left, c);
      right = Math.max(right, c);
      y = Math.min(y, r);
      end = Math.max(end, r);
      uncovered += Number(!owned[p]);
    }
    const w = right - left + 1, h = end - y + 1;
    if (left < margin || y < margin || right + 1 + margin > columns || end + 1 + margin > rows) return;
    if ([w / width, h / height].some((extent) => extent < 0.70 || extent > 5.2 || Math.abs(extent - roundEven(extent)) > 0.13)) return;
    const fraction = uncovered / points.length;
    if (fraction < 0.65) return;
    const box = [left, y, w, h];
    const supports = Object.entries(distances).map(([grade, map]) => [grade, supportFor(map, columns, rows, box)]);
    const [grade, support] = supports.sort((a, b) => b[1] - a[1])[0];
    const contrast = exterior(lab, columns, rows, box);
    if (support < 0.45 || contrast < 0.55) return;
    found.push({
      source_pixels: [roundEven(left / factor), top + roundEven(y / factor),
        roundEven((right + 1) / factor), top + roundEven((end + 1) / factor)],
      unexplained_fraction: rounded(fraction), quality_candidate: grade,
      lab: {status: "pass", cell_support: [support], mean_cell_support: support, edge_support: contrast},
      reason: "UNEXPLAINED_RECTANGULAR_BASE",
    });
  });
  return found;
}
