// 后天机缘图谱的浏览、整树详情和检索。
// < Last Update @ 2026-12-08 21:05:43 >
//
// CHANGELOG
//   - 2026-12-08  悬浮名单显示前辈的四个机缘槽位。
//   - 2026-12-08  悬停高亮机缘时查看拥有者的头像和昵称。
//   - 2026-12-08  在总览按前辈清单高亮已有机缘。
//   - 2026-12-07  接入前辈录屏解析弹窗。
//   - 2026-12-06  机缘树和词条的筛选条件分别清除。
//   - 2026-12-06  补充筛选说明弹窗。
//   - 2026-12-06  降低词条组底色饱和度，将最长行放在首行、最短行放在末行。
//   - 2026-12-06  词条按组配色，随可用宽度均衡换行。
//   - 2026-12-06  重排战斗词条组，使用等宽内边距。
//   - 2026-12-06  支持 Esc 清除机缘树和词条筛选。
//   - 2026-12-06  属性词条筛选仅显示增伤，收紧双形态弧线占用高度。
//   - 2026-12-06  统一单形态、双形态的筛选名称。
//   - 2026-12-06  按具体战斗机制细分词条组。
//   - 2026-12-06  按效果类别排列词条筛选项。
//   - 2026-12-06  按效果词条筛选节点，新增设置弹窗与随机示例。
//   - 2026-12-06  普通点击增减条件，Shift 组合双类型并通过弧线移除。
//   - 2026-12-06  支持多选属性和类型、精确双类型及条件回显。
//   - 2026-12-06  支持按装备类型筛选单类型和双类型机缘树。
//   - 2026-12-06  添加总览卡片列数切换。
//   - 2026-12-06  按机缘类型分区，统一打开完整机缘树。
//   - 2026-12-06  使用统一的蓝、紫、铜色词条标签。
//   - 2026-12-06  创建静态图谱。
"use strict";

const grades = ["凡品", "良品", "优品"];
const groups = ["全部", "单属性", "单形态", "双形态"];
// 读取数值前的效果名，去掉形态前缀，并合并同一数值对应的三维属性。
// < Last Update @ 2026-12-06 15:06:37 >
//
// CHANGELOG
//   - 2026-12-06  从机缘原文提取筛选词条。
function effectTerms(text) {
  const clauses = text.replace(/攻击、防御、生命各/g, "三维属性").split(/[，,。；;]+/);
  const terms = new Set();
  for (const clause of clauses) {
    const match = clause.match(/([^：:\d]+?)[+＋−-]\s*\d/);
    if (!match) continue;
    const name = match[1].trim().replace(/百分比$/, "").replace(/^攻击力$/, "攻击");
    terms.add(name);
  }
  return terms;
}

const byId = new Map(fateRecords.map(([id, name, effect, parentId]) =>
  [id, {id, name, effect, terms: effectTerms(effect), parentId, children: []}]));
const roots = [];
for (const node of byId.values()) {
  if (node.parentId === null) roots.push(node);
  else byId.get(node.parentId).children.push(node);
}
function indexTree(node, root, level) {
  node.root = root;
  node.level = level;
  node.group = Number(String(root.id)[0]);
  for (const child of node.children) indexTree(child, root, level + 1);
}
for (const root of roots) indexTree(root, root, 0);

const el = (tag, cls, value) => {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (value !== undefined) item.textContent = value;
  return item;
};
const $ = id => document.getElementById(id);
const detail = $("detail");
const rules = $("rules");
const settings = $("settings");
const filterHelp = $("filter-help");
const hideUnmatchedTrees = $("hide-unmatched-trees");
const highlightOwnedFates = $("highlight-owned-fates");
const clearEffectFilters = $("clear-effect-filters");
const forest = $("trees");
const ownerPanel = $("fate-owners");
const ownerList = $("fate-owners-list");
const query = $("query");
const popup = document.querySelector(".search-popup");
let filter = 0;
const selectedBadges = new Set();
const selectedPairs = new Set();
const selectedTerms = new Set();
const ownedFates = new Map();
const ancestorStorageKey = "acoppo:ancestor-list:v1";
let pendingType = "";
let matches = [];
let activeMatch = -1;
let ownerAnchor = null;
let ownerHideTimer;

