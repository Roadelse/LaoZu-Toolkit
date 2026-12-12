// 汇总装备原图占格、配置和觉醒状态。2026-12-02
import {cropRgb, pixelBox} from "./pixels.js";

export function boxPixels(bounds) {
  return pixelBox([bounds.left, bounds.top, bounds.right, bounds.bottom]);
}

export function finishItem(evidence, id, cells, image, width, catalog, readAwakening) {
  const bounds = {left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity};
  for (const cell of cells) {
    bounds.left = Math.min(bounds.left, cell.bounds.left);
    bounds.top = Math.min(bounds.top, cell.bounds.top);
    bounds.right = Math.max(bounds.right, cell.bounds.right);
    bounds.bottom = Math.max(bounds.bottom, cell.bounds.bottom);
  }
  const keys = cells.map(({row, col}) => [row, col]);
  const metadata = evidence.equipment_id == null ? null : catalog.metadata(evidence.equipment_id);
  const box = boxPixels(cells.at(-1).bounds);
  const w = box[2] - box[0];
  const h = box[3] - box[1];
  const awakening = metadata && metadata.kind !== "red"
    ? {level: 0, status: "not_applicable", flame: null, number: null, cell_size_px: [w, h]}
    : readAwakening(cropRgb(image, width, box), w, h);
  const reasons = evidence.reasons.slice();
  if (awakening.status === "unknown") reasons.push("AWAKENING_LEVEL_UNRESOLVED");
  return {...evidence, instance_id: id, metadata, status: reasons.length ? "partial" : "ok", reasons,
    cells: keys, cell_geometry: cells.map(({row, col, bounds}) => ({row, col, bounds})), bounds,
    attribute_cell: keys[0], resonance_cell: keys.at(-1),
    resonance: {observed: evidence.observed.resonance.value, catalog: metadata?.resonance ?? null}, awakening};
}
