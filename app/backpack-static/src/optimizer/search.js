// 在浏览器编排搜索、转发位板进度并复算最终结果。2026-12-03

import {bitAt, bitCount, boardCellStates, compareCells, compileScoring, evaluate, loadScene, objectives, scoreScale} from "./scoring.js";

const PACKING_MODE = 4;

function runBitboard(solver, scene, scoring, seconds, mode, onProgress) {
  const original = scene.items.map((item) => item.original);
  const exact = mode >= 2;
  const fillFirst = mode === 0 || mode === 3 || mode === PACKING_MODE;
  const terminal = exact ? "time_limit" : "heuristic";
  if (!original.length) return {choices: original, status: exact ? "optimal" : terminal,
    nodes: 0, trials: 0, upper: exact ? 0n : null};
  const seed = 1;
  const lines = [`${mode} ${scene.items.length} ${scene.available} ${Math.max(1, Math.floor(seconds * 1000))} ${seed} ${scene.expandable} ${scene.expansionBudget}`];
  const groups = new Map();
  const shapes = new Map();
  for (const [i, item] of scene.items.entries()) {
    const key = `${item.identifier},${item.level}`;
    const shape = JSON.stringify(item.shape);
    if (!groups.has(key)) groups.set(key, groups.size);
    if (!shapes.has(shape)) shapes.set(shape, shapes.size);
    const itemLine = `${item.shape.length} ${scoring.base[i]} ${groups.get(key)} ${shapes.get(shape)} ${item.original} ${item.placements.length}`;
    lines.push(mode === PACKING_MODE ? `${itemLine} ${item.grade}` : itemLine);
    for (const {mask, neighbors} of item.placements) lines.push(`${mask} ${neighbors}`);
  }
  for (const table of [scoring.adjacent, scoring.bag]) {
    for (const row of table) lines.push(row.join(" "));
  }
  let result;
  let callbackError;
  solver.onLine = (line) => {
    if (callbackError) return;
    try {
      const [kind, ...fields] = line.trim().split(/\s+/u);
      if (kind === "progress") {
        const [nodes, trials, ...choices] = fields.map(Number);
        evaluate(scene, scoring, choices);
        onProgress?.({choices, status: terminal, nodes, trials, upper: null});
      } else if (kind === "result") {
        const [code, nodes, trials] = fields.slice(0, 3).map(Number);
        if (!(exact ? [0, 1] : [2]).includes(code)) throw new Error("浏览器位板返回未知状态");
        result = {choices: fields.slice(4).map(Number), status: code === 1 ? "optimal" : terminal,
          nodes, trials, upper: exact ? BigInt(fields[3]) : null};
      } else throw new Error("浏览器位板返回未知记录");
    } catch (error) {
      callbackError = error;
    }
  };
  try {
    const status = solver.ccall("laozu_solve", "number", ["string"], [lines.join("\n") + "\n"]);
    if (callbackError) throw callbackError;
    if (status !== 0 || !result) throw new Error("浏览器位板未返回有效结果");
  } finally {
    solver.onLine = null;
  }
  const baseline = evaluate(scene, scoring, original);
  const found = evaluate(scene, scoring, result.choices);
  let worse = fillFirst
    ? found.area < baseline.area || (found.area === baseline.area && found.score < baseline.score)
    : found.score < baseline.score || (found.score === baseline.score && found.area < baseline.area);
  if (mode === PACKING_MODE) {
    const gradeDiff = [0, 0, 0, 0, 0, 0];
    for (const [i, item] of scene.items.entries()) {
      gradeDiff[item.grade] += Number(result.choices[i] >= 0) - Number(original[i] >= 0);
    }
    const difference = gradeDiff.slice(2).reverse().find((value) => value !== 0);
    if (difference !== undefined) worse = difference < 0;
  }
  if (worse || (result.upper !== null &&
      (result.upper < found.score || (result.status === "optimal" && result.upper !== found.score)))) {
    throw new Error("浏览器位板返回的方案或上界不合法");
  }
  return result;
}