// 总览与前辈窗口使用同一份本地清单。
// < Last Update @ 2026-12-08 00:03:48 >
//
// CHANGELOG
//   - 2026-12-08  导入和清除清单时同步更新总览的已有机缘。
const ancestorStore = {
  load() {
    const data = JSON.parse(localStorage.getItem(ancestorStorageKey) ?? "null");
    if (!Array.isArray(data?.ancestors) ||
        data.ancestors.some(card => !Array.isArray(card?.slots) || card.slots.length !== 4)) return null;
    return data;
  },
  save(data) {
    updateOwnedFates(data);
    localStorage.setItem(ancestorStorageKey, JSON.stringify(data));
  },
  clear() {
    localStorage.removeItem(ancestorStorageKey);
    updateOwnedFates(null);
  },
};

function updateOwnedFates(data) {
  ownedFates.clear();
  for (const ancestor of data?.ancestors ?? []) {
    for (const id of new Set(ancestor.slots)) {
      if (!byId.has(id)) continue;
      if (!ownedFates.has(id)) ownedFates.set(id, []);
      ownedFates.get(id).push(ancestor);
    }
  }
  const wasActive = highlightOwnedFates.checked;
  highlightOwnedFates.disabled = !ownedFates.size;
  if (highlightOwnedFates.disabled) highlightOwnedFates.checked = false;
  $("owned-fates-toggle").title = ownedFates.size ? "高亮前辈已有机缘" : "导入前辈录屏后可高亮已有机缘";
  if (wasActive) renderForest();
}

// 前辈窗口和机缘悬浮面板共用头像、文字昵称和裁片。
// < Last Update @ 2026-12-08 00:36:58 >
//
// CHANGELOG
//   - 2026-12-08  统一显示本地录屏里的前辈身份。
function ancestorIdentity(ancestor) {
  const isImage = value => typeof value === "string" && value.startsWith("data:image/");
  let portrait = el("span", "ancestor-portrait");
  if (isImage(ancestor.portrait)) {
    portrait = el("img", "ancestor-portrait");
    portrait.src = ancestor.portrait;
    portrait.alt = ancestor.element ? ancestor.element + "属性前辈头像" : "前辈头像";
    portrait.loading = "lazy";
  }
  let name;
  if (typeof ancestor.nickname === "string" && ancestor.nickname.trim()) {
    name = el("span", "ancestor-nickname", ancestor.nickname);
  } else if (isImage(ancestor.nicknameImage)) {
    name = el("img", "ancestor-name");
    name.src = ancestor.nicknameImage;
    name.alt = "前辈昵称裁片";
  } else {
    name = el("span", "", "昵称待确认");
  }
  return {portrait, name};
}

// 前辈窗口和悬浮名单按相同顺序显示四个槽位。
// < Last Update @ 2026-12-08 21:05:43 >
//
// CHANGELOG
//   - 2026-12-08  将机缘槽位用于前辈清单和悬浮名单。
function ancestorSlots(ancestor) {
  const slots = el("div", "ancestor-slots");
  ancestor.slots.forEach((value, index) => {
    const fate = byId.get(value);
    const slot = fate ? fateTag(fate) :
      value === "empty" ? el("span", "fate-tag ancestor-slot-empty", "仙缘不足") :
        el("span", "ancestor-slot-empty pending", "待确认");
    slot.setAttribute("aria-label", "槽位 " + (index + 1) + " " + slot.textContent);
    slots.append(slot);
  });
  return slots;
}

