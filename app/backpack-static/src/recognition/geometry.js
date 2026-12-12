// 从原截图定位棋盘。沿用组件的背景窄缝观测和等间距拟合。2026-12-02
import {backgroundMask, median, roundEven} from "./pixels.js";

const sum = (values) => values.reduce((total, value) => total + value, 0);

function runs(length, active) {
  const intervals = [];
  let start = 0;
  while (start < length) {
    if (!active(start)) {
      start++;
      continue;
    }
    let end = start + 1;
    while (end < length && active(end)) end++;
    intervals.push([start, end]);
    start = end;
  }
  return intervals;
}

function whiteBands(mask, width, height, vertical, start, end, fraction) {
  const counts = new Uint32Array(vertical ? width : height);
  if (vertical) {
    for (let y = start; y < end; y++) {
      const offset = y * width;
      for (let x = 0; x < width; x++) counts[x] += mask[offset + x];
    }
  } else {
    for (let y = 0; y < height; y++) {
      const offset = y * width;
      let count = 0;
      for (let x = start; x < end; x++) count += mask[offset + x];
      counts[y] = count;
    }
  }
  const depth = end - start;
  return runs(counts.length, (i) => counts[i] / depth >= fraction)
    .filter(([a, b]) => b - a >= 2)
    .map(([a, b]) => {
      let white = 0;
      for (let i = a; i < b; i++) white += counts[i] / depth;
      return {start: a, end: b, mean_white: white / (b - a)};
    });
}

function scanBands(mask, width, height, config) {
  const half = config.scan_center_fraction / 2;
  const xs = [Math.trunc((0.5 - half) * width), Math.trunc((0.5 + half) * width)];
  const ys = [Math.trunc(config.side_scan_min_fraction * height), Math.trunc(config.side_scan_max_fraction * height)];
  return {
    horizontal: whiteBands(mask, width, height, false, ...xs, config.white_fraction),
    vertical: whiteBands(mask, width, height, true, ...ys, config.white_fraction),
    windows: {horizontal_x: xs, vertical_y: ys},
  };
}

function gapObservations(mask, width, height, roi, vertical, config) {
  const [left, top, right, bottom] = roi;
  const offset = vertical ? left : top;
  const tangentOffset = vertical ? top : left;
  const length = vertical ? right - left : bottom - top;
  const tangentEnd = vertical ? bottom : right;
  const maxWidth = Math.max(3, roundEven(Math.min(width, height) * config.max_gap_fraction));
  const sampleAt = Array.from({length: vertical ? width : height}, () => []);
  const step = vertical ? 1 : width;
  for (let tangent = tangentOffset; tangent < tangentEnd; tangent++) {
    const first = vertical ? tangent * width + left : top * width + tangent;
    const pixel = (index) => mask[first + index * step];
    for (const [a, b] of runs(length, pixel)) {
      if (!a || b === length || b - a > maxWidth || b - a < 2) continue;
      const before = Math.min(3, a);
      const after = Math.min(3, length - b);
      let foreground = 0;
      for (let i = a - before; i < a; i++) foreground += pixel(i);
      if (foreground / before > 0.34) continue;
      foreground = 0;
      for (let i = b; i < b + after; i++) foreground += pixel(i);
      if (foreground / after > 0.34) continue;
      const center = (a + b) / 2 + offset;
      sampleAt[roundEven(center)].push([center, tangent, b - a]);
    }
  }
  const smooth = sampleAt.map((bucket, i) =>
    ((sampleAt[i - 1]?.length ?? 0) + 2 * bucket.length + (sampleAt[i + 1]?.length ?? 0)) / 4);
  const ranked = smooth.map((value, index) => ({value, index})).filter(({value, index}) =>
    value >= (smooth[index - 1] ?? 0) && value > (smooth[index + 1] ?? 0) && value >= config.min_fragment_length / 4);
  ranked.sort((a, b) => b.value - a.value);
  const peaks = [];
  for (const {index} of ranked) {
    if (peaks.some((other) => Math.abs(index - other) < 4)) continue;
    peaks.push(index);
    if (peaks.length === 80) break;
  }
  const observations = [];
  const visible = new Uint8Array(tangentEnd - tangentOffset);
  for (const peak of peaks.sort((a, b) => a - b)) {
    visible.fill(0);
    const coordinates = [];
    const widths = [];
    let support = 0;
    for (let i = Math.max(0, peak - 2); i <= Math.min(sampleAt.length - 1, peak + 2); i++) {
      for (const [center, tangent, thickness] of sampleAt[i]) {
        if (Math.abs(center - peak) > 2) continue;
        coordinates.push(center);
        widths.push(thickness);
        if (!visible[tangent - tangentOffset]) support++;
        visible[tangent - tangentOffset] = 1;
      }
    }
    if (!support) continue;
    const intervals = runs(visible.length, (i) => visible[i]);
    const longest = Math.max(...intervals.map(([a, b]) => b - a));
    if (longest < config.min_fragment_length) continue;
    const fragments = intervals.filter(([a, b]) => b - a >= config.min_fragment_length)
      .map(([a, b]) => [a + tangentOffset, b + tangentOffset]);
    observations.push({coordinate: median(coordinates), width: median(widths), support,
      longest_fragment: longest, fragments});
  }
  return observations;
}

