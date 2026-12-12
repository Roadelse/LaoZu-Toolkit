// 棋盘内用首末角标、品阶、原格缝与单格原画解释全部已占用格。2026-12-05
import {singleCellIdentity} from "./art.js";
import {TILE} from "./cells.js";
import {chooseFullCover} from "./cover.js";
import {finishItem} from "./items.js";
import {readMarker} from "./markers.js";
import {readResonance} from "./numbers.js";
import {cropRgb, median, pixelBox} from "./pixels.js";
import {measureSeams} from "./seams.js";

import {GRADES} from "./resources.js";
export const MAX_COVER_VISITS = 30_000;
// 角标证据的绝对下界，不要求第一名领先第二名。
const FIELD_SCORE_FLOORS = {element: 0.83, type: 0.82, resonance: 0.60};
const key = (r, c) => r * 8 + c;
const at = (value) => [Math.floor(value / 8), value % 8];
const sum = (values) => values.reduce((total, value) => total + value, 0);

function normalized(cells) {
  const rows = cells.map(([row]) => row);
  const cols = cells.map(([, col]) => col);
  return cells.map(([row, col]) => [row - Math.min(...rows), col - Math.min(...cols)]);
}

function project(shape, row, col, tiles) {
  const cells = shape.map(([dy, dx]) => [row + dy, col + dx]);
  if (cells.some(([r, c]) => r < 1 || r > 6 || c < 1 || c > 7 || !tiles.has(key(r, c)))) return null;
  return cells;
}

function groups(tiles, catalog) {
  const candidates = [];
  for (const cell of tiles.keys()) {
    const [row, col] = at(cell);
    for (const {shape} of catalog.shapes.values()) {
      const cells = project(shape, row, col - shape[0][1], tiles);
      if (cells) candidates.push(cells);
    }
  }
  return candidates;
}

function joinEdges(keys, edges) {
  const parents = new Map(keys.map((code) => [code, code]));
  const scores = [];
  for (const [a, b, score] of edges) {
    const left = parents.get(a);
    const right = parents.get(b);
    if (left === undefined || right === undefined || left === right) continue;
    for (const [node, component] of parents) {
      if (component === right) parents.set(node, left);
    }
    scores.push(score - 0.5);
  }
  return scores.length === keys.length - 1 ? sum(scores) : null;
}

/**
 * 用实际可见的角标和品阶约束目录候选。
 * < Last Update @ 2026-12-05 02:17:51 >
 *
 * CHANGELOG
 *   - 2026-12-05 忽略未达下界的读数，缺失字段不计模板分。
 */
function variantsFor(shape, observed, relative, catalog) {
  const supported = Object.fromEntries(Object.entries(observed).map(([kind, {scores}]) =>
    [kind, Object.fromEntries(Object.entries(scores).filter(([, score]) => score >= FIELD_SCORE_FLOORS[kind]))]));
  const {element: elements, resonance: numbers, type: types = {}} = supported;
  const ids = catalog.shapes.get(String(shape))?.ids ?? [];
  const options = [];
  for (const id of ids) {
    const {family, grade} = catalog.entries.get(id);
    const element = family.element;
    const resonance = grade.resonance;
    if (!(element in elements) || !(resonance in numbers)) continue;
    const allowed = family.types.filter((name) => name in types);
    if (shape.length > 1 ? !allowed.length : family.types.length > 0) continue;
    const type = allowed.sort((a, b) => (types[b] ?? 0) - (types[a] ?? 0))[0];
    const fields = {element, resonance};
    if (type != null) fields.type = type;
    const typeScore = type == null ? 0.85 : types[type];
    const score = 2 * elements[element] + 3 * numbers[resonance] + 2 * typeScore
      + relative[GRADES[grade.grade - 1]];
    options.push({id, grade, fields, score});
  }
  return options.sort((a, b) => b.score - a.score || a.id - b.id);
}

function solve(options, occupied, maxVisits) {
  const {best, search} = chooseFullCover(options.map((option) => [option.cells, option.score, option.variants[0].id]),
    occupied, maxVisits);
  return [best.map((index) => options[index]), search];
}

