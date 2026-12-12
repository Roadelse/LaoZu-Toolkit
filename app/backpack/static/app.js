// 截图、清单和结果共用当前识别会话。
// 2026-12-04 可直接修改新增装备的品阶，右栏用物品图像显示优化结果。
// 2026-12-02 在物品图像里标记实际扩格。
// 2026-12-03 根据原棋盘的锁格切换快速装入和扩格。
// 2026-12-02 提供扩格预算、空格隐藏快捷键和装备描述。
// 2026-12-02 QQ 原图晚于识别结果到达时补绘装备缩略图。
// 2026-12-01 接入 QQ 截图与快速优化的实时状态。

const el = (id) => document.getElementById(id);
const cellKey = ({row, col}) => `${row},${col}`;
const form = el("optimization-form");
const fileInput = el("file-input");
const state = {
  generation: 0, image: null, objectUrl: null, filename: "", scene: null, result: null, progress: null,
  solveRequest: null,
  phase: null, scanError: "", solveError: "", filter: "all", selected: null,
  selectedCell: null, unlockedCells: new Map(),
  hidden: new Set(), nextAddition: 1, revision: 0, catalog: null,
  catalogIcons: null, maxUpload: 24 * 1024 * 1024,
};
let catalogRequest = null;
let pickerSequence = 0;
const external = {source: null, currentId: null, deferredId: null, snapshot: null, paused: false};
const grades = ["", "绿", "蓝", "紫", "橙", "红", "彩"];
const gradeColors = ["#d4dbc9", "#afcfa5", "#a5c4db", "#c8b6dd", "#e3c68a", "#dc9d8b", "#aed0bd"];
const scoreLabels = {resonance: "共鸣评分", health: "生命估算", attack: "攻击估算", defense: "防御估算"};
const formatter = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 2});
const budgets = {quick: {values: [1, 3, 5, 10, 20], default: 10},
                 deep: {values: [5, 10, 30, 60, 120, 300], default: 60}};

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const document = await response.json().catch(() => null);
  if (!response.ok || !document) {
    throw new Error(document?.error || "服务暂时无法响应，请稍后再试。");
  }
  return document;
}

function setNotice(id, message) {
  const notice = el(id);
  notice.textContent = message;
  notice.hidden = !message;
}

function sourcePreview() {
  const canvas = el("source-canvas");
  const image = state.image;
  const originals = state.scene?.items.filter((item) => item.source !== "added") ?? [];
  el("source-image-wrap").hidden = !image;
  canvas.classList.toggle("selectable", originals.length > 0);
  el("source-empty").hidden = Boolean(image);
  if (!image) return;
  const width = image.naturalWidth;
  const height = image.naturalHeight;
  const scale = Math.min(1, 1600 / Math.max(width, height));
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const ctx = canvas.getContext("2d");
  ctx.scale(canvas.width / width, canvas.height / height);
  ctx.drawImage(image, 0, 0);
  ctx.fillStyle = "rgba(24, 40, 35, .67)";
  for (const item of originals) {
    if (state.hidden.has(item.id)) {
      for (const [x, y, r, b] of item.cells) ctx.fillRect(x, y, r - x, b - y);
    }
  }
  ctx.lineWidth = Math.max(3, width / 160);
  ctx.strokeStyle = "#eb354d";
  for (const {bounds: [x, y, right, bottom]} of state.scene?.review_locations ?? []) {
    ctx.strokeRect(x, y, right - x, bottom - y);
  }
  const selected = originals.find((item) => item.id === state.selected);
  if (!selected) return;
  ctx.lineWidth = Math.max(3, width / 90);
  ctx.strokeStyle = "#fff099";
  ctx.shadowColor = "#1a2750";
  ctx.shadowBlur = 4;
  for (const [x, y, r, b] of selected.cells) {
    ctx.strokeRect(x, y, r - x, b - y);
  }
}

/**
 * 把选格按钮和手动扩格标记叠在原图坐标上。
 * < Last Update @ 2026-12-04 00:23:54 >
 *
 * CHANGELOG
 *   - 2026-12-04 更新选中状态时保留按钮和键盘焦点。
 */
function renderSourceLocks() {
  const layer = el("source-locks");
  const {image, scene, selectedCell, unlockedCells} = state;
  const sceneId = image && scene?.can_optimize ? String(scene.id) : "";
  if (layer.dataset.scene !== sceneId) {
    layer.dataset.scene = sceneId;
    layer.replaceChildren();
    if (sceneId) {
      const {naturalWidth: width, naturalHeight: height} = image;
      for (const cell of scene.board.cells) {
        if (cell.state !== "unavailable") continue;
        const [x, y, right, bottom] = cell.bounds;
        const button = document.createElement("button");
        button.type = "button";
        button.className = "source-lock";
        button.dataset.key = cellKey(cell);
        button.dataset.position = `第 ${cell.row} 行第 ${cell.col} 列`;
        button.style.left = `${100 * x / width}%`;
        button.style.top = `${100 * y / height}%`;
        button.style.width = `${100 * (right - x) / width}%`;
        button.style.height = `${100 * (bottom - y) / height}%`;
        button.addEventListener("click", () => {
          state.selected = null;
          state.selectedCell = state.selectedCell === cell ? null : cell;
          renderSelection();
        });
        layer.append(button);
      }
    }
  }
  const selectedKey = selectedCell && cellKey(selectedCell);
  for (const button of layer.children) {
    const unlocked = unlockedCells.has(button.dataset.key);
    const label = `${button.dataset.position}，原截图不可用${unlocked ? "，已设为可用" : ""}`;
    button.dataset.unlocked = String(unlocked);
    button.title = label;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(selectedKey === button.dataset.key));
  }
  const editor = el("source-cell-editor");
  editor.hidden = !layer.children.length;
  const status = selectedCell
    ? `第 ${selectedCell.row} 行第 ${selectedCell.col} 列 · ${unlockedCells.has(selectedKey) ? "已设为可用" : "不可用"}`
    : "点选截图中的不可用格";
  const description = [status, unlockedCells.size ? `已模拟扩格 ${unlockedCells.size} 格` : ""]
    .filter(Boolean).join(" · ");
  const statusLabel = el("source-cell-status");
  if (statusLabel.textContent !== description) statusLabel.textContent = description;
  const action = el("toggle-source-lock");
  action.hidden = !selectedCell;
  action.disabled = Boolean(state.phase);
  action.textContent = unlockedCells.has(selectedKey) ? "恢复不可用" : "设为可用";
}

function toggleSourceLock() {
  const cell = state.selectedCell;
  if (!cell || state.phase) return;
  const key = cellKey(cell);
  if (!state.unlockedCells.delete(key)) state.unlockedCells.set(key, [cell.row, cell.col]);
  invalidateLayout();
}

