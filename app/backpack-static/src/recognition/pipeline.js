// 运行浏览器识别并从原图复算自洽性，输出界面和求解入口所需结果。2026-12-02
import {BLOCKED_NOTICE} from "./awakening-notice.js";
import {recognizeBoardScene} from "./board.js";
import {fieldLayout, identifyInside, MAX_COVER_VISITS} from "./inside.js";
import {boxPixels} from "./items.js";
import {identifyOutside, overlap, unverifiedOutside} from "./outside.js";
import {tileSampler} from "./outside-sampling.js";

const STATES = new Set(["unavailable", "available_empty", "occupied"]);
const FIELD_METHODS = new Set(["fields_and_seams", "single_cell_art"]);
const BOARD_PARAMETERS = {
  layout: {min_width_fraction: 0.80, min_height_fraction: 0.20, max_height_fraction: 0.60,
    max_cell_aspect: 1.10, max_margin_ratio: 1.50, min_top_fraction: 0.40, max_top_fraction: 0.60,
    min_bottom_margin_fraction: 0.10, max_bottom_margin_fraction: 0.30},
  color_threshold: 50, white_fraction: 0.98, scan_center_fraction: 0.40, scan_top_fraction: 0.40,
  side_scan_min_fraction: 0.50, side_scan_max_fraction: 0.70, max_gap_fraction: 0.025,
  min_fragment_length: 16, fit_tolerance_fraction: 0.045, min_observed_lines: 3,
  max_axis_candidates: 24, max_candidates: 12, min_expansion_white_fraction: 0.80, ambiguity_gap: 0.04,
};

const STAGES = [
  ["board", "棋盘识别", {geometry: "定位棋盘与格线", classification: "单元格状态分类", gap_segments: "整理格缝与交点"}],
  ["inside", "棋盘内装备识别", {preparation: "取样与格缝分组", matching: "候选匹配与占格覆盖",
    recovery: "冲突修复与回查", finalization: "装备整理与觉醒读取"}],
  ["outside", "上方待摆放装备识别", {retry: "回退前的分带识别", bandSearch: "分带检索角标",
    fullSearch: "全区检索角标", calibration: "盘内偏移校准", refinement: "原图角标精定位", projection: "格形投影与字段筛选",
    matching: "候选确认与原画比对", recovery: "候选补检与去重", finalization: "觉醒读取与残留检查"}],
];
const ms = (value) => Math.round(value * 100) / 100;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const key = (r, c) => r * 8 + c;

function finiteNear(value, desired) {
  return Number.isFinite(value) && Math.abs(value - desired) <= 1e-6;
}

function matchesBounds(bounds, left, top, right, bottom) {
  return bounds && finiteNear(bounds.left, left) && finiteNear(bounds.top, top) &&
    finiteNear(bounds.right, right) && finiteNear(bounds.bottom, bottom);
}

function validGrid(location, width, height) {
  const {board, cells, gaps, image} = location;
  if (location.schema_version !== 4 || image.width !== width || image.height !== height ||
    board.rows !== 6 || board.cols !== 7 || cells.length !== 42 || gaps.length !== 11) return false;
  const {origin: {x, y}, pitch_x: px, pitch_y: py, gap_width_x: gx, gap_width_y: gy} = board;
  const w = px - gx;
  const h = py - gy;
  const endX = x + 7 * px - gx;
  const endY = y + 6 * py - gy;
  if (!(gx > 0 && gy > 0 && w > 0 && h > 0 && x >= 0 && y >= 0 && endX <= width && endY <= height) ||
    !matchesBounds(board.bounds, x, y, endX, endY) || !matchesBounds(board.content_bounds, x, y, endX, endY) ||
    !finiteNear(board.cell_width, w) || !finiteNear(board.cell_height, h)) return false;
  const xs = [x, ...Array.from({length: 6}, (_, i) => x + (i + 1) * px - gx / 2), endX];
  const ys = [y, ...Array.from({length: 5}, (_, i) => y + (i + 1) * py - gy / 2), endY];
  if (board.x_lines.length !== xs.length || !xs.every((v, i) => finiteNear(board.x_lines[i], v)) ||
    board.y_lines.length !== ys.length || !ys.every((v, i) => finiteNear(board.y_lines[i], v))) return false;
  for (let i = 0; i < cells.length; i++) {
    const r = Math.floor(i / 7);
    const c = i % 7;
    const left = x + c * px;
    const top = y + r * py;
    const cell = cells[i];
    if (cell.row !== r + 1 || cell.col !== c + 1 || !finiteNear(cell.width, w) || !finiteNear(cell.height, h) ||
      !matchesBounds(cell.bounds, left, top, left + w, top + h) ||
      !matchesBounds(cell.lattice_bounds, xs[c], ys[r], xs[c + 1], ys[r + 1]) ||
      !finiteNear(cell.center.x, left + w / 2) || !finiteNear(cell.center.y, top + h / 2)) return false;
  }
  for (let i = 0; i < gaps.length; i++) {
    const vertical = i < 6;
    const index = vertical ? i + 1 : i - 5;
    const a = vertical ? xs[index] : ys[index];
    const gap = gaps[i];
    if (gap.axis !== (vertical ? "vertical" : "horizontal") || gap.index !== index) return false;
    if (vertical ? !matchesBounds(gap.bounds, a - gx / 2, y, a + gx / 2, endY)
      : !matchesBounds(gap.bounds, x, a - gy / 2, endX, a + gy / 2)) return false;
  }
  return true;
}

