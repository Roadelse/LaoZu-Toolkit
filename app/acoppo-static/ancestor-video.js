// 顺序解码本地录屏，分时间窗口选取裁片并并行识别。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-13  直接复制列表区域，按亮度采样跳过静止帧。
//   - 2026-12-13  按源帧筛选窗口内裁片，兼容路径在停稳和断段后补采。
//   - 2026-12-08  优先顺序解码，默认使用四个帧识别 Worker。
//   - 2026-12-08  并行匹配独立视频帧与昵称，按顺序合并识别证据。
//   - 2026-12-07  解析录屏时识别昵称，仅将未识别的原图裁片写入结果。
//   - 2026-12-07  高分辨率录屏保留更清晰的词条像素。
//   - 2026-12-07  支持原生视频解码与 HEVC 兼容路径。
import {AncestorScan, createFrameRecognizer, FRAME_WIDTH} from "./ancestor-scan.js?v=20261214-scroll";

const SAMPLE_INTERVAL = 1 / 12.5;
const FRAME_WORKERS = 4;
const RECOGNITION_WINDOW = .10;

// 与扫描器的 640 宽坐标对齐，给两侧角标和上下边缘的裁片留出余量。
function listRect(width, height) {
  const scale = width / FRAME_WIDTH;
  const x = Math.floor(40 * scale / 2) * 2;
  const y = Math.floor((height * .47 - 22 * scale) / 2) * 2;
  const right = Math.ceil(596 * scale / 2) * 2;
  const bottom = Math.ceil((height * .853 + 5 * scale) / 2) * 2;
  return {x, y, width: right - x, height: bottom - y};
}

class ListPixels {
  constructor(width, height) {
    this.width = width;
    this.height = height;
    this.rect = listRect(width, height);
    this.image = new ImageData(this.rect.width, this.rect.height);
    this.points = new Uint8Array(Math.ceil(this.rect.width / 16) * Math.ceil(this.rect.height / 16));
    this.current = new Uint8Array(this.points.length);
    this.lastTime = -Infinity;
    this.checkMotion = true;
  }

  async stationary(frame, rect, time) {
    const options = {rect};
    const size = frame.allocationSize(options);
    if (!this.yuv || this.yuv.length < size) this.yuv = new Uint8Array(size);
    const [plane] = await frame.copyTo(this.yuv, options);
    const {width, height} = this.rect;
    let delta = 0, index = 0;
    for (let y = 0; y < height; y += 16) {
      const row = plane.offset + y * plane.stride;
      for (let x = 0; x < width; x += 16) {
        const value = this.yuv[row + x];
        delta += Math.abs(this.points[index] - value);
        this.current[index++] = value;
      }
    }
    // 与最近保留帧比较，每隔半秒强制复查停稳后逐渐恢复的笔画。
    if (time - this.lastTime < .5 && delta < this.points.length * 1.2) return true;
    this.points.set(this.current);
    this.lastTime = time;
    return false;
  }

  async read(sample, time, profile) {
    const frame = sample.toVideoFrame();
    try {
      profile.pixelFormat = frame.format;
      const visible = frame.visibleRect;
      if (sample.rotation || frame.rotation || frame.flip || !visible || !frame.format ||
          frame.format.startsWith("BG") ||
          visible.width !== this.width || visible.height !== this.height) return null;
      const rect = {...this.rect, x: visible.x + this.rect.x, y: visible.y + this.rect.y};
      // 8 位平面和半平面格式的第一平面均是逐字节的亮度值。
      if (this.checkMotion && ["I420", "I420A", "NV12", "I422", "I444"].includes(frame.format)) {
        const started = performance.now();
        try {
          const skip = await this.stationary(frame, rect, time);
          profile.motionFrames++;
          if (skip) return "skip";
        } catch {
          profile.motionFailed = true;
          this.checkMotion = false;
        } finally {
          profile.motionMs += performance.now() - started;
        }
      }
      const started = performance.now();
      const layout = await frame.copyTo(this.image.data, {rect, format: "RGBA"});
      profile.rgbaMs += performance.now() - started;
      // 部分浏览器会忽略 format，返回原始多平面数据。
      if (layout.length !== 1 || layout[0].offset || layout[0].stride !== rect.width * 4) return null;
      return "ready";
    } finally {
      frame.close();
    }
  }
}

function* timestamps(start, end) {
  let last = start;
  for (let i = 0; start + i * SAMPLE_INTERVAL < end; i++) {
    last = start + i * SAMPLE_INTERVAL;
    yield last;
  }
  const tail = end - .025;
  if (end - start > SAMPLE_INTERVAL && tail > last) yield tail;
}

