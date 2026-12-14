const $=id=>document.getElementById(id);
const ms=n=>Math.round(n)+" ms";
let rows=[], start, row, session;
export function beginTiming(initial) {
  if (initial) {
    rows=[];
    $("report").hidden=true;
    $("report").open=false;
  }
  session={initial,t0:performance.now()};
  start=session.t0;
  row=null;
}
export function newFrame(native,step) {
  row={label:session.initial ? "首次优化" : step ? "步骤" : "执行前复核",values:{...native},sub:[],session};
  return row;
}
export function fullTiming(entry,scene,elapsed) {
  const {profile,image}=scene;
  entry.size=image.width+" × "+image.height;
  entry.recognition=profile.total_ms;
  if (entry.session.initial) {
    entry.capture=Object.values(entry.values).reduce((sum,v)=>sum+v,0);
  }
  entry.full=true;
  for (const stage of profile.stages) {
    entry.values[stage.label]=stage.ms??0;
    for (const child of stage.children??[]) entry.sub.push(child.label+"  "+ms(child.ms));
  }
  entry.values["引擎准备与消息传递"]=Math.max(0,elapsed-profile.total_ms);
}
export function endFrame() {
  if (!row) return;
  const now=performance.now();
  row.duration=now-start;
  start=now;
  row.values["其他调度"]=Math.max(0,row.duration-Object.values(row.values).reduce((sum,v)=>sum+v,0));
  rows.push(row);
  row=null;
}
function detail(title,lines,open=false) {
  const box=document.createElement("details"), heading=document.createElement("summary"), p=document.createElement("p");
  heading.textContent=title;
  p.textContent=lines.join("\n");
  box.open=open;
  box.append(heading,p);
  $("breakdown").append(box);
}
const lines=values=>Object.entries(values).map(([k,v])=>k+"  "+ms(v));
function overview(entry) {
  const v=entry.values;
  const parts={
    "截图与读取":entry.capture,
    "引擎准备与消息传递":v["引擎准备与消息传递"],
    "识别算法合计":entry.recognition,
    "求解搜索":v["求解搜索"]??0,
    "预览出图与结果传递":v["出图与结果传递"]??0,
    "建立样本与其他调度":(v["建立装备样本"]??0)+v["其他调度"],
  };
  return ["识别以外合计 "+ms(Math.max(0,entry.duration-entry.recognition)),"",
    ...lines(parts),"","分项明细（已计入上方）"];
}
export function report() {
  endFrame();
  if (!rows.length) return;
  $("report").hidden=false;
  $("breakdown").replaceChildren();
  const first=rows[0], runs=rows.filter(r=>!r.session.initial);
  const totals={}, count=runs.filter(r=>r.label==="步骤").length;
  let elapsed=0;
  for (const r of runs) {
    elapsed+=r.duration;
    for (const [name,value] of Object.entries(r.values)) totals[name]=(totals[name]??0)+value;
  }
  $("totals").textContent="耗时明细 · 优化总计 "+ms(first.duration)+(runs.length ? " · 摆放 "+ms(elapsed) : "");
  if (runs.length) detail("摆放累计 · "+count+" 步",[
    "含执行前复核，不计手动停留时间",
    "快速通过 "+runs.filter(r=>r.fast).length+" 次 · 完整识别 "+runs.filter(r=>r.full).length+" 次",
    "快速回退 "+runs.filter(r=>r.fallback).length+" 次",
    ...lines(totals)],true);
  let index=0;
  for (const r of rows) {
    const name=r.label==="步骤" ? "第 "+(++index)+" 步" : r.label;
    detail(name+" · "+(r.fast?"快速 · ":r.fallback?"回退 · ":"")+ms(r.duration),[
      ...(r.size ? ["原图 "+r.size,...(r.session.initial ? overview(r) : ["识别算法合计 "+ms(r.recognition),""])] : []),
      ...lines(r.values),
      ...(r.sub.length ? ["","识别子项（已包含在上方）",...r.sub] : [])],!runs.length);
  }
}