function validate(result, image, catalog, resources, getArt, readAwakening) {
  const {board, inside, outside} = result;
  const {width, height} = result.image;
  if (!board.board) return {status: "unavailable", errors: ["NO_BOARD_GEOMETRY"], equipment_issues: []};
  const errors = [];
  const issues = [];
  if (!validGrid(board, width, height)) errors.push("BOARD_GEOMETRY_INVALID");
  if (board.gap_segments.length !== 101) errors.push("GAP_SEGMENT_COUNT_MISMATCH");
  const grid = new Map(board.cells.map((cell) => [key(cell.row, cell.col), cell]));
  const instances = new Set();
  const insideOwners = new Map();
  const outsideOwners = [];
  const checked = {inside: [], outside: []};

  for (const [cell, {state, available}] of grid) {
    if (!STATES.has(state) || available !== (state !== "unavailable")) errors.push(`CELL_STATE_INVALID ${cell}`);
  }
  if (board.awakening_notice?.blocked_cells.length) {
    return {status: errors.length ? "fail" : "unavailable", errors: [...errors, BLOCKED_NOTICE], equipment_issues: []};
  }
  for (const region of ["inside", "outside"]) {
    for (const item of result[region].equipment) {
      const {instance_id: instance, cells, equipment_id: id, metadata, cell_geometry: geometry} = item;
      if (instances.has(instance)) errors.push(`DUPLICATE_INSTANCE ${instance}`);
      instances.add(instance);
      if (!cells.length) {
        errors.push(`ITEM_WITHOUT_CELLS ${instance}`);
        continue;
      }
      const top = Math.min(...cells.map(([r]) => r));
      const left = Math.min(...cells.map(([, c]) => c));
      const shape = cells.map(([r, c]) => [r - top, c - left]).sort(([ar, ac], [br, bc]) => ar - br || ac - bc);
      const stamps = new Set(cells.map(([r, c]) => key(r, c)));
      if (!same(shape, item.shape) || stamps.size !== cells.length) errors.push(`ITEM_SHAPE_MISMATCH ${instance}`);
      if (!same(cells, geometry.map(({row, col}) => [row, col]))) errors.push(`ITEM_COORDINATE_MISMATCH ${instance}`);
      if (id != null) {
        const entry = catalog.entries.get(id);
        if (!entry || !same(entry.family.cells.slice().sort(([ar, ac], [br, bc]) => ar - br || ac - bc), shape) ||
          !same(metadata, catalog.metadata(id))) errors.push(`ITEM_METADATA_MISMATCH ${instance}`);
        else if (item.group_supported) checked[region].push(item);
      } else if (metadata != null) errors.push(`UNRESOLVED_ITEM_HAS_METADATA ${instance}`);
      if (id == null || !item.group_supported) {
        issues.push({region, instance_id: instance,
          reason: item.group_supported ? "EQUIPMENT_ID_UNVERIFIED" : "EQUIPMENT_GROUP_UNVERIFIED"});
      }
      for (const {row, col, bounds} of geometry) {
        const {left, top, right, bottom} = bounds;
        if (!(0 <= left && left < right && right <= width && 0 <= top && top < bottom && bottom <= height)) {
          errors.push(`ITEM_OUT_OF_BOUNDS ${instance}`);
        }
        if (region === "inside") {
          const cell = key(row, col);
          const expected = grid.get(cell)?.bounds;
          if (insideOwners.has(cell) || !same(expected, bounds)) errors.push(`INSIDE_CELL_CONFLICT ${instance}`);
          insideOwners.set(cell, instance);
        } else {
          if (top < outside.search_bounds.top || bottom > outside.search_bounds.bottom) errors.push(`OUTSIDE_ITEM_OUT_OF_SEARCH_ZONE ${instance}`);
          if (outsideOwners.some(([owner, other]) => owner !== instance && overlap(bounds, other))) errors.push(`OUTSIDE_CELL_CONFLICT ${instance}`);
          outsideOwners.push([instance, bounds]);
        }
      }
    }
  }
  const occupied = [...grid.values()].filter(({state}) => state === "occupied");
  if (insideOwners.size !== occupied.length || occupied.some(({row, col}) => !insideOwners.has(key(row, col))) ||
    inside.cell_ownership.length !== insideOwners.size ||
    inside.cell_ownership.some(({row, col, instance_id}) => insideOwners.get(key(row, col)) !== instance_id)) {
    errors.push("INSIDE_OWNERSHIP_MISMATCH");
  }
  for (const reason of ["UNEXPLAINED_OUTSIDE_ANCHOR", "UNEXPLAINED_OUTSIDE_BASE"]) {
    if (outside.reasons.includes(reason)) issues.push({region: "outside", instance_id: null, reason});
  }
  if (!errors.length) {
    const sample = tileSampler(image, width, resources);
    if (checked.inside.length) {
      const rechecked = occupied.map((cell) => ({...cell, state_badge_reading: null, quality_scores: sample.tile(cell).quality}));
      const {placements} = fieldLayout(image, width, rechecked, catalog, resources, getArt, MAX_COVER_VISITS);
      const replay = new Map(placements.map(([cells, item]) => [String(cells), item]));
      for (const item of checked.inside) {
        const candidate = replay.get(String(item.cells));
        const agrees = FIELD_METHODS.has(item.identity_method) && candidate &&
          ["equipment_id", "identity_method", "field_matches", "art_cells"].every((name) => same(item[name], candidate[name]));
        if (!agrees) issues.push({region: "inside", instance_id: item.instance_id, reason: "EQUIPMENT_FIELDS_UNVERIFIED"});
      }
    }
    for (const instance of unverifiedOutside(checked.outside, image, width, board, outside.scan, catalog,
      resources, getArt, readAwakening)) {
      issues.push({region: "outside", instance_id: instance, reason: "EQUIPMENT_FIELDS_UNVERIFIED"});
    }
  }
  return {status: errors.length ? "fail" : issues.length ? "partial" : "pass", errors, equipment_issues: issues};
}

