/**
 * 由原图上方角标投影装备格形并复核占用。
 * < Last Update @ 2026-12-03 01:47:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 同步 component 固定格距、软排序和同字段红装单格区分。
 */
import {remainingBases} from "./bases.js";
import {sameRedFields, singleCellIdentity} from "./art.js";
import {TILE} from "./cells.js";
import {boxPixels, finishItem} from "./items.js";
import {shapeFields} from "./outside-fields.js";
import {cropRgb} from "./pixels.js";
import {frameInset, scanOutside, tileSampler} from "./outside-sampling.js";
import {GRADES} from "./resources.js";

const key = (r, c) => r * 8 + c;
const code = ({row, col}) => key(row, col);
const maximum = (scores) => Math.max(...Object.values(scores));
const same = (a, b) => String(a) === String(b);

function anchorCell(left, top, width, height, row = 1, col = 1) {
  return {row, col, width, height, bounds: {left, top, right: left + width, bottom: top + height}};
}

function inRegion(cell, imageWidth, searchTop, searchBottom) {
  const [left, top, right, bottom] = boxPixels(cell.bounds);
  return 0 <= left && left < right && right <= imageWidth &&
    searchTop <= top && top < bottom && bottom <= searchBottom;
}

function readFields(cells, shape, qualities, sample, catalog) {
  const observed = {element: sample.reading(cells[0], "element"), resonance: sample.reading(cells.at(-1), "resonance")};
  if (shape.length > 1) observed.type = sample.reading(cells[0], "type");
  return shapeFields(shape, observed, qualities, catalog);
}

function *project(marker, board, imageWidth, topBound, bottomBound, catalog, sample, review = false) {
  let [left, top, right, bottom] = marker.bounds;
  const element = marker.kind === "element";
  const groupGrade = review && element && marker.glyph_score >= 0.55 && marker.rim_score >= 0.35;
  const [dx, dy] = frameInset(marker, sample.offsets);
  if (element) {
    left -= dx;
    top -= dy;
  } else {
    right += dx;
    bottom += dy;
  }
  const width = board.cell_width;
  const height = board.cell_height;
  const x = element ? left : right - width;
  const y = element ? top : bottom - height;
  const seed = anchorCell(x, y, width, height);
  if (!inRegion(seed, imageWidth, topBound, bottomBound)) return;
  const {quality} = sample.tile(seed);
  if (!groupGrade && maximum(quality) < 0.24) return;
  const reading = sample.reading(seed, marker.kind);
  if (!Object.keys(reading.scores).length || (!element && reading.window[1] === 0)) return;

  for (const {shape, ids} of catalog.shapes.values()) {
    const suitable = ids.filter((id) => {
      const {family, grade} = catalog.entries.get(id);
      return (groupGrade || quality[GRADES[grade.grade - 1]] >= 0.15)
        && (element ? family.element in reading.scores : grade.resonance in reading.scores);
    });
    if (!suitable.length) continue;
    const pitchX = width + board.gap_width_x;
    const pitchY = height + board.gap_width_y;
    const [firstRow, firstCol] = shape[0];
    const [lastRow, lastCol] = shape.at(-1);
    const originX = element ? x : x - (lastCol - firstCol) * pitchX;
    const originY = element ? y : y - (lastRow - firstRow) * pitchY;
    const cells = shape.map(([r, c]) =>
      anchorCell(originX + (c - firstCol) * pitchX, originY + (r - firstRow) * pitchY,
        width, height, r + 1, c + 1));
    if (!cells.every((cell) => inRegion(cell, imageWidth, topBound, bottomBound))) continue;
    const tiles = new Map();
    const qualities = new Map();
    for (const cell of cells) {
      const {pixel, quality} = sample.tile(cell);
      tiles.set(code(cell), pixel);
      qualities.set(code(cell), quality);
    }
    if (!groupGrade && Math.min(...Array.from(qualities.values(), maximum)) < 0.10) continue;
    const group = Math.max(...GRADES.map((grade) =>
      Array.from(qualities.values()).reduce((sum, score) => sum + score[grade], 0) / cells.length));
    if (group < 0.28) continue;
    const fields = readFields(cells, shape, qualities, sample, catalog);
    yield {marker, cells, tiles, qualities, quality: group, fields, suitable, reading};
  }
}

export function overlap(a, b) {
  const common = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
    Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  return common > 0.15 * Math.min((a.right - a.left) * (a.bottom - a.top), (b.right - b.left) * (b.bottom - b.top));
}

