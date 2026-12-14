import {analyzeScreenshot, optimizeScreenshot} from "./engine.js";
import {observe, plan, checkFrame} from "./planner.mjs";
import {templates,verify} from "./verify.mjs";
import {beginTiming,newFrame,fullTiming,endFrame,report} from "./timing.mjs";

const $ = id => document.getElementById(id);
const footer = document.querySelector("footer");
let active, current, target, move, steps, controller, cache;
const say = text => $("status").textContent = text;
const names = items => items.map(i => i.name + (i.awakening ? " +" + i.awakening : "")).join("、") || "无";
const selected = name => document.querySelector("input[name=" + name + "]:checked");
function syncMode() {
  $("goals").hidden=selected("mode").value==="quick";
  $("hint").hidden=!$("goals").hidden;
}
const speeds=["drag","settle","hide","prepare"];
for (const input of document.querySelectorAll("input")) {
  const id = input.name || input.id;
  const saved=localStorage.getItem(id);
  if (input.type==="range") {
    if (saved) input.value=saved;
    input.oninput=()=>{
      input.nextElementSibling.value=input.value+" ms";
      localStorage.setItem(id,input.value);
    };
    input.oninput();
  } else {
    if (saved) input.checked=JSON.parse(saved)===(input.name ? input.value : true);
    input.onchange=()=>{
      localStorage.setItem(id,JSON.stringify(input.name ? input.value : input.checked));
      syncMode();
      if (target && input.closest("#options")) {
        current=target=cache=move=null;
        footer.hidden=$("result").hidden=true;
        say("设置已变更，请重新开始优化。");
      }
    };
  }
}
// Earlier versions also offered 30 and 60 seconds.
if (!selected("budget")) document.querySelector('[name=budget][value="10"]').checked=true;
syncMode();
for (const id of ["reset","faster"]) $(id).onclick=()=>speeds.forEach((key,i)=>{
  $(key).value=id==="reset" ? $(key).defaultValue : [300,300,90,50][i];
  $(key).oninput();
});

function refresh() {
  footer.hidden = true;
  const action = plan(current,target);
  $("list").textContent = action.pending.map(g => names([g]) + " → " + g.at.map(c => "(" + c + ")").join(" ")).join("\n")
    + "\n目标未部署：" + names(target.unplaced);
  if (action.done) {
    $("move").textContent = action.verifiedOutside ? "棋盘、觉醒和可见未部署装备与目标一致。" :
      "盘内目标已核实。上方列表可见范围已变化，未核实全部未部署装备。";
    return action;
  }
  footer.hidden = false;
  $("auto").hidden = action.blocked;
  $("one").textContent = action.blocked ? "重新查看上方装备" : "摆放一步";
  if (action.blocked) {
    $("move").textContent = "请收起面板，手动滑动上方列表，完整露出任一待摆装备：" + names(action.pending);
    return action;
  }
  const {kind,item,from,to,blockers} = action.next;
  const detail = {unload:"拖回上方待摆放区", swap:"同形交换：" + names(blockers),
    cover:"覆盖后复核：" + names(blockers), move:"移入空位"};
  $("move").textContent = "下一步 · " + detail[kind] + "\n" + names([item]) +
    "（" + (item.source === "inside" ? "盘内" : "上方") + "）抓取 (" + from + ") → 松手 (" + to + ")";
  return action;
}

function finish(message) {
  const token = active;
  active = null;
  say(message);
  report();
  Native.finish(token);
  window.scrollTo(0,0);
}
window.cancelTask = (message, reset) => {
  if (active!=null) report();
  active = null;
  controller?.abort();
  if (reset) {
    current = target = cache = move = null;
    footer.hidden = true;
  }
  say(message);
  window.scrollTo(0,0);
};
window.begin = (token, mode) => {
  active = token;
  move = null;
  beginTiming(mode==="quick" || mode==="deep");
  if (mode === "quick" || mode === "deep") {
    steps = 0;
    current = target = cache = null;
    footer.hidden = $("result").hidden = true;
    $("move").textContent = $("list").textContent = "";
  }
};