function thumbnail(canvas, item) {
  if (!state.image || !item.cells?.length) return;
  const [left, top, right, bottom] = item.bounds;
  const width = right - left;
  const height = bottom - top;
  if (width <= 0 || height <= 0) return;
  const ctx = canvas.getContext("2d");
  const scale = (canvas.width - 10) / Math.max(width, height);
  ctx.translate((canvas.width - width * scale) / 2, (canvas.height - height * scale) / 2);
  ctx.scale(scale, scale);
  ctx.beginPath();
  for (const [x, y, r, b] of item.cells) ctx.rect(x - left, y - top, r - x, b - y);
  ctx.clip();
  ctx.drawImage(state.image, left, top, width, height, 0, 0, width, height);
}

function paintThumbnail(box, item) {
  // 目录缩略图的透明像素下使用该品阶的 APK 底板。
  const grade = item.art ? item.grade ?? item.variants?.[0]?.grade : null;
  const backdrop = state.catalogIcons?.grade[grade];
  box.style.backgroundImage = backdrop ? `url(${JSON.stringify(backdrop)})` : "";
  box.style.backgroundColor = gradeColors[grade] ?? "";
  if (item.art) {
    const image = document.createElement("img");
    image.src = item.art;
    image.alt = "";
    image.loading = "lazy";
    box.append(image);
  } else {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 104;
    canvas.setAttribute("aria-hidden", "true");
    thumbnail(canvas, item);
    box.append(canvas);
  }
}

function itemSummary(item) {
  return [grades[item.grade], item.element && `${item.element}系`, item.types.join("·"),
    `${item.cell_count} 格`, item.awakening ? `觉醒 ${item.awakening}` : ""].filter(Boolean).join(" · ");
}

function artworkList(list, items, choose = selectItem, picker = false) {
  list.replaceChildren();
  for (const item of items) {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "art-item";
    if (item.id) {
      button.dataset.id = item.id;
      button.classList.toggle("excluded", state.hidden.has(item.id));
      button.setAttribute("aria-pressed", String(item.id === state.selected));
    }
    button.addEventListener("click", () => choose(item, button));
    const thumb = document.createElement("span");
    thumb.className = "item-thumb";
    paintThumbnail(thumb, item);
    const text = document.createElement("span");
    text.textContent = item.name;
    button.append(thumb, text);
    if (picker) {
      const restriction = copyLimitReason(item);
      button.disabled = Boolean(restriction);
      if (restriction) button.title = restriction;
      const metadata = document.createElement("small");
      metadata.textContent = [itemSummary(item), restriction].filter(Boolean).join(" · ");
      text.append(metadata);
    }
    row.append(button);
    list.append(row);
  }
}

function matchesFilter(item, filter) {
  return filter === "all" || item.source === filter;
}

function revealSelectedRow() {
  const selected = document.querySelector('.inventory-panel .item-row[aria-pressed="true"]')?.parentElement;
  if (!selected) return;
  const list = selected.parentElement;
  const viewport = list.getBoundingClientRect();
  const row = selected.getBoundingClientRect();
  if (row.top < viewport.top) list.scrollTop += row.top - viewport.top;
  else if (row.bottom > viewport.bottom) list.scrollTop += row.bottom - viewport.bottom;
}

function selectItem(item) {
  state.selectedCell = null;
  state.selected = state.selected === item.id ? null : item.id;
  if (state.selected && item.source !== "added" && !matchesFilter(item, state.filter)) {
    state.filter = "all";
    inventory();
  }
  renderSelection();
}

function renderSelection() {
  for (const row of document.querySelectorAll(".inventory-panel .item-row")) {
    const selected = row.dataset.id === state.selected;
    row.setAttribute("aria-pressed", String(selected));
  }
  for (const row of document.querySelectorAll("#added-list button, #unplaced-list button")) {
    row.setAttribute("aria-pressed", String(row.dataset.id === state.selected));
  }
  revealSelectedRow();
  renderSourceLocks();
  sourcePreview();
  renderBoardOverlays();
  itemDetail();
}

let termDefinitions = Object.create(null);

/**
 * 将描述中的术语保留为原文，并为有 APK 释义的词添加提示。
 * < Last Update @ 2026-12-05 09:50:49 >
 *
 * CHANGELOG
 *   - 2026-12-05 支持悬停、聚焦及 Escape 关闭。
 */
function renderItemDescription(description, text) {
  let offset = 0;
  for (const match of text.matchAll(/【([^】\n]+)】|\[([^\]\n]+)\]/g)) {
    const definition = termDefinitions[(match[1] ?? match[2]).trim()];
    if (!definition) continue;
    description.append(text.slice(offset, match.index));
    offset = match.index + match[0].length;
    const term = document.createElement("span");
    term.className = "item-term";
    term.tabIndex = 0;
    term.textContent = match[0];
    const tooltip = document.createElement("span");
    tooltip.className = "term-tooltip";
    tooltip.id = `item-term-${match.index}`;
    tooltip.setAttribute("role", "tooltip");
    tooltip.textContent = definition;
    term.setAttribute("aria-describedby", tooltip.id);
    term.append(tooltip);
    description.append(term);

    const open = () => {
      document.querySelector(".item-term[data-tooltip-open]")?.removeAttribute("data-tooltip-open");
      term.setAttribute("data-tooltip-open", "");
      const rect = term.getBoundingClientRect();
      const left = Math.max(8, Math.min(rect.left, document.documentElement.clientWidth - tooltip.offsetWidth - 8));
      const bottom = rect.bottom + 6;
      const top = bottom + tooltip.offsetHeight <= window.innerHeight - 8
        ? bottom : Math.max(8, rect.top - tooltip.offsetHeight - 6);
      Object.assign(tooltip.style, {left: `${left}px`, top: `${top}px`});
    };
    const close = () => term.removeAttribute("data-tooltip-open");
    term.addEventListener("mouseenter", open);
    term.addEventListener("mouseleave", () => {
      if (document.activeElement !== term) close();
    });
    term.addEventListener("focus", open);
    term.addEventListener("blur", close);
    term.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }
  description.append(text.slice(offset));
}

function itemDetail() {
  const detail = el("item-detail");
  const item = state.scene?.items.find((entry) => entry.id === state.selected);
  detail.hidden = !item;
  detail.replaceChildren();
  if (!item) return;
  const name = document.createElement("strong");
  name.textContent = item.name;
  const note = document.createElement("span");
  const displayed = state.result ?? state.progress;
  const target = displayed?.after.placements.find((entry) => entry.instance_id === item.id);
  const stats = item.stats && Object.entries(item.stats).map(([label, value]) => `${label} ${value}`).join(" · ");
  const position = state.hidden.has(item.id) ? "已隐藏 · 不参与优化"
    : displayed && !target ? "未装入当前方案" : "";
  note.textContent = [stats, position].filter(Boolean).join(" ｜ ");
  detail.append(name);
  if (note.textContent) detail.append(note);
  if (item.description) {
    const description = document.createElement("p");
    description.className = "item-description";
    renderItemDescription(description, item.description);
    detail.append(description);
  }
}