function conflicting(a, b) {
  return a.some((x) => b.some((y) => overlap(x.bounds, y.bounds)));
}

function unclaimed(cells, selected) {
  return !selected.some((choice) => conflicting(cells, choice.cells));
}

function markerOffset(marker, cell, offsets) {
  const [left, top, right, bottom] = marker.bounds;
  const rectangle = cell.bounds;
  const [insetX, insetY] = frameInset(marker, offsets);
  const dx = marker.kind === "element" ? left - insetX - rectangle.left : right + insetX - rectangle.right;
  const dy = marker.kind === "element" ? top - insetY - rectangle.top : bottom + insetY - rectangle.bottom;
  return Math.max(Math.abs(dx) / (rectangle.right - rectangle.left), Math.abs(dy) / (rectangle.bottom - rectangle.top));
}

function hasVisibleCenters(tiles) {
  for (const tile of tiles.values()) {
    const first = 3 * (24 * TILE + 24);
    let variation = false;
    for (let y = 24; y < 40 && !variation; y++) {
      for (let x = 24; x < 40; x++) {
        const i = 3 * (y * TILE + x);
        if (tile[i] !== tile[first] || tile[i + 1] !== tile[first + 1] || tile[i + 2] !== tile[first + 2]) {
          variation = true;
          break;
        }
      }
    }
    if (!variation) return false;
  }
  return true;
}

function anchoredFields(proposal, anchors, catalog, sample) {
  const {observed, quality, structural} = proposal.fields;
  if (!structural.length || Object.values(observed).some((reading) => reading.value == null) ||
    !hasVisibleCenters(proposal.tiles) || observed.resonance.window[1] === 0) return null;
  const endpoints = [];
  let displacement = 0;
  for (const [kind, cell] of [["element", proposal.cells[0]], ["resonance", proposal.cells.at(-1)]]) {
    let best = null;
    let offset = Infinity;
    for (const marker of anchors) {
      if (marker.kind !== kind || (kind === "element" && marker.label !== observed.element.value)) continue;
      const distance = markerOffset(marker, cell, sample.offsets);
      if (distance < offset) {
        best = marker;
        offset = distance;
      }
    }
    if (best && offset <= 0.17) {
      displacement += offset;
      endpoints.push(best);
    }
  }
  if (!endpoints.length) return null;
  const grades = new Set(structural.map((id) => catalog.entries.get(id).grade.grade));
  if (grades.size !== 1) return null;
  const grade = GRADES[grades.values().next().value - 1];
  if (quality[grade] < 0.40 || [...proposal.qualities.values()].some((scores) => scores[grade] < 0.15)) return null;
  const readings = Object.values(observed);
  const score = readings.reduce((sum, reading) => sum + reading.score, 0) / readings.length + quality[grade] - displacement;
  return {score, endpoints, proposal};
}

function sameProjection(a, b) {
  return same(a.fields.shape, b.fields.shape) && same(a.fields.structural, b.fields.structural) &&
    a.cells.every(({bounds, width, height}, i) => Math.abs(bounds.left - b.cells[i].bounds.left) <= 0.17 * width
      && Math.abs(bounds.top - b.cells[i].bounds.top) <= 0.17 * height);
}

function localTiles(shape, tiles) {
  return new Map(shape.map((position, i) => [key(...position), tiles[i]]));
}

function outsideGrade(catalog, id) {
  return GRADES[catalog.entries.get(id).grade.grade - 1];
}

function outlineSupported(sample, cells, grade) {
  const [boundary, interior] = sample.outline(cells, grade);
  return boundary > Math.max(0, interior);
}

function markerLoss(reading, values) {
  const scores = reading?.scores ?? {};
  return Math.max(0, ...Object.values(scores)) - Math.max(0, ...values.map((label) => scores[label] ?? 0));
}