function nearest(values, target) {
  let best;
  let distance = Infinity;
  for (const value of values) {
    const error = Math.abs(value - target);
    if (error < distance) {
      distance = error;
      best = value;
    }
  }
  return best;
}

function axisEvidence(observations, count, origin, pitch, tolerance) {
  const points = [];
  for (let index = 1; index < count; index++) {
    const expected = origin + index * pitch;
    let picked;
    let error = Infinity;
    for (const observation of observations) {
      const distance = Math.abs(observation.coordinate - expected);
      if (distance < error) {
        error = distance;
        picked = observation;
      }
    }
    if (error <= tolerance) points.push({index, observation: picked});
  }
  return points;
}

function refineAxis(points) {
  // 最小化按各条线的可见像素数加权的平方误差。
  let weight = 0;
  let indexSum = 0;
  let positionSum = 0;
  for (const {index, observation} of points) {
    weight += observation.support;
    indexSum += observation.support * index;
    positionSum += observation.support * observation.coordinate;
  }
  const meanIndex = indexSum / weight;
  const meanPosition = positionSum / weight;
  let cross = 0;
  let variance = 0;
  for (const {index, observation} of points) {
    const delta = index - meanIndex;
    cross += observation.support * delta * (observation.coordinate - meanPosition);
    variance += observation.support * delta * delta;
  }
  const pitch = cross / variance;
  return [meanPosition - meanIndex * pitch, pitch];
}

function fitAxis(observations, count, extent, pitchMin, pitchMax, originMin, originMax, config) {
  if (observations.length < config.min_observed_lines) return [];
  const pitches = [];
  const inside = (origin, pitch) =>
    pitch >= pitchMin && pitch <= pitchMax && origin >= originMin && origin <= originMax && origin + count * pitch <= extent;
  for (let i = 0; i < observations.length; i++) {
    for (let j = i + 1; j < observations.length; j++) {
      const distance = observations[j].coordinate - observations[i].coordinate;
      for (let steps = 1; steps < count; steps++) {
        const pitch = distance / steps;
        if (pitch >= pitchMin && pitch <= pitchMax && !pitches.some((prior) => Math.abs(prior - pitch) < 0.4)) pitches.push(pitch);
      }
    }
  }
  const candidates = [];
  for (const pitch of pitches) {
    const tolerance = Math.max(2, pitch * config.fit_tolerance_fraction);
    for (const {coordinate} of observations) {
      for (let index = 1; index < count; index++) {
        const origin = coordinate - index * pitch;
        if (!inside(origin, pitch)) continue;
        let points = axisEvidence(observations, count, origin, pitch, tolerance);
        if (points.length < config.min_observed_lines) continue;
        let [x, p] = refineAxis(points);
        if (!inside(x, p)) continue;
        for (let pass = 0; pass < 2; pass++) {
          points = axisEvidence(observations, count, x, p, tolerance);
          if (points.length < config.min_observed_lines) break;
          [x, p] = refineAxis(points);
        }
        if (points.length < config.min_observed_lines || !inside(x, p)) continue;
        const residual = Math.max(...points.map(({index, observation}) =>
          Math.abs(observation.coordinate - (x + index * p))));
        if (residual > tolerance) continue;
        const selected = points.map(({observation}) => observation);
        const score = sum(selected.map(({support}) => support)) / (count - 1);
        const duplicate = candidates.findIndex((candidate) =>
          Math.abs(x - candidate.origin) < tolerance && Math.abs(p - candidate.pitch) * count < tolerance);
        if (duplicate !== -1) {
          if (candidates[duplicate].score >= score) continue;
          candidates.splice(duplicate, 1);
        }
        candidates.push({origin: x, pitch: p, gap: median(selected.map(({width}) => width)), score,
          observed_lines: selected.length, residual_max: residual, observations: selected,
          indices: points.map(({index}) => index)});
      }
    }
  }
  return candidates.sort((a, b) => b.score - a.score).slice(0, config.max_axis_candidates);
}