function supportedCells(options) {
  const supported = new Set();
  for (const {observed, variants, keys} of options) {
    if (observed.element.value == null || observed.resonance.value == null) continue;
    const required = Object.entries(observed).filter(([, reading]) => reading.value != null);
    if (variants.some(({fields}) => required.every(([kind, reading]) => fields[kind] === reading.value))) {
      supported.add(keys.at(-1));
    }
  }
  return supported;
}

function explainsResonance({keys, variants, observed}, supported) {
  return !supported.has(keys.at(-1)) || variants[0].fields.resonance === observed.resonance.value;
}

function conflictsFor(options, supported) {
  return new Set(options.filter((choice) => !explainsResonance(choice, supported)).flatMap(({keys}) => keys));
}

function countsByCell(choices) {
  const counts = new Map();
  for (const {keys} of choices) {
    for (const cell of keys) counts.set(cell, (counts.get(cell) ?? 0) + 1);
  }
  return counts;
}

function confirm(choice, tiles, catalog, getArt, kernels) {
  const {cells, keys, shape, variants, quality, observed} = choice;
  const best = variants[0];
  const signature = JSON.stringify(best.fields);
  const compatibleIds = variants.filter((v) => v.grade.grade === best.grade.grade && JSON.stringify(v.fields) === signature)
    .map(({id}) => id);
  let identifier = best.id;
  let method = "fields_and_seams";
  let chosenCells = [];
  let losses = {};
  if (compatibleIds.length > 1) {
    const local = new Map(shape.map(([r, c], i) => [key(r, c), tiles.get(keys[i])]));
    const art = singleCellIdentity(local, compatibleIds, catalog, getArt, kernels);
    if (!art) return null;
    method = "single_cell_art";
    identifier = art.identifier;
    chosenCells = art.used.map((local) => cells[shape.findIndex(([r, c]) => key(r, c) === local)]);
    losses = art.scores;
  }
  const {score} = variants.find(({id}) => id === identifier);
  const candidates = variants.slice().sort((a, b) => Number(a.id !== identifier) - Number(b.id !== identifier))
    .slice(0, 10).map((v) => ({equipment_id: v.id, quality_support: quality[GRADES[v.grade.grade - 1]],
      field_score: v.score, conflicts: compatibleIds.includes(v.id) ? [] : ["field_rank"],
      art_rmse: losses[v.id] ?? null, art_status: v.grade.images.main.status}));
  const result = {equipment_id: identifier, status: "ok", shape, group_supported: true,
    evidence_score: score / 8, quality_scores: quality, observed, identity_method: method,
    field_matches: best.fields, art_cells: chosenCells, compatible_ids: compatibleIds, candidates,
    candidate_count: variants.length, reasons: []};
  return [cells, result];
}

