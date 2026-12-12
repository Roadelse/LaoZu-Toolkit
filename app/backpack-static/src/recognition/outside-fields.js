// 在上方候选格形内组合角标、品阶与原画证据。2026-12-02
import {GRADES} from "./resources.js";

export function shapeFields(shape, observed, grades, catalog) {
  const quality = {};
  for (const label of GRADES) {
    const scores = Array.from(grades.values(), (row) => row[label]).sort((a, b) => b - a);
    const count = Math.ceil(scores.length / 2);
    const strong = scores.slice(0, count).reduce((sum, value) => sum + value, 0);
    const all = scores.reduce((sum, value) => sum + value, 0);
    quality[label] = 0.7 * strong / count + 0.3 * all / scores.length;
  }
  const element = observed.element.value;
  const resonance = observed.resonance.value;
  const type = observed.type?.value;
  const candidates = new Map();
  const structural = [];
  const identifiers = catalog.shapes.get(String(shape))?.ids ?? [];
  const strongest = Math.max(...Object.values(quality));
  for (const id of identifiers) {
    const {family, grade} = catalog.entries.get(id);
    const support = quality[GRADES[grade.grade - 1]];
    const conflicts = [];
    if (support < Math.max(0.12, strongest - 0.23)) conflicts.push("quality");
    if (element != null && element !== family.element) conflicts.push("element");
    if (type != null && !family.types.includes(type)) conflicts.push("type");
    if (resonance != null && resonance !== grade.resonance) conflicts.push("resonance");
    if (!conflicts.length) structural.push(id);
    candidates.set(id, {equipment_id: id, quality_support: support, conflicts,
      art_rmse: null, art_status: grade.images.main.status});
  }
  return {shape, observed, quality, structural, candidates};
}