function rankedFields(proposal, sample, catalog) {
  const {observed, quality, candidates} = proposal.fields;
  const last = proposal.cells.at(-1);
  if (!Object.keys(observed.element.scores).length || !hasVisibleCenters(proposal.tiles) || !sample.resonancePresent(last)) return [];
  const direct = observed.resonance;
  let scores = sample.resonanceScores(last);
  if (!Object.keys(scores).length && direct.window[1] === 45) scores = direct.scores;
  const ring = sample.localRing(last);
  const ranked = [];
  for (const [id, candidate] of candidates) {
    const {family, grade} = catalog.entries.get(id);
    const {element: label} = family;
    const {resonance} = grade;
    if (!(label in observed.element.scores) || !(resonance in scores)) continue;
    if (!ring && (direct.window[1] !== 45 || direct.candidate !== resonance)) continue;
    const color = outsideGrade(catalog, id);
    if (candidate.quality_support <= 0 || !outlineSupported(sample, proposal.cells, color)) continue;
    const [boundary, , contrast] = sample.outline(proposal.cells, color);
    let score = quality[color] + 2 * scores[resonance] - 3 * markerLoss(observed.element, [label]) -
      2 * markerLoss(observed.type, family.types) + boundary / 255 + 0.15 * contrast;
    if (proposal.marker.kind === "element" && proposal.marker.label === label) score += 0.16 * proposal.marker.score;
    ranked.push([score, id]);
  }
  return ranked.sort(([a, ai], [b, bi]) => b - a || bi - ai);
}

function resolveProjection(proposal, sample, catalog, resources, getArt, ids, score, endpoints) {
  const {shape, observed, quality, candidates} = proposal.fields;
  let id = ids[0], artCells = [], losses = {};
  let method = "outside_fields";
  if (ids.length > 1) {
    const local = localTiles(shape, [...proposal.tiles.values()]);
    const match = singleCellIdentity(local, ids, catalog, getArt, resources.kernels);
    if (!match) return null;
    id = match.identifier;
    losses = match.scores;
    artCells = match.used.map((position) => {
      const [row, col] = shape.find((cell) => key(...cell) === position);
      return [row + 1, col + 1];
    });
    method = "outside_single_cell_art";
  }
  if (!outlineSupported(sample, proposal.cells, outsideGrade(catalog, id))) return null;
  const {family, grade} = catalog.entries.get(id);
  const values = {element: family.element, resonance: grade.resonance};
  if (observed.type) {
    const scores = observed.type.scores;
    values.type = family.types.reduce((best, label) => (scores[label] ?? 0) > (scores[best] ?? 0) ? label : best);
  }
  const readings = Object.fromEntries(Object.entries(observed).map(([kind, reading]) =>
    [kind, {...reading, value: values[kind], independent_value: reading.value}]));
  const evidence = {equipment_id: id, shape, group_supported: true, observed: readings,
    evidence_score: score, quality_scores: quality, identity_method: method, compatible_ids: ids,
    candidates: ids.map((candidate) => ({...candidates.get(candidate), art_rmse: losses[candidate] ?? null})),
    candidate_count: candidates.size, reasons: [], art_cells: artCells, anchor_evidence: endpoints, projected_from: proposal.marker};
  return {score, evidence, cells: proposal.cells};
}

function matchProjection(proposal, sample, catalog, resources, getArt, reviewShapes) {
  const ranked = rankedFields(proposal, sample, catalog);
  if (ranked.length) {
    const [score, id] = ranked[0];
    const ids = [id, ...ranked.slice(1).map(([, other]) => other).filter((other) => sameRedFields(catalog, id, other))];
    return resolveProjection(proposal, sample, catalog, resources, getArt, ids, score + 0.12 * proposal.quality, []);
  }
  const {observed, quality, structural} = proposal.fields;
  if (reviewShapes && !hasVisibleCenters(proposal.tiles) && proposal.reading.value === proposal.marker.label &&
      observed.resonance.value != null && sample.resonancePresent(proposal.cells.at(-1))) {
    const grades = new Set(structural.filter((id) => proposal.suitable.includes(id)).map((id) => outsideGrade(catalog, id)));
    if ([...grades].some((grade) => quality[grade] >= 0.40 && outlineSupported(sample, proposal.cells, grade))) {
      reviewShapes.push(proposal.cells);
    }
  }
  return null;
}