function hideFateOwners() {
  clearTimeout(ownerHideTimer);
  if (!ownerAnchor) return;
  ownerAnchor.removeAttribute("aria-describedby");
  ownerAnchor = null;
  ownerPanel.hidden = true;
  ownerList.replaceChildren();
}

function placeFateOwners() {
  if (!ownerAnchor) return;
  const margin = 10;
  const gap = 6;
  const {clientWidth, clientHeight} = document.documentElement;
  const {left, right, top, bottom} = ownerAnchor.getBoundingClientRect();
  if (bottom <= 0 || top >= clientHeight || right <= 0 || left >= clientWidth) {
    hideFateOwners();
    return;
  }
  const below = clientHeight - bottom - gap - margin;
  const above = top - gap - margin;
  ownerPanel.style.maxHeight = "";
  const showBelow = below >= ownerPanel.offsetHeight || below >= above;
  ownerPanel.style.maxHeight = Math.min(320, showBelow ? below : above) + "px";
  const width = ownerPanel.offsetWidth;
  const x = (left + right - width) / 2;
  const y = showBelow ? bottom + gap : top - gap - ownerPanel.offsetHeight;
  ownerPanel.style.left = Math.max(margin, Math.min(x, clientWidth - width - margin)) + "px";
  ownerPanel.style.top = y + "px";
}

function scheduleOwnerHide() {
  clearTimeout(ownerHideTimer);
  ownerHideTimer = setTimeout(hideFateOwners, 180);
}

document.addEventListener("pointerover", event => {
  if (event.pointerType === "touch") return;
  const tag = event.target.closest(".fate-tag");
  const node = tag?.closest("[data-node]");
  if (!node) return;
  const id = Number(node.dataset.node);
  const fate = byId.get(id);
  if (!fate) return;
  const owners = highlightOwnedFates.checked ? ownedFates.get(id) ?? [] : [];
  clearTimeout(ownerHideTimer);
  if (ownerAnchor === tag) return;
  hideFateOwners();
  ownerAnchor = tag;
  tag.setAttribute("aria-describedby", ownerPanel.id);
  const host = tag.closest("dialog") ?? document.body;
  if (ownerPanel.parentElement !== host) host.append(ownerPanel);
  $("fate-owners-name").textContent = fate.name;
  $("fate-effect").textContent = fate.effect;
  $("fate-owners-count").textContent = owners.length ? owners.length + " 位前辈" : "";
  ownerList.hidden = !owners.length;
  ownerList.replaceChildren(...owners.map(ancestor => {
    const row = el("li", "fate-owner");
    const {portrait, name} = ancestorIdentity(ancestor);
    const info = el("div");
    info.append(name, ancestorSlots(ancestor));
    row.append(portrait, info);
    return row;
  }));
  ownerPanel.hidden = false;
  ownerList.scrollTop = 0;
  placeFateOwners();
});
document.addEventListener("pointerout", event => {
  if (ownerAnchor?.contains(event.target) && !ownerAnchor.contains(event.relatedTarget) &&
      !ownerPanel.contains(event.relatedTarget)) scheduleOwnerHide();
});
ownerPanel.addEventListener("pointerenter", () => clearTimeout(ownerHideTimer));
ownerPanel.addEventListener("pointerleave", scheduleOwnerHide);
detail.addEventListener("close", hideFateOwners);
detail.addEventListener("scroll", placeFateOwners, {passive: true});
window.addEventListener("resize", placeFateOwners);
window.addEventListener("scroll", placeFateOwners, {passive: true});

// 创建总览、详情和搜索共用的品级标签。
// < Last Update @ 2026-12-06 11:53:26 >
//
// CHANGELOG
//   - 2026-12-06  按品级为机缘名称着色。
function fateTag(node) {
  return el("span", "fate-tag t" + node.level, node.name);
}

function graphNode(node, className) {
  const item = el("span", className);
  item.dataset.node = node.id;
  item.append(fateTag(node));
  return item;
}

