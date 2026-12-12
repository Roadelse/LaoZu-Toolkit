// 保留 APK PNG 的原始颜色与透明度，供识别用模板。2026-12-02
import {TILE} from "./cells.js";
import {roundEven} from "./pixels.js";

export const GRADES = ["green", "blue", "purple", "gold", "red", "rainbow"];

export function storedSprites(buffer) {
  const files = new Map();
  const bytes = new Uint8Array(buffer);
  const view = new DataView(buffer);
  const names = new TextDecoder();
  for (let start = 0; start + 30 <= bytes.length && view.getUint32(start, true) === 0x04034b50;) {
    const flags = view.getUint16(start + 6, true);
    const method = view.getUint16(start + 8, true);
    const length = view.getUint32(start + 18, true);
    const nameLength = view.getUint16(start + 26, true);
    const extra = view.getUint16(start + 28, true);
    const data = start + 30 + nameLength + extra;
    const end = data + length;
    if (end > bytes.length || (flags & 8)) throw new Error("APK 识别素材包损坏");
    const name = names.decode(bytes.subarray(start + 30, start + 30 + nameLength));
    if (method === 0 && name.endsWith(".png")) files.set(name, bytes.subarray(data, end));
    start = end;
  }
  return files;
}

function paeth(left, up, diagonal) {
  const predicted = left + up - diagonal;
  const a = Math.abs(predicted - left);
  const b = Math.abs(predicted - up);
  const c = Math.abs(predicted - diagonal);
  if (a <= b && a <= c) return left;
  return b <= c ? up : diagonal;
}

export function decodeSprite(bytes, kernels) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (bytes.length < 33 || view.getUint32(0) !== 0x89504e47 || view.getUint32(4) !== 0x0d0a1a0a ||
    view.getUint32(12) !== 0x49484452 || bytes[24] !== 8 || bytes[26] || bytes[27] || bytes[28]) {
    throw new Error("APK 素材须为原始的 8 位非交错 PNG");
  }
  const channels = bytes[25] === 6 ? 4 : bytes[25] === 0 ? 1 : 0;
  const width = view.getUint32(16);
  const height = view.getUint32(20);
  if (!channels || !width || !height || width * height > 24_000_000) throw new Error("APK 素材像素格式不受支持");
  const chunks = [];
  let length = 0;
  for (let start = 33; start + 12 <= bytes.length;) {
    const size = view.getUint32(start);
    const type = view.getUint32(start + 4);
    const end = start + 8 + size;
    if (end + 4 > bytes.length) throw new Error("APK PNG 图像数据不完整");
    if (type === 0x49444154) {
      chunks.push(bytes.subarray(start + 8, end));
      length += size;
    }
    if (type === 0x49454e44) break;
    start = end + 4;
  }
  const compressed = new Uint8Array(length);
  let offset = 0;
  for (const bytes of chunks) {
    compressed.set(bytes, offset);
    offset += bytes.length;
  }
  const stride = width * channels;
  const raw = kernels.inflate(compressed, (stride + 1) * height);
  const data = new Uint8Array(stride * height);
  for (let y = 0; y < height; y++) {
    const start = y * (stride + 1);
    const line = y * stride;
    const filter = raw[start];
    if (filter > 4) throw new Error("APK PNG 图像的行过滤器无效");
    if (!filter) {
      data.set(raw.subarray(start + 1, start + 1 + stride), line);
      continue;
    }
    for (let x = 0; x < stride; x++) {
      const left = x >= channels ? data[line + x - channels] : 0;
      const up = y ? data[line - stride + x] : 0;
      const diagonal = y && x >= channels ? data[line - stride + x - channels] : 0;
      let prediction;
      switch (filter) {
        case 1: prediction = left; break;
        case 2: prediction = up; break;
        case 3: prediction = (left + up) >> 1; break;
        default: prediction = paeth(left, up, diagonal); break;
      }
      data[line + x] = raw[start + 1 + x] + prediction;
    }
  }
  return {width, height, channels, data};
}

export function composeTile(sprite, background, kernels) {
  const {width, height, data, channels} = sprite;
  if (channels !== 4) throw new Error("装备裁片缺少 Alpha 通道");
  const rgb = new Float32Array(width * height * 3);
  const opacity = new Float32Array(width * height);
  for (let i = 0; i < opacity.length; i++) {
    opacity[i] = data[i * 4 + 3] / 255;
    for (let c = 0; c < 3; c++) rgb[i * 3 + c] = data[i * 4 + c] * opacity[i];
  }
  const output = kernels.resize(rgb, width, height, TILE, TILE, 3, "area");
  const alpha = kernels.resize(opacity, width, height, TILE, TILE, 1, "area");
  const fill = background.length === 3;
  for (let i = 0; i < output.length; i++) {
    const behind = Math.fround(1 - alpha[Math.floor(i / 3)]);
    output[i] += Math.fround(behind * background[fill ? i % 3 : i]);
  }
  return {rgb: output, alpha};
}