function confirmFields(projected, anchors, sample, catalog, image, width, resources, getArt, readAwakening) {
  const ranked = projected.map((proposal) => anchoredFields(proposal, anchors, catalog, sample)).filter((support) => {
    if (!support || !sample.resonancePresent(support.proposal.cells.at(-1))) return false;
    const {proposal} = support;
    const [id, ...others] = proposal.fields.structural;
    return others.every((other) => sameRedFields(catalog, id, other)) &&
      outlineSupported(sample, proposal.cells, outsideGrade(catalog, id));
  });
  const selected = [];
  for (const {score, proposal, endpoints} of ranked.slice().sort((a, b) =>
    b.endpoints.length - a.endpoints.length || b.score - a.score)) {
    if (!unclaimed(proposal.cells, selected)) continue;
    if (ranked.some((other) => other.proposal !== proposal && other.endpoints.length >= endpoints.length
      && conflicting(proposal.cells, other.proposal.cells) && !sameProjection(proposal, other.proposal))) continue;
    const match = resolveProjection(proposal, sample, catalog, resources, getArt, proposal.fields.structural, score, endpoints);
    if (!match) continue;
    if (catalog.entries.get(match.evidence.equipment_id).family.kind === "red") {
      const box = boxPixels(proposal.cells.at(-1).bounds);
      const awakening = readAwakening(cropRgb(image, width, box), box[2] - box[0], box[3] - box[1]);
      if (awakening.status === "unknown") continue;
    }
    selected.push(match);
  }
  return selected;
}

function select(proposals, selected) {
  for (const proposal of proposals.sort((a, b) => b.score - a.score)) {
    if (unclaimed(proposal.cells, selected)) selected.push(proposal);
  }
}

export function identifyOutside(image, width, height, location, inside, catalog, resources, getArt, readAwakening) {
  const board = location.board;
  if (!board) return {status: "not_run", equipment: [], reasons: ["NO_BOARD_GEOMETRY"]};
  const args = [image, width, height, location, inside, catalog, resources, getArt, readAwakening];
  // 若截图布局异常、未找到装备或仍有未解释的底板/角标，用原范围复查。
  if (Math.abs((height / 2 - board.bounds.top) / board.pitch_y - 0.30) > 0.10) {
    return identifyRegion(...args, true);
  }
  const start = performance.now();
  const result = identifyRegion(...args, false);
  if (result.equipment.length && result.status === "ok") return result;
  const retry = Math.round((performance.now() - start) * 100) / 100;
  const full = identifyRegion(...args, true);
  full.profile_ms = {retry, ...full.profile_ms};
  return full;
}

function identifyRegion(image, width, height, location, inside, catalog, resources, getArt, readAwakening, full) {
  const board = location.board;
  const start = performance.now();
  const {backgrounds, kernels} = resources;
  // 同帧校核复用角标位置与偏移，字段、格形和觉醒仍从原图独立复读。
  const scan = scanOutside(image, width, height, location, inside, resources, full);
  const {top, bottom, anchors, truncated, offsets} = scan;
  const anchored = performance.now();
  const sample = tileSampler(image, width, resources, offsets);
  const projected = anchors.flatMap((marker) => [...project(marker, board, width, top, bottom, catalog, sample)]);
  const projectedAt = performance.now();
  const selected = confirmFields(projected, anchors, sample, catalog, image, width, resources, getArt, readAwakening);
  const proposals = projected.filter((p) => unclaimed(p.cells, selected)).map((p) => matchProjection(p, sample, catalog, resources, getArt)).filter(Boolean);
  const matched = performance.now();

  const recovered = [], pending = [];
  for (const marker of anchors) {
    if (marker.kind !== "element") continue;
    const seed = anchorCell(marker.bounds[0], marker.bounds[1], board.cell_width, board.cell_height);
    if (!unclaimed([seed], selected)) continue;
    const reviewShapes = [];
    for (const projection of project(marker, board, width, top, bottom, catalog, sample, true)) {
      if (!unclaimed(projection.cells, selected)) continue;
      const candidate = matchProjection(projection, sample, catalog, resources, getArt, reviewShapes);
      if (candidate) recovered.push(candidate);
    }
    if (reviewShapes.length) pending.push([marker, reviewShapes]);
  }
  const candidateCount = selected.length + proposals.length + recovered.length;
  select([...proposals, ...recovered], selected);
  const unexplained = pending.filter(([, shapes]) => shapes.some((cells) => unclaimed(cells, selected))).map(([marker]) => marker);
  const recoveredAt = performance.now();
  selected.sort((a, b) => a.cells[0].bounds.top - b.cells[0].bounds.top || a.cells[0].bounds.left - b.cells[0].bounds.left);
  const equipment = selected.map(({evidence, cells}, i) =>
    finishItem(evidence, "O" + String(i + 1).padStart(3, "0"), cells, image, width, catalog, readAwakening));
  const reasons = Array.from(new Set(equipment.flatMap((item) => item.reasons))).sort();
  if (unexplained.length) reasons.push("UNEXPLAINED_OUTSIDE_ANCHOR");
  const bases = remainingBases(image, width, top, bottom, board, equipment.flatMap((item) => item.cell_geometry), backgrounds, kernels);
  if (bases.length) reasons.push("UNEXPLAINED_OUTSIDE_BASE");
  if (truncated) reasons.push("OUTSIDE_ANCHOR_SEARCH_TRUNCATED");
  const ms = (time) => Math.round(time * 100) / 100;
  return {status: reasons.length ? "partial" : "ok", equipment, reasons, scan,
    search_bounds: {left: 0, top, right: width, bottom}, anchor_count: anchors.length,
    candidate_count: candidateCount, projected_count: projected.length,
    unexplained_anchors: unexplained, unexplained_bases: bases,
    profile_ms: {[full ? "fullSearch" : "bandSearch"]: ms(scan.searchMs), calibration: ms(scan.calibrationMs),
      refinement: ms(anchored - start - scan.searchMs - scan.calibrationMs),
      projection: ms(projectedAt - anchored), matching: ms(matched - projectedAt),
      recovery: ms(recoveredAt - matched), finalization: ms(performance.now() - recoveredAt)}};
}