const svgNS = "http://www.w3.org/2000/svg";
const graphObserver = new ResizeObserver(entries => {
  for (const {target} of entries) drawWires(target);
});
function prepareGraph(graph, direction) {
  graph.classList.add("graph");
  graph.dataset.direction = direction;
  const svg = document.createElementNS(svgNS, "svg");
  svg.classList.add("wires");
  svg.setAttribute("aria-hidden", "true");
  graph.prepend(svg);
  graphObserver.observe(graph);
}
function drawWires(graph) {
  const bounds = graph.getBoundingClientRect();
  if (!bounds.width || !bounds.height) return;
  const svg = graph.querySelector(".wires");
  const positions = new Map(Array.from(graph.querySelectorAll("[data-node]"),
    item => [Number(item.dataset.node), item.getBoundingClientRect()]));
  const paths = [];
  for (const [id, child] of positions) {
    const parent = positions.get(byId.get(id).parentId);
    if (!parent) continue;
    let d;
    if (graph.dataset.direction === "right") {
      const x = parent.right - bounds.left, y = parent.top + parent.height / 2 - bounds.top;
      const x2 = child.left - bounds.left, y2 = child.top + child.height / 2 - bounds.top;
      const mid = (x + x2) / 2;
      d = 'M ' + x + ' ' + y + ' C ' + mid + ' ' + y + ', ' + mid + ' ' + y2 + ', ' + x2 + ' ' + y2;
    } else {
      const x = parent.left + parent.width / 2 - bounds.left, y = parent.bottom - bounds.top;
      const x2 = child.left + child.width / 2 - bounds.left, y2 = child.top - bounds.top;
      const mid = (y + y2) / 2;
      d = 'M ' + x + ' ' + y + ' C ' + x + ' ' + mid + ', ' + x2 + ' ' + mid + ', ' + x2 + ' ' + y2;
    }
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("d", d);
    path.setAttribute("pathLength", "1");
    paths.push(path);
  }
  svg.replaceChildren(...paths);
}

function levels(root) {
  return [[root], root.children, root.children.flatMap(child => child.children)];
}
function renderHero() {
  const graph = $("hero-tree");
  const example = roots[Math.floor(Math.random() * roots.length)];
  graph.setAttribute("aria-label", example.name + "传功分支");
  for (const level of levels(example)) {
    const column = el("div", "hero-level");
    for (const node of level) column.append(graphNode(node, "hero-node"));
    graph.append(column);
  }
  prepareGraph(graph, "right");
  for (const [count, title] of [[roots.length, "棵树"], [byId.size, "个机缘"],
    [Array.from(byId.values()).filter(n => n.level === 2).length, "条传功序列"]]) {
    const stat = el("span");
    stat.append(el("b", "", count), title);
    $("stats").append(stat);
  }
}

// 角标来自装备预制体 EquipItem 的属性和类型图层。
function badgeImage(label) {
  const badge = el("img", "equipment-badge");
  badge.src = "./img/badges/" + label + ".png";
  badge.alt = label;
  return badge;
}

function rootBadgeLabels(root) {
  return root.group === 1 ? root.effect[0] : root.name.slice(0, root.group - 1);
}

function matchesEffect(node) {
  return Array.from(selectedTerms).some(term => node.terms.has(term));
}

function makeCard(root) {
  const card = el("button", "tree-card");
  card.type = "button";
  card.setAttribute("aria-label", "查看" + root.name + "的完整机缘树");
  card.setAttribute("aria-haspopup", "dialog");
  card.addEventListener("click", () => openTree(root));

  const badges = el("span", "equipment-badges");
  badges.append(...Array.from(rootBadgeLabels(root), badgeImage));

  const graph = el("span", "card-tree");
  const [, middle, leaves] = levels(root);
  graph.append(graphNode(root, "root-node"));
  graph.style.setProperty("--leaves", leaves.length);
  for (const rowNodes of [middle, leaves]) {
    const row = el("span", "node-row");
    for (const node of rowNodes) {
      const item = graphNode(node, "card-node");
      if (node.level === 1) item.style.gridColumn = "span " + node.children.length;
      row.append(item);
    }
    graph.append(row);
  }
  card.append(badges, graph);
  prepareGraph(graph, "down");
  return card;
}

