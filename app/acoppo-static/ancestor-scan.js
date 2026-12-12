// 从继承列表的卡片、角标和词条识别前辈，并按滚动位置合并多帧。
// < Last Update @ 2026-12-08 21:52:33 >
//
// CHANGELOG
//   - 2026-12-08  将单帧匹配与跨帧追踪分开，预计算角标坐标。
//   - 2026-12-07  在内存中传递原始视频帧的昵称像素。
//   - 2026-12-07  从高分辨率帧保存昵称区域。
//   - 2026-12-07  从较高分辨率的帧读取词条细笔画。
//   - 2026-12-07  识别两栏前辈和四个词条槽，按画面重叠追踪卡片。
export const FRAME_WIDTH = 640;
const elements = [..."金木水火土雷邪体"];
const slotX = [[166, 258], [455, 546]];
const portraitX = [50, 338];
const slotColors = [[82, 126, 148], [157, 97, 127], [153, 114, 85], [106, 99, 89]];
const WORD_WIDTH = 112;
const WORD_HEIGHT = 24;
const BADGE_RADIUS = 21;
const BADGE_SIDE = BADGE_RADIUS * 2;
const badgeOffsets = [-5, -3, -1, 0, 1, 3, 5].flatMap(dy =>
  [-4, -2, 0, 2, 4].map(dx => (BADGE_RADIUS + dy) * BADGE_SIDE + BADGE_RADIUS + dx));

const canvas = (width, height) => Object.assign(document.createElement("canvas"), {width, height});
const pixels = (context, x, y, w, h) => context.getImageData(x, y, w, h).data;
const squareDistance = (r, g, b, color) => (r - color[0]) ** 2 + (g - color[1]) ** 2 + (b - color[2]) ** 2;

// 把文字缩到等高等宽、对齐软化后的笔画，字数仍由原始字宽独立推断。
// < Last Update @ 2026-12-08 21:52:33 >
//
// CHANGELOG
//   - 2026-12-08  复用像素掩膜画布及其软件绘制上下文。
//   - 2026-12-07  同一处理用于视频字形和已知名称模板。
function wordNormalizer(makeCanvas = canvas) {
  const source = makeCanvas(1, 1);
  const maskContext = source.getContext("2d", {willReadFrequently: true});
  const scaled = makeCanvas(WORD_WIDTH, WORD_HEIGHT);
  const output = scaled.getContext("2d", {willReadFrequently: true});
  return (rgba, width, height, threshold, scale) => {
    const mask = new Uint8ClampedArray(rgba.length);
    let left = width, right = -1, top = height, bottom = -1;
    let textLeft = width, textRight = -1;
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const index = (y * width + x) * 4;
        const ink = Math.min(rgba[index], rgba[index + 1], rgba[index + 2]) - threshold;
        mask[index + 3] = Math.max(0, Math.min(255, ink * scale));
        if (ink <= 0) continue;
        left = Math.min(x, left); right = Math.max(x, right);
        top = Math.min(y, top); bottom = Math.max(y, bottom);
        if (mask[index + 3] > 64) {
          textLeft = Math.min(textLeft, x); textRight = Math.max(textRight, x);
        }
      }
    }
    if (right <= left || bottom - top < 5 || textRight < textLeft) return null;
    if (source.width !== width) source.width = width;
    if (source.height !== height) source.height = height;
    maskContext.putImageData(new ImageData(mask, width, height), 0, 0);
    output.clearRect(0, 0, WORD_WIDTH, WORD_HEIGHT);
    output.filter = "blur(1.2px)";
    output.drawImage(source, left, top, right - left + 1, bottom - top + 1, 4, 3, WORD_WIDTH - 8, WORD_HEIGHT - 6);
    output.filter = "none";
    const normalized = pixels(output, 0, 0, WORD_WIDTH, WORD_HEIGHT);
    const vector = new Float32Array(normalized.length / 4);
    let size = 0;
    for (let i = 0; i < vector.length; i++) {
      vector[i] = normalized[4 * i + 3];
      size += vector[i] ** 2;
    }
    size = Math.sqrt(size);
    for (let i = 0; i < vector.length; i++) vector[i] /= size;
    return {vector, span: textRight - textLeft + 1, height: bottom - top + 1};
  };
}