function verifyProjection(item, scan, board, sample, image, width, catalog, resources, getArt, readAwakening) {
  const {equipment_id: id, compatible_ids: ids, observed, cell_geometry: cells, identity_method: method} = item;
  if (!catalog.entries.has(id) || !ids.includes(id) || !cells.length ||
      ids.some((other) => other !== id && (!catalog.entries.has(other) || !sameRedFields(catalog, id, other)))) return false;
  const first = cells[0];
  for (const {row, col, bounds} of cells) {
    const expected = [board.cell_width, board.cell_height, (col - first.col) * board.pitch_x, (row - first.row) * board.pitch_y];
    const actual = [bounds.right - bounds.left, bounds.bottom - bounds.top,
      bounds.left - first.bounds.left, bounds.top - first.bounds.top];
    if (!actual.every((value, i) => Math.abs(value - expected[i]) <= 1e-6)) return false;
  }
  if (ids.length === 1 ? method !== "outside_fields" || item.art_cells.length :
    method !== "outside_single_cell_art" || !item.art_cells.length ||
    item.art_cells.some((cell) => !item.cells.some((other) => same(other, cell)))) return false;
  const {family, grade} = catalog.entries.get(id);
  if (observed.element.value !== family.element || observed.resonance.value !== grade.resonance ||
      (cells.length > 1 && !family.types.includes(observed.type?.value))) return false;
  const {anchors, top, bottom} = scan;
  const marker = anchors.find((anchor) => JSON.stringify(anchor) === JSON.stringify(item.projected_from));
  if (!marker || !sample.resonancePresent(cells.at(-1))) return false;
  for (const review of [false, true]) {
    for (const projection of project(marker, board, width, top, bottom, catalog, sample, review)) {
      if (!same(projection.fields.shape, item.shape) || !projection.cells.every((cell, i) =>
        JSON.stringify(cell.bounds) === JSON.stringify(cells[i].bounds))) continue;
      let match;
      if (item.anchor_evidence.length) {
        const support = anchoredFields(projection, anchors, catalog, sample);
        if (!support || JSON.stringify(support.endpoints) !== JSON.stringify(item.anchor_evidence) ||
            !same(projection.fields.structural, ids)) continue;
        match = resolveProjection(projection, sample, catalog, resources, getArt, ids, support.score, support.endpoints);
      } else {
        match = matchProjection(projection, sample, catalog, resources, getArt);
      }
      if (!match) continue;
      const verified = finishItem(match.evidence, item.instance_id, projection.cells, image, width, catalog, readAwakening);
      if (["equipment_id", "compatible_ids", "art_cells", "identity_method"].every((name) => same(verified[name], item[name])) &&
          Object.entries(verified.observed).every(([kind, reading]) =>
            ["value", "candidate", "independent_value"].every((name) => reading[name] === observed[kind]?.[name])) &&
          ["level", "status"].every((name) => verified.awakening[name] === item.awakening[name])) return true;
    }
  }
  return false;
}

export function unverifiedOutside(items, image, width, location, scan, catalog, resources, getArt, readAwakening) {
  if (!items.length) return [];
  const sample = tileSampler(image, width, resources, scan.offsets);
  return items.filter((item) => !verifyProjection(item, scan, location.board, sample, image, width, catalog, resources,
    getArt, readAwakening)).map((item) => item.instance_id);
}