const PACK_ITEM_RESONANCE_WEIGHT = 6;

/**
 * 先求全装和最少扩格，放不全时先比品级，再比占格和加权共鸣。
 * < Last Update @ 2026-12-03 19:50:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 用真实共鸣和每件加权区分同占格方案。
 */
function pack(solver, scene, scoring, seconds, onProgress) {
  const deadline = performance.now() + seconds * 1000;
  const choices = scene.items.map((item) => item.original);
  let fallback = {choices, status: "packing_search", nodes: 0, trials: 0, upper: null};
  if (!choices.length) return {...fallback, status: "packing_complete"};
  const bonus = BigInt(PACK_ITEM_RESONANCE_WEIGHT) * BigInt(scoreScale);
  const weighted = {...scoring, base: scoring.base.map((value) => value + bonus)};
  const minimum = Math.max(0, scene.items.reduce((sum, item) => sum + item.shape.length, 0) - bitCount(scene.available));
  const budgets = [0];
  for (let budget = Math.max(1, minimum); budget <= scene.expansionBudget; budget++) budgets.push(budget);
  let trials = 0;
  let nodes = 0;
  for (const budget of budgets) {
    let remaining = (deadline - performance.now()) / 1000;
    if (remaining <= 0) {
      const status = fallback.choices.every((choice) => choice >= 0) ? "packing_complete" : "packing_time_limit";
      return {...fallback, status, trials, nodes, upper: null};
    }
    const tooSmall = budget < minimum;
    if (tooSmall && budgets.length > 1) remaining = Math.min(remaining, 0.2, seconds / 5);
    const attempt = runBitboard(solver, {...scene, expansionBudget: budget}, weighted, remaining, PACKING_MODE, (progress) => {
      const complete = progress.choices.every((choice) => choice >= 0);
      onProgress?.({choices: budget === 0 || complete ? progress.choices : fallback.choices,
        status: "packing_search", trials: trials + progress.trials, nodes: nodes + progress.nodes, upper: null});
    });
    trials += attempt.trials;
    nodes += attempt.nodes;
    if (attempt.choices.every((choice) => choice >= 0)) {
      return {choices: attempt.choices, status: "packing_complete", trials, nodes, upper: null};
    }
    if (budget === 0) fallback = attempt;
    if (!tooSmall && attempt.status !== "optimal") return {...fallback, status: "packing_time_limit", trials, nodes, upper: null};
  }
  return {...fallback, status: "packing_infeasible", trials, nodes, upper: null};
}

export function layoutReport(scene, models, choices) {
  const grid = Array.from({length: scene.rows}, (_, r) => Array.from({length: scene.cols}, (_, c) =>
    scene.available & bitAt(r + 1, c + 1, scene.cols) ? "." : "#"));
  const placements = [];
  const unplaced = [];
  const expanded = [];
  const scores = Object.fromEntries(objectives.map((objective) => {
    const {score} = evaluate(scene, models[objective], choices);
    return [objective, Number(score) / scoreScale];
  }));
  let area = 0;
  for (const [i, item] of scene.items.entries()) {
    const data = {instance_id: item.id, equipment_id: item.identifier, name: item.name, source: item.source,
      awakening: item.level};
    if (choices[i] < 0) unplaced.push(data);
    else {
      const {cells} = item.placements[choices[i]];
      area += cells.length;
      for (const [r, c] of cells) {
        if (grid[r - 1][c - 1] === "#") expanded.push([r, c]);
        grid[r - 1][c - 1] = item.id;
      }
      placements.push({...data, cells});
    }
  }
  return {grid, placements, unplaced, expanded_cells: expanded.sort(compareCells), scores,
    occupied_cells: area, equipment_count: placements.length};
}