// 准备 193 个已知词条及八种属性的模板。前辈昵称随原图裁片展示。
// < Last Update @ 2026-12-07 21:52:00 >
//
// CHANGELOG
//   - 2026-12-07  词条候选使用品级和文字宽度辅助排序。
export async function prepareAncestorScan(nodes) {
  await document.fonts.load('32px "Game FZCY"');
  const normalize = wordNormalizer();
  const scratch = canvas(160, 54).getContext("2d", {willReadFrequently: true});
  const words = [[], [], []];
  for (const node of nodes) {
    scratch.clearRect(0, 0, 160, 54);
    scratch.fillStyle = "#000";
    scratch.fillRect(0, 0, 160, 54);
    scratch.fillStyle = "#fff";
    scratch.font = '32px "Game FZCY"';
    scratch.textBaseline = "middle";
    scratch.fillText(node.name, 4, 27);
    const glyph = normalize(pixels(scratch, 0, 0, 160, 54), 160, 54, 0, 1);
    if (glyph) words[node.level].push({id: node.id, length: [...node.name].length, vector: glyph.vector});
  }
  const badgeCanvas = canvas(29, 27).getContext("2d", {willReadFrequently: true});
  const badges = [];
  const images = await Promise.all(elements.map(async element => {
    const image = new Image();
    image.src = new URL("./img/badges/" + element + ".png", import.meta.url);
    await image.decode();
    return image;
  }));
  for (const [index, image] of images.entries()) {
    const variants = [];
    for (const width of [22, 23, 24, 25, 26, 27, 28, 29]) {
      const height = Math.round(width * 70 / 76);
      badgeCanvas.clearRect(0, 0, 29, 27);
      badgeCanvas.drawImage(image, 0, 0, width, height);
      const rgba = pixels(badgeCanvas, 0, 0, width, height);
      const offsets = [];
      const colors = [];
      let power = 0;
      for (let y = 2; y < height - 2; y++) {
        for (let x = 2; x < width - 2; x++) {
          const i = (y * width + x) * 4;
          if (rgba[i + 3] < 248 || ((x - width / 2) / (.42 * width)) ** 2 +
              ((y - height / 2) / (.42 * height)) ** 2 > 1) continue;
          const r = rgba[i], g = rgba[i + 1], b = rgba[i + 2];
          power += r * r + g * g + b * b;
          colors.push(r, g, b);
          offsets.push((y - Math.floor(height / 2)) * BADGE_SIDE + x - Math.floor(width / 2));
        }
      }
      variants.push({offsets: Int16Array.from(offsets), colors: Uint8Array.from(colors), power});
    }
    badges.push({element: elements[index], variants});
  }
  return {words, badges};
}

// 在列表中定位重复的两行词条。横向位置按视频有效宽度归一化。
// < Last Update @ 2026-12-07 21:52:00 >
//
// CHANGELOG
//   - 2026-12-07  以多个槽的底色和组内垂直距离定位卡片。
function findRows(frame) {
  const {data, height} = frame;
  const start = Math.round(height * .47);
  const end = Math.round(height * .853);
  const bands = [];
  for (let y = start; y < end; y++) {
    let visible = 0;
    for (const x of slotX.flat()) {
      // 标签中间可能有白字，所以从左右边缘内侧取底色。
      let sides = 0;
      for (const offset of [-34, 32]) {
        const index = (y * FRAME_WIDTH + x + offset) * 4;
        if (slotColors.some(color => squareDistance(data[index], data[index + 1], data[index + 2], color) < 25 ** 2)) sides++;
      }
      if (sides === 2) visible++;
    }
    if (visible < 3) continue;
    const last = bands.at(-1);
    if (last && y - last.last <= 3) last.last = y;
    else bands.push({first: y, last: y});
  }
  const centers = bands.filter(band => band.last - band.first >= 7 && band.last - band.first <= 29)
    .map(band => Math.round((band.first + band.last) / 2));
  const rows = [];
  for (let i = 0; i + 1 < centers.length; i++) {
    const top = centers[i], bottom = centers[i + 1];
    if (bottom - top < 28 || bottom - top > 36) continue;
    if (top - 15 >= start && bottom + 11 < end) rows.push({top, bottom});
    i++;
  }
  return rows;
}

