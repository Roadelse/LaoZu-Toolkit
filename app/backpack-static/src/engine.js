// 页面和本地 Worker 的请求、进度及结果分发。2026-12-02

let worker;
let sequence = 0;
let sceneVersion = 0;
let activeScene;
const requests = new Map();

function stopWorker(error) {
  worker?.terminate();
  worker = undefined;
  for (const request of requests.values()) {
    request.cleanup();
    request.reject(error);
  }
  requests.clear();
}

function encodeBoard(image) {
  const canvas = document.createElement("canvas");
  canvas.width = image.width;
  canvas.height = image.height;
  try {
    canvas.getContext("2d", {alpha: false}).drawImage(image, 0, 0);
  } finally {
    image.close();
  }
  return new Promise((resolve, reject) => canvas.toBlob(
    (blob) => blob ? resolve(blob) : reject(new Error("无法生成棋盘 PNG。")), "image/png"));
}

function getWorker() {
  if (worker) return worker;
  const instance = new Worker(new URL("./worker.js", import.meta.url), {type: "module"});
  instance.onmessage = ({data: message}) => {
    const request = requests.get(message.id);
    if (!request) {
      message.image?.close();
      return;
    }
    if (message.state) {
      request.onState?.(message.state);
      return;
    }
    const finish = () => {
      requests.delete(message.id);
      request.cleanup();
    };
    request.frames = request.frames.then(async () => {
      if (!requests.has(message.id)) {
        message.image?.close();
        return;
      }
      if (message.error) throw new Error(message.error);
      const blob = message.image && await encodeBoard(message.image);
      if (!requests.has(message.id)) return;
      if (message.progress) request.onFrame?.(message.result, blob);
      else {
        finish();
        request.resolve([message.result, blob]);
      }
    }).catch((error) => {
      if (requests.has(message.id)) {
        finish();
        request.reject(error);
      }
    });
  };
  instance.onerror = () => {
    if (instance === worker) {
      stopWorker(new Error("浏览器识别引擎启动失败，请刷新或检查静态资源。"));
    }
  };
  worker = instance;
  return worker;
}

function request(type, payload, {onState, onFrame, signal, transfer = []} = {}) {
  if (signal?.aborted) return Promise.reject(signal.reason);
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const abort = () => stopWorker(signal.reason);
    const cleanup = () => signal?.removeEventListener("abort", abort);
    signal?.addEventListener("abort", abort, {once: true});
    try {
      getWorker().postMessage({id, type, ...payload}, transfer);
      requests.set(id, {resolve, reject, onState, onFrame, cleanup, frames: Promise.resolve()});
    } catch (error) {
      cleanup();
      reject(error);
    }
  });
}

// 移动端传入原分辨率 ImageData，保留主线程样本用于快速复核和取消后的会话恢复。
async function analyzeFrame(file, options, current) {
  const raw = file instanceof ImageData;
  const screenshot = raw ? file : await file.arrayBuffer();
  if (!current()) throw new DOMException("截图会话已更换。", "AbortError");
  return request("analyze", {screenshot}, {...options, transfer:raw ? [] : [screenshot]});
}

export async function analyzeScreenshot(file, onState) {
  const version = ++sceneVersion;
  activeScene = undefined;
  const replaced = new DOMException("截图已更换。", "AbortError");
  if (requests.size) stopWorker(replaced);
  const [scene] = await analyzeFrame(file, {onState}, () => version === sceneVersion);
  if (version !== sceneVersion) throw replaced;
  activeScene = {version, file, worker, engineId: scene.id};
  return {...scene, id: version};
}

export async function optimizeScreenshot(scene, options, onFrame, signal) {
  const current = activeScene;
  if (!current || current.version !== scene) throw new Error("截图会话已更换，请重新识别。");
  if (current.worker !== worker) {
    // 取消同步 WASM 搜索时会终止 Worker，下一次求解重建原截图的会话。
    const [restored] = await analyzeFrame(current.file, {signal}, () => current === activeScene);
    current.worker = worker;
    current.engineId = restored.id;
  }
  return request("solve", {scene: current.engineId, options}, {onFrame, signal});
}