function waitForVideo(video, event, signal, action) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const finish = (error) => {
      clearTimeout(timer);
      video.removeEventListener(event, ready);
      video.removeEventListener("error", failed);
      signal.removeEventListener("abort", aborted);
      if (error) reject(error);
      else resolve();
    };
    const ready = () => finish();
    const failed = () => finish(new Error("浏览器无法解码此视频。"));
    const aborted = () => finish(signal.reason);
    const timer = setTimeout(failed, 4000);
    video.addEventListener(event, ready);
    video.addEventListener("error", failed);
    signal.addEventListener("abort", aborted);
    action();
  });
}

// 顺序解码不可用时，使用浏览器自带的视频元素兼容原有编码。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-08  保留按时间跳转作为兼容路径。
//   - 2026-12-07  确认存在真实视频画面后再读取各时刻。
async function seekFrames(file, useFrame, signal) {
  const video = document.createElement("video");
  video.muted = true;
  video.preload = "auto";
  const url = URL.createObjectURL(file);
  try {
    try {
      await waitForVideo(video, "loadeddata", signal, () => { video.src = url; });
    } catch {
      signal.throwIfAborted();
      return false;
    }
    if (!video.videoWidth || !video.videoHeight || !Number.isFinite(video.duration) || video.duration <= 0) return false;
    const read = async time => {
      signal.throwIfAborted();
      if (Math.abs(video.currentTime - time) > .0001) {
        await waitForVideo(video, "seeked", signal, () => { video.currentTime = time; });
      }
      return useFrame(video.videoWidth, video.videoHeight, time, video.duration,
        (context, width, height) => context.drawImage(video, 0, 0, width, height));
    };
    let previous = 0, lastExtra = -Infinity, checkAgain = false;
    for (const time of timestamps(0, video.duration)) {
      if (checkAgain && time - previous >= .06 && time - lastExtra >= .4) {
        lastExtra = (previous + time) / 2;
        await read(lastExtra);
      }
      checkAgain = await read(time);
      previous = time;
    }
    return true;
  } finally {
    video.removeAttribute("src");
    video.load();
    URL.revokeObjectURL(url);
  }
}

// 顺序检查原始视频帧。软件 HEVC 使用独立的解码器模块实例。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-08  默认尝试 WebCodecs，对 HEVC 保留 WASM 顺序解码。
//   - 2026-12-07  对 HEVC 视频按时间抽取解码帧并释放解码资源。
async function sequentialFrames(file, useFrame, signal, useWasm = false, preferSoftware = false) {
  if (!useWasm && typeof VideoDecoder !== "function") return false;
  const {Input, BlobSource, MP4, QTFF, MATROSKA, WEBM, VideoSampleSink, registerHevcDecoder} = useWasm ?
    await import("./vendor/video/decoder.mjs?hevc-wasm") : await import("./vendor/video/decoder.mjs");
  signal.throwIfAborted();
  const input = new Input({source: new BlobSource(file), formats: [MP4, QTFF, MATROSKA, WEBM]});
  const abort = () => input.dispose();
  signal.addEventListener("abort", abort);
  try {
    const track = await input.getPrimaryVideoTrack();
    if (!track) return false;
    // H.264 逐帧读回 CPU 像素，优先请求软件解码以减少显存回读。
    if (preferSoftware && await track.getCodec() !== "avc") return false;
    if (useWasm) {
      if (await track.getCodec() !== "hevc") return false;
      await registerHevcDecoder({workerUrl: new URL("./vendor/video/decode-worker.js", import.meta.url).href, force: true});
    }
    signal.throwIfAborted();
    if (!await track.canDecode()) return false;
    const [start, end] = await Promise.all([track.getFirstTimestamp(), track.computeDuration()]);
    if (!Number.isFinite(end) || end <= start) throw new Error("无法读取录屏时长。");
    let count = 0;
    const options = preferSoftware ? {hardwareAcceleration: "prefer-software"} : {};
    const sink = new VideoSampleSink(track, options);
    for await (const sample of sink.samples(start, end)) {
      signal.throwIfAborted();
      if (!sample) continue;
      try {
        await useFrame(sample.displayWidth, sample.displayHeight, sample.timestamp - start, end - start,
          (context, width, height) => sample.draw(context, 0, 0, width, height), sample);
        count++;
      } finally {
        sample.close();
      }
    }
    return count > 0;
  } finally {
    signal.removeEventListener("abort", abort);
    input.dispose();
  }
}