// 读一个槽位的品级和名称。裁切不完整或候选冲突时返回未确认。
// < Last Update @ 2026-12-07 22:43:47 >
//
// CHANGELOG
//   - 2026-12-07  按输入画布的实际像素比例裁取槽位。
//   - 2026-12-07  保留灰槽，并用笔画相似度筛除不可靠候选。
function readSlot(rgba, tools, scale, width, height) {
  const votes = [0, 0, 0, 0];
  for (let row = 5; row < 13; row++) {
    for (const col of [3, 5, 8, 64, 68]) {
      const i = (Math.round(row * scale) * width + Math.round(col * scale)) * 4;
      const distances = slotColors.map(color => squareDistance(rgba[i], rgba[i+1], rgba[i+2], color));
      const minimum = Math.min(...distances);
      if (minimum < 42 ** 2) votes[distances.indexOf(minimum)]++;
    }
  }
  const grade = votes.indexOf(Math.max(...votes));
  if (votes[grade] < 10) return null;
  const glyph = tools.normalize(rgba, width, height, 166, 3.3);
  if (grade === 3) return glyph && glyph.height >= 8 * scale ? null : {value: "empty", confidence: .9};
  if (!glyph || glyph.height < 7 * scale) return null;
  const approximateLength = glyph.span / (14.5 * scale);
  let best = null, second = -Infinity;
  for (const word of tools.words[grade]) {
    if (Math.abs(word.length - approximateLength) > .75) continue;
    let similarity = 0;
    for (let i = 0; i < word.vector.length; i++) similarity += glyph.vector[i] * word.vector[i];
    const confidence = similarity - .09 * Math.abs(word.length - approximateLength);
    if (!best || confidence > best.confidence) {
      second = best?.confidence ?? second;
      best = {value: word.id, confidence};
    } else {
      second = Math.max(second, confidence);
    }
  }
  if (!best || best.confidence < .77) return null;
  const gap = best.confidence - second;
  return {value: best.value, confidence: best.confidence * (.45 + .55 * Math.min(1, gap / .045))};
}

// 比较角标的字样和颜色。像素来自前辈头像左上方。
// < Last Update @ 2026-12-08 21:52:33 >
//
// CHANGELOG
//   - 2026-12-08  复用像素平方和，用点积计算等价的颜色差。
//   - 2026-12-07  在少量偏移和尺寸中搜索属性角标。
function readElement(rgba, tools) {
  const pixelPower = new Uint32Array(rgba.length / 4);
  for (let pixel = 0, i = 0; pixel < pixelPower.length; pixel++, i += 4) {
    pixelPower[pixel] = rgba[i] ** 2 + rgba[i + 1] ** 2 + rgba[i + 2] ** 2;
  }
  const scores = tools.badges.map(badge => {
    let best = Infinity;
    for (const {offsets, colors, power} of badge.variants) {
      for (const base of badgeOffsets) {
        let dot = 0, actualPower = 0;
        for (let sample = 0, color = 0; sample < offsets.length; sample++, color += 3) {
          const pixel = base + offsets[sample];
          const i = pixel * 4;
          dot += rgba[i] * colors[color] + rgba[i + 1] * colors[color + 1] + rgba[i + 2] * colors[color + 2];
          actualPower += pixelPower[pixel];
        }
        const error = actualPower + power - 2 * dot;
        best = Math.min(best, error / Math.sqrt(power * Math.max(1, actualPower)));
      }
    }
    return {value: badge.element, error: best};
  }).sort((a, b) => a.error - b.error);
  const [best, second] = scores;
  return best.error < .33 && second.error - best.error > .012 ?
    {value: best.value, confidence: (1 - best.error) * Math.min(1, (second.error - best.error) / .07)} : null;
}

// 单帧像素匹配不读取跨帧状态，可在 Worker 中独立完成。
// < Last Update @ 2026-12-08 21:52:33 >
//
// CHANGELOG
//   - 2026-12-08  对角标和槽位分别记录匹配耗时。
export function createFrameRecognizer(templates, makeCanvas) {
  const tools = {...templates, normalize: wordNormalizer(makeCanvas)};
  return ({subjects, scale, width, height}) => {
    let badgeMs = 0, termMs = 0;
    const observations = subjects.map(subject => {
      let started = performance.now();
      const element = readElement(subject.badge, tools);
      badgeMs += performance.now() - started;
      started = performance.now();
      const slots = subject.slots.map(rgba => readSlot(rgba, tools, scale, width, height));
      termMs += performance.now() - started;
      return {element, slots};
    });
    return {observations, badgeMs, termMs};
  };
}