function recognitionProfile() {
  const box = el("recognition-profile");
  const profile = state.scene?.profile;
  box.hidden = !profile;
  if (!profile) return;
  const formatMs = (ms) => ms === null ? "未执行" : `${formatter.format(ms)} ms`;
  el("profile-total").textContent = formatMs(profile.total_ms);
  const rows = el("profile-stages");
  rows.replaceChildren();
  for (const stage of profile.stages) {
    for (const entry of [stage, ...(stage.children ?? [])]) {
      const row = document.createElement("div");
      if (entry !== stage) row.className = "profile-substage";
      const label = document.createElement("dt");
      label.textContent = entry.label;
      const time = document.createElement("dd");
      time.textContent = formatMs(entry.ms);
      row.append(label, time);
      rows.append(row);
    }
  }
  const counts = el("profile-confirmations");
  counts.replaceChildren();
  const confirmation = profile.confirmations;
  const confirmationNote = el("profile-confirmation-note");
  confirmationNote.hidden = !confirmation?.seam_art_checked;
  if (confirmation?.seam_art_checked) {
    confirmationNote.textContent = `直接定组中有 ${confirmation.seam_art_checked} 件仍做了例行原画校验。`;
  }
  if (confirmation) {
    for (const [key, label] of [["seam", "格缝与字段直接确认"], ["outside_direct", "上方字段直接确认"], ["art", "需原画确认"],
                                ["outside", "其中上方装备"], ["unconfirmed", "装备待确认"]]) {
      if (key === "unconfirmed" && !confirmation[key]) continue;
      const row = document.createElement("div");
      const term = document.createElement("dt");
      term.textContent = label;
      const value = document.createElement("dd");
      value.textContent = `${confirmation[key]} 件`;
      row.append(term, value);
      counts.append(row);
    }
  }
}

function renderItemRows(list, items) {
  list.hidden = !items.length;
  list.replaceChildren();
  for (const item of items) {
    const row = el("item-template").content.cloneNode(true);
    const manual = item.source === "added";
    row.firstElementChild.classList.toggle("manual-item", manual);
    const button = row.querySelector("button");
    button.dataset.id = item.id;
    button.classList.toggle("excluded", state.hidden.has(item.id));
    button.setAttribute("aria-pressed", String(state.selected === item.id));
    button.addEventListener("click", () => selectItem(item));
    row.querySelector(".item-body strong").textContent = item.name;
    row.querySelector(".item-body small").textContent = [itemSummary(item), state.hidden.has(item.id) ? "已隐藏" : ""]
      .filter(Boolean).join(" · ");
    row.querySelector(".item-score strong").textContent = item.resonance ?? "—";
    const actions = row.querySelector(".item-actions");
    const hide = actions.querySelector('[data-action="hide"]');
    const excluded = state.hidden.has(item.id);
    hide.title = excluded ? "显示" : "隐藏";
    hide.setAttribute("aria-label", hide.title);
    hide.classList.toggle("is-excluded", excluded);
    hide.addEventListener("click", () => toggleHidden(item.id));
    const copy = actions.querySelector('[data-action="copy"]');
    const restriction = copyLimitReason(item);
    copy.hidden = manual;
    copy.disabled = item.equipment_id === null || Boolean(restriction);
    if (restriction) copy.title = restriction;
    copy.addEventListener("click", () => addItem(item));
    const grade = actions.querySelector('[data-action="grade"]');
    grade.hidden = !manual;
    if (manual) {
      grade.textContent = grades[item.grade];
      grade.style.setProperty("--item-grade-color", gradeColors[item.grade] ?? gradeColors[0]);
      grade.disabled = equipmentFamily(item.equipment_id)?.variants.length === 1;
      grade.title = grade.disabled ? `固定品阶 · ${grades[item.grade]}阶` : `修改品阶 · 当前${grades[item.grade]}阶`;
      grade.setAttribute("aria-label", grade.title);
      grade.addEventListener("click", () => openEquipmentPicker(item));
    }
    const remove = actions.querySelector('[data-action="delete"]');
    remove.hidden = !manual;
    remove.addEventListener("click", () => deleteAddedItem(item));
    paintThumbnail(row.querySelector(".item-thumb"), item);
    list.append(row);
  }
}

/**
 * 判断当前截图是否因可觉醒提醒遮挡而中止。
 * < Last Update @ 2026-12-03 14:09:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 中间清单与右侧优化共用非法判定。
 */
function isIllegalScreenshot() {
  return Boolean(state.scene?.board.awakening_notice?.blocked_cells.length);
}

function inventory() {
  const illegal = isIllegalScreenshot();
  el("inventory-switch").hidden = illegal;
  el("inventory-additions").hidden = illegal;
  const items = illegal ? [] : state.scene?.items ?? [];
  const originals = items.filter((item) => item.source !== "added");
  const additions = items.filter((item) => item.source === "added");
  const current = originals.filter((item) => matchesFilter(item, state.filter));
  for (const control of document.querySelectorAll("[data-filter]")) {
    const filter = control.dataset.filter;
    const count = originals.filter((item) => matchesFilter(item, filter)).length;
    control.setAttribute("aria-pressed", String(state.filter === filter));
    control.querySelector("span").textContent = state.scene ? count : "";
  }
  const empty = el("inventory-empty");
  empty.hidden = current.length > 0;
  empty.querySelector("p").textContent = state.phase === "scan" ? "正在识别装备…"
    : illegal ? "截图非法，装备识别已中止。" : state.scene ? "这个分组暂无装备。" : "识别完成后可在这里查看装备。";
  renderItemRows(el("item-list"), current);
  renderItemRows(el("added-items"), additions);
  el("added-items-title").hidden = !additions.length;
  revealSelectedRow();
  itemDetail();
  recognitionProfile();
}

function renderBoardOverlays() {
  const layout = (state.result ?? state.progress)?.after;
  const target = layout?.placements.find((item) => item.instance_id === state.selected);
  const board = state.scene?.board;
  for (const [id, cells] of [["target-highlight", target?.cells], ["expansion-highlight", layout?.expanded_cells]]) {
    const layer = el(id);
    layer.replaceChildren();
    if (!cells?.length || !board?.bounds) continue;
    const [left, top, right, bottom] = board.bounds;
    const width = right - left;
    const height = bottom - top;
    for (const [row, col] of cells) {
      const cell = board.cells.find((entry) => entry.row === row && entry.col === col);
      if (!cell) continue;
      const [x, y, r, b] = cell.bounds;
      const tag = document.createElement("span");
      tag.style.left = `${100 * (x - left) / width}%`;
      tag.style.top = `${100 * (y - top) / height}%`;
      tag.style.width = `${100 * (r - x) / width}%`;
      tag.style.height = `${100 * (b - y) / height}%`;
      layer.append(tag);
    }
  }
}