// 解码失败可切换路径，帧处理失败直接报告，以免重复处理无效的输入。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-08  依次尝试 WebCodecs、HEVC WASM 和视频元素的兼容解码。
async function readVideoFrames(file, useFrame, restart, onProgress, signal) {
  let decodeError;
  let frameError;
  const handleFrame = async (...args) => {
    try {
      return await useFrame(...args);
    } catch (error) {
      frameError = error;
      throw error;
    }
  };
  const paths = [
    ["webcodecs-software", () => sequentialFrames(file, handleFrame, signal, false, true)],
    ["webcodecs", () => sequentialFrames(file, handleFrame, signal)],
    ["wasm", () => sequentialFrames(file, handleFrame, signal, true)],
    ["native", () => seekFrames(file, handleFrame, signal)],
  ];
  for (const [path, decode] of paths) {
    signal.throwIfAborted();
    if (path === "wasm") onProgress(null, "正在尝试本地兼容解码…");
    if (path === "native") onProgress(null, "正在尝试浏览器兼容解码…");
    try {
      if (await decode()) return path;
    } catch (error) {
      signal.throwIfAborted();
      if (frameError) throw frameError;
      decodeError = error;
    }
    await restart();
  }
  throw decodeError ?? new Error("这段录屏的视频编码无法解码。请试用 H.264 MP4 录屏。");
}

export function recognizeNicknameBatch(items, signal, onProgress) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const worker = new Worker(new URL("./ancestor-nickname-worker.js?v=20261213-frame-quality", import.meta.url), {type: "module"});
    const finish = (error, result) => {
      signal.removeEventListener("abort", abort);
      worker.terminate();
      if (error) reject(error);
      else resolve(result);
    };
    const abort = () => finish(signal.reason);
    signal.addEventListener("abort", abort, {once: true});
    worker.addEventListener("error", () => finish(new Error("无法加载昵称识别组件。")));
    worker.addEventListener("message", ({data}) => {
      if (data.error) finish(new Error(data.error));
      else if (data.nicknames) finish(null, data.nicknames);
      else onProgress(data.done);
    });
    try {
      worker.postMessage(items);
    } catch (error) {
      finish(error);
    }
  });
}

async function recognizeNicknames(items, signal, profile, onProgress) {
  if (profile.ocrWorkers === 1) {
    return recognizeNicknameBatch(items, signal, onProgress);
  }
  const batches = [[], []];
  items.forEach((item, index) => batches[index % 2].push(item));
  const controller = new AbortController();
  const abort = () => controller.abort(signal.reason);
  signal.throwIfAborted();
  signal.addEventListener("abort", abort, {once: true});
  const done = [0, 0];
  try {
    const results = await Promise.all(batches.map((batch, index) =>
      recognizeNicknameBatch(batch, controller.signal, count => {
        done[index] = count;
        onProgress(done[0] + done[1]);
      })));
    return results.flat();
  } catch {
    controller.abort();
    profile.ocrWorkers = 1;
    signal.throwIfAborted();
    return recognizeNicknameBatch(items, signal, onProgress);
  } finally {
    signal.removeEventListener("abort", abort);
  }
}

// 每个 Worker 同时只接收一帧。异常时保留原裁片，由主线程补做这一帧。
// < Last Update @ 2026-12-08 21:52:33 >
//
// CHANGELOG
//   - 2026-12-08  支持取消并在 Worker 不可用时连续回退。
function startFrameWorker(templates) {
  let worker;
  let task;
  const close = (error = new Error("后台机缘识别已停止。")) => {
    worker?.terminate();
    worker = null;
    task?.reject(error);
    task = null;
  };
  try {
    worker = new Worker(new URL("./ancestor-frame-worker.js?v=20261213-frame-quality", import.meta.url),
      {type: "module"});
    worker.postMessage({templates});
  } catch {
    close();
    return null;
  }
  worker.addEventListener("error", event => {
    event.preventDefault();
    close(new Error("无法启动后台机缘识别。"));
  });
  worker.addEventListener("messageerror", () => close(new Error("无法读取后台机缘识别结果。")));
  worker.addEventListener("message", ({data}) => {
    if (data.error) close(new Error(data.error));
    else {
      task?.resolve(data);
      task = null;
    }
  });
  return {
    close,
    run(input) {
      if (!worker) return Promise.reject(new Error("后台机缘识别不可用。"));
      return new Promise((resolve, reject) => {
        task = {resolve, reject};
        try {
          worker.postMessage({input});
        } catch (error) {
          close(error);
        }
      });
    },
  };
}