function gridBounds({x, y, pitch_x: px, pitch_y: py, gap_x: gx, gap_y: gy}) {
  return {left: x, top: y, right: (x + 6 * px) + (px - gx), bottom: (y + 5 * py) + (py - gy)};
}

function whiteCoverage(mask, width, height, [left, top, right, bottom]) {
  const l = Math.max(0, Math.ceil(left - 0.5));
  const t = Math.max(0, Math.ceil(top - 0.5));
  const r = Math.min(width, Math.ceil(right - 0.5));
  const b = Math.min(height, Math.ceil(bottom - 0.5));
  if (r <= l || b <= t) return 0;
  let count = 0;
  for (let y = t; y < b; y++) {
    const offset = y * width;
    for (let x = l; x < r; x++) count += mask[offset + x];
  }
  return count / ((r - l) * (b - t));
}

function outerSupport(mask, width, height, bounds) {
  return Object.fromEntries(Object.keys(bounds).map((side) => {
    const values = [];
    for (let offset = -2; offset <= 2; offset++) {
      const coordinate = bounds[side] + offset;
      const region = side === "left" || side === "right"
        ? [coordinate - 0.5, bounds.top, coordinate + 0.5, bounds.bottom]
        : [bounds.left, coordinate - 0.5, bounds.right, coordinate + 0.5];
      values.push(whiteCoverage(mask, width, height, region));
    }
    return [side, Math.max(...values)];
  }));
}

function supplementalBands(mask, width, height, count, origin, pitch, vertical, fraction) {
  const result = [];
  for (let index = 0; index < count; index++) {
    const a = Math.max(0, Math.trunc(origin + (index + 0.2) * pitch));
    const b = Math.min(vertical ? height : width, Math.trunc(origin + (index + 0.8) * pitch));
    if (b <= a) continue;
    for (const {start, end} of whiteBands(mask, width, height, vertical, a, b, fraction)) {
      result.push({start, end, window: [a, b], [vertical ? "row" : "col"]: index + 1});
    }
  }
  return result;
}

function coarseMatches(count, origin, pitch, gap, bands) {
  const starts = bands.map(({end}) => end);
  const ends = bands.map(({start}) => start);
  const tolerance = Math.max(3, pitch * 0.07);
  const choices = [];
  for (let first = 0; first < count; first++) {
    const start = origin + first * pitch;
    const a = nearest(starts, start);
    if (a == null || Math.abs(a - start) > tolerance) continue;
    for (let last = first; last < count; last++) {
      const end = origin + (last + 1) * pitch - gap;
      const z = nearest(ends, end);
      if (z == null || Math.abs(z - end) > tolerance) continue;
      choices.push({first, last, start: a, end: z, count: last - first + 1,
        error: Math.abs(a - start) + Math.abs(z - end)});
    }
  }
  return choices.sort((a, b) => b.count - a.count || a.error - b.error).slice(0, 4);
}