/**
 * 求解前预览可用格，有摆放图时显示装备图像。
 * < Last Update @ 2026-12-04 00:35:31 >
 *
 * CHANGELOG
 *   - 2026-12-04 将格网限定为求解前的可用性预览。
 */
function renderBoardAvailability(image) {
  const board = state.scene?.board;
  const preview = el("board-availability");
  el("result-empty").hidden = Boolean(image || board?.bounds);
  el("result-image-wrap").hidden = !image;
  preview.hidden = Boolean(image || !board?.bounds);
  if (!board?.bounds) {
    preview.replaceChildren();
    delete preview.dataset.layout;
  }
  if (preview.hidden) return;
  const layout = `${state.scene.id}:${state.revision}`;
  if (preview.dataset.layout === layout) return;
  preview.dataset.layout = layout;
  preview.style.setProperty("--columns", board.cols);
  preview.style.aspectRatio = `${board.cols} / ${board.rows}`;
  if (board.locked_rgb) {
    preview.style.setProperty("--locked-cell-color", `rgb(${board.locked_rgb.join(" ")})`);
  }
  const locked = new Set(board.cells.filter(isLockedCell).map(cellKey));
  const cells = Array.from({length: board.rows * board.cols}, (_, index) => {
    const row = Math.floor(index / board.cols) + 1;
    const col = index % board.cols + 1;
    const blocked = locked.has(cellKey({row, col}));
    const cell = document.createElement("span");
    cell.className = blocked ? "availability-cell blocked" : "availability-cell";
    if (blocked) cell.textContent = "×";
    cell.title = `${row} 行 ${col} 列${blocked ? "不可用" : "可用"}`;
    cell.setAttribute("role", "img");
    cell.setAttribute("aria-label", cell.title);
    return cell;
  });
  preview.replaceChildren(...cells);
}

function isLockedCell(cell) {
  return cell.state === "unavailable" && !state.unlockedCells.has(cellKey(cell));
}

/**
 * 判断当前棋盘是否还有未解锁的格。
 * < Last Update @ 2026-12-04 00:23:54 >
 *
 * CHANGELOG
 *   - 2026-12-04 允许手动解锁全部锁格后使用常规优化模式。
 *   - 2026-12-03 右栏控件和进度提示共用锁格判定。
 */
function hasLockedCells() {
  return state.scene?.board.cells.some(isLockedCell) ?? false;
}

function setButtonState() {
  renderSourceLocks();
  const working = state.phase === "solve";
  const illegal = isIllegalScreenshot();
  const packing = hasLockedCells();
  if (packing && form.elements.mode.value !== "quick") {
    form.elements.mode.value = "quick";
    renderBudgetOptions();
  }
  el("mode-controls").hidden = packing;
  el("mode-controls").disabled = working || packing || illegal;
  el("packing-mode").hidden = !packing;
  const showObjectives = !packing && form.elements.mode.value === "deep";
  el("objective-controls").disabled = working || packing || illegal;
  el("objective-controls").hidden = !showObjectives;
  el("fill-first").disabled = working || illegal || !showObjectives || !state.scene?.can_optimize;
  el("budget").disabled = working || illegal;
  el("expansion-control").hidden = !packing;
  el("allow-expansion").disabled = working || !packing || !state.scene?.can_optimize;
  const participating = state.scene?.items.some((item) => !state.hidden.has(item.id));
  const button = el("optimize-button");
  button.disabled = Boolean(state.phase) || illegal || !state.scene?.can_optimize || !participating;
  button.textContent = packing
    ? working ? "装入搜索中…" : state.result ? "重新装入" : "开始装入"
    : working ? "优化中…" : state.result ? "重新优化" : "开始优化";
}

function renderResult() {
  setButtonState();
  const result = state.result ?? state.progress;
  const status = el("result-status");
  const proof = result?.search.status;
  const running = hasLockedCells() ? "正在搜索装入方案" : "正在优化";
  const progressLabel = state.progress ? `${running} · ${Math.floor(state.progress.search.elapsed_seconds)} 秒` : running;
  const packingStatus = {
    packing_complete: "全部装备已装入",
    packing_infeasible: "当前扩格设置下无法放全",
    packing_time_limit: "搜索超时，放全未确认",
  }[proof];
  status.textContent = state.phase === "scan" ? "正在识别" : state.phase === "solve" ? progressLabel
    : isIllegalScreenshot() ? "识别已中止" : state.solveError ? "优化失败" : state.scene && !state.scene.can_optimize ? "待复核"
      : proof === "optimal" ? "已证明最优" : proof === "time_limit" ? "限时最好解"
        : packingStatus || (result ? "结果已生成" : state.revision ? "摆放条件已调整" : state.scene ? "等待手动优化" : "等待截图");
  status.dataset.kind = state.phase ? "running" : (state.solveError || state.scene && !state.scene.can_optimize)
    ? "review" : result ? "ready" : "";
  setNotice("solve-error", state.solveError);
  el("result-content").hidden = !result;
  const imageUrl = result?.files?.["board.png"];
  renderBoardAvailability(imageUrl);
  if (!result) {
    el("score-label").textContent = "共鸣评分";
    for (const id of ["score-value", "area-value", "placed-value"]) el(id).textContent = "—";
    el("score-delta").textContent = "";
    el("result-image").removeAttribute("src");
    renderBoardOverlays();
    el("unplaced-list").replaceChildren();
    el("unplaced").hidden = true;
    return;
  }
  const {before, after, objective, search} = result;
  const proofText = state.result && result.mode === "deep"
    ? search.proven_optimal ? "已证明最优" : "达到时间上限，未证明最优"
    : "";
  el("score-label").textContent = scoreLabels[objective];
  el("score-value").textContent = formatter.format(after.scores[objective]);
  const delta = after.scores[objective] - before.scores[objective];
  const deltaLabel = el("score-delta");
  deltaLabel.textContent = `${delta > 0 ? "+" : ""}${formatter.format(delta)}`;
  deltaLabel.dataset.negative = String(delta < 0);
  deltaLabel.title = `原布局 ${formatter.format(before.scores[objective])}`;
  el("area-value").textContent = `${after.occupied_cells} / ${result.board.available_cells}`;
  el("placed-value").textContent = `${after.equipment_count} / ${after.equipment_count + after.unplaced.length}`;
  el("result-caption").textContent = [
    result.mode === "pack" ? "快速装入" : result.mode === "deep" ? "最优模式" : "快速优化",
    result.fill_first ? "优先满格" : "",
    result.board.unlocked_cells?.length ? `手动扩格 ${result.board.unlocked_cells.length} 格` : "",
    state.progress ? "当前最好摆放" : `用时 ${formatter.format(search.elapsed_seconds)} 秒`,
    result.mode === "pack" && state.result
      ? `${search.minimum_expansion_proven ? "最少扩格" : "扩格"} ${after.expanded_cells.length} 格` : "",
    proofText,
    objective === "resonance" ? "" : "装备属性估算",
  ].filter(Boolean).join(" · ");
  const image = el("result-image");
  if (imageUrl && image.getAttribute("src") !== imageUrl) image.src = imageUrl;
  el("unplaced").hidden = !after.unplaced.length;
  el("unplaced-title").textContent = `未装入 ${after.unplaced.length} 件`;
  const items = new Map(state.scene.items.map((item) => [item.id, item]));
  artworkList(el("unplaced-list"), after.unplaced.map((item) => items.get(item.instance_id)).filter(Boolean));
  setNotice("result-warnings", result.warnings.join("。"));
  renderBoardOverlays();
  itemDetail();
}

