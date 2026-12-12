// 在 Canvas 拼接原截图的格子、格缝和新增装备。2026-12-02

import {boardCellStates, compareCells} from "./scoring.js";

function pixelBox(bounds) {
  const b = Array.isArray(bounds) ? bounds : [bounds.left, bounds.top, bounds.right, bounds.bottom];
  return b.map((value) => Math.ceil(value - 0.5));
}

const key = (row, col) => `${row},${col}`;
const rgb = (color) => `rgb(${color.join(",")})`;
const positive = ([left, top, right, bottom]) => right > left && bottom > top;

function sourceParts(cells, indexed) {
  const includes = new Set(cells.map(([row, col]) => key(row, col)));
  const parts = [];
  for (const [row, col] of cells) {
    const a = indexed.get(key(row, col)).bounds;
    parts.push(pixelBox(a));
    const right = includes.has(key(row, col + 1));
    const below = includes.has(key(row + 1, col));
    if (right) {
      const b = indexed.get(key(row, col + 1)).bounds;
      parts.push(pixelBox([a.right, a.top, b.left, a.bottom]));
    }
    if (below) {
      const c = indexed.get(key(row + 1, col)).bounds;
      parts.push(pixelBox([a.left, a.bottom, a.right, c.top]));
    }
    if (right && below && includes.has(key(row + 1, col + 1))) {
      const b = indexed.get(key(row, col + 1)).bounds;
      const c = indexed.get(key(row + 1, col)).bounds;
      parts.push(pixelBox([a.right, a.bottom, b.left, c.top]));
    }
  }
  return parts;
}

function median(samples) {
  const sorted = [...samples].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : Math.round((sorted[middle - 1] + sorted[middle]) / 2);
}

export function createBoardRenderer(recognition, original, palette, additions, sprites) {
  const {board, inside, outside} = recognition;
  const indexed = new Map(boardCellStates(recognition).map((cell) => [key(cell.row, cell.col), cell]));
  const [originX, originY, right, bottom] = pixelBox(board.board.bounds);
  const items = new Map([...inside.equipment, ...outside.equipment].map((item) => [item.instance_id, item]));
  const owners = new Map(inside.equipment.flatMap((item) =>
    item.cells.map(([row, col]) => [key(row, col), item.instance_id])));
  const added = new Map(additions.map((item) => [item.id, item]));

  const sampleCanvas = new OffscreenCanvas(1, 1);
  const sample = sampleCanvas.getContext("2d", {willReadFrequently: true});
  const colors = [];
  for (const {row, col, kind, bounds} of board.gap_segments ?? []) {
    if (kind === "intersection") continue;
    const neighbor = kind === "vertical" ? key(row, col + 1) : key(row + 1, col);
    const owner = owners.get(key(row, col));
    if (owner && owner === owners.get(neighbor)) continue;
    let [left, top, right, bottom] = pixelBox(bounds);
    if (right <= left || bottom <= top) continue;
    if (kind === "vertical") {
      left = Math.floor((left + right) / 2);
      right = left + 1;
    } else {
      top = Math.floor((top + bottom) / 2);
      bottom = top + 1;
    }
    sample.drawImage(original, left, top, right - left, bottom - top, 0, 0, 1, 1);
    colors.push(sample.getImageData(0, 0, 1, 1).data);
  }
  const seamColor = colors.length ? [0, 1, 2].map((channel) => median(colors.map((c) => c[channel]))) : [69, 62, 47];
  const empty = [...indexed.values()].find((cell) => cell.state === "available_empty");
  const emptyTile = new OffscreenCanvas(palette.tile, palette.tile);
  const rgba = new Uint8ClampedArray(palette.tile ** 2 * 4);
  for (let i = 0; i < palette.tile ** 2; i++) {
    rgba[i * 4] = palette.empty[i * 3];
    rgba[i * 4 + 1] = palette.empty[i * 3 + 1];
    rgba[i * 4 + 2] = palette.empty[i * 3 + 2];
    rgba[i * 4 + 3] = 255;
  }
  emptyTile.getContext("2d").putImageData(new ImageData(rgba, palette.tile, palette.tile), 0, 0);
  const canvas = new OffscreenCanvas(right - originX, bottom - originY);
  const context = canvas.getContext("2d", {alpha: false});

  const paste = (image, source, target, smooth = false) => {
    if (!positive(source) || !positive(target)) return;
    const [sx, sy, sr, sb] = source;
    const [x, y, r, b] = target;
    context.imageSmoothingEnabled = smooth;
    context.drawImage(image, sx, sy, sr - sx, sb - sy, x - originX, y - originY, r - x, b - y);
  };

  return (layout) => {
    context.fillStyle = rgb(seamColor);
    context.fillRect(0, 0, canvas.width, canvas.height);
    layout.grid.forEach((states, y) => states.forEach((state, x) => {
      const cell = indexed.get(key(y + 1, x + 1));
      const target = pixelBox(cell.bounds);
      if (state === "#" || (state === "." && cell.state === "available_empty")) paste(original, target, target);
      else if (state === ".") {
        if (empty) paste(original, pixelBox(empty.bounds), target);
        else paste(emptyTile, [0, 0, palette.tile, palette.tile], target, true);
      }
    }));
    for (const placement of layout.placements) {
      const instance = placement.instance_id;
      const cells = [...placement.cells].sort(compareCells);
      const targets = sourceParts(cells, indexed);
      const addition = added.get(instance);
      if (addition && addition.source_id == null) {
        const {bitmap, grade} = sprites.get(addition.equipment_id);
        const left = Math.min(...targets.map((part) => part[0]));
        const top = Math.min(...targets.map((part) => part[1]));
        const width = Math.max(...targets.map((part) => part[2])) - left;
        const height = Math.max(...targets.map((part) => part[3])) - top;
        const layer = new OffscreenCanvas(width, height);
        const paint = layer.getContext("2d", {alpha: false});
        paint.fillStyle = rgb(palette.grades[grade - 1]);
        paint.fillRect(0, 0, width, height);
        paint.imageSmoothingQuality = "high";
        paint.drawImage(bitmap, 0, 0, width, height);
        for (const target of targets) {
          const [x, y, r, b] = target;
          paste(layer, [x - left, y - top, r - left, b - top], target);
        }
      } else {
        const item = items.get(addition?.source_id ?? instance);
        const keys = [...item.cells].sort(compareCells);
        const dr = cells[0][0] - keys[0][0];
        const dc = cells[0][1] - keys[0][1];
        if (!keys.every(([r, c], i) => r + dr === cells[i]?.[0] && c + dc === cells[i]?.[1])) {
          throw new Error(`装备占格与截图裁片不同形 ${instance}`);
        }
        const source = new Map(item.cell_geometry.map((cell) => [key(cell.row, cell.col), cell]));
        const parts = sourceParts(keys, source);
        targets.forEach((target, i) => paste(original, parts[i], target));
      }
    }
    return canvas.transferToImageBitmap();
  };
}