export function fieldLayout(image, width, cells, catalog, resources, getArt, maxVisits) {
  if (!cells.length) return {placements: [], readings: [], search: {full_covers: 0, first_candidates: 0, last_candidates: 0}};
  const {digits, markers, kernels} = resources;
  const tiles = new Map();
  const quality = new Map();
  const readings = new Map();
  const starts = new Map();
  const ends = new Map();
  for (const {row, col, bounds, quality_scores: scores, state_badge_reading: badge} of cells) {
    const code = key(row, col);
    const box = pixelBox([bounds.left, bounds.top, bounds.right, bounds.bottom]);
    const tile = kernels.resizeTile(cropRgb(image, width, box), box[2] - box[0], box[3] - box[1], TILE);
    tiles.set(code, tile);
    quality.set(code, scores);
    const element = readMarker(tile, "element", markers);
    const resonance = badge ?? readResonance(tile, digits);
    if (Object.keys(element.scores).length) starts.set(code, element.score);
    if (Object.keys(resonance.scores).length) ends.set(code, resonance.score);
    readings.set(code, {element, resonance});
  }
  const known = groups(tiles, catalog);
  const occupied = [...tiles.keys()].map(at);
  const edges = measureSeams(image, width, cells.map(({row, col, bounds}) => [row, col, bounds]), catalog.boardRgb)
    .filter(([, , score]) => score > 0).map(([a, b, score]) => [key(...a), key(...b), score]).sort((a, b) => b[2] - a[2]);
  const scores = [...starts.values()];
  const midpoint = scores.length ? median(scores) : 0;
  const startBaseline = scores.length ? (midpoint + median(scores.filter((score) => score >= midpoint))) / 2 : 0;
  let endBaseline = ends.size ? 0.9 * median([...ends.values()]) : 0;
  const strongest = new Map([...quality].map(([cell, values]) => [cell, Math.max(...Object.values(values))]));

  function create(cells, requireSeams = true) {
    const keys = cells.map(([r, c]) => key(r, c));
    const first = keys[0], last = keys.at(-1);
    if (!starts.has(first) || !ends.has(last)) return null;
    const shape = normalized(cells);
    const linkScore = joinEdges(keys, edges);
    if (requireSeams && keys.length > 1 && linkScore == null) return null;
    const observed = {element: readings.get(first).element, resonance: readings.get(last).resonance};
    if (keys.length > 1) {
      const read = readings.get(first);
      read.type ??= readMarker(tiles.get(first), "type", markers);
      observed.type = read.type;
    }
    const merged = {};
    const relative = {};
    for (const grade of GRADES) {
      merged[grade] = sum(keys.map((cell) => quality.get(cell)[grade])) / keys.length;
      relative[grade] = sum(keys.map((cell) => strongest.get(cell) ? quality.get(cell)[grade] / strongest.get(cell) : 1)) / keys.length;
    }
    const variants = variantsFor(shape, observed, relative, catalog);
    if (!variants.length) return null;
    const anchorScore = 6 * ((starts.get(first) ?? startBaseline) - startBaseline) + 5 * ((ends.get(last) ?? endBaseline) - endBaseline);
    return {cells, keys, variants, shape, observed, quality: merged,
      score: variants[0].score * keys.length + (linkScore ?? 0) + anchorScore};
  }

  let choices = known.map((cells) => create(cells)).filter(Boolean);
  let [selected, search] = solve(choices, occupied, maxVisits);
  let supported = supportedCells(choices);
  let conflicts = conflictsFor(selected, supported);
  const recheckCells = new Set(conflicts);
  if (!selected.length) {
    for (const cells of known) {
      const keys = cells.map(([r, c]) => key(r, c));
      if ((starts.get(keys[0]) ?? 0) < FIELD_SCORE_FLOORS.element) continue;
      if (keys.length === 1 || joinEdges(keys, edges) !== null) recheckCells.add(keys.at(-1));
    }
  }
  const rechecked = [];
  for (const cell of [...recheckCells].filter((cell) => !ends.has(cell)).sort((a, b) => a - b)) {
    const reading = readResonance(tiles.get(cell), digits, false);
    if (reading.score < FIELD_SCORE_FLOORS.resonance) continue;
    readings.get(cell).resonance = reading;
    ends.set(cell, reading.score);
    rechecked.push(at(cell));
  }
  if (rechecked.length) {
    endBaseline = 0.9 * median([...ends.values()]);
    choices = known.map((cells) => create(cells)).filter(Boolean);
    [selected, search] = solve(choices, occupied, maxVisits);
    supported = supportedCells(choices);
    conflicts = conflictsFor(selected, supported);
    search.resonance_rechecks = rechecked;
  }
  Object.assign(search, {first_candidates: starts.size, last_candidates: ends.size, candidates: choices.length});
  const complete = (options) => solve(options.filter((choice) => explainsResonance(choice, supported)), occupied, maxVisits);
  let consistency = search;
  if (conflicts.size) {
    [selected, consistency] = complete(choices);
    search.consistency_search = consistency;
  }
  if (!selected.length || consistency.truncated) {
    const started = performance.now();
    const relaxed = known.map((cells) => create(cells, false)).filter(Boolean);
    const [resolved, relaxedSearch] = complete(relaxed);
    search.recovery_ms = Math.round((performance.now() - started) * 100) / 100;
    search.field_recovery_search = relaxedSearch;
    if (resolved.length && !relaxedSearch.truncated && relaxedSearch.tied_best === 1) {
      selected = resolved;
    } else if (!selected.length) {
      const counts = countsByCell(choices);
      selected = choices.filter((choice) =>
        choice.keys.every((cell) => counts.get(cell) === 1) && explainsResonance(choice, supported));
    }
  }
  return {
    placements: selected.map((choice) => confirm(choice, tiles, catalog, getArt, kernels)).filter(Boolean),
    search,
    readings: [...readings].map(([cell, results]) => [at(cell), results]),
  };
}