/**
 * 显示可觉醒提醒覆盖的格状态以及截图中止原因。
 * < Last Update @ 2026-12-03 14:09:00 >
 *
 * CHANGELOG
 *   - 2026-12-03 左栏显示逐格复核结论，非法截图在顶部提示。
 */
function renderAwakeningNotice() {
  const board = state.scene?.board;
  const notice = board?.awakening_notice;
  const illegal = isIllegalScreenshot();
  const reason = state.scene?.reason;
  setNotice("illegal-screenshot", illegal ? `非法截图。${reason || "请处理「可觉醒」提醒后重新截图。"}` : "");
  el("awakening-notice").hidden = !notice;
  const list = el("awakening-notice-cells");
  list.replaceChildren();
  if (!notice) return;
  const states = {available_empty: "可用未部署格", unavailable: "不可用格"};
  for (const [row, col] of notice.affected_cells) {
    const blocked = notice.blocked_cells.some(([r, c]) => r === row && c === col);
    const reading = notice.cell_results?.find((cell) => cell.row === row && cell.col === col);
    const state = reading?.state ?? board.cells.find((cell) => cell.row === row && cell.col === col)?.state;
    const label = blocked ? (reading?.observed_state === "occupied" ? "疑似已部署，无法确认" : "遮挡下无法确认")
      : states[state] + (reading?.subtype === "expandable" ? "（可扩展）" : "");
    const item = document.createElement("li");
    item.textContent = `第 ${row} 行第 ${col} 列 · ${label}`;
    item.dataset.blocked = String(blocked);
    list.append(item);
  }
}

function renderSourcePanel() {
  sourcePreview();
  const cells = state.scene?.board.cells ?? [];
  const items = state.scene?.items ?? [];
  const added = items.filter((item) => item.source === "added");
  el("total-items").textContent = items.length - added.length;
  el("total-occupied").textContent = cells.length ? cells.filter((cell) => cell.state === "occupied").length : "—";
  el("total-capacity").textContent = cells.length ? cells.filter((cell) => cell.state !== "unavailable").length : "—";
  el("upload-button").textContent = state.filename ? "更换截图" : "上传截图";
  const caption = el("file-caption");
  caption.hidden = !state.filename;
  caption.textContent = [state.filename, state.image && `${state.image.naturalWidth} × ${state.image.naturalHeight}`]
    .filter(Boolean).join(" · ");
  renderAwakeningNotice();
  setNotice("scan-error", isIllegalScreenshot() ? "" : state.scanError || state.scene?.reason || "");
  el("added-section").hidden = !added.length;
  artworkList(el("added-list"), added);
  el("add-equipment").disabled = !state.scene?.can_optimize;
}

function toggleHidden(id) {
  if (state.hidden.has(id)) state.hidden.delete(id);
  else state.hidden.add(id);
  invalidateLayout();
}

function invalidateLayout() {
  state.revision++;
  state.result = null;
  state.progress = null;
  if (external.currentId && !state.solveRequest) state.phase = null;
  state.solveRequest?.abort();
  state.solveError = "";
  renderSourcePanel();
  inventory();
  renderResult();
}

function copyLimitReason(item, replacedId = null) {
  if (item.copy_limit == null) return "";
  const copies = state.scene.items.filter((entry) =>
    entry.id !== replacedId && entry.copy_limit != null && entry.name === item.name);
  return copies.length < item.copy_limit ? "" : `同名红装最多 ${item.copy_limit} 件`;
}

function addItem(item) {
  if (!state.scene || item.equipment_id == null || copyLimitReason(item)) return;
  const id = `A${state.nextAddition++}`;
  const sourceId = item.source === "added" ? item.source_id : item.id;
  const addition = {...item, id, source: "added", source_id: sourceId ?? null, awakening: item.awakening ?? 0};
  state.scene.items.push(addition);
  state.selectedCell = null;
  state.selected = id;
  invalidateLayout();
}

function deleteAddedItem(item) {
  state.scene.items = state.scene.items.filter((entry) => entry.id !== item.id);
  state.hidden.delete(item.id);
  if (state.selected === item.id) state.selected = null;
  invalidateLayout();
}

function changeAddedGrade(item, variant) {
  const index = state.scene.items.findIndex((entry) => entry.id === item.id);
  if (index < 0 || item.equipment_id === variant.equipment_id || copyLimitReason(variant, item.id)) return;
  // 改阶后使用对应的 APK 原画和目录值，截图裁片只适用于原品阶。
  state.scene.items[index] = {...variant, id: item.id, source: "added", source_id: null, awakening: 0};
  state.selectedCell = null;
  state.selected = item.id;
  invalidateLayout();
}

function groupEquipmentOptions(options) {
  const families = new Map();
  for (const option of options) {
    const {family_id, name, element, types, cell_count, copy_limit} = option;
    if (!families.has(family_id)) {
      families.set(family_id, {name, element, types, cell_count, copy_limit, variants: []});
    }
    families.get(family_id).variants.push(option);
  }
  return Array.from(families.values(), (family) => {
    family.variants.sort((first, second) => second.grade - first.grade);
    return {...family, art: family.variants[0].art};
  });
}

function equipmentFamily(identifier) {
  return state.catalog?.find((family) => family.variants.some((item) => item.equipment_id === identifier));
}

function iconChoice(group, value, label, source, checked = false) {
  const option = document.createElement("label");
  option.className = "equipment-choice-option";
  option.title = label;
  const radio = document.createElement("input");
  radio.type = "radio";
  radio.name = group;
  radio.value = value;
  radio.checked = checked;
  radio.setAttribute("aria-label", label);
  option.append(radio);
  if (source) {
    const image = document.createElement("img");
    image.src = source;
    image.alt = "";
    option.append(image);
  } else {
    const glyph = document.createElement("span");
    glyph.className = `filter-glyph ${value === "untyped" ? "untyped" : "all"}`;
    glyph.setAttribute("aria-hidden", "true");
    option.append(glyph);
  }
  return option;
}