function alignCoarseBox(grid, bounds, bands, mask, width, height, config) {
  const {x, y, pitch_x: px, pitch_y: py, gap_x: gx, gap_y: gy} = grid;
  const {left, top, right, bottom} = bounds;
  const supplemental = {
    vertical: supplementalBands(mask, width, height, 6, y, py, true, config.white_fraction),
    horizontal: supplementalBands(mask, width, height, 7, x, px, false, config.white_fraction),
  };
  const xMatches = coarseMatches(7, x, px, gx, [...bands.vertical, ...supplemental.vertical]);
  const yMatches = coarseMatches(6, y, py, gy, [...bands.horizontal, ...supplemental.horizontal]);
  const choices = [];
  for (const xm of xMatches) {
    for (const ym of yMatches) {
      const regions = [
        ["left", xm.first, [left, top, x + xm.first * px - gx / 2, bottom]],
        ["right", 6 - xm.last, [x + (xm.last + 1) * px - gx / 2, top, right, bottom]],
        ["top", ym.first, [left, top, right, y + ym.first * py - gy / 2]],
        ["bottom", 5 - ym.last, [left, y + (ym.last + 1) * py - gy / 2, right, bottom]],
      ];
      const expansions = regions.filter(([, cells]) => cells).map(([side, cells, region]) =>
        ({side, cells, bounds: region, white_fraction: whiteCoverage(mask, width, height, region)}));
      if (expansions.some(({white_fraction: fraction}) => fraction < config.min_expansion_white_fraction)) continue;
      choices.push({box: {left: xm.start, top: ym.start, right: xm.end, bottom: ym.end},
        rows: ym.count, cols: xm.count, expansions, alignment_error: xm.error / px + ym.error / py,
        supplemental_scan_bands: supplemental});
    }
  }
  return choices.sort((a, b) => b.rows * b.cols - a.rows * a.cols || a.alignment_error - b.alignment_error)[0];
}

function lineCoverages(fit, start, end) {
  return fit.observations.map(({fragments}) =>
    sum(fragments.map(([a, b]) => Math.max(0, Math.min(b, end) - Math.max(a, start)))) / (end - start));
}

function equivalent(a, b) {
  return Math.max(Math.abs(a.x - b.x) / a.pitch_x, Math.abs(a.y - b.y) / a.pitch_y,
    7 * Math.abs(a.pitch_x - b.pitch_x) / a.pitch_x, 6 * Math.abs(a.pitch_y - b.pitch_y) / a.pitch_y) < 0.10;
}

