// 顺序解码本地录屏并按时间采样，解码期间并行识别已采集的帧。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-08  优先顺序解码，默认使用四个帧识别 Worker。
//   - 2026-12-08  并行匹配独立视频帧与昵称，按顺序合并识别证据。
//   - 2026-12-07  解析录屏时识别昵称，仅将未识别的原图裁片写入结果。
//   - 2026-12-07  高分辨率录屏保留更清晰的词条像素。
//   - 2026-12-07  支持原生视频解码与 HEVC 兼容路径。
import {AncestorScan, createFrameRecognizer, FRAME_WIDTH} from "./ancestor-scan.js?v=20261208-parallel-scan";

const SAMPLE_INTERVAL = 1 / 12.5;
const FRAME_WORKERS = 4;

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
    for (const time of timestamps(0, video.duration)) {
      signal.throwIfAborted();
      if (Math.abs(video.currentTime - time) > .0001) {
        await waitForVideo(video, "seeked", signal, () => { video.currentTime = time; });
      }
      await useFrame(video.videoWidth, video.videoHeight, time, video.duration,
        (context, width, height) => context.drawImage(video, 0, 0, width, height));
    }
    return true;
  } finally {
    video.removeAttribute("src");
    video.load();
    URL.revokeObjectURL(url);
  }
}

// 复用单个解码器按递增时间抽取视频帧。软件 HEVC 使用独立的解码器模块实例。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-08  默认尝试 WebCodecs，对 HEVC 保留 WASM 顺序解码。
//   - 2026-12-07  对 HEVC 视频按时间抽取解码帧并释放解码资源。
async function sequentialFrames(file, useFrame, signal, useWasm = false) {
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
    if (useWasm) {
      if (await track.getCodec() !== "hevc") return false;
      await registerHevcDecoder({workerUrl: new URL("./vendor/video/decode-worker.js", import.meta.url).href, force: true});
    }
    signal.throwIfAborted();
    if (!await track.canDecode()) return false;
    const [start, end] = await Promise.all([track.getFirstTimestamp(), track.computeDuration()]);
    if (!Number.isFinite(end) || end <= start) throw new Error("无法读取录屏时长。");
    let count = 0;
    for await (const sample of new VideoSampleSink(track).samplesAtTimestamps(timestamps(start, end))) {
      signal.throwIfAborted();
      if (!sample) continue;
      try {
        await useFrame(sample.displayWidth, sample.displayHeight, sample.timestamp - start, end - start,
          (context, width, height) => sample.draw(context, 0, 0, width, height));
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
      await useFrame(...args);
    } catch (error) {
      frameError = error;
      throw error;
    }
  };
  const paths = [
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

function recognizeNicknameBatch(items, signal, onProgress) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const worker = new Worker(new URL("./ancestor-nickname-worker.js", import.meta.url), {type: "module"});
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

async function recognizeNicknames(items, signal, onProgress) {
  if (items.length < 16 || navigator.hardwareConcurrency < 4) {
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
    worker = new Worker(new URL("./ancestor-frame-worker.js?v=20261208-parallel-scan", import.meta.url),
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

export async function scanAncestorVideo(file, templates, onProgress, signal) {
  signal.throwIfAborted();
  const started = performance.now();
  let scanner = new AncestorScan();
  const frameCounters = {frames: 0, matchedFrames: 0, workerFrames: 0, drawMs: 0, badgeMs: 0, termMs: 0};
  const profile = {...frameCounters, restarts: 0, ocrMs: 0};
  const workerCount = typeof OffscreenCanvas === "function" ? FRAME_WORKERS : 0;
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
  const useFrame = async (sourceWidth, sourceHeight, time, duration, draw) => {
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
      draw(wordContext, wordWidth, wordHeight);
      context.drawImage(wordCanvas, 0, 0, FRAME_WIDTH, height);
    } else {
      draw(context, FRAME_WIDTH, height);
    }
    profile.drawMs += performance.now() - drawStart;
    const frame = scanner.prepare(context, time, sourceWidth > FRAME_WIDTH ? wordContext : context);
    if (frame) {
      profile.matchedFrames++;
      const worker = workers[nextWorker];
      nextWorker = (nextWorker + 1) % maxInFlight;
      const result = worker?.run(frame.input).catch(() => null);
      pending.push({frame, result});
      if (pending.length >= maxInFlight) await mergeNext();
    }
    if (performance.now() - lastYield >= 80) {
      onProgress(.8 * Math.min(1, Math.max(0, time / duration)));
      await new Promise(resolve => setTimeout(resolve, 0));
      lastYield = performance.now();
    }
    frameCallbackMs += performance.now() - drawStart;
  };
  try {
    const decodeStarted = performance.now();
    profile.decodePath = await readVideoFrames(file, useFrame, async () => {
      if (!profile.frames) return;
      // 等此前交给 Worker 的裁片处理完，再用新解码路径从头开始追踪。
      await Promise.all(pending.map(({result}) => result));
      signal.throwIfAborted();
      pending.length = 0;
      scanner = new AncestorScan();
      Object.assign(profile, frameCounters);
      profile.restarts++;
    }, onProgress, signal);
    profile.decodeWaitMs = performance.now() - decodeStarted - frameCallbackMs;
    while (pending.length) await mergeNext();
  } finally {
    signal.removeEventListener("abort", closeWorkers);
    closeWorkers();
  }
  profile.framesMs = performance.now() - started;
  const scanned = scanner.result();
  const items = scanned.ancestors.flatMap(({nicknamePixels}, index) =>
    nicknamePixels ? [{index, pixels: nicknamePixels}] : []);
  let names = [];
  let nicknameError = false;
  if (items.length) {
    const ocrStarted = performance.now();
    onProgress(.8, "正在加载昵称识别组件…");
    try {
      names = await recognizeNicknames(items, signal, done => {
        onProgress(.8 + .2 * done / items.length, "正在识别前辈昵称 · " + done + " / " + items.length);
      });
    } catch {
      signal.throwIfAborted();
      nicknameError = true;
    }
    profile.ocrMs = performance.now() - ocrStarted;
  }
  signal.throwIfAborted();

  const byIndex = new Map(names.map(({index, nickname}) => [index, nickname]));
  const preview = document.createElement("canvas");
  const ancestors = scanned.ancestors.map(({nicknamePixels, ...card}, index) => {
    const nickname = byIndex.get(index) ?? null;
    if (nickname || !nicknamePixels) return {...card, nickname};
    preview.width = nicknamePixels.width;
    preview.height = nicknamePixels.height;
    preview.getContext("2d").putImageData(nicknamePixels, 0, 0);
    return {...card, nickname, nicknameImage: preview.toDataURL("image/webp", .95)};
  });
  // 匹配累加各 Worker 的用时，取帧和 OCR 使用实际经过的时间。
  performance.measure("acoppo:ancestor-video", {start: started,
    detail: {...profile, ...scanner.profile, workers: workers.length}});
  return {...scanned, ancestors, nicknameError};
}
