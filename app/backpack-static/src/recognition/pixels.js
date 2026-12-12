// 棋盘底板色距离。输入为按行排列的 RGB 像素。2026-12-02

export function backgroundMask(pixels, width, height, red, green, blue, threshold) {
  const mask = new Uint8Array(width * height);
  const maxDistance = threshold * threshold;
  for (let i = 0, offset = 0; i < mask.length; i++, offset += 3) {
    const dr = pixels[offset] - red;
    const dg = pixels[offset + 1] - green;
    const db = pixels[offset + 2] - blue;
    mask[i] = db * db + dg * dg + dr * dr <= maxDistance;
  }
  return mask;
}

export function roundEven(value) {
  const lower = Math.floor(value);
  return value - lower === 0.5 ? lower + lower % 2 : Math.round(value);
}

export function median(values) {
  values.sort((a, b) => a - b);
  const middle = Math.floor(values.length / 2);
  return values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2;
}

export function pixelBox(bounds) {
  return bounds.map((coordinate) => Math.ceil(coordinate - 0.5));
}

export function cropRgb(image, width, [left, top, right, bottom], channel = null) {
  const w = right - left;
  const h = bottom - top;
  const output = new Uint8Array(w * h * (channel === null ? 3 : 1));
  for (let y = 0; y < h; y++) {
    const start = 3 * ((top + y) * width + left);
    if (channel === null) {
      output.set(image.subarray(start, start + w * 3), y * w * 3);
    } else {
      for (let x = 0; x < w; x++) output[y * w + x] = image[start + 3 * x + channel];
    }
  }
  return output;
}

/**
 * 提高属性角标的色度权重，保留字形和明暗信息。
 * < Last Update @ 2026-12-03 01:03:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 与原生组件共用属性角标颜色权重。
 */
export function elementColorPixels(rgb) {
  const result = new Float32Array(rgb.length);
  const gain = Math.fround(1.10);
  const offset = Math.fround(0.30);
  for (let i = 0; i < rgb.length; i += 3) {
    const mean = Math.fround((rgb[i] + rgb[i + 1] + rgb[i + 2]) / 3);
    const brightness = Math.fround(offset * mean);
    for (let c = 0; c < 3; c++) result[i + c] = Math.fround(gain * rgb[i + c]) - brightness;
  }
  return result;
}