export function artworkReader(catalog, sprites, backgrounds, kernels) {
  const cache = new Map();
  return (id) => {
    if (cache.has(id)) return cache.get(id);
    const tiles = new Map();
    const cell = catalog.recognitionCells[id];
    if (cell) {
      const {grade} = catalog.entries.get(id);
      const {row, col, path} = cell;
      const png = sprites.get(path);
      if (!png) throw new Error(`静态原画素材缺失 ${id}（${row}, ${col}）`);
      tiles.set(row * 8 + col, composeTile(decodeSprite(png, kernels), backgrounds[GRADES[grade.grade - 1]], kernels));
    }
    cache.set(id, tiles);
    return tiles;
  };
}

function glyph(sprite) {
  const {width, height, channels, data} = sprite;
  const ink = new Uint8Array(width * height);
  let minX = width;
  let minY = height;
  let maxX = -1;
  let maxY = -1;
  for (let i = 0; i < ink.length; i++) {
    const lightness = channels === 1 ? data[i]
      : (19595 * data[i * 4] + 38470 * data[i * 4 + 1] + 7471 * data[i * 4 + 2] + 32768) >> 16;
    if (lightness < 123) continue;
    ink[i] = 1;
    const x = i % width;
    const y = Math.floor(i / width);
    minX = Math.min(minX, x);
    maxX = Math.max(maxX, x);
    minY = Math.min(minY, y);
    maxY = Math.max(maxY, y);
  }
  if (maxX < minX) throw new Error("APK 字形缺少笔画");
  const w = maxX - minX + 1;
  const h = maxY - minY + 1;
  const pixels = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    const start = (y + minY) * width + minX;
    pixels.set(ink.subarray(start, start + w), y * w);
  }
  return {width: w, height: h, data: pixels};
}

function combineDigits(values, glyphs) {
  return Object.fromEntries(values.map((value) => {
    const parts = String(value).split("").map((digit) => glyphs[digit]);
    const height = Math.max(...parts.map((part) => part.height));
    const width = parts.reduce((sum, part) => sum + part.width, 2 * (parts.length - 1));
    const data = new Float32Array(width * height);
    let left = 0;
    for (const part of parts) {
      for (let y = 0; y < part.height; y++) {
        const offset = (height - part.height + y) * width + left;
        data.set(part.data.subarray(y * part.width, (y + 1) * part.width), offset);
      }
      left += part.width + 2;
    }
    return [value, {width, height, data}];
  }));
}

export function markerTemplate(kernels, sprite, width, height, label, minimumAlpha, annulus) {
  const resized = kernels.resize(sprite.data, sprite.width, sprite.height, width, height, 4, "area");
  const rgb = new Uint8Array(width * height * 3);
  const mask = new Uint8Array(width * height);
  for (let i = 0; i < mask.length; i++) {
    rgb.set(resized.subarray(4 * i, 4 * i + 3), 3 * i);
    if (resized[i * 4 + 3] < minimumAlpha) continue;
    if (annulus) {
      const x = (i % width + 0.5 - width / 2) / (width / 2);
      const y = (Math.floor(i / width) + 0.5 - height / 2) / (height / 2);
      const distance = x * x + y * y;
      if (distance <= 0.46 || distance >= 1) continue;
    }
    mask[i] = 1;
  }
  return {label, width, height, data: rgb, rgb, mask};
}

function circleDetail(kernels, sprite) {
  const pixels = kernels.resize(sprite.data, sprite.width, sprite.height, 24, 24, 4, "area");
  const center = [], border = [];
  for (let i = 0; i < 24 * 24; i++) {
    const distance = ((i % 24 - 11.5) / 12) ** 2 + ((Math.floor(i / 24) - 11.5) / 12) ** 2;
    if (distance <= 0.48 && pixels[4 * i + 3] > 240) center.push(i);
    if (distance >= 0.54 && pixels[4 * i + 3] > 200) border.push(i);
  }
  function pattern(positions, channel) {
    const values = positions.map((i) => pixels[i * 4 + channel]);
    const mean = Math.fround(values.reduce((sum, value) => sum + value, 0) / values.length);
    const reference = values.map((value) => Math.fround(value - mean));
    const energy = Math.fround(reference.reduce((sum, value) => sum + value * value, 0));
    return {positions, reference, energy};
  }
  const channels = [0, 1, 2].map((channel) => pattern(center, channel));
  const channel = channels.reduce((best, value, i) => value.energy > channels[best].energy ? i : best, 0);
  return {channel, regions: [channels[channel], pattern(border, channel)]};
}

