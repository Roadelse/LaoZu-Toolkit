// 从已裁好的局部像素读取一帧的属性角标和机缘词条。
// < Last Update @ 2026-12-08 21:52:33 >
//
// CHANGELOG
//   - 2026-12-08  在独立 Worker 内复用匹配模板与字形画布。
import {createFrameRecognizer} from "./ancestor-scan.js?v=20261208-parallel-scan";

let recognize;
self.addEventListener("message", ({data}) => {
  try {
    if (data.templates) {
      const context = new OffscreenCanvas(1, 1).getContext("2d");
      if (!context || !("filter" in context)) throw new Error("无法在后台处理机缘字形。");
      recognize = createFrameRecognizer(data.templates, (width, height) => new OffscreenCanvas(width, height));
    } else {
      self.postMessage(recognize(data.input));
    }
  } catch (error) {
    self.postMessage({error: error.message});
  }
});