export function locateBoard(pixels, width, height, config) {
  const started = performance.now();
  const [red, green, blue] = config.background_rgb;
  const mask = backgroundMask(pixels, width, height, red, green, blue, config.color_threshold);
  const bands = scanBands(mask, width, height, config);
  const layout = config.layout;
  const roi = [Math.trunc(0.02 * width), Math.trunc(config.scan_top_fraction * height),
    Math.trunc(0.98 * width), Math.trunc((1 - layout.min_bottom_margin_fraction) * height)];
  const vertical = gapObservations(mask, width, height, roi, true, config);
  const horizontal = gapObservations(mask, width, height, roi, false, config);
  const minPitch = layout.min_width_fraction * width / 7;
  const maxPitch = width / 7;
  const aspect = layout.max_cell_aspect + 0.05;
  const xFits = fitAxis(vertical, 7, width, minPitch, maxPitch, 0, (1 - layout.min_width_fraction) * width, config);
  const yFits = fitAxis(horizontal, 6, height, minPitch / aspect, maxPitch * aspect,
    layout.min_top_fraction * height, layout.max_top_fraction * height, config);
  const candidates = [];
  const rejected = {};
  const reject = (reason) => { rejected[reason] = (rejected[reason] ?? 0) + 1; };
  for (const xf of xFits) {
    for (const yf of yFits) {
      const grid = {x: xf.origin + xf.gap / 2, y: yf.origin + yf.gap / 2,
        pitch_x: xf.pitch, pitch_y: yf.pitch, gap_x: xf.gap, gap_y: yf.gap};
      if (grid.x + 7 * xf.pitch - xf.gap > width || grid.y + 6 * yf.pitch - yf.gap > height
        || grid.x < 0 || grid.y < 0 || xf.gap <= 0 || yf.gap <= 0 || xf.gap >= xf.pitch || yf.gap >= yf.pitch) continue;
      const bounds = gridBounds(grid);
      const boardWidth = bounds.right - bounds.left;
      const boardHeight = bounds.bottom - bounds.top;
      const margin = (height - bounds.bottom) / height;
      const right = width - bounds.right;
      const cellWidth = xf.pitch - xf.gap;
      const cellHeight = yf.pitch - yf.gap;
      if (boardWidth / width < layout.min_width_fraction || Math.max(cellWidth, cellHeight) / Math.min(cellWidth, cellHeight) > layout.max_cell_aspect
        || Math.max(bounds.left, right) > layout.max_margin_ratio * Math.min(bounds.left, right)
        || boardHeight / height <= layout.min_height_fraction || boardHeight / height >= layout.max_height_fraction
        || margin < layout.min_bottom_margin_fraction || margin > layout.max_bottom_margin_fraction) {
        reject("LAYOUT_RANGE_MISMATCH");
        continue;
      }
      const vc = lineCoverages(xf, bounds.top, bounds.bottom);
      const hc = lineCoverages(yf, bounds.left, bounds.right);
      if (vc.filter((value) => value * boardHeight >= config.min_fragment_length).length < config.min_observed_lines
        || hc.filter((value) => value * boardWidth >= config.min_fragment_length).length < config.min_observed_lines) {
        reject("LOCAL_GAP_SUPPORT_INSUFFICIENT");
        continue;
      }
      const coarse = alignCoarseBox(grid, bounds, bands, mask, width, height, config);
      if (!coarse) {
        reject("NO_SCAN_BOX_OR_EXPANSION_SUPPORT");
        continue;
      }
      const peripheral = outerSupport(mask, width, height, bounds);
      if (Math.min(...Object.values(peripheral)) < 0.75) {
        reject("OUTER_BACKGROUND_INSUFFICIENT");
        continue;
      }
      const score = sum(vc) / 6 + sum(hc) / 5 + 0.5 * (xf.observed_lines / 6 + yf.observed_lines / 5)
        + 0.5 * sum(Object.values(peripheral)) / 4 - 0.15 * coarse.alignment_error;
      const duplicate = candidates.findIndex((prior) => equivalent(grid, prior.grid));
      if (duplicate !== -1) {
        if (candidates[duplicate].score >= score) continue;
        candidates.splice(duplicate, 1);
      }
      candidates.push({grid, score, evidence: {vertical_fit: xf, horizontal_fit: yf,
        outer_background: peripheral, coarse, vertical_line_coverages: vc, horizontal_line_coverages: hc}});
    }
  }
  candidates.sort((a, b) => b.score - a.score);
  return {candidates: candidates.slice(0, config.max_candidates), diagnostics: {
    scan_bands: bands, roi, vertical_observations: vertical, horizontal_observations: horizontal,
    vertical_hypotheses: xFits.length, horizontal_hypotheses: yFits.length, rejected_counts: rejected,
    search_complete: false,
  }, timing_ms: performance.now() - started};
}

// 生成组件后续阶段读取的原图网格，包含实际边缘和格缝中心。
function gridDocument(grid, evidence) {
  const rows = 6;
  const cols = 7;
  const {x, y, pitch_x: px, pitch_y: py, gap_x: gx, gap_y: gy} = grid;
  const width = px - gx;
  const height = py - gy;
  const bounds = gridBounds(grid);
  const xLines = [x, ...Array.from({length: cols - 1}, (_, i) => x + (i + 1) * px - gx / 2), bounds.right];
  const yLines = [y, ...Array.from({length: rows - 1}, (_, i) => y + (i + 1) * py - gy / 2), bounds.bottom];
  const cells = [];
  for (let row = 0; row < rows; row++) {
    for (let col = 0; col < cols; col++) {
      const left = x + col * px;
      const top = y + row * py;
      const right = left + width;
      const bottom = top + height;
      cells.push({row: row + 1, col: col + 1, width, height, bounds: {left, top, right, bottom},
        lattice_bounds: {left: xLines[col], top: yLines[row], right: xLines[col + 1], bottom: yLines[row + 1]},
        center: {x: (left + right) / 2, y: (top + bottom) / 2}});
    }
  }
  const gaps = [];
  for (const [axis, count, fit] of [["vertical", cols, evidence.vertical_fit], ["horizontal", rows, evidence.horizontal_fit]]) {
    for (let i = 1; i < count; i++) {
      const region = axis === "vertical" ? {left: x + (i - 1) * px + width, right: x + i * px}
        : {top: y + (i - 1) * py + height, bottom: y + i * py};
      const observation = fit.observations[fit.indices.indexOf(i)] ?? null;
      gaps.push({axis, index: i, bounds: {...bounds, ...region}, observation,
        center_source: observation ? "observed-fit" : "equal-spacing-inference",
        width_source: "shared-median-of-observed-strips"});
    }
  }
  return {board: {
    rows, cols, origin: {x, y}, pitch_x: px, pitch_y: py, gap_width_x: gx, gap_width_y: gy,
    cell_width: width, cell_height: height, bounds, content_bounds: {...bounds},
    cell_size_scope: "uniform-all-cells", bounds_source: "uniform-cells-and-internal-gaps",
    x_lines: xLines, y_lines: yLines,
  }, cells, gaps};
}