function populateEquipmentFilters() {
  for (const [kind, label] of [["element", "属性"], ["type", "类型"]]) {
    const id = `equipment-${kind}`;
    const choices = el(id);
    choices.replaceChildren(iconChoice(id, "", `全部${label}`, null, true));
    for (const [value, icon] of Object.entries(state.catalogIcons[kind])) {
      choices.append(iconChoice(id, value, kind === "element" ? `${value}系` : value, icon));
    }
    if (kind === "type" && state.catalog.some((family) => !family.types.length)) {
      choices.append(iconChoice(id, "untyped", "无类型", null));
    }
  }
}

function checkedValue(id) {
  return el(id).querySelector("input:checked")?.value ?? "";
}

function matchesType(family, type) {
  return !type || (type === "untyped" ? !family.types.length : family.types.includes(type));
}

function showEquipmentOptions() {
  const query = el("equipment-query").value.trim().toLocaleLowerCase();
  const element = checkedValue("equipment-element");
  const type = checkedValue("equipment-type");
  const elements = new Set(state.catalog.filter((family) => matchesType(family, type)).map((family) => family.element));
  const familiesOfElement = state.catalog.filter((family) => !element || family.element === element);
  for (const radio of el("equipment-element").querySelectorAll("input")) {
    radio.disabled = Boolean(radio.value) && !elements.has(radio.value);
  }
  for (const radio of el("equipment-type").querySelectorAll("input")) {
    radio.disabled = Boolean(radio.value) && !familiesOfElement.some((family) => matchesType(family, radio.value));
  }
  const matching = state.catalog.filter((family) =>
    (!element || family.element === element) &&
    matchesType(family, type) &&
    (!query || family.name.toLocaleLowerCase().includes(query) ||
      family.variants.some(({equipment_id}) => String(equipment_id).includes(query))));
  el("equipment-status").textContent = matching.length ? `${matching.length} 种装备` : "没有找到匹配的装备。";
  const list = el("equipment-options");
  artworkList(list, matching, showEquipmentGrades, true);
  list.scrollTop = 0;
}

function paintGradePreview(item) {
  el("equipment-choice-meta").textContent = itemSummary(item);
  const thumb = el("equipment-choice-thumb");
  thumb.replaceChildren();
  paintThumbnail(thumb, item);
}

function showEquipmentGrades(family, familyButton) {
  const browse = el("equipment-browse");
  const gradeForm = el("equipment-grade-form");
  const choices = el("equipment-grade");
  const confirm = el("equipment-confirm");
  const back = el("equipment-back");
  el("equipment-choice-name").textContent = family.name;
  el("equipment-choice-actions").hidden = false;
  choices.replaceChildren();
  const initialId = family.variants.length === 1 ? family.variants[0].equipment_id : null;
  const byId = new Map(family.variants.map((variant) => [String(variant.equipment_id), variant]));
  for (const variant of family.variants) {
    const label = `${grades[variant.grade]}阶`;
    const option = iconChoice("equipment-grade", variant.equipment_id, label, state.catalogIcons.grade[variant.grade],
                              variant.equipment_id === initialId);
    const restriction = copyLimitReason(variant);
    option.querySelector("input").disabled = Boolean(restriction);
    option.title = restriction || `${label} · 共鸣 ${variant.resonance ?? "—"}`;
    choices.append(option);
  }
  const updateGradePreview = () => {
    const item = byId.get(checkedValue("equipment-grade"));
    confirm.disabled = !item || Boolean(copyLimitReason(item));
    paintGradePreview(item ?? family);
  };
  choices.onchange = updateGradePreview;
  updateGradePreview();
  gradeForm.onsubmit = (event) => {
    event.preventDefault();
    const item = byId.get(checkedValue("equipment-grade"));
    if (!item || confirm.disabled) return;
    el("equipment-dialog").close();
    addItem(item);
  };
  back.onclick = () => {
    gradeForm.hidden = true;
    browse.hidden = false;
    familyButton.focus();
  };
  browse.hidden = true;
  gradeForm.hidden = false;
  (choices.querySelector("input:checked") ?? choices.querySelector("input"))?.focus();
}

/**
 * 为清单里的同一件装备选品阶，点选档位后立即应用。
 * < Last Update @ 2026-12-04 00:35:31 >
 *
 * CHANGELOG
 *   - 2026-12-04 复用目录品阶图标，保持装备实例和清单选择。
 */
function showGradeEditor(family, editing) {
  const form = el("equipment-grade-form");
  const choices = el("equipment-grade");
  form.onsubmit = (event) => event.preventDefault();
  choices.onchange = null;
  choices.replaceChildren();
  el("equipment-choice-name").textContent = family.name;
  el("equipment-choice-actions").hidden = true;
  paintGradePreview(editing);
  for (const variant of family.variants) {
    const current = variant.equipment_id === editing.equipment_id;
    const label = `${grades[variant.grade]}阶`;
    const restriction = copyLimitReason(variant, editing.id);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "equipment-choice-option";
    button.disabled = current || Boolean(restriction);
    button.setAttribute("aria-pressed", String(current));
    button.setAttribute("aria-label", label);
    button.title = restriction || `${label} · 共鸣 ${variant.resonance ?? "—"}`;
    const icon = state.catalogIcons.grade[variant.grade];
    if (icon) {
      const image = document.createElement("img");
      image.src = icon;
      image.alt = "";
      button.append(image);
    } else {
      button.textContent = grades[variant.grade];
    }
    button.addEventListener("click", () => {
      el("equipment-dialog").close();
      changeAddedGrade(editing, variant);
      el("added-items").querySelector(`.item-row[data-id="${editing.id}"]`)?.focus();
    });
    choices.append(button);
  }
  if (family.variants.length === 1) setNotice("equipment-loading", "该装备为固定品阶。");
  form.hidden = false;
  choices.querySelector("button:not(:disabled)")?.focus();
}

async function openEquipmentPicker(editing = null) {
  const dialog = el("equipment-dialog");
  const sequence = ++pickerSequence;
  el("equipment-dialog-title").textContent = editing ? "修改品阶" : "新增装备";
  el("equipment-grade-form").hidden = true;
  el("equipment-browse").hidden = Boolean(editing);
  el("equipment-query").value = "";
  el("equipment-options").replaceChildren();
  el("equipment-status").textContent = "";
  setNotice("equipment-loading", "");
  dialog.showModal();
  if (!editing) el("equipment-query").focus();
  if (!state.catalog) {
    setNotice("equipment-loading", "正在读取装备目录…");
    try {
      catalogRequest ??= Promise.all([requestJson("/api/equipment"), requestJson("/api/equipment/icons")])
        .then(([options, icons]) => {
          state.catalogIcons = icons;
          state.catalog = groupEquipmentOptions(options);
        }).finally(() => { catalogRequest = null; });
      await catalogRequest;
    } catch (error) {
      if (sequence === pickerSequence) setNotice("equipment-loading", error.message);
      return;
    }
  }
  if (!dialog.open || sequence !== pickerSequence) return;
  setNotice("equipment-loading", "");
  if (editing) {
    const family = equipmentFamily(editing.equipment_id);
    if (family) showGradeEditor(family, editing);
    else setNotice("equipment-loading", "目录中找不到该装备。");
  } else {
    populateEquipmentFilters();
    showEquipmentOptions();
  }
}