function renderForest() {
  hideFateOwners();
  for (const graph of forest.querySelectorAll(".graph")) graphObserver.unobserve(graph);
  forest.replaceChildren();
  const hasTargets = selectedBadges.size > 0 || selectedPairs.size > 0;
  for (const [i, title] of groups.entries()) {
    if (!i || (filter && i !== filter)) continue;
    const matchingRoots = roots.filter(root => {
      if (root.group !== i) return false;
      if (hideUnmatchedTrees.checked && selectedTerms.size &&
          !levels(root).some(level => level.some(matchesEffect))) return false;
      if (!hasTargets) return true;
      const labels = rootBadgeLabels(root);
      return Array.from(labels).some(label => selectedBadges.has(label)) ||
        (i === 3 && selectedPairs.has(Array.from(labels).sort().join("")));
    });
    if (!matchingRoots.length) continue;
    const section = el("section", "tree-group group-" + i);
    const heading = el("h3", "group-title", title);
    heading.id = "tree-group-" + i;
    section.setAttribute("aria-labelledby", heading.id);
    const grid = el("div", "tree-grid");
    grid.append(...matchingRoots.map(makeCard));
    section.append(heading, grid);
    forest.append(section);
  }
  if (selectedTerms.size || highlightOwnedFates.checked) {
    for (const item of forest.querySelectorAll("[data-node]")) {
      const id = Number(item.dataset.node);
      const termMismatch = selectedTerms.size > 0 && !matchesEffect(byId.get(id));
      const unowned = highlightOwnedFates.checked && !ownedFates.has(id);
      item.classList.toggle("effect-muted", termMismatch || unowned);
    }
  }
  for (const button of $("effect-options").querySelectorAll(".effect-chip")) {
    button.setAttribute("aria-pressed", String(selectedTerms.has(button.textContent)));
  }
  clearEffectFilters.disabled = !selectedTerms.size;
  if (!forest.childElementCount) {
    forest.append(el("p", "filter-empty", "没有符合当前条件的机缘树。"));
  }
  for (const [i, button] of Array.from($("filters").children).entries()) {
    button.setAttribute("aria-pressed", String(!hasTargets && i === filter));
  }
  const pairedBadges = new Set(Array.from(selectedPairs).flatMap(pair => Array.from(pair)));
  for (const id of ["type-filters", "attribute-filters"]) {
    for (const button of $(id).children) {
      const badge = button.dataset.badge;
      const active = selectedBadges.has(badge);
      const paired = pairedBadges.has(badge);
      button.setAttribute("aria-pressed", String(active || paired));
      button.classList.toggle("is-paired", paired);
      button.classList.toggle("is-selected", active);
      button.classList.toggle("is-pending", badge === pendingType);
      button.classList.toggle("is-muted", (hasTargets || !!pendingType) && !active && !paired &&
        badge !== pendingType);
    }
  }
  $("pair-hint").textContent = pendingType ? "已选 " + pendingType + "，按 Shift 再选一个形态" : "";
  renderPairArcs();
}

function clearTreeFilters() {
  selectedBadges.clear();
  selectedPairs.clear();
  pendingType = "";
  filter = 0;
}

for (const [i, group] of groups.entries()) {
  const button = el("button", "", group);
  button.append(el("small", "", i ? roots.filter(r => r.group === i).length : roots.length));
  button.onclick = () => {
    clearTreeFilters();
    filter = i;
    renderForest();
  };
  $("filters").append(button);
}

