// 固定朝向占格和 APK 整数计分。2026-12-02

import {blockedNoticeMessage} from "../recognition/awakening-notice.js";

export const objectives = ["resonance", "attack", "defense", "health"];
export const scoreScale = 100_000_000;
const rateScale = 10_000n;
const elements = ["金", "木", "水", "火", "土", "雷", "邪", "体"];
const bits = new Map(elements.map((element, index) => [element, 1 << (index + 1)]));
const weapons = ["兵", "剑", "乐", "异", "御", "枪", "刀", "锤", "幡", "斗"];
const attributes = {attack: ["攻击力", 2004], defense: ["防御", 2005], health: ["生命值", 2006]};
const directions = [[-1, 0], [1, 0], [0, -1], [0, 1]];
export const compareCells = ([row, col], [otherRow, otherCol]) => row - otherRow || col - otherCol;
export const bitAt = (row, col, cols) => 1n << BigInt((row - 1) * cols + col - 1);

export function bitCount(mask) {
  let count = 0;
  for (; mask; mask &= mask - 1n) count++;
  return count;
}

/**
 * 读取归一化的格状态，并在副本里应用手动扩格。
 * < Last Update @ 2026-12-04 00:23:54 >
 *
 * CHANGELOG
 *   - 2026-12-04 校验原截图的锁格坐标和重复选择。
 */
export function boardCellStates(recognition, unlockedCells = []) {
  const board = recognition.board;
  const legacy = !("cell_state_version" in board) && "catalog" in recognition;
  const cells = board.cells.map((cell) => {
    let state = cell.state;
    if (legacy && "state_template_rmse" in cell) {
      if (state === "available_empty") state = "unavailable";
      else if (state === "unavailable" && cell.subtype === "unavailable") state = "available_empty";
    }
    return {...cell, state};
  });
  if (!Array.isArray(unlockedCells)) throw new Error("手动扩格应为格坐标列表");
  const locked = new Map(cells.filter(({state}) => state === "unavailable")
    .map((cell) => [`${cell.row},${cell.col}`, cell]));
  for (const position of unlockedCells) {
    const cell = Array.isArray(position) && position.length === 2 && position.every(Number.isInteger)
      && locked.get(position.join(","));
    if (!cell || cell.state !== "unavailable") throw new Error("手动扩格只能选择原截图中的不可用格，每格只能选择一次");
    cell.state = "available_empty";
  }
  return cells;
}

function placementsFor(shape, rows, cols, allowed, expandable, budget) {
  const height = Math.max(...shape.map(([row]) => row)) + 1;
  const width = Math.max(...shape.map(([, col]) => col)) + 1;
  const placements = [];
  for (let top = 1; top <= rows - height + 1; top++) {
    for (let left = 1; left <= cols - width + 1; left++) {
      const cells = shape.map(([row, col]) => [top + row, left + col]);
      const mask = cells.reduce((value, [row, col]) => value | bitAt(row, col, cols), 0n);
      if ((mask & ~allowed) || bitCount(mask & expandable) > budget) continue;
      let neighbors = 0n;
      for (const [row, col] of cells) {
        for (const [dy, dx] of directions) {
          const y = row + dy;
          const x = col + dx;
          if (y >= 1 && y <= rows && x >= 1 && x <= cols) neighbors |= bitAt(y, x, cols);
        }
      }
      placements.push({mask, neighbors: neighbors & allowed & ~mask, cells});
    }
  }
  return placements;
}

function sameConfig(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => Object.hasOwn(b, key) && sameConfig(a[key], b[key]));
}