async function solve() {
  if (el("optimize-button").disabled || !form.reportValidity()) return;
  const generation = state.generation;
  const revision = state.revision;
  const options = {mode: form.elements.mode.value, objective: form.elements.objective.value,
    seconds: Number(el("budget").value), hidden: [...state.hidden],
    unlocked_cells: [...state.unlockedCells.values()],
    allow_expansion: !el("allow-expansion").disabled && el("allow-expansion").checked,
    fill_first: !el("fill-first").disabled && el("fill-first").checked,
    additions: state.scene.items.filter((item) => item.source === "added").map(
      ({id, equipment_id, source_id}) => ({id, equipment_id, source_id})),
  };
  if (options.mode === "quick") options.objective = "resonance";
  external.paused = true;
  state.phase = "solve";
  state.result = null;
  state.progress = null;
  state.solveError = "";
  const controller = new AbortController();
  state.solveRequest = controller;
  renderResult();
  try {
    const response = await fetch(`/api/scenes/${state.scene.id}/optimize`, {
      method: "POST", headers: {"Content-Type": "application/json", Accept: "application/x-ndjson"},
      body: JSON.stringify(options), signal: controller.signal,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      throw new Error(error?.error || "服务暂时无法响应，请稍后再试。");
    }
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    let finished = false;
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      pending += value;
      const records = pending.split("\n");
      pending = records.pop();
      for (const line of records) {
        const {type, data} = JSON.parse(line);
        if (type === "error") throw new Error(data);
        if (generation !== state.generation || revision !== state.revision) return;
        if (type === "progress") {
          state.progress = data;
          renderResult();
        } else if (type === "result") {
          state.result = data;
          finished = true;
        }
      }
    }
    if (!finished) throw new Error("优化进度连接已中断，请重新优化。");
  } catch (error) {
    if (!controller.signal.aborted && generation === state.generation && revision === state.revision) {
      state.solveError = error.message;
    }
  } finally {
    controller.abort();
    if (state.solveRequest === controller) {
      state.solveRequest = null;
      state.progress = null;
      state.phase = null;
      renderResult();
    }
  }
}

function resetScreenshot(filename, objectUrl = null) {
  const generation = ++state.generation;
  state.solveRequest?.abort();
  if (state.objectUrl) URL.revokeObjectURL(state.objectUrl);
  if (el("equipment-dialog").open) el("equipment-dialog").close();
  el("allow-expansion").checked = false;
  el("fill-first").checked = false;
  Object.assign(state, {filename, objectUrl, image: null, scene: null, result: null, progress: null, solveRequest: null, selected: null,
    filter: "all", phase: "scan", solveError: "", scanError: "",
    revision: 0, nextAddition: 1, hidden: new Set(), selectedCell: null, unlockedCells: new Map(),
  });
  renderSourcePanel();
  inventory();
  renderResult();
  return generation;
}

async function loadScreenshot(file) {
  if (!file) return;
  if (file.size > state.maxUpload || !(/\.(?:jpe?g|png)$/i.test(file.name) || /^image\/(?:jpeg|png)$/.test(file.type))) {
    state.scanError = file.size > state.maxUpload ? "截图超过允许上传的大小。" : "请选择 JPEG 或 PNG 截图。";
    renderSourcePanel();
    return;
  }
  external.currentId = null;
  external.deferredId = external.snapshot?.job?.id ?? null;
  const generation = resetScreenshot(file.name, URL.createObjectURL(file));
  renderExternalStatus();
  try {
    const image = new Image();
    image.src = state.objectUrl;
    await image.decode().catch(() => { throw new Error("图片无法打开，请选择有效的原截图。"); });
    if (generation !== state.generation) return;
    state.image = image;
    renderSourcePanel();
    const mime = file.type === "image/png" || file.type === "image/jpeg" ? file.type : "application/octet-stream";
    const scene = await requestJson("/api/scenes", {method: "POST", headers: {"Content-Type": mime}, body: file});
    if (generation !== state.generation) return;
    state.scene = scene;
  } catch (error) {
    if (generation !== state.generation) return;
    state.scanError = error.message;
  }
  state.phase = null;
  renderSourcePanel();
  inventory();
  renderResult();
}

function renderExternalStatus() {
  if (!external.source) return;
  const job = external.snapshot?.job;
  const pending = job && job.id !== external.currentId;
  el("external-open").hidden = !pending;
  const {label, statuses, delivery} = external.source;
  const sent = delivery[job?.delivery];
  el("external-open").textContent = `查看 ${label} 截图`;
  el("external-status").textContent = pending ? `有 ${label} 截图可查看`
    : [statuses[external.snapshot?.connection], job?.id === external.currentId && sent].filter(Boolean).join(" · ");
}

function showExternalJob(job, {open = false} = {}) {
  if (open || external.currentId !== job.id) {
    external.currentId = job.id;
    external.deferredId = null;
    external.paused = false;
    form.elements.mode.value = "quick";
    form.elements.objective.value = "resonance";
    renderBudgetOptions();
    const generation = resetScreenshot(job.filename);
    if (job.image_url) {
      const image = new Image();
      image.src = job.image_url;
      image.decode().then(() => {
        if (generation !== state.generation) return;
        state.image = image;
        renderSourcePanel();
        if (state.scene) {
          inventory();
          renderResult();
        }
      }).catch(() => {
        if (generation !== state.generation) return;
        state.scanError = "外部截图暂时无法打开。";
        renderSourcePanel();
      });
    }
  }
  if (!external.paused && !state.revision) {
    const recognized = !state.scene && job.scene;
    if (recognized) state.scene = structuredClone(job.scene);
    state.phase = {scanning: "scan", optimizing: "solve"}[job.phase] ?? null;
    state.progress = job.progress ?? null;
    state.result = job.result ?? null;
    if (job.error) {
      if (state.scene?.can_optimize) state.solveError = job.error;
      else state.scanError = job.error;
    }
    if (recognized || job.error) {
      renderSourcePanel();
      inventory();
    }
    renderResult();
  }
  renderExternalStatus();
}