// 卡片内容按同一相对位置采样，比较跨帧的头像及四个槽，而非绝对屏幕坐标。
// < Last Update @ 2026-12-07 21:52:00 >
//
// CHANGELOG
//   - 2026-12-07  用两栏位移一致性追踪相邻帧的行。
function rowSignature(frame, y) {
  const vector = [];
  for (const x of portraitX) {
    for (let dy = -12; dy <= 47; dy += 4) {
      for (let dx = 8; dx <= 247; dx += 6) {
        const i = ((y + dy) * FRAME_WIDTH + x + dx) * 4;
        vector.push(frame.data[i], frame.data[i + 1], frame.data[i + 2]);
      }
    }
  }
  return vector;
}

const distance = (a, b) => a.reduce((sum, value, i) => sum + Math.abs(value - b[i]), 0) / a.length;

function alignment(current, previous) {
  const pairs = [];
  for (const row of current) {
    for (const earlier of previous) {
      const error = distance(row.signature, earlier.signature);
      if (error <= 18) pairs.push({shift: earlier.top - row.top, error});
    }
  }
  let best = null;
  for (const pair of pairs) {
    const agreeing = pairs.filter(other => Math.abs(other.shift - pair.shift) <= 4);
    const weight = agreeing.reduce((sum, match) => sum + 19 - match.error, 0);
    if (!best || weight > best.weight) {
      best = {weight, shift: agreeing.reduce((sum, match) => sum + match.shift, 0) / agreeing.length};
    }
  }
  return best?.shift ?? null;
}

// 在相邻帧的可滚动区域内寻找同一片列表图像，卡片的识别结果可独立变化。
// < Last Update @ 2026-12-07 21:58:00 >
//
// CHANGELOG
//   - 2026-12-07  使用列表像素的垂直位移维持整段的行位置。
function scrollShift(previous, current, rows, previousRows) {
  if (!previous || previous.height !== current.height) return null;
  const low = Math.round(current.height * .48);
  const high = Math.round(current.height * .84);
  const columns = [69, 78, 87, 97, 106, 148, 161, 173, 186, 239, 254, 268, 279];
  const xOffsets = [...columns, ...columns.map(x => x + 288)].map(x => x * 4 + 1);
  const shifts = new Set();
  for (const row of rows) {
    for (const earlier of previousRows) {
      const delta = earlier.top - row.top;
      for (let adjust = -4; adjust <= 4; adjust++) shifts.add(delta + adjust);
    }
  }
  const matches = [];
  for (const shift of shifts) {
    const start = Math.max(low, low + shift);
    const end = Math.min(high, high + shift);
    if (end - start < 170) continue;
    let error = 0, count = 0;
    for (let y = start; y < end; y += 4) {
      const a = y * FRAME_WIDTH * 4;
      const b = (y - shift) * FRAME_WIDTH * 4;
      for (const x of xOffsets) {
        error += Math.abs(previous.data[a + x] - current.data[b + x]);
        count++;
      }
    }
    matches.push({shift, error: error / count});
  }
  matches.sort((a, b) => a.error - b.error);
  const best = matches[0];
  if (!best) return null;
  const other = matches.find(match => Math.abs(match.shift - best.shift) > 5);
  return best.error <= 19 && (!other || other.error - best.error >= 3) ? best.shift : null;
}

function recordObservation(votes, evidence) {
  if (!evidence) return;
  const current = votes.get(evidence.value) ?? {sum: 0, best: 0};
  current.sum += evidence.confidence;
  current.best = Math.max(current.best, evidence.confidence);
  votes.set(evidence.value, current);
}

function votedValue(votes) {
  const ranking = [...votes].sort((a, b) => b[1].sum - a[1].sum);
  const [leader, runnerUp] = ranking;
  if (!leader) return null;
  if (!runnerUp || leader[1].sum >= 1.16 * runnerUp[1].sum) return leader[0];
  // 多帧票数接近时，用区分度更高的一帧复核，避免重复模糊帧淹没清晰笔画。
  ranking.sort((a, b) => b[1].best - a[1].best);
  return ranking[0][1].best >= .48 && ranking[0][1].best >= 1.15 * ranking[1][1].best ?
    ranking[0][0] : null;
}

export class AncestorScan {
  constructor() {
    this.segments = [];
    this.previous = [];
    this.previousFrame = null;
    this.offset = 0;
    this.gaps = 0;
    this.thumbnail = canvas(70, 68).getContext("2d", {willReadFrequently: true});
    this.nicknameContext = canvas(136, 38).getContext("2d", {willReadFrequently: true});
    this.profile = {alignMs: 0, cropMs: 0, mergeMs: 0};
  }