export function loadScene(recognition, catalog, options = {}) {
  const {hidden = [], additions = [], expansionBudget = 0, unlockedCells = []} = options;
  if (recognition.schema_version !== 1 || catalog.schema_version !== 1) {
    throw new Error("不支持的识别结果或目录版本");
  }
  const notice = blockedNoticeMessage(recognition.board.awakening_notice);
  if (notice) throw new Error(notice);
  if (recognition.verification.status !== "pass") throw new Error("识别结果有未通过校核的项目，请先确认棋盘和装备 ID");
  const {board, inside, outside} = recognition;
  const validRegion = ({status, reasons}) => status === "ok" ||
    (reasons?.length && reasons.every((reason) => reason === "AWAKENING_LEVEL_UNRESOLVED"));
  if (recognition.status !== "ok" && (board.status !== "ok" || !validRegion(inside) || !validRegion(outside))) {
    throw new Error("识别结果有待确认的棋盘或装备，请先完成识别校核");
  }
  const {rows, cols} = board.board;
  if (rows < 1 || cols < 1 || rows * cols > 64) throw new Error("棋盘必须有 1～64 格");
  const cells = boardCellStates(recognition, unlockedCells);
  if (cells.length !== rows * cols ||
      new Set(cells.map(({row, col}) => `${row},${col}`)).size !== cells.length) {
    throw new Error("棋盘格坐标必须完整且唯一");
  }
  let available = 0n;
  let occupied = 0n;
  for (const {row, col, state} of cells) {
    if (!Number.isInteger(row) || row < 1 || row > rows || !Number.isInteger(col) || col < 1 || col > cols) {
      throw new Error("棋盘格坐标必须完整且唯一");
    }
    const bit = bitAt(row, col, cols);
    if (state === "occupied" || state === "available_empty") {
      available |= bit;
      if (state === "occupied") occupied |= bit;
    } else if (state !== "unavailable") throw new Error(`非法棋盘状态 ${state}`);
  }
  const locked = ((1n << BigInt(rows * cols)) - 1n) ^ available;
  if (!Number.isInteger(expansionBudget) || expansionBudget < 0 || expansionBudget > bitCount(locked)) {
    throw new Error(`允许扩展的格数应为 0～${bitCount(locked)} 的整数`);
  }
  const expandable = expansionBudget ? locked : 0n;
  const entries = new Map(catalog.equipment.flatMap((family) => family.grades.map((grade) => [grade.id, {family, grade}])));
  const originals = new Map([...inside.equipment, ...outside.equipment].map((item) => [item.instance_id, item]));
  const supplemental = additions.map(({id, equipment_id, source_id}) => {
    const entry = entries.get(equipment_id);
    const source = source_id == null ? null : originals.get(source_id);
    if (!entry || (source_id != null && source?.equipment_id !== equipment_id)) {
      throw new Error("新增装备或复制件的配置无效");
    }
    return {instance_id: id, equipment_id, metadata: {...entry.family, ...entry.grade},
      shape: entry.family.cells, awakening: {level: source ? source.awakening.level : 0}};
  });
  const items = [];
  const seen = new Set();
  const excluded = new Set(hidden);
  const warnings = [];
  const placements = new Map();
  const copyCounts = new Map();
  const teachers = new Map();
  const estimates = {};
  let owned = 0n;
  for (const [region, records] of [["inside", inside.equipment], ["outside", outside.equipment], ["added", supplemental]]) {
    for (const record of records) {
      const {instance_id: id, equipment_id: identifier, metadata} = record;
      if (seen.has(id) || !entries.has(identifier)) throw new Error(`无效的装备实例或配置 ID ${id} / ${identifier}`);
      seen.add(id);
      const {family, grade} = entries.get(identifier);
      for (const [config, keys] of [[family, ["kind", "cells", "element", "types"]], [grade, ["stats", "resonance"]]]) {
        if (keys.some((key) => !sameConfig(metadata?.[key], config[key]))) {
          throw new Error(`当前目录与识别使用的装备配置不一致 ${identifier}`);
        }
      }
      const shape = [...family.cells].sort(compareCells);
      const key = JSON.stringify(shape);
      if (key !== JSON.stringify([...record.shape].sort(compareCells))) throw new Error(`识别格形与 APK 不一致 ${id}`);
      if (!placements.has(key)) placements.set(key, placementsFor(shape, rows, cols, available | expandable, expandable, expansionBudget));
      const legal = placements.get(key);
      let original = -1;
      if (region === "inside") {
        const originalCells = JSON.stringify([...record.cells].sort(compareCells));
        original = legal.findIndex(({cells}) => JSON.stringify(cells) === originalCells);
        if (original < 0 || ((owned | ~available) & legal[original].mask)) throw new Error(`原布局占格不合法 ${id}`);
        owned |= legal[original].mask;
      }
      const red = family.kind === "red";
      if (red) {
        const count = (copyCounts.get(family.name) ?? 0) + 1;
        copyCounts.set(family.name, count);
        if (region === "added" && count > 2) throw new Error(`同名红装「${family.name}」最多 2 件`);
      }
      if (excluded.has(id)) continue;
      const level = red ? record.awakening.level : 0;
      const skills = new Map(grade.equipment_skills.map((skill) => [skill.id, skill]));
      const effects = [];
      let teacher = null;
      if (red) {
        if (level !== null && (!Number.isInteger(level) || level < 0 || level > 5)) throw new Error(`觉醒等级应为 0～5 ${id}`);
        if (level === null) warnings.push(`${id} ${family.name} 的红装觉醒等级待确认，暂按 0 计`);
        if (family.teacher_star_config.length !== 1) throw new Error(`红装缺少唯一的来源长老 ${identifier}`);
        teacher = family.teacher_star_config[0];
        const former = teachers.get(teacher.teacher_id);
        teachers.set(teacher.teacher_id, {config: teacher, count: (former?.count ?? 0) + 1});
        let awakened = [];
        for (const row of family.awakening) {
          if (row.level > (level ?? 0)) continue;
          for (const effect of row.effects) {
            if (effect.type === 2) awakened = effect.equipment_skills;
            else effects.push(effect);
          }
        }
        for (const skill of awakened) skills.set(skill.id, skill);
      }
      items.push({id, identifier, name: family.name, source: region, element: family.element, types: family.types,
        shape, grade: grade.grade, resonance: grade.resonance, stats: grade.stats, level, teacherId: teacher?.teacher_id ?? null,
        skills: [...skills.values()], effects, placements: legal, original});
    }
  }
  if (owned !== occupied) throw new Error("原布局的装备占格与棋盘状态不一致");
  if ([...excluded].some((id) => !seen.has(id))) throw new Error("待隐藏装备不属于当前装备池");
  for (const [id, {config, count}] of teachers) {
    const {name, quality} = config;
    const level = count === 1 ? 1 : count === 2 ? ({4: 3, 3: 5}[quality] ?? null) : null;
    if (level === null) warnings.push(`${name} 的 ${count} 件红装缺少星级估算规则，加成暂按 0%`);
    estimates[id] = {name, quality, count, estimated_stars: level,
      attribute_bonus_percent: level === null ? 0 : config.levels[level].attribute_bonus_percent};
  }
  return {rows, cols, available, expandable, expansionBudget, items, teachers: estimates, warnings};
}