function ranges(document, width, height, layout) {
  const {left, top, right, bottom} = document.board.bounds;
  const marginRight = width - right;
  const small = Math.min(left, marginRight);
  const big = Math.max(left, marginRight);
  const margin = small > 0 ? big / small : (big === 0 ? 1 : null);
  const aspect = Math.max(...document.cells.map(({bounds}) => {
    const w = bounds.right - bounds.left;
    const h = bounds.bottom - bounds.top;
    return Math.max(w, h) / Math.min(w, h);
  }));
  const specifications = [
    ["BOARD_WIDTH_FRACTION", (right - left) / width, layout.min_width_fraction, 1, true],
    ["BOARD_HEIGHT_FRACTION", (bottom - top) / height, layout.min_height_fraction, layout.max_height_fraction, false],
    ["CELL_ASPECT_RATIO", aspect, 1, layout.max_cell_aspect, true],
    ["SIDE_MARGIN_RATIO", margin, 1, layout.max_margin_ratio, true],
    ["BOARD_TOP_FRACTION", top / height, layout.min_top_fraction, layout.max_top_fraction, true],
    ["BOTTOM_MARGIN_FRACTION", (height - bottom) / height, layout.min_bottom_margin_fraction, layout.max_bottom_margin_fraction, true],
  ];
  const reasons = [];
  const checks = specifications.map(([criterion, value, minimum, maximum, inclusive]) => {
    const valid = value !== null && (inclusive ? minimum <= value && value <= maximum : minimum < value && value < maximum);
    if (!valid) reasons.push(criterion + "_OUT_OF_RANGE");
    return {criterion, value, minimum, maximum, inclusive, status: valid ? "pass" : "fail"};
  });
  return {version: "geometry-range-v4", parameters: layout, image: {width, height}, checks, reasons,
    status: reasons.length ? "fail" : "pass"};
}

export function recognizeBoard(pixels, width, height, config) {
  const started = performance.now();
  const detection = locateBoard(pixels, width, height, config);
  const candidates = detection.candidates.map(({grid, score, evidence}, index) => {
    const document = gridDocument(grid, evidence);
    return {id: index + 1, ...document, score, evidence, verification: ranges(document, width, height, config.layout)};
  });
  const passed = candidates.filter((candidate) => candidate.verification.status === "pass");
  const gap = passed.length > 1 ? passed[0].score - passed[1].score : null;
  const selected = passed.length && (gap === null || gap >= config.ambiguity_gap) ? passed[0] : null;
  const status = selected ? "ok" : (passed.length ? "ambiguous" : "not_found");
  return {schema_version: 4, status, image: {width, height, coordinate_system: "source-pixel-edges"},
    board: selected?.board ?? null, cells: selected?.cells ?? [], gaps: selected?.gaps ?? [],
    candidates, diagnostics: detection.diagnostics, selection: {candidate_id: selected?.id ?? null, runner_up_gap: gap},
    timing_ms: {detection: detection.timing_ms, analysis: performance.now() - started},
    verification: selected?.verification ?? {status: "not_applicable", reasons: ["NO_CONFIRMED_BOARD"]},
    reasons: selected ? [] : [passed.length ? "COMPETING_COLOR_GRID_HYPOTHESES" : "NO_SUPPORTED_COLOR_GRID"]};
}
