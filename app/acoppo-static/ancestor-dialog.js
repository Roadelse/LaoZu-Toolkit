// 导入前辈录屏、呈现识别结果并恢复浏览器本地清单。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-07  解析录屏时统一识别昵称，提供清除历史清单的入口。
//   - 2026-12-07  按需识别、保存及显示可复制的昵称。
//   - 2026-12-07  显示录屏昵称，支持属性图标多选。
//   - 2026-12-07  增加导入、粘贴、进度、按属性查看及本地保存。
import {prepareAncestorScan} from "./ancestor-scan.js?v=20261213-frame-quality";
import {scanAncestorVideo} from "./ancestor-video.js?v=20261213-pixels";

const byElement = "金木水火土雷邪体";
let mounted = false;

function normalizeList(data, catalog) {
  if (!data) return null;
  for (const record of data.ancestors) {
    record.slots = record.slots.map(value => value === "empty" || catalog.has(value) ? value : null);
    if (!record.element || !byElement.includes(record.element)) record.element = null;
  }
  return data;
}

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

// 挂载一次事件，解析完成后才切换当前清单并保存。
// < Last Update @ 2026-12-08 21:05:43 >
//
// CHANGELOG
//   - 2026-12-08  与总览悬浮面板共用机缘槽位展示。
//   - 2026-12-08  与总览悬浮面板共用前辈身份展示。
//   - 2026-12-08  未识别的昵称直接显示原始裁片。
//   - 2026-12-08  选择或粘贴录屏即解析，清除历史数据前先确认。
//   - 2026-12-07  增加属性筛选清除和词条排序，去掉昵称旁重复的属性标记。
//   - 2026-12-07  展示随录屏生成的昵称和未识别裁片，支持清除历史。
//   - 2026-12-07  属性多选取并集。
//   - 2026-12-07  上传和剪贴板走同一路径，保留上一份成功结果。
export function mountAncestorDialog(catalog, {badgeImage, ancestorIdentity, ancestorSlots}, store) {
  if (mounted) return;
  mounted = true;
  const id = name => document.getElementById(name);
  const dialog = id("ancestors");
  const input = id("ancestor-video");
  const filename = id("ancestor-filename");
  const cancel = id("ancestor-cancel");
  const clearHistory = id("ancestor-clear-history");
  const progress = id("ancestor-progress");
  const status = id("ancestor-status");
  const threads = id("ancestor-threads");
  const timing = id("ancestor-timing");
  const elementFilter = id("ancestor-element");
  const clearElement = id("ancestor-clear-element");
  const sortRule = id("ancestor-sort");
  const reverseSort = id("ancestor-reverse-sort");
  const results = id("ancestor-results");
  const summary = id("ancestor-summary");
  const selectedElements = new Set();
  let ascending = false;
  let job = null;
  let data = null;
  let templates;

  const say = (text, error = false) => {
    status.textContent = text;
    status.classList.toggle("error", error);
  };

  function showTiming(profile, prepareMs, totalMs) {
    const seconds = ms => (ms / 1000).toFixed(2) + " 秒";
    const paths = {webcodecs: "WebCodecs", wasm: "HEVC 软件解码", native: "浏览器逐帧跳转"};
    const info = timing.querySelector("dl");
    info.replaceChildren();
    const add = (label, value) => {
      const row = el("div");
      row.append(el("dt", "", label), el("dd", "", value));
      info.append(row);
    };
    timing.querySelector("strong").textContent = seconds(totalMs);
    add("模板准备", seconds(prepareMs));
    add("视频扫描", seconds(profile.framesMs));
    add("昵称识别与词条复核", seconds(profile.ocrMs));
    add("清单整理与保存", seconds(Math.max(0, totalMs - prepareMs - profile.framesMs - profile.ocrMs)));
    info.append(el("dt", "timing-section", "视频扫描明细"));
    if (profile.restarts) add("解码回退（" + profile.restarts + " 次）", seconds(profile.retryMs));
    add("解码等待", seconds(profile.decodeWaitMs));
    add("取图与缩放", seconds(profile.drawMs));
    add("定位与追踪", seconds(profile.alignMs));
    add("裁片筛选", seconds(profile.cropMs));
    add("识别结果合并", seconds(profile.mergeMs));
    const accounted = profile.retryMs + profile.decodeWaitMs + profile.drawMs + profile.alignMs +
      profile.cropMs + profile.mergeMs;
    add("匹配等待与调度", seconds(Math.max(0, profile.framesMs - accounted)));
    info.append(el("dt", "timing-section", "解码与并行处理（累计用时可重叠）"));
    add("解码方式", paths[profile.decodePath] + (profile.preferSoftware ? "（请求软件解码）" : ""));
    if (profile.pixelFormat) add("像素格式", profile.pixelFormat);
    add("亮度检测", profile.motionFailed ? "读取失败" : profile.motionFrames + " 帧");
    add("亮度读取与检测", seconds(profile.motionMs));
    add("RGBA 复制", seconds(profile.rgbaMs));
    add("画布写入、缩放及其他", seconds(Math.max(0, profile.drawMs - profile.motionMs - profile.rgbaMs)));
    add("总帧 / 局部读取 / 跳过", [profile.frames, profile.copiedFrames, profile.skippedFrames].join(" / "));
    add("帧识别线程", profile.workerFrames ? profile.workers : "主线程");
    add("OCR 线程", profile.ocrWorkers);
    add("角标匹配（累计）", seconds(profile.badgeMs));
    add("词条匹配（累计）", seconds(profile.termMs));
    timing.open = false;
    timing.hidden = false;
  }

  function render() {
    id("ancestor-results-head").hidden = !data;
    results.replaceChildren();
    if (!data) return;
    clearElement.disabled = selectedElements.size === 0;
    for (const button of elementFilter.children) {
      const active = selectedElements.has(button.dataset.element);
      button.setAttribute("aria-pressed", String(active));
      button.classList.toggle("is-muted", selectedElements.size > 0 && !active);
    }
    const cards = data.ancestors.filter(ancestor => !selectedElements.size || selectedElements.has(ancestor.element))
      .map(ancestor => {
        const grades = [0, 0, 0];
        for (const value of ancestor.slots) {
          const fate = catalog.get(value);
          if (fate) grades[fate.level]++;
        }
        return {ancestor, grades, count: grades[0] + grades[1] + grades[2]};
      });
    const byQuality = sortRule.value === "quality";
    const direction = ascending ? -1 : 1;
    cards.sort((a, b) => direction * (byQuality
      ? b.grades[2] - a.grades[2] || b.grades[1] - a.grades[1] || b.grades[0] - a.grades[0]
      : b.count - a.count));
    const pending = data.ancestors.filter(card => !card.element || card.slots.includes(null)).length;
    const label = cards.length === data.ancestors.length ? "共 " + cards.length : cards.length + " / " + data.ancestors.length;
    summary.textContent = label + " 位前辈" + (pending ? " · " + pending + " 位含待确认项" : "");
    if (data.savedAt) summary.title = "导入于 " + new Date(data.savedAt).toLocaleString();
    for (const {ancestor} of cards) {
      const card = el("article", "ancestor-card");
      const info = el("div");
      const heading = el("h3", "ancestor-card-title");
      const {portrait, name} = ancestorIdentity(ancestor);
      card.append(portrait);
      heading.append(name);
      if (!ancestor.element) heading.append(el("span", "", "属性待确认"));
      if (Number.isFinite(ancestor.time)) {
        heading.title = "录屏 " + ancestor.time.toFixed(1) + " 秒";
      }
      info.append(heading, ancestorSlots(ancestor));
      card.append(info);
      results.append(card);
    }
    if (!cards.length) results.append(el("p", "ancestor-status", "没有符合当前属性条件的前辈。"));
  }

  function clearElementFilters() {
    selectedElements.clear();
    render();
  }

  clearElement.addEventListener("click", clearElementFilters);
  sortRule.addEventListener("change", render);
  reverseSort.addEventListener("click", () => {
    ascending = !ascending;
    reverseSort.setAttribute("aria-pressed", String(ascending));
    reverseSort.title = ascending ? "当前从低到高，点击反转" : "当前从高到低，点击反转";
    render();
  });

  for (const element of byElement) {
    const button = el("button", "badge-filter");
    button.type = "button";
    button.title = element;
    button.dataset.element = element;
    button.append(badgeImage(element));
    button.addEventListener("click", event => {
      if (event.ctrlKey) {
        selectedElements.clear();
        selectedElements.add(element);
      } else if (selectedElements.has(element)) {
        selectedElements.delete(element);
      } else {
        selectedElements.add(element);
      }
      render();
    });
    elementFilter.append(button);
  }

  input.addEventListener("change", () => {
    const file = input.files[0];
    input.value = "";
    analyzeVideo(file);
  });
  document.addEventListener("paste", event => {
    if (!dialog.open || job || !event.clipboardData) return;
    const items = [...event.clipboardData.files];
    if (!items.length) {
      for (const item of event.clipboardData.items) {
        const pasted = item.getAsFile();
        if (pasted) items.push(pasted);
      }
    }
    const video = items.find(isVideo);
    if (video) {
      event.preventDefault();
      analyzeVideo(video);
    }
  });
  dialog.addEventListener("cancel", event => {
    if (job || !selectedElements.size) return;
    event.preventDefault();
    clearElementFilters();
  });
  dialog.addEventListener("close", () => job?.abort());
  cancel.addEventListener("click", () => job?.abort());
  clearHistory.addEventListener("click", () => {
    if (!window.confirm("确定清除当前浏览器保存的前辈机缘清单吗？")) return;
    try {
      store.clear();
    } catch {
      say("无法清除浏览器中的历史数据。", true);
      return;
    }
    data = null;
    timing.hidden = true;
    clearElementFilters();
    say("已清除前辈历史数据。");
  });

  function isVideo(file) {
    return file.type.startsWith("video/") || /\.(mp4|mov|m4v|webm|mkv)$/i.test(file.name);
  }

  async function analyzeVideo(file) {
    if (!file || job) return;
    if (!isVideo(file)) {
      say("请选择视频文件。", true);
      return;
    }
    const start = performance.now();
    timing.hidden = true;
    threads.disabled = true;
    filename.textContent = file.name || "已粘贴录屏";
    job = new AbortController();
    const {signal} = job;
    cancel.hidden = false;
    clearHistory.disabled = true;
    input.disabled = true;
    progress.hidden = false;
    progress.removeAttribute("value");
    say("正在读取录屏…");
    try {
      templates ??= await prepareAncestorScan(catalog.values());
      signal.throwIfAborted();
      const prepareMs = performance.now() - start;
      const {profile, ...scanned} = await scanAncestorVideo(file, templates, (fraction, phase) => {
        if (fraction === null) progress.removeAttribute("value");
        else progress.value = fraction;
        say(phase || "正在识别前辈与词条 · " + Math.round(fraction * 100) + "%");
      }, signal, Number(threads.value));
      signal.throwIfAborted();
      if (!scanned.ancestors.some(card => card.element && card.slots.some(value => catalog.has(value)))) {
        throw new Error("未找到可识别的前辈。请录制「选择前辈随机继承后天词条」列表。");
      }
      data = {...scanned, savedAt: Date.now()};
      clearElementFilters();
      const gap = scanned.gaps ? " 有 " + scanned.gaps + " 处画面之间未能确认重叠，清单可能有遗漏或重复。" : "";
      const nicknames = scanned.ancestors.filter(card => card.nickname).length;
      const fallback = scanned.ancestors.filter(card => card.nicknameImage).length;
      const nameSummary = scanned.nicknameError ? " 昵称识别未能运行，已保留裁片。" :
        " " + nicknames + " 个昵称已转成文字" + (fallback ? "，" + fallback + " 个保留原图。" : "。");
      try {
        store.save(data);
        say("已保存在此浏览器。" + nameSummary + gap);
      } catch {
        say("解析完成，浏览器本地存储不可用。" + nameSummary + gap, true);
      }
      showTiming(profile, prepareMs, performance.now() - start);
    } catch (error) {
      say(signal.aborted ? "已取消解析。" : error.message || "无法解析录屏。", !signal.aborted);
    } finally {
      job = null;
      cancel.hidden = true;
      input.disabled = false;
      threads.disabled = false;
      clearHistory.disabled = false;
      progress.hidden = true;
    }
  }

  try {
    data = normalizeList(store.load(), catalog);
    if (data) say("已恢复此浏览器中保存的清单。" +
      (data.gaps ? " 上次扫描有 " + data.gaps + " 处未确认重叠。" : ""));
  } catch {
    say("浏览器保存的清单无法读取，可重新导入录屏。", true);
  }
  render();
}