function percentRate(value) {
  const [integer, fractional = ""] = String(value).split(".");
  return BigInt(integer) * 100n + BigInt(fractional.padEnd(2, "0").slice(0, 2));
}

export function compileScoring(scene, objective) {
  const attribute = attributes[objective];
  if (!objectives.includes(objective)) throw new Error(`未知优化目标 ${objective}`);
  const units = [];
  const base = [];
  const rules = [];
  const auras = [];
  for (const item of scene.items) {
    let selfRate = 0n;
    const itemAuras = [];
    const [label, statCode] = attribute ?? [];
    const teacher = attribute && scene.teachers[item.teacherId];
    const rate = teacher ? percentRate(teacher.attribute_bonus_percent) : 0n;
    for (const effect of attribute ? item.effects : []) {
      const args = effect.parameters;
      if (effect.type === 3) {
        for (let i = 1; i + 1 < args.length; i += 3) if (args[i] === statCode) selfRate += BigInt(args[i + 1]);
      } else if (effect.type === 4 || effect.type === 5) itemAuras.push([effect.type, ...args]);
    }
    const weighted = BigInt(attribute ? item.stats[label] : item.resonance) * (rateScale + rate);
    auras.push(itemAuras);
    units.push(weighted);
    base.push(weighted * (rateScale + selfRate));
    rules.push(item.skills.flatMap((skill) => {
      if (![1005, 1006, 1007, 1008].includes(skill.type)) throw new Error(`不支持的装备相邻被动类型 ${skill.type}`);
      const args = skill.parameters;
      let rate = 0n;
      if (attribute) {
        for (let i = 1; i + 1 < args.length; i += 2) if (args[i] === statCode) rate += BigInt(args[i + 1]);
      } else {
        const amounts = [...skill.description.matchAll(/(\d+(?:\.\d+)?)\s*[%％]/gu)];
        if (amounts.length !== 1) throw new Error(`装备相邻被动 ${skill.id} 缺少唯一的加成比例`);
        rate = percentRate(amounts[0][1]);
      }
      const target = args[0] ?? [...bits].reduce((mask, [element, bit]) =>
        skill.description.includes(`相邻${element}系`) ? mask | bit : mask, 0);
      if (rate && !target) throw new Error(`装备相邻被动 ${skill.id} 缺少目标属性`);
      return rate ? [{self: skill.type === 1005 || skill.type === 1007, target, rate}] : [];
    }));
  }
  const size = scene.items.length;
  const adjacent = Array.from({length: size}, () => Array(size).fill(0n));
  const bag = Array.from({length: size}, () => Array(size).fill(0n));
  for (let source = 0; source < size; source++) {
    for (let target = 0; target < size; target++) {
      if (source === target) continue;
      const item = scene.items[target];
      const edge = rules[source].reduce((gain, rule) => (bits.get(item.element) & rule.target)
        ? gain + units[rule.self ? source : target] * rule.rate : gain, 0n);
      const global = auras[source].reduce((gain, [kind, match, rate]) =>
        (kind === 4 ? item.types.includes(weapons[match - 1]) : elements[match - 1] === item.element)
          ? gain + units[target] * BigInt(rate) : gain, 0n);
      adjacent[source][target] += edge;
      adjacent[target][source] += edge;
      bag[source][target] += global;
      bag[target][source] += global;
    }
  }
  return {base, adjacent, bag};
}

export function evaluate(scene, scoring, choices) {
  if (choices.length !== scene.items.length) throw new Error("摆放结果的实例数量不匹配");
  let area = 0;
  let occupied = 0n;
  let score = 0n;
  const placed = [];
  for (const [i, item] of scene.items.entries()) {
    const choice = choices[i];
    if (choice === -1) continue;
    const position = Number.isInteger(choice) && item.placements[choice];
    if (!position) throw new Error(`无效的平移方案 ${item.id}`);
    if (position.mask & (occupied | ~(scene.available | scene.expandable))) {
      throw new Error(`装备重叠或覆盖不可用格 ${item.id}`);
    }
    occupied |= position.mask;
    if (bitCount(occupied & scene.expandable) > scene.expansionBudget) throw new Error("摆放方案超过扩格预算");
    area += item.shape.length;
    score += scoring.base[i];
    for (const [j, existing] of placed) {
      score += scoring.bag[i][j];
      if (position.neighbors & existing.mask) score += scoring.adjacent[i][j];
    }
    placed.push([i, position]);
  }
  return {score, area};
}