async function solve(scene, mode, token, file, entry) {
  const locked = scene.board.cells.some(c => c.state === "unavailable");
  const deep = !locked && mode === "deep";
  controller = new AbortController();
  const start=performance.now();
  const [result, image] = await optimizeScreenshot(scene.id, {
    mode:deep ? "deep" : "quick", seconds:Number(selected("budget").value),
    objective:selected("objective").value, hidden:[], additions:[],
    allow_expansion:locked && $("expand").checked, fill_first:deep && $("fill").checked,
  }, undefined, controller.signal);
  if (active !== token) return;
  const {after, before, search, objective} = result;
  entry.values["求解搜索"]=search.elapsed_seconds*1000;
  entry.values["出图与结果传递"]=Math.max(0,performance.now()-start-search.elapsed_seconds*1000);
  target = after;
  URL.revokeObjectURL($("preview").src);
  $("preview").src = URL.createObjectURL(image);
  $("result").hidden = false;
  $("score").textContent = (locked ? "有锁格 · 快速装入" : deep ? "最优搜索" : "快速优化") +
    " · " + (search.proven_optimal ? "已证明最优" : search.minimum_expansion_proven ? "已证明最少扩格" : "当前最佳");
  $("note").textContent = (deep ? selected("objective").parentElement.textContent : "共鸣") + " " +
    before.scores[objective] + " → " + after.scores[objective] + " · 占格 " + after.occupied_cells +
    result.warnings.map(w => "\n" + w).join("");
  $("note").textContent += "\n盘内 "+scene.items.filter(i=>i.source==="inside").length+" 件 · 上方 "+
    scene.items.filter(i=>i.source==="outside").length+" 件，请核对数量";
  if (after.expanded_cells.length) throw Error("需手动扩格 " + after.expanded_cells.map(c => "(" + c + ")").join(" ") + "，然后重新优化");
  current = observe(scene);
  const cacheStart=performance.now();
  const reference=$("fast").checked ? await templates(file,current).catch(()=>null) : null;
  if (active!==token) return;
  cache=reference;
  entry.values["建立装备样本"]=performance.now()-cacheStart;
  const action = refresh();
  finish(action.done ? "当前布局已经符合目标" : action.blocked ?
    "请将待摆装备滑到可见区域。" : "请核对方案。摆放时可能交换、覆盖或拖回上方。");
}

window.frameReady = async (token, mode, step, native={}, width, height) => {
  if (active!==token) return;
  const entry=newFrame(native,step);
  const stats=entry.values;
  try {
    const reading=performance.now();
    const response = await fetch("./frame/" + token + "/" + step, {cache:"no-store"});
    if (!response.ok) throw Error("截图已失效");
    const file = width === undefined ? await response.blob() :
      new ImageData(new Uint8ClampedArray(await response.arrayBuffer()),width,height);
    if (active !== token) return;
    stats["WebView 读取截图"]=performance.now()-reading;
    const initial=mode==="quick" || mode==="deep";
    let frame;
    const finalStep=move && typeof move.expected==="string" && plan({...current,state:move.expected},target).done;
    if (!initial && !finalStep && cache && $("fast").checked) {
      frame=await verify(file,cache,current,move,target,stats).catch(()=>null);
      if (active!==token) return;
      entry.fast=!!frame;
      entry.fallback=!frame;
    }
    if (!frame) {
      const checking=performance.now();
      const scene=await analyzeScreenshot(file);
      if (active!==token) return;
      fullTiming(entry,scene,performance.now()-checking);
      if (!scene.can_optimize) throw Error(scene.reason);
      if (initial) return await solve(scene,mode,token,file,entry);
      frame=observe(scene);
      if ($("fast").checked && (!cache || cache.count!==frame.items.length)) {
        const start=performance.now();
        const updated=await templates(file,frame).catch(()=>null);
        if (active!==token) return;
        cache=updated;
        stats["建立装备样本"]=performance.now()-start;
      }
    }
    const planning=performance.now();
    const reviewOnly = mode === "one" && !move && plan(current,target).blocked;
    checkFrame(current,frame,move?.expected ?? current.state);
    current = frame;
    if (move) steps++;
    const action = refresh();
    stats["落位核对与规划"]=performance.now()-planning;
    if (action.done) return finish("盘内目标已核实 · 共执行 " + steps + " 步");
    if (action.blocked) return finish("待摆装备暂不可见，请手动滑动上方列表后重新查看。");
    if (reviewOnly || (mode === "one" && move)) return finish("已核实 " + steps + " 步，请检查下一步");
    const {from,to} = action.next;
    move=action.next;
    endFrame();
    Native.drag(token,step,...from,...to);
  } catch (e) {
    if (active !== token) return;
    footer.hidden = true;
    current = null;
    finish((mode === "one" || mode === "auto" ? "第 " + (steps+1) + " 步停止 · " : "") + e.message);
  }
};
for (const id of ["start","one","auto"]) $(id).onclick = () => {
  if (active != null) return;
  $("options").open = $("motion").open = $("report").open = false;
  Native.start(id==="start" ? selected("mode").value : id,...speeds.map(key=>Number($(key).value)));
};
$("exit").onclick=()=>Native.exit();
$("close").onclick = () => Native.hide();
say("打开完整背包后选择优化模式。截图和计算均在本机完成。");
