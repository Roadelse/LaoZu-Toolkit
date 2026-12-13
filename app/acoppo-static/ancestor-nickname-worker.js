// 仅识别裁好的昵称行。模型与 WASM 都从本静态站点按需加载。
// < Last Update @ 2026-12-07 23:36:21 >
//
// CHANGELOG
//   - 2026-12-13  首选昵称裁片未通过校验时，再用次优裁片识别。
//   - 2026-12-07  直接读取从当前视频帧提取的像素。
//   - 2026-12-07  使用 PP-OCRv6 tiny，在 Worker 中解码昵称文字。
import * as ort from "./vendor/nickname-ocr/ort.wasm.min.mjs";

const WIDTH = 320;
const HEIGHT = 48;
const directory = new URL("./vendor/nickname-ocr/", import.meta.url);

async function unpack(name) {
  const response = await fetch(new URL(name, directory));
  if (!response.ok) throw new Error("无法加载昵称识别组件。");
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (bytes[0] !== 31 || bytes[1] !== 139) return bytes.buffer;
  return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}

function tensorFor(image, bounds, grayscale) {
  const [x, y, sourceWidth, sourceHeight] = bounds;
  const width = Math.min(WIDTH, Math.round(sourceWidth * HEIGHT / sourceHeight));
  const canvas = new OffscreenCanvas(width, HEIGHT);
  const context = canvas.getContext("2d", {willReadFrequently: true});
  context.imageSmoothingQuality = "high";
  context.drawImage(image, x, y, sourceWidth, sourceHeight, 0, 0, width, HEIGHT);
  const pixels = context.getImageData(0, 0, width, HEIGHT).data;
  let low = 255, high = 0;
  const grays = new Float32Array(width * HEIGHT);
  if (grayscale) {
    for (let i = 0; i < grays.length; i++) {
      const p = i * 4;
      const gray = .299 * pixels[p] + .587 * pixels[p + 1] + .114 * pixels[p + 2];
      grays[i] = gray;
      low = Math.min(low, gray);
      high = Math.max(high, gray);
    }
  }
  const plane = WIDTH * HEIGHT;
  const data = new Float32Array(3 * plane);
  for (let row = 0; row < HEIGHT; row++) {
    for (let col = 0; col < width; col++) {
      const offset = row * width + col;
      const position = row * WIDTH + col;
      if (grayscale) {
        const value = 2 * (grays[offset] - low) / Math.max(1, high - low) - 1;
        data[position] = data[plane + position] = data[2 * plane + position] = value;
      } else {
        data[position] = pixels[offset * 4 + 2] / 127.5 - 1;
        data[plane + position] = pixels[offset * 4 + 1] / 127.5 - 1;
        data[2 * plane + position] = pixels[offset * 4] / 127.5 - 1;
      }
    }
  }
  return new ort.Tensor("float32", data, [1, 3, HEIGHT, WIDTH]);
}

function decode(output, characters) {
  const [, columns, classes] = output.dims;
  if (characters.length !== classes) throw new Error("昵称识别模型与字表版本不一致。");
  const probabilities = [];
  let text = "", previous = -1;
  for (let column = 0; column < columns; column++) {
    const start = column * classes;
    let index = 0;
    for (let i = 1; i < classes; i++) {
      if (output.data[start + i] > output.data[start + index]) index = i;
    }
    if (index !== 0 && index !== previous) {
      text += characters[index];
      probabilities.push(output.data[start + index]);
    }
    previous = index;
  }
  text = text.trim().replace(/\s+/gu, " ").replace(/(?<=\p{Script=Han}) | (?=\p{Script=Han})/gu, "");
  if (!text || !probabilities.length || !/[\p{L}\p{N}]/u.test(text)) return null;
  return {text, mean: probabilities.reduce((sum, value) => sum + value, 0) / probabilities.length,
    floor: Math.min(...probabilities)};
}

// 多个裁剪范围必须给出一致结果，保留低置信度及有冲突的原图。
// < Last Update @ 2026-12-07 23:36:21 >
//
// CHANGELOG
//   - 2026-12-07  从内存中的未编码视频像素创建识别输入。
async function readNickname(session, characters, pixels) {
  const image = await createImageBitmap(pixels);
  try {
    const variants = [
      [0, 0, false], [0, 2, true], [2, 1, false], [4, 2, true], [2, 0, true],
    ];
    const candidates = new Map();
    for (const [top, bottom, grayscale] of variants) {
      const side = 2;
      const input = tensorFor(image, [side, top, image.width - 2 * side, image.height - top - bottom], grayscale);
      const result = await session.run({[session.inputNames[0]]: input});
      const output = result[session.outputNames[0]];
      const guess = decode(output, characters);
      output.dispose();
      input.dispose();
      if (!guess || guess.mean < .81 || guess.floor < .48) continue;
      const votes = candidates.get(guess.text) ?? [];
      votes.push(guess.mean);
      candidates.set(guess.text, votes);
    }
    const ranking = [...candidates].sort((a, b) => b[1].length - a[1].length);
    const [best, other] = ranking;
    if (!best) return null;
    const [text, scores] = best;
    const strongMatch = scores.length >= 3 && scores.some(value => value >= .89) &&
      (!other || scores.length - other[1].length >= 2);
    const cleanMatch = !other && scores.length === 2 && scores.every(value => value >= .92);
    return strongMatch || cleanMatch ? text : null;
  } finally {
    image.close();
  }
}

self.addEventListener("message", async ({data: items}) => {
  let session;
  try {
    const [wasm, model, characters] = await Promise.all([
      unpack("ort-wasm-simd-threaded.wasm.gz"),
      unpack("pp-ocrv6-tiny-rec.onnx.gz"),
      fetch(new URL("characters.json", directory)).then(response => response.json()),
    ]);
    ort.env.wasm.numThreads = 1;
    ort.env.wasm.wasmBinary = wasm;
    ort.env.wasm.wasmPaths = {mjs: new URL("ort-wasm-simd-threaded.mjs", directory).href};
    session = await ort.InferenceSession.create(model, {executionProviders: ["wasm"]});
    const nicknames = [];
    for (const [i, item] of items.entries()) {
      const read = async pixels => {
        const text = await readNickname(session, characters, pixels);
        return item.choices && !item.choices.includes(text) ? null : text;
      };
      const nickname = await read(item.pixels) ?? (item.alternate ? await read(item.alternate) : null);
      if (nickname) nicknames.push({index: item.index, nickname});
      self.postMessage({done: i + 1});
    }
    self.postMessage({nicknames});
  } catch (error) {
    self.postMessage({error: error.message || "无法识别昵称。"});
  } finally {
    await session?.release();
  }
});