function selectBadge(event, badge, isType) {
  if (event.ctrlKey) {
    clearTreeFilters();
    selectedBadges.add(badge);
  } else if (event.shiftKey && isType) {
    if (!pendingType || pendingType === badge) {
      pendingType = pendingType ? "" : badge;
    } else {
      selectedPairs.add([pendingType, badge].sort().join(""));
      pendingType = "";
      filter = 0;
    }
  } else {
    if (selectedBadges.has(badge)) selectedBadges.delete(badge);
    else selectedBadges.add(badge);
    pendingType = "";
    filter = 0;
  }
  renderForest();
}

// 弧线按类型按钮的实际位置绘制，并独立移除其对应的双类型条件。
function renderPairArcs() {
  const svg = $("pair-arcs");
  const row = $("type-filters");
  const offset = row.getBoundingClientRect().left;
  const buttons = Array.from(row.children);
  const positions = new Map(buttons.map((button, index) => {
    const bounds = button.getBoundingClientRect();
    return [button.dataset.badge, {index, x: bounds.left + bounds.width / 2 - offset}];
  }));
  let height = 0;
  const arcs = [];
  for (const pair of selectedPairs) {
    const [a, b] = Array.from(pair, label => positions.get(label));
    const depth = 14 + 6 * Math.abs(a.index - b.index);
    // 三次贝塞尔曲线的最低点在中点，纵坐标为 0.75 × depth + 0.5。
    height = Math.max(height, Math.ceil(depth * 0.75 + 2));
    const arc = document.createElementNS(svgNS, "g");
    arc.classList.add("pair-arc");
    arc.setAttribute("role", "button");
    arc.setAttribute("tabindex", "0");
    const label = "移除双形态筛选 " + Array.from(pair).join("＋");
    arc.setAttribute("aria-label", label);
    const title = document.createElementNS(svgNS, "title");
    title.textContent = label;
    arc.append(title);
    const curve = "M " + a.x + " 2 C " + a.x + " " + depth + ", " +
      b.x + " " + depth + ", " + b.x + " 2";
    for (const className of ["pair-hit", "pair-line"]) {
      const path = document.createElementNS(svgNS, "path");
      path.setAttribute("d", curve);
      path.classList.add(className);
      arc.append(path);
    }
    const removePair = () => {
      const restoreFocus = arc === document.activeElement;
      selectedPairs.delete(pair);
      renderForest();
      if (restoreFocus) buttons[a.index].focus({preventScroll: true});
    };
    arc.addEventListener("click", removePair);
    arc.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        removePair();
      }
    });
    arcs.push(arc);
  }
  svg.style.height = (height || 0) + "px";
  svg.parentElement.style.paddingBottom = (height || 0) + "px";
  svg.replaceChildren(...arcs);
}
new ResizeObserver(renderPairArcs).observe($("type-filters"));

for (const [group, id] of [[2, "type-filters"], [1, "attribute-filters"]]) {
  for (const root of roots.filter(root => root.group === group)) {
    const badge = rootBadgeLabels(root);
    const button = el("button", "badge-filter");
    button.type = "button";
    button.dataset.badge = badge;
    button.title = badge;
    button.append(badgeImage(badge));
    button.addEventListener("click", event => selectBadge(event, badge, group === 2));
    $(id).append(button);
  }
}

const allTerms = new Set(Array.from(byId.values())
  .flatMap(node => Array.from(node.terms))
  .filter(term => !/^[金木水火土雷邪体]系抵抗$/.test(term)));