  // 用上一张有效帧的重复卡片锁定位移，再按滚动坐标累计槽位证据。
  // < Last Update @ 2026-12-08 21:52:33 >
  //
  // CHANGELOG
  //   - 2026-12-08  先完成定位，再将独立识别所需的局部像素交给 Worker。
  //   - 2026-12-07  从原视频帧取得昵称像素并与头像分开。
  //   - 2026-12-07  缺少重叠证据时保留新段并提示复核。
  prepare(context, time, wordContext = context) {
    const started = performance.now();
    const frame = context.getImageData(0, 0, FRAME_WIDTH, context.canvas.height);
    const rows = findRows(frame).map(row => ({...row, signature: rowSignature(frame, row.top)}));
    const shift = rows.length ? scrollShift(this.previousFrame, frame, rows, this.previous) ??
      alignment(rows, this.previous) : null;
    const repeated = shift === 0 && this.previous.length === rows.length &&
      rows.every((row, index) => distance(row.signature, this.previous[index].signature) < 1.9);
    this.profile.alignMs += performance.now() - started;
    if (!rows.length) return null;
    this.previousFrame = frame;
    if (repeated) return null;
    if (shift === null) {
      if (this.previous.length) this.gaps++;
      this.segments.push([]);
      this.offset = 0;
    } else {
      this.offset += shift;
    }
    this.previous = rows;
    const cropStart = performance.now();
    const scale = wordContext.canvas.width / FRAME_WIDTH;
    const width = Math.round(72 * scale), height = Math.round(18 * scale);
    const subjects = [];
    const records = [];
    const segment = this.segments.at(-1);
    for (const row of rows) {
      const position = row.top + this.offset;
      let stored = segment.find(candidate => Math.abs(candidate.position - position) <= 18);
      if (!stored) {
        stored = {position, cards: [0, 1].map(() => ({elementVotes: new Map(),
          slotVotes: [0, 1, 2, 3].map(() => new Map()), portrait: null, time}))};
        segment.push(stored);
      }
      for (const [column, card] of stored.cards.entries()) {
        const x = portraitX[column];
        const badge = pixels(context, x + 14 - BADGE_RADIUS, row.top - 12 - BADGE_RADIUS, BADGE_SIDE, BADGE_SIDE);
        const slots = [row.top, row.bottom].flatMap(y => slotX[column].map(center =>
          pixels(wordContext, Math.round((center - 36) * scale), Math.round((y - 9) * scale), width, height)));
        subjects.push({badge, slots});
        const record = {card};
        if (!card.portrait && row.top - 25 >= frame.height * .47 &&
            row.top + 60 <= frame.height * .853) {
          record.portrait = context.getImageData(x, row.top - 25, 70, 68);
          this.nicknameContext.drawImage(wordContext.canvas,
            (x + 1) * scale, (row.top + 41) * scale, 68 * scale, 19 * scale, 0, 0, 136, 38);
          record.nicknamePixels = this.nicknameContext.getImageData(0, 0, 136, 38);
        }
        records.push(record);
      }
    }
    this.profile.cropMs += performance.now() - cropStart;
    return {time, records, input: {subjects, scale, width, height}};
  }

  merge(frame, observations) {
    const started = performance.now();
    for (const [index, {element, slots}] of observations.entries()) {
      const {card, portrait, nicknamePixels} = frame.records[index];
      recordObservation(card.elementVotes, element);
      slots.forEach((slot, i) => recordObservation(card.slotVotes[i], slot));
      if (!card.portrait && element && portrait) {
        this.thumbnail.putImageData(portrait, 0, 0);
        card.portrait = this.thumbnail.canvas.toDataURL("image/webp", .65);
        card.nicknamePixels = nicknamePixels;
        card.time = frame.time;
      }
    }
    this.profile.mergeMs += performance.now() - started;
  }

  result() {
    const ancestors = this.segments.flatMap(segment => segment.sort((a, b) => a.position - b.position)
      .flatMap(row => row.cards.map(card => ({element: votedValue(card.elementVotes),
        slots: card.slotVotes.map(votedValue), portrait: card.portrait,
        nicknamePixels: card.nicknamePixels, time: card.time}))));
    return {ancestors, gaps: this.gaps};
  }
}
