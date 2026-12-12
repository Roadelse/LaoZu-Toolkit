// 共享像素 WASM 的线性内存，按操作拷贝连续的裁片。2026-12-02

const CV_8UC1 = 0;
const CV_8UC3 = 16;
const CV_32FC1 = 5;
const CV_32FC3 = 21;
const INTER_AREA = 3;
const INTER_LINEAR = 1;
const TM_SQDIFF = 0;
const TM_CCORR = 2;

export function imageKernels(module) {
  let buffer = 0;
  let capacity = 0;
  const align = (bytes) => Math.ceil(bytes / 4) * 4;

  function run(inputs, Output, count, operation) {
    const sizes = inputs.map((item) => align(item.byteLength));
    const inputSize = sizes.reduce((sum, size) => sum + size, 0);
    const needed = inputSize + count * Output.BYTES_PER_ELEMENT;
    if (needed > capacity) {
      const next = module._malloc(needed);
      if (!next) throw new Error("像素处理内存不足");
      module._free(buffer);
      buffer = next;
      capacity = needed;
    }
    let cursor = buffer;
    const pointers = inputs.map((item, index) => {
      module.HEAPU8.set(new Uint8Array(item.buffer, item.byteOffset, item.byteLength), cursor);
      const current = cursor;
      cursor += sizes[index];
      return current;
    });
    operation(pointers, cursor);
    return new Output(module.HEAPU8.buffer, cursor, count).slice();
  }

  function resize(pixels, width, height, targetWidth, targetHeight, channels, method, factor = 0) {
    if (width <= 0 || height <= 0 || targetWidth <= 0 || targetHeight <= 0) {
      throw new Error("无法缩放空白图像区域");
    }
    const floating = pixels instanceof Float32Array;
    const type = (channels - 1) * 8 + (floating ? CV_32FC1 : CV_8UC1);
    const interpolation = method === "area" ? INTER_AREA : INTER_LINEAR;
    return run([pixels], floating ? Float32Array : Uint8Array, targetWidth * targetHeight * channels, ([source], output) =>
      module._resize_pixels(source, width, height, type, output, targetWidth, targetHeight, interpolation, factor));
  }

  return {
    resize,
    rgbLab(rgb, width, height) {
      return run([rgb], Float32Array, width * height * 3, ([source], output) =>
        module._rgb_to_lab(source, width, height, output));
    },
    inflate(input, count) {
      return run([input], Uint8Array, count, ([source], output) => {
        if (!module._inflate_blob(source, input.byteLength, output, count)) throw new Error("无法解压 APK 识别素材");
      });
    },
    resizeTile(rgb, width, height, tile) {
      return resize(rgb, width, height, tile, tile, 3, "area");
    },
    correlate(image, template, width, height, templateWidth, templateHeight, channels) {
      const count = (width - templateWidth + 1) * (height - templateHeight + 1);
      const type = channels === 1 ? CV_32FC1 : CV_32FC3;
      return run([image, template], Float32Array, count, ([source, pattern], output) =>
        module._match_pixels(source, width, height, pattern, templateWidth, templateHeight,
          type, TM_CCORR, 0, 0, output));
    },
    squaredDistances(image, template, mask, width, height, templateWidth, templateHeight) {
      const count = (width - templateWidth + 1) * (height - templateHeight + 1);
      return run([image, template, mask], Float32Array, count, ([source, pattern, weight], output) =>
        module._match_pixels(source, width, height, pattern, templateWidth, templateHeight,
          CV_8UC3, TM_SQDIFF, weight, CV_8UC1, output));
    },
    artDistances(tile, reference, weight, tileSize, referenceSize) {
      const size = tileSize - referenceSize + 1;
      return run([tile, reference, weight], Float32Array, size * size, ([source, pattern, mask], output) =>
        module._match_pixels(source, tileSize, tileSize, pattern, referenceSize, referenceSize,
          CV_32FC3, TM_SQDIFF, mask, CV_32FC1, output));
    },
  };
}
