// 按原图格缝的短轴异色支持度给装备连接计分。2026-12-02
import {median, pixelBox} from "./pixels.js";

function stripEvidence(image, width, background, box, vertical) {
  const [left, top, right, bottom] = pixelBox(box);
  if (right <= left || bottom <= top) return null;
  const strip = new Float64Array(vertical ? bottom - top : right - left);
  strip.fill(Infinity);
  for (let y = top; y < bottom; y++) {
    let offset = 3 * (y * width + left);
    for (let x = left; x < right; x++, offset += 3) {
      const r = image[offset] - background[0];
      const g = image[offset + 1] - background[1];
      const b = image[offset + 2] - background[2];
      const position = vertical ? y - top : x - left;
      strip[position] = Math.min(strip[position], Math.sqrt(r * r + g * g + b * b));
    }
  }
  return strip;
}

export function measureSeams(image, width, cells, background) {
  const ordered = cells.slice().sort(([ar, ac], [br, bc]) => ar - br || ac - bc);
  const indexed = new Map(ordered.map(([row, col, bounds]) => [7 * row + col, bounds]));
  const edges = [];
  const distribution = [];
  for (const [row, col, here] of ordered) {
    for (const vertical of [true, false]) {
      if (vertical && col === 7) continue;
      const neighbor = vertical ? [row, col + 1] : [row + 1, col];
      const there = indexed.get(7 * neighbor[0] + neighbor[1]);
      if (!there) continue;
      const rectangle = vertical ? [here.right, here.top, there.left, here.bottom]
        : [here.left, here.bottom, here.right, there.top];
      const evidence = stripEvidence(image, width, background, rectangle, vertical);
      if (!evidence) continue;
      for (const value of evidence) distribution.push(value);
      edges.push([[row, col], neighbor, evidence]);
    }
  }
  if (!distribution.length) return [];
  const typical = median(distribution);
  const epsilon = 2 ** -23;
  return edges.map(([a, b, strip]) => {
    const support = strip.reduce((sum, value) => sum + value / (value + typical + epsilon), 0) / strip.length;
    return [a, b, support];
  });
}