export function recognitionResources(document, boardImages, kernels) {
  const board = document.board;
  const {rgb} = board.background;
  const cache = new Map();
  function read(path) {
    if (!cache.has(path)) {
      const bytes = boardImages.get(path);
      if (!bytes) throw new Error("APK 棋盘素材缺失 " + path);
      cache.set(path, decodeSprite(bytes, kernels));
    }
    return cache.get(path);
  }
  function composites(entries) {
    return Object.fromEntries(Object.entries(entries).map(([key, item]) =>
      [key, composeTile(read(item.path), rgb, kernels).rgb]));
  }
  const emptyRefs = {...board.empty_cells};
  if (emptyRefs.available_empty.sprite === "ui_ylgz_null" && emptyRefs.unavailable.sprite === "ui_ylgz_hui") {
    [emptyRefs.available_empty, emptyRefs.unavailable] = [emptyRefs.unavailable, emptyRefs.available_empty];
  }
  const empty = composites(emptyRefs);
  const backgrounds = composites(board.equipment_backgrounds);
  const markerSprites = Object.fromEntries(["element", "type"].map((kind) => [
    kind, Object.fromEntries(Object.entries(board.markers[kind]).map(([label, item]) => [label, read(item.path)])),
  ]));
  const markerTemplates = (sources, sizes, alpha, minimumHeight = 0) =>
    sources.flatMap(([label, sprite]) => sizes.flatMap((width) => {
      const height = Math.max(minimumHeight, roundEven(width * sprite.height / sprite.width));
      return markerTemplate(kernels, sprite, width, height, label, alpha, label === null);
    }));
  const normalizedMarkers = {
    element: markerTemplates(Object.entries(markerSprites.element), [15, 16, 17, 18, 19], 220),
    type: markerTemplates(Object.entries(markerSprites.type), [14, 15, 16, 17], 220),
  };
  const resonanceBadge = read(board.markers.resonance.background.path);
  const outsideMarkers = {
    sprites: markerSprites.element,
    badge: resonanceBadge,
    templates: [
      ...markerTemplates(Object.entries(markerSprites.element), [11, 12, 13, 14], 230, 4),
      ...markerTemplates([[null, resonanceBadge]], [13, 14, 15], 230, 4),
    ],
    details: Object.fromEntries(Object.entries(markerSprites.element).map(([label, sprite]) => [label, circleDetail(kernels, sprite)])),
  };
  const glyphSet = (kind) => Object.fromEntries(Object.entries(board.markers[kind].digits)
    .map(([digit, item]) => [digit, glyph(read(item.path))]));
  const values = [...new Set(document.equipment.flatMap((family) => family.grades.map((grade) => grade.resonance)))];
  const resonance = combineDigits(values, glyphSet("resonance"));
  const awakening = combineDigits([1, 2, 3, 4, 5], glyphSet("awakening"));
  const flames = Object.fromEntries(Object.entries(board.markers.awakening.flames)
    .map(([label, item]) => [label, read(item.path)]));
  const center = 3 * (32 * TILE + 32);
  const palette = {
    tile: TILE, empty: Uint8Array.from(empty.available_empty, roundEven),
    grades: GRADES.map((grade) => Array.from(backgrounds[grade].subarray(center, center + 3), Math.trunc)),
    locked: Array.from(empty.unavailable.subarray(center, center + 3), roundEven),
  };
  return {empty, backgrounds, normalizedMarkers, outsideMarkers, resonance, awakening, flames, palette};
}

export function indexCatalog(document) {
  const entries = new Map();
  const shapes = new Map();
  for (const family of document.equipment) {
    const shape = family.cells.slice().sort(([ar, ac], [br, bc]) => ar - br || ac - bc);
    const code = String(shape);
    if (!shapes.has(code)) shapes.set(code, {shape, ids: []});
    for (const grade of family.grades) {
      entries.set(grade.id, {family, grade});
      shapes.get(code).ids.push(grade.id);
    }
  }
  function metadata(identifier) {
    const {family, grade} = entries.get(identifier);
    const {id, grades, ...familyDetails} = family;
    const termDetails = Object.fromEntries(grade.terms.map(({id}) => [id, document.terms[id]]));
    return {...familyDetails, ...grade, family_id: id, term_details: termDetails};
  }
  return {entries, shapes, recognitionCells: document.recognition_cells, boardRgb: document.board.background.rgb, metadata};
}