export async function scanAncestorVideo(file, templates, onProgress, signal, threads = FRAME_WORKERS) {
  signal.throwIfAborted();
  if (!Number.isInteger(threads) || threads < 1 || threads > 8) throw new RangeError("解析线程数应为 1 到 8。");
  const started = performance.now();
  let scanner = new AncestorScan();
  const frameCounters = {frames: 0, copiedFrames: 0, skippedFrames: 0, matchedFrames: 0,
    pixelFormat: null, motionFrames: 0, motionFailed: false, motionMs: 0, rgbaMs: 0,
    workerFrames: 0, drawMs: 0, badgeMs: 0, termMs: 0};
  const profile = {...frameCounters, restarts: 0, retryMs: 0, ocrMs: 0, ocrWorkers: 0};
  const workerCount = typeof OffscreenCanvas === "function" ? threads : 0;
  const workers = Array.from({length: workerCount}, () => startFrameWorker(templates)).filter(Boolean);
  const maxInFlight = Math.max(1, workers.length);
  const closeWorkers = () => workers.forEach(worker => worker.close());
  signal.addEventListener("abort", closeWorkers, {once: true});
  const pending = [];
  let nextWorker = 0;
  let recognizeInline;
  const mergeNext = async () => {
    const {frame, result} = pending.shift();
    const fromWorker = await result;
    signal.throwIfAborted();
    if (fromWorker) profile.workerFrames++;
    const matched = fromWorker ?? (recognizeInline ??= createFrameRecognizer(templates))(frame.input);
    scanner.merge(frame, matched.observations);
    profile.badgeMs += matched.badgeMs;
    profile.termMs += matched.termMs;
  };

  const canvas = document.createElement("canvas");
  canvas.width = FRAME_WIDTH;
  const context = canvas.getContext("2d", {willReadFrequently: true});
  const wordCanvas = document.createElement("canvas");
  const wordContext = wordCanvas.getContext("2d", {willReadFrequently: true});
  let lastYield = performance.now();
  let frameCallbackMs = 0;
  let windowStart = null;
  const submit = async frame => {
    if (!frame) return;
    profile.matchedFrames++;
    const worker = workers[nextWorker];
    nextWorker = (nextWorker + 1) % maxInFlight;
    const result = worker?.run(frame.input).catch(() => null);
    pending.push({frame, result});
    if (pending.length >= maxInFlight) await mergeNext();
  };
  let region;
  let directCopy = true;
  const useFrame = async (sourceWidth, sourceHeight, time, duration, draw, sample) => {
    let state;
    const drawStart = performance.now();
    profile.frames++;
    const height = Math.round(sourceHeight * FRAME_WIDTH / sourceWidth);
    if (height < FRAME_WIDTH || height > FRAME_WIDTH * 4) throw new Error("请选择竖屏的继承列表录屏。");
    if (canvas.height !== height) canvas.height = height;
    if (sourceWidth > FRAME_WIDTH) {
      const wordWidth = Math.min(sourceWidth, 2 * FRAME_WIDTH);
      const wordHeight = Math.round(sourceHeight * wordWidth / sourceWidth);
      if (wordCanvas.width !== wordWidth) wordCanvas.width = wordWidth;
      if (wordCanvas.height !== wordHeight) wordCanvas.height = wordHeight;
      if (directCopy && sample && wordWidth === sourceWidth && typeof sample.toVideoFrame === "function") {
        if (region?.width !== wordWidth || region.height !== wordHeight) {
          region = new ListPixels(wordWidth, wordHeight);
        }
        try {
          state = await region.read(sample, time, profile);
        } catch {
          // 当前解码器不支持区域复制时，本帧也走原绘制路径。
          state = null;
        }
        signal.throwIfAborted();
        if (!state) directCopy = false;
      }
      if (state === "ready") {
        const {x, y, width, height: rows} = region.rect;
        wordContext.putImageData(region.image, x, y);
        context.drawImage(wordCanvas, x, y, width, rows, x * FRAME_WIDTH / wordWidth,
          y * height / wordHeight, width * FRAME_WIDTH / wordWidth, rows * height / wordHeight);
        profile.copiedFrames++;
      } else if (state === "skip") {
        profile.skippedFrames++;
      } else {
        draw(wordContext, wordWidth, wordHeight);
        context.drawImage(wordCanvas, 0, 0, FRAME_WIDTH, height);
      }
    } else {
      draw(context, FRAME_WIDTH, height);
    }
    profile.drawMs += performance.now() - drawStart;
    if (windowStart === null || time - windowStart >= RECOGNITION_WINDOW) {
      await submit(scanner.flush());
      windowStart = time;
    }
    const checkAgain = state !== "skip" &&
      scanner.prepare(context, time, sourceWidth > FRAME_WIDTH ? wordContext : context);
    if (performance.now() - lastYield >= 80) {
      onProgress(.8 * Math.min(1, Math.max(0, time / duration)));
      await new Promise(resolve => setTimeout(resolve, 0));
      lastYield = performance.now();
    }
    frameCallbackMs += performance.now() - drawStart;
    return checkAgain;
  };
  try {
    let decodeStarted = performance.now();
    profile.decodePath = await readVideoFrames(file, useFrame, async () => {
      if (!profile.frames) return;
      // 等此前交给 Worker 的裁片处理完，再用新解码路径从头开始追踪。
      await Promise.all(pending.map(({result}) => result));
      signal.throwIfAborted();
      pending.length = 0;
      scanner = new AncestorScan();
      windowStart = null;
      region = null;
      directCopy = true;
      Object.assign(profile, frameCounters);
      profile.restarts++;
      profile.retryMs += performance.now() - decodeStarted;
      decodeStarted = performance.now();
      frameCallbackMs = 0;
    }, onProgress, signal);
    profile.preferSoftware = profile.decodePath === "webcodecs-software";
    if (profile.preferSoftware) profile.decodePath = "webcodecs";
    profile.decodeWaitMs = performance.now() - decodeStarted - frameCallbackMs;
    await submit(scanner.flush());
    while (pending.length) await mergeNext();
    for (let pass = 0; pass < 2; pass++) {
      for (const frame of scanner.retries()) await submit(frame);
      while (pending.length) await mergeNext();
    }
  } finally {
    signal.removeEventListener("abort", closeWorkers);
    closeWorkers();
  }
  profile.framesMs = performance.now() - started;
  const {ancestors: cards, gaps, gapTimes, reviews} = scanner.result();
  const items = cards.flatMap(({nicknamePixels, alternateNickname}, index) =>
    nicknamePixels ? [{index, pixels: nicknamePixels, alternate: alternateNickname}] : []);
  const terms = new Map(templates.words.flat().map(({id, name}) => [id, name]));
  for (const [index, {values, pixels, alternate}] of reviews.entries()) {
    items.push({index: cards.length + index, pixels, alternate, choices: values.map(value => terms.get(value))});
  }
  let names = [];
  let nicknameError = false;
  if (items.length) {
    const ocrStarted = performance.now();
    onProgress(.8, "正在加载昵称识别组件…");
    try {
      profile.ocrWorkers = threads > 1 && items.length >= 16 && navigator.hardwareConcurrency >= 4 ? 2 : 1;
      names = await recognizeNicknames(items, signal, profile, done => {
        onProgress(.8 + .2 * done / items.length, "正在复核词条与识别前辈昵称 · " + done + " / " + items.length);
      });
    } catch {
      signal.throwIfAborted();
      nicknameError = true;
    }
    profile.ocrMs = performance.now() - ocrStarted;
  }
  signal.throwIfAborted();

  const byIndex = new Map(names.map(({index, nickname}) => [index, nickname]));
  for (const [index, review] of reviews.entries()) {
    const text = byIndex.get(cards.length + index);
    if (!text) continue;
    const value = review.values.find(candidate => terms.get(candidate) === text);
    if (value !== undefined) cards[review.index].slots[review.slot] = value;
  }
  const preview = document.createElement("canvas");
  const ancestors = cards.map(({nicknamePixels, alternateNickname: _, ...card}, index) => {
    const nickname = byIndex.get(index) ?? null;
    if (nickname || !nicknamePixels) return {...card, nickname};
    preview.width = nicknamePixels.width;
    preview.height = nicknamePixels.height;
    preview.getContext("2d").putImageData(nicknamePixels, 0, 0);
    return {...card, nickname, nicknameImage: preview.toDataURL("image/webp", .95)};
  });
  // 匹配累加各 Worker 的用时，取帧和 OCR 使用实际经过的时间。
  const detail = {...profile, ...scanner.profile, termReviews: reviews.length, workers: workers.length};
  performance.measure("acoppo:ancestor-video", {start: started, detail});
  return {ancestors, gaps, gapTimes, nicknameError, profile: detail};
}