// 空行对应常用桌面宽度下的四行，窄窗继续按整组换行。
const termGroups = [
  ["属性", Array.from("金木水火土雷邪体", element => element + "系增伤"), "#dee5cc"],
  ["法宝", ["法宝增伤", "法宝减伤"], "#efdee2"],

  ["基础属性与增伤", ["攻击", "生命", "防御", "三维属性", "增伤"], "#f1ead5"],
  ["毒与灼烧", ["毒增伤", "灼烧增伤"], "#cfded0"],
  ["穿甲", ["穿甲", "穿甲抵抗"], "#dddedb"],
  ["回复", ["治疗效果", "汲取率"], "#eaddce"],

  ["怒气技", ["怒气回复效率", "怒气技增伤", "怒气技减伤"], "#d1e4dd"],
  ["连击", ["连击增伤", "忽视连击"], "#e8ecd7"],
  ["反击", ["反击增伤", "忽视反击"], "#e5d6d0"],
  ["闪避", ["忽视闪避"], "#e8ebe8"],

  ["暴击", ["暴击", "暴击增伤", "忽视暴击"], "#e6ced4"],
  ["普攻", ["普攻增伤", "普攻减伤"], "#d7ddcc"],
  ["击晕", ["击晕增伤", "忽视击晕"], "#ebe6d7"],
  ["护盾", ["护盾效果", "破盾强化"], "#cbdad5"]
];
const groupedTerms = new Set(termGroups.flatMap(([, terms]) => terms));
const otherTerms = Array.from(allTerms).filter(term => !groupedTerms.has(term));
for (const [label, terms, fill] of [...termGroups, ["其他", otherTerms, "#dae2db"]]) {
  const group = el("div", "effect-chip-group");
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", label);
  group.style.setProperty("--chip-fill", fill);
  for (const term of terms.filter(term => allTerms.has(term))) {
    const button = el("button", "effect-chip", term);
    button.type = "button";
    button.addEventListener("click", () => {
      if (selectedTerms.has(term)) selectedTerms.delete(term);
      else selectedTerms.add(term);
      renderForest();
    });
    group.append(button);
  }
  // 组间的空格提供换行点，让浏览器按整组平衡各行宽度。
  if (group.childElementCount) $("effect-options").append(group, " ");
}
hideUnmatchedTrees.addEventListener("change", renderForest);
highlightOwnedFates.addEventListener("change", renderForest);
clearEffectFilters.addEventListener("click", () => {
  selectedTerms.clear();
  renderForest();
});

function openTree(root, highlightedNode = null) {
  hideFateOwners();
  const previousGraph = $("detail-body").querySelector(".graph");
  if (previousGraph) graphObserver.unobserve(previousGraph);

  $("detail-title").textContent = "后天机缘树：" + Array.from(rootBadgeLabels(root)).join("＋");
  const graph = el("div", "detail-graph");
  const labels = el("div", "detail-labels");
  levels(root).forEach((level, i) => {
    labels.append(el("span", "grade t" + i, grades[i]));
    const column = el("div", "detail-column");
    for (const node of level) {
      const entry = graphNode(node, "entry");
      entry.classList.toggle("selected", node === highlightedNode);
      entry.append(el("span", "entry-effect", node.effect));
      column.append(entry);
    }
    graph.append(column);
  });
  $("detail-body").replaceChildren(labels, graph);
  prepareGraph(graph, "right");
  detail.scrollTop = 0;
  if (!detail.open) detail.showModal();
  drawWires(graph);
}

document.addEventListener("click", event => {
  if (!event.target.closest(".search-wrap")) hideSearch();
});
const dialogs = [detail, rules, settings, filterHelp, $("ancestors")];
for (const dialog of dialogs) {
  dialog.querySelector(".close").onclick = () => dialog.close();
  dialog.addEventListener("click", event => {
    const r = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < r.left || event.clientX > r.right ||
        event.clientY < r.top || event.clientY > r.bottom)) dialog.close();
  });
}
$("rules-open").onclick = () => rules.showModal();
$("settings-open").onclick = () => settings.showModal();
$("filter-help-open").onclick = () => filterHelp.showModal();
$("ancestors-open").onclick = async () => {
  try {
    const {mountAncestorDialog} = await import("./ancestor-dialog.js?v=20261214-scroll");
    mountAncestorDialog(byId, {badgeImage, ancestorIdentity, ancestorSlots}, ancestorStore);
  } catch {
    $("ancestor-status").textContent = "请通过静态网站或本地 HTTP 地址打开页面，以加载录屏解析。";
  }
  if (!$("ancestors").open) $("ancestors").showModal();
};