/**
 * 按调整后的棋盘和用户选项选择求解方式。
 * < Last Update @ 2026-12-04 00:23:54 >
 *
 * CHANGELOG
 *   - 2026-12-04 用手动扩格后的可用格选择求解方式，保留截图容量。
 *   - 2026-12-03 支持最优模式先最大化占格数，再最大化所选指标。
 *   - 2026-12-03 有锁格时进入快速装入，并允许使用锁格作为扩格预算。
 */
export function optimize(solver, recognition, catalog, options, onProgress) {
  const started = performance.now();
  const {seconds, hidden, additions, unlocked_cells: unlockedCells = []} = options;
  if (!Number.isFinite(seconds) || seconds < 0.01 || seconds > 3600) throw new Error("搜索预算应为 0.01～3600 秒");
  const states = boardCellStates(recognition, unlockedCells);
  const lockedCount = states.filter(({state}) => state === "unavailable").length;
  const {mode: requestedMode, allow_expansion: allowExpansion, fill_first: fillFirst = false} = options;
  if (!["quick", "deep"].includes(requestedMode)) throw new Error("未知优化模式");
  if (typeof fillFirst !== "boolean") throw new Error("优先满格应为布尔值。");
  if (fillFirst && requestedMode !== "deep") throw new Error("优先满格仅用于最优模式。");
  if (lockedCount && requestedMode !== "quick") throw new Error("当前棋盘有不可用格，仅支持快速装入。");
  if (allowExpansion && !lockedCount) throw new Error("当前棋盘所有格均可用，无需扩格。");
  const mode = lockedCount ? "pack" : requestedMode;
  const objective = mode === "deep" ? options.objective : "resonance";
  if (!objectives.includes(objective)) throw new Error("未知优化目标");
  const expansionBudget = allowExpansion ? lockedCount : 0;
  const scene = loadScene(recognition, catalog, {hidden, additions, expansionBudget, unlockedCells});
  const models = Object.fromEntries(objectives.map((target) => [target, compileScoring(scene, target)]));
  const before = layoutReport(scene, models, scene.items.map(({original}) => original));
  const capacity = bitCount(scene.available);
  const board = {rows: scene.rows, cols: scene.cols, original_available_cells: capacity - unlockedCells.length,
    unlocked_cells: [...unlockedCells].sort(compareCells),
    expansion_budget: expansionBudget};
  const ordering = {quick: ["occupied_cells", "score"],
    deep: fillFirst ? ["occupied_cells", "score"] : ["score", "occupied_cells"],
    pack: ["all_equipment", "fewest_expanded_cells", "higher_grade_counts",
      "occupied_cells", "weighted_resonance_and_count"]}[mode];

  const report = ({choices, status, upper, trials, nodes}) => {
    const after = layoutReport(scene, models, choices);
    return {schema_version: 1, mode, objective, fill_first: fillFirst,
      ...(mode === "pack" ? {packing_item_resonance_weight: PACK_ITEM_RESONANCE_WEIGHT} : {}),
      scoring_model: "apk_equipment_additive_v1", ordering,
      image: recognition.image, before, after, teacher_star_estimates: scene.teachers, warnings: scene.warnings,
      board: {...board, available_cells: capacity + after.expanded_cells.length},
      search: {status, proven_optimal: status === "optimal", minimum_expansion_proven: status === "packing_complete",
        score_upper_bound: upper === null ? null : Number(upper) / scoreScale,
        time_limit_seconds: seconds, elapsed_seconds: Math.round((performance.now() - started) * 10) / 10_000,
        heuristic_trials: trials, nodes, seed: 1}};
  };
  const publish = onProgress && ((value) => onProgress(report(value)));
  const solverMode = mode === "deep" ? (fillFirst ? 3 : 2) : 0;
  const result = mode === "pack" ? pack(solver, scene, models[objective], seconds, publish)
    : runBitboard(solver, scene, models[objective], seconds, solverMode, publish);
  return report(result);
}