function confirmationCounts({inside, outside}) {
  const direct = inside.equipment.filter(({identity_method}) => identity_method === "fields_and_seams").length;
  const insideArt = inside.equipment.filter((item) => item.equipment_id != null && item.identity_method !== "fields_and_seams").length;
  const outsideDirect = outside.equipment.filter(({identity_method}) => identity_method === "outside_fields").length;
  const outsideArt = outside.equipment.filter((item) => item.equipment_id != null && item.identity_method !== "outside_fields").length;
  const unconfirmed = [...inside.equipment, ...outside.equipment].filter(({equipment_id}) => equipment_id == null).length;
  return {seam: direct, seam_art_checked: 0, outside_direct: outsideDirect, art: insideArt + outsideArt, outside: outsideArt, unconfirmed};
}

function summaryFor(result, id, palette, stages, total) {
  const location = result.board;
  const board = location.board;
  const cells = location.cells.map(({row, col, state, bounds}) => ({row, col, state, bounds: boxPixels(bounds)}));
  const items = ["inside", "outside"].flatMap((source) => result[source].equipment.map((item) => {
    const {metadata, cell_geometry: geometry} = item;
    return {id: item.instance_id, equipment_id: item.equipment_id, source, name: metadata?.name ?? "待确认装备",
      grade: metadata?.grade ?? null, copy_limit: metadata?.kind === "red" ? 2 : null, element: metadata?.element ?? null,
      types: metadata?.types ?? [], resonance: item.resonance.catalog, awakening: item.awakening.level,
      stats: metadata?.stats ?? null, description: metadata?.description ?? null, bounds: boxPixels(item.bounds),
      cell_count: item.cells.length, cells: geometry.map(({bounds}) => boxPixels(bounds)),
      identity_method: item.identity_method, art_cells: item.art_cells ?? [], shape: item.shape};
  }));
  return {id, status: result.status, outside_status: result.outside.status, image: result.image, items, board: {
    bounds: board ? boxPixels(board.bounds) : null, rows: board?.rows ?? 0, cols: board?.cols ?? 0,
    cells, awakening_notice: location.awakening_notice ?? null, has_available_empty: cells.some(({state}) => state === "available_empty"), locked_rgb: palette.locked,
  }, profile: {total_ms: total, stages, confirmations: confirmationCounts(result)}};
}