function hideSearch() {
  popup.hidden = true;
  query.setAttribute("aria-expanded", "false");
  query.removeAttribute("aria-activedescendant");
  activeMatch = -1;
}
function setMatch(index) {
  if (!matches.length) return;
  activeMatch = (index + matches.length) % matches.length;
  for (const [i, option] of Array.from($("matches").children).entries()) {
    const active = i === activeMatch;
    option.classList.toggle("active", active);
    option.setAttribute("aria-selected", String(active));
    if (active) {
      query.setAttribute("aria-activedescendant", option.id);
      option.scrollIntoView({block:"nearest"});
    }
  }
}
function renderSearch() {
  const term = query.value.trim();
  if (!term) { hideSearch(); return; }
  matches = Array.from(byId.values()).filter(n => n.name.includes(term))
    .sort((a,b) => Number(b.name === term) - Number(a.name === term) || a.name.indexOf(term) - b.name.indexOf(term));
  activeMatch = -1;
  query.removeAttribute("aria-activedescendant");
  $("matches").replaceChildren(...matches.map((n,i) => {
    const option = el("div", "match");
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", "false");
    option.id = "match-" + n.id;
    option.append(fateTag(n), el("span", "search-grade", grades[n.level]),
      el("small", "", n.root.name));
    option.onmousedown = event => event.preventDefault();
    option.onclick = () => selectMatch(i);
    return option;
  }));
  $("empty").hidden = !!matches.length;
  popup.hidden = false;
  popup.scrollTop = 0;
  query.setAttribute("aria-expanded", "true");
}
function selectMatch(i) {
  const node = matches[i];
  if (!node) return;
  hideSearch();
  openTree(node.root, node);
}
query.addEventListener("input", renderSearch);
query.addEventListener("focus", renderSearch);
query.addEventListener("blur", hideSearch);
query.addEventListener("keydown", event => {
  if (event.isComposing || event.keyCode === 229) return;
  if (event.key === "Escape") hideSearch();
  else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    if (popup.hidden) renderSearch();
    if (!popup.hidden) setMatch(activeMatch < 0 && event.key === "ArrowUp" ? matches.length-1 :
      activeMatch + (event.key === "ArrowDown" ? 1 : -1));
  } else if (event.key === "Enter" && !popup.hidden) {
    event.preventDefault();
    selectMatch(Math.max(0, activeMatch));
  }
});
document.addEventListener("keydown", event => {
  if (dialogs.some(dialog => dialog.open)) return;
  if (event.key === "Escape" && !event.isComposing && event.keyCode !== 229 &&
      (filter || selectedBadges.size || selectedPairs.size || selectedTerms.size || pendingType ||
        highlightOwnedFates.checked)) {
    clearTreeFilters();
    selectedTerms.clear();
    highlightOwnedFates.checked = false;
    renderForest();
  }
  if (event.key === "/" && event.target !== query && !event.ctrlKey && !event.metaKey) {
    event.preventDefault(); query.focus(); query.select();
  }
});
for (const button of $("layout-switch").children) {
  button.addEventListener("click", () => {
    $("trees").dataset.columns = button.dataset.columns;
    for (const option of $("layout-switch").children) {
      option.setAttribute("aria-pressed", String(option === button));
    }
  });
}
try {
  updateOwnedFates(ancestorStore.load());
} catch {
  // 本地清单无法读取时仍可浏览图谱，原因在前辈窗口中提示。
}
renderHero();
renderForest();
