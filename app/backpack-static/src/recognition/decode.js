// 在 Worker 中读取原图像素。先校验文件头，避免展开过大的图像。2026-12-02

const invalid = "无法读取截图，请选择 JPEG 或 PNG 原图。";
const unsupported = "请选择默认方向的 JPEG 或 PNG 截图，像素总数需在 2400 万以内。";

function orientation(bytes, start, end) {
  if (end - start < 8) return 1;
  const tiff = new DataView(bytes.buffer, bytes.byteOffset + start, end - start);
  const order = tiff.getUint16(0);
  if (order !== 0x4949 && order !== 0x4d4d) return 1;
  const little = order === 0x4949;
  if (tiff.getUint16(2, little) !== 42) return 1;
  const directory = tiff.getUint32(4, little);
  if (directory + 2 > tiff.byteLength) return 1;
  const count = tiff.getUint16(directory, little);
  for (let i = 0, offset = directory + 2; i < count && offset + 12 <= tiff.byteLength; i++, offset += 12) {
    if (tiff.getUint16(offset, little) === 274 && tiff.getUint16(offset + 2, little) === 3 &&
        tiff.getUint32(offset + 4, little) === 1) return tiff.getUint16(offset + 8, little);
  }
  return 1;
}

function jpegMetadata(bytes, view) {
  let width;
  let height;
  let rotation = 1;
  const frames = new Set([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf]);
  for (let offset = 2; offset + 4 <= bytes.length;) {
    if (bytes[offset++] !== 0xff) throw new Error(invalid);
    while (bytes[offset] === 0xff) offset++;
    const marker = bytes[offset++];
    if (marker === 0xda || marker === 0xd9) break;
    if (marker === 1 || (marker >= 0xd0 && marker <= 0xd7)) continue;
    if (offset + 2 > bytes.length) throw new Error(invalid);
    const length = view.getUint16(offset);
    const end = offset + length;
    if (length < 2 || end > bytes.length) throw new Error(invalid);
    const start = offset + 2;
    if (frames.has(marker) && length >= 7) {
      height = view.getUint16(start + 1);
      width = view.getUint16(start + 3);
    }
    if (marker === 0xe1 && length >= 8 && view.getUint32(start) === 0x45786966 && view.getUint16(start + 4) === 0) {
      rotation = orientation(bytes, start + 6, end);
    }
    offset = end;
  }
  return {type: "image/jpeg", width, height, rotation};
}

function pngMetadata(bytes, view) {
  if (view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452) throw new Error(invalid);
  let rotation = 1;
  for (let offset = 8; offset + 12 <= bytes.length;) {
    const length = view.getUint32(offset);
    const type = view.getUint32(offset + 4);
    const start = offset + 8;
    const end = start + length;
    if (end + 4 > bytes.length) throw new Error(invalid);
    if (type === 0x65584966) rotation = orientation(bytes, start, end);
    if (type === 0x49454e44) break;
    offset = end + 4;
  }
  return {type: "image/png", width: view.getUint32(16), height: view.getUint32(20), rotation};
}

export function screenshotMetadata(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let metadata;
  if (bytes.length >= 4 && view.getUint16(0) === 0xffd8) metadata = jpegMetadata(bytes, view);
  else if (bytes.length >= 24 && view.getUint32(0) === 0x89504e47 && view.getUint32(4) === 0x0d0a1a0a) {
    metadata = pngMetadata(bytes, view);
  } else throw new Error(invalid);
  const {width, height, rotation} = metadata;
  if (!width || !height) throw new Error(invalid);
  if ((rotation !== 0 && rotation !== 1) || width * height > 24_000_000) throw new Error(unsupported);
  return metadata;
}

export async function decodeScreenshot(bytes) {
  const raw = bytes instanceof ImageData;
  const {type, width, height} = raw ? bytes : screenshotMetadata(bytes);
  if (width * height > 24_000_000) throw new Error(unsupported);
  let bitmap;
  try {
    const canvas = new OffscreenCanvas(width, height);
    const context = canvas.getContext("2d", {willReadFrequently: true});
    let rgba;
    if (raw) {
      // 先生成可重复裁绘的位图，避免 WebView 在逐格 drawImage 时反复转换整帧。
      rgba = bytes.data;
      context.putImageData(bytes, 0, 0);
      bitmap = canvas.transferToImageBitmap();
    } else {
      bitmap = await createImageBitmap(new Blob([bytes], {type}), {
        imageOrientation: "none", colorSpaceConversion: "none", premultiplyAlpha: "none",
      });
      if (bitmap.width !== width || bitmap.height !== height) throw new Error(invalid);
      context.drawImage(bitmap, 0, 0);
      rgba = context.getImageData(0, 0, width, height).data;
    }
    const rgb = new Uint8Array(width * height * 3);
    for (let i = 0, j = 0; i < rgba.length; i += 4, j += 3) {
      rgb[j] = rgba[i];
      rgb[j + 1] = rgba[i + 1];
      rgb[j + 2] = rgba[i + 2];
    }
    return {bitmap, rgb, width, height};
  } catch {
    bitmap?.close();
    throw new Error(invalid);
  }
}
