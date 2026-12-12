// 用 APK 单格主图比较截图的共同位移和主体残差。2026-12-02
import {TILE} from "./cells.js";

export function artWeight(alpha, first, last, cutoff) {
  const weight = new Float32Array(TILE * TILE);
  for (let y = 5; y < TILE - 5; y++) {
    for (let x = 5; x < TILE - 5; x++) {
      if ((first && y < 39 && x < 22) || (last && x >= 43)) continue;
      const i = y * TILE + x;
      weight[i] = Math.max(0, alpha[i] - cutoff);
    }
  }
  return weight;
}

function inset(source, channels, trim) {
  const size = TILE - trim * 2;
  const result = new Float32Array(size * size * channels);
  for (let y = 0; y < size; y++) {
    const start = ((y + trim) * TILE + trim) * channels;
    result.set(source.subarray(start, start + size * channels), y * size * channels);
  }
  return result;
}

export function artResidual(tile, reference, weight, kernels) {
  const mask = inset(weight, 1, 5);
  for (let i = 0; i < mask.length; i++) mask[i] = Math.sqrt(mask[i]);
  const response = kernels.artDistances(inset(tile, 3, 3), inset(reference, 3, 5), mask, TILE - 6, TILE - 10);
  const shifted = [];
  for (let y = 0; y < 5; y += 2) {
    for (let x = 0; x < 5; x += 2) shifted.push(Math.fround(response[y * 5 + x] / 3));
  }
  return shifted;
}

export function weightMass(weight) {
  return Math.fround(weight.reduce((sum, value) => sum + value, 0));
}

export function sameRedFields(catalog, a, b) {
  const first = catalog.entries.get(a);
  const second = catalog.entries.get(b);
  return first.family.kind === "red" && second.family.kind === "red" &&
    first.family.element === second.family.element && first.grade.grade === second.grade.grade &&
    first.grade.resonance === second.grade.resonance && first.family.types.some((type) => second.family.types.includes(type)) &&
    String(first.family.cells) === String(second.family.cells);
}

/**
 * 用构建时为同字段红装选定的同一格裁决 ID。
 * < Last Update @ 2026-12-05 02:26:22 >
 *
 * CHANGELOG
 *   - 2026-12-05 在原画入口核对所有候选均为同字段红装。
 *   - 2026-12-03 只读同字段红装的判别格。
 */
export function singleCellIdentity(tiles, identifiers, catalog, getArt, kernels) {
  const first = catalog.entries.get(identifiers[0]);
  if (new Set(identifiers).size < 2 ||
      identifiers.slice(1).some((id) => !sameRedFields(catalog, identifiers[0], id)) ||
      !first.family.types.some((type) => identifiers.every((id) => catalog.entries.get(id).family.types.includes(type)))) {
    return null;
  }
  const templates = identifiers.map(getArt);
  const [key] = templates[0].keys();
  if (key === undefined || !tiles.has(key) || templates.some((sprite) => !sprite.has(key))) return null;
  const keys = [...tiles.keys()];
  const scores = {};
  let identifier = identifiers[0];
  for (let i = 0; i < identifiers.length; i++) {
    const {alpha, rgb} = templates[i].get(key);
    const weight = artWeight(alpha, key === keys[0], key === keys.at(-1), 0.25);
    const mass = weightMass(weight);
    if (mass < 6) return null;
    const residual = artResidual(tiles.get(key), rgb, weight, kernels);
    const current = identifiers[i];
    scores[current] = Math.sqrt(Math.max(0, Math.min(...residual)) / mass);
    if (scores[current] < scores[identifier]) identifier = current;
  }
  return {identifier, used: [key], scores};
}