function compactResult(result) {
  const board = result.board;
  const geometry = board.board;
  const doc = {schema_version: 1, image: result.image, status: result.status,
    verification: {status: result.verification.status}, board: {
      status: board.status, cell_state_version: board.cell_state_version,
      board: geometry ? {bounds: geometry.bounds, rows: geometry.rows, cols: geometry.cols} : null,
      gap_segments: board.gap_segments ?? [], awakening_notice: board.awakening_notice,
      cells: board.cells.map(({row, col, bounds, state}) => ({row, col, bounds, state})),
    }};
  for (const region of ["inside", "outside"]) {
    doc[region] = {status: result[region].status, reasons: result[region].reasons,
      equipment: result[region].equipment.map(({instance_id, equipment_id, cells, shape, awakening, cell_geometry, metadata}) => ({
        instance_id, equipment_id, cells, shape, awakening: {level: awakening.level}, cell_geometry,
        metadata: metadata ? {kind: metadata.kind, cells: metadata.cells, element: metadata.element, types: metadata.types,
          stats: metadata.stats, resonance: metadata.resonance} : {},
      }))};
  }
  return doc;
}

export function recognizeScene(image, width, height, id, {catalog, resources, getArt, readAwakening, palette}, decodeMs) {
  const started = performance.now();
  const {digits, kernels} = resources;
  const board = recognizeBoardScene(image, width, height, {...BOARD_PARAMETERS, background_rgb: catalog.boardRgb}, resources, digits, kernels);
  const located = performance.now();
  const blocked = board.awakening_notice?.blocked_cells.length;
  const skipped = {status: "not_run", equipment: [], reasons: [BLOCKED_NOTICE]};
  const inside = blocked ? skipped : identifyInside(image, width, board, catalog, resources, getArt, readAwakening);
  const placed = performance.now();
  const outside = blocked ? skipped : identifyOutside(image, width, height, board, inside, catalog, resources, getArt, readAwakening);
  const recognized = performance.now();
  const result = {board, inside, outside, image: {width, height}};
  result.verification = validate(result, image, catalog, resources, getArt, readAwakening);
  result.status = result.verification.status === "pass" && [board, inside, outside].every((phase) => phase.status === "ok") ? "ok" : "partial";
  const verified = performance.now();
  const timings = [located - started, placed - located, recognized - placed];
  const stages = [{label: "浏览器读取与解码", ms: ms(decodeMs)}];
  for (const [index, [key, label, sublabels]] of STAGES.entries()) {
    const phase = result[key];
    stages.push({label, ms: phase.status === "not_run" ? null : ms(timings[index]),
      children: Object.entries(phase.profile_ms ?? {}).map(([name, ms]) => ({label: sublabels[name], ms}))});
  }
  stages.push({label: "结果一致性校核", ms: ms(verified - recognized)});
  const summary = summaryFor(result, id, palette, stages, 0);
  const recognition = compactResult(result);
  const finished = performance.now();
  stages.push({label: "识别结果整理", ms: ms(finished - verified)});
  summary.profile.total_ms = ms(decodeMs + finished - started);
  return {summary, recognition};
}