export function identifyInside(image, width, board, catalog, resources, getArt, readAwakening) {
  if (!board.board) return {status: "not_run", equipment: [], reasons: ["NO_BOARD_GEOMETRY"]};
  const started = performance.now();
  const cells = board.cells.filter((cell) => cell.state === "occupied");
  const grid = new Map(cells.map((cell) => [key(cell.row, cell.col), cell]));
  const prepared = performance.now();
  const {placements, readings, search} = fieldLayout(image, width, cells, catalog, resources, getArt, MAX_COVER_VISITS);
  const matched = performance.now();
  const groups = new Map(placements.map(([cells, item]) => [String(cells), item]));
  const observed = new Map(readings.map(([cell, fields]) => [key(...cell), fields]));
  const covered = new Set(placements.flatMap(([keys]) => keys.map((cell) => key(...cell))));
  const unexplained = [...grid.keys()].filter((cell) => !covered.has(cell));
  const all = [...placements.map(([cells]) => cells), ...unexplained.map((cell) => [at(cell)])];
  all.sort((a, b) => {
    for (let i = 0; i < Math.min(a.length, b.length); i++) {
      const difference = key(...a[i]) - key(...b[i]);
      if (difference) return difference;
    }
    return a.length - b.length;
  });
  const owners = new Map();
  const equipment = all.map((coords, i) => {
    const keys = coords.map((cell) => key(...cell));
    const id = "I" + String(i + 1).padStart(3, "0");
    for (const key of keys) owners.set(key, id);
    const item = groups.get(String(coords)) ?? {equipment_id: null, identity_method: null,
      group_supported: false, shape: [[0, 0]], evidence_score: 0, quality_scores: grid.get(keys[0]).quality_scores,
      observed: observed.get(keys[0]), compatible_ids: [], candidates: [], candidate_count: 0,
      reasons: ["EQUIPMENT_ID_UNRESOLVED", "UNRESOLVED_GROUPING"]};
    return finishItem(item, id, keys.map((key) => grid.get(key)), image, width, catalog, readAwakening);
  });
  const reasons = Array.from(new Set(equipment.flatMap((item) => item.reasons))).sort();
  const finalSearch = search.field_recovery_search ?? search;
  const recovery = search.recovery_ms ?? 0;
  if (unexplained.length && (search.truncated || finalSearch.truncated)) reasons.push("GROUPING_SEARCH_TRUNCATED");
  const byMethod = (name) => placements.filter(([, item]) => item.identity_method === name).map(([cells]) => cells);
  const ms = (time) => Math.round(time * 100) / 100;
  return {status: reasons.length ? "partial" : "ok", equipment, reasons,
    cell_ownership: [...owners].sort((a, b) => a[0] - b[0]).map(([cell, id]) => {
      const [row, col] = at(cell);
      return {row, col, instance_id: id};
    }),
    grouping: {fields_confirmed: byMethod("fields_and_seams"), field_art_confirmed: byMethod("single_cell_art"),
      recovered: [], field_search: search, unexplained: unexplained.map(at), search: finalSearch},
    profile_ms: {preparation: ms(prepared - started), matching: ms(Math.max(0, matched - prepared - recovery)),
      recovery, finalization: ms(performance.now() - matched)},
  };
}