function showQQSetup(url) {
  const button = el("qq-setup-open");
  const dialog = el("qq-setup-dialog");
  const form = el("qq-setup-form");
  const error = el("qq-setup-error");
  const submit = form.querySelector('button[type="submit"]');
  el("external-source").hidden = false;
  el("external-status").textContent = "QQ Bot 缺少可用配置";
  button.hidden = false;
  button.onclick = () => dialog.showModal();
  el("qq-setup-cancel").onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    form.reset();
    error.textContent = "";
  });
  form.onsubmit = async event => {
    event.preventDefault();
    submit.disabled = true;
    error.textContent = "";
    try {
      const config = await requestJson(url, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(Object.fromEntries(new FormData(form))),
      });
      dialog.close();
      button.hidden = true;
      connectExternalSource(config);
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      submit.disabled = false;
    }
  };
}

function connectExternalSource(config) {
  external.source = config;
  el("external-source").hidden = false;
  const source = new EventSource(config.events_url);
  source.onmessage = (event) => {
    external.snapshot = JSON.parse(event.data);
    const job = external.snapshot.job;
    if (job) {
      if (job.id === external.currentId) {
        showExternalJob(job);
        return;
      }
      const manualWork = state.revision || state.solveRequest || el("equipment-dialog").open
        || (state.phase && !external.currentId);
      if (manualWork) external.deferredId = job.id;
      if (external.deferredId !== job.id) {
        showExternalJob(job);
        return;
      }
    }
    renderExternalStatus();
  };
  source.onerror = () => {
    external.snapshot = {...external.snapshot, connection: "disconnected"};
    renderExternalStatus();
  };
}

async function loadExample() {
  const generation = state.generation;
  const button = el("example-button");
  button.disabled = true;
  try {
    const response = await fetch("/api/example");
    if (!response.ok) throw new Error("示例截图暂不可用，请上传自己的截图。");
    const blob = await response.blob();
    if (generation !== state.generation) return;
    await loadScreenshot(new File([blob], "20260917a.jpg", {type: "image/jpeg"}));
  } catch (error) {
    if (generation === state.generation) {
      state.scanError = error.message;
      renderSourcePanel();
    }
  } finally {
    button.disabled = false;
  }
}

el("upload-button").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  loadScreenshot(fileInput.files[0]);
  fileInput.value = "";
});
const drop = el("source-panel");
drop.addEventListener("dragover", (event) => {
  event.preventDefault();
  drop.classList.add("dragging");
});
drop.addEventListener("dragleave", (event) => {
  if (!drop.contains(event.relatedTarget)) drop.classList.remove("dragging");
});
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("dragging");
  loadScreenshot(event.dataTransfer.files[0]);
});
document.addEventListener("paste", (event) => {
  const clipboard = event.clipboardData;
  if (!clipboard) return;
  const item = Array.from(clipboard.items).find((entry) => entry.kind === "file" && /^image\//.test(entry.type));
  const screenshot = item?.getAsFile() ?? Array.from(clipboard.files).find((file) => /^image\//.test(file.type));
  if (!screenshot) return;
  event.preventDefault();
  const name = {"image/png": "剪贴板截图.png", "image/jpeg": "剪贴板截图.jpg"}[screenshot.type];
  loadScreenshot(name ? new File([screenshot], name, {type: screenshot.type}) : screenshot);
});
el("toggle-source-lock").addEventListener("click", toggleSourceLock);
document.addEventListener("keydown", (event) => {
  if (event.code !== "Space" || event.defaultPrevented || event.isComposing ||
      event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || (!state.selected && !state.selectedCell) ||
      document.querySelector("dialog[open]")) return;
  const target = event.target;
  if (target instanceof Element) {
    const lock = target.closest(".source-lock");
    if (lock) {
      if (!state.selectedCell || lock.dataset.key !== cellKey(state.selectedCell)) return;
    } else if (target.closest("input, textarea, select, summary, a, [contenteditable]") ||
      target.closest("button:not(.item-row):not(.art-item)")) return;
  }
  event.preventDefault();
  if (event.repeat) return;
  if (state.selectedCell) toggleSourceLock();
  else toggleHidden(state.selected);
});
function renderBudgetOptions() {
  const budget = budgets[form.elements.mode.value];
  el("budget").replaceChildren(...budget.values.map((value) =>
    new Option(`${value} 秒`, value, value === budget.default, value === budget.default)));
}

for (const group of ["mode", "objective"]) {
  for (const control of form.elements[group]) {
    control.addEventListener("change", () => {
      if (group === "mode") renderBudgetOptions();
      setButtonState();
    });
  }
}
for (const control of document.querySelectorAll("[data-filter]")) {
  control.addEventListener("click", () => {
    state.filter = control.dataset.filter;
    inventory();
  });
}
el("result-image").addEventListener("click", (event) => {
  const displayed = state.result ?? state.progress;
  if (!displayed || !state.scene.board.bounds) return;
  const rect = event.currentTarget.getBoundingClientRect();
  const [left, top, right, bottom] = state.scene.board.bounds;
  const x = left + (event.clientX - rect.left) / rect.width * (right - left);
  const y = top + (event.clientY - rect.top) / rect.height * (bottom - top);
  const cell = state.scene.board.cells.find(({bounds: [l, t, r, b]}) => x >= l && x < r && y >= t && y < b);
  if (!cell) return;
  const owner = displayed.after.grid[cell.row - 1][cell.col - 1];
  const item = state.scene.items.find((entry) => entry.id === owner);
  if (item) selectItem(item);
});
el("source-canvas").addEventListener("click", (event) => {
  if (!state.image || !state.scene) return;
  const rect = event.currentTarget.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width * state.image.naturalWidth;
  const y = (event.clientY - rect.top) / rect.height * state.image.naturalHeight;
  const item = state.scene.items.find((entry) => entry.source !== "added" &&
    entry.cells.some(([l, t, r, b]) => x >= l && x < r && y >= t && y < b));
  if (item) selectItem(item);
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  solve();
});
el("help-button").addEventListener("click", () => el("help-dialog").showModal());
el("example-button").addEventListener("click", loadExample);
el("external-open").addEventListener("click", () => {
  if (external.snapshot?.job) showExternalJob(external.snapshot.job, {open: true});
});
el("add-equipment").addEventListener("click", () => openEquipmentPicker());
for (const [id, event] of [["equipment-query", "input"], ["equipment-element", "change"], ["equipment-type", "change"]]) {
  el(id).addEventListener(event, () => {
    if (state.catalog) showEquipmentOptions();
  });
}
requestJson("/api/status").then((info) => {
  termDefinitions = Object.assign(Object.create(null), info.term_definitions);
  itemDetail();
  state.maxUpload = info.max_upload_bytes;
  renderSourcePanel();
  setButtonState();
  el("engine-status").textContent = "引擎就绪";
  el("engine-status").dataset.ready = "true";
  el("example-button").hidden = !info.example;
  if (info.external_source?.setup_url) showQQSetup(info.external_source.setup_url);
  else if (info.external_source) connectExternalSource(info.external_source);
}).catch(() => {
  el("engine-status").textContent = "引擎连接失败";
});
