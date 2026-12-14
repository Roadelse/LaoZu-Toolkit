import test from "node:test";
import assert from "node:assert/strict";
import {observe,plan,checkFrame} from "../app/src/main/assets/planner.mjs";

const cell = c => [100*c,200,100*c+90,290];
const equipment = (id, cells, awakening=0) => ({equipment_id:id,awakening,cells});
const target = (placements,unplaced=[]) => ({placements,unplaced,expanded_cells:[]});
function frame(...items) {
  const used = new Set(items.flatMap(i => i.cells.map(c => c[1])));
  return observe({status:"ok",can_optimize:true,image:{width:640,height:480},
    board:{cells:[1,2,3,4].map(col => ({row:1,col,bounds:cell(col),
      state:used.has(col) ? "occupied" : "available_empty"}))},
    items:items.map((i,n) => ({...i,id:n,source:i.cells.length ? "inside":"outside",
      cells:i.cells.length ? i.cells.map(c => cell(c[1])) : [[n*100,0,n*100+90,90]]}))});
}
const a = c => equipment(1,c ? [[1,c]] : []);
const b = c => equipment(2,c ? [[1,c]] : []);

test("空位优先，盘外重排后重新抓取", () => {
  const goal = target([a(2), b(3)]);
  const before = frame(a(), b(2));
  const {next} = plan(before,goal);
  assert.deepEqual(next.from,[245,245]);
  const after = frame(b(3),a());
  checkFrame(before,after,next.expected);
  assert.deepEqual(plan(after,goal).next.from,[145,45]);
  assert.equal(plan(frame(a(2),b(3)),goal).done,true);
});

test("保留等价副本，按觉醒匹配，拒绝缺失、未落位和扩格", () => {
  const high = equipment(1,[],4);
  const goal = target([a(2),equipment(1,[[1,1]],4)],[a()]);
  const before = frame(a(),a(2),high);
  const {next} = plan(before,goal);
  assert.equal(next.item.awakening,4);
  assert.deepEqual(next.from,[245,45]);
  assert.throws(()=>checkFrame(before,before,next.expected),/未变化/);
  assert.throws(()=>checkFrame(before,{...before,geometry:"changed"}),/锁格/);
  assert.equal(plan(frame(a(),a(2),a()),goal).blocked,true);
  assert.throws(()=>checkFrame(before,frame(a(1),a(2),a()),next.expected),/觉醒/);
  assert.throws(()=>plan(before,{...goal,expanded_cells:[[1,1]]}),/扩格/);
});

test("同形精确交换，拒绝把消失的装备误当交换成功", () => {
  const goal = target([a(2),b(1)]);
  const before = frame(a(1),b(2));
  const {next} = plan(before,goal);
  assert.equal(next.kind,"swap");
  checkFrame(before,frame(b(1),a(2)),next.expected);
  assert.throws(()=>checkFrame(before,frame(b(),a(2)),next.expected));
});

test("多件挤出后允许屏外或重新落位，拒绝无关变化", () => {
  const big = equipment(3,[[1,1],[1,2]]);
  const goal = target([big],[a(),b()]);
  const before = frame(a(1),b(2),equipment(3,[]));
  const {next} = plan(before,goal);
  assert.deepEqual(next.to,[195,245]);
  assert.equal(next.blockers.length,2);
  checkFrame(before,frame(big,b(3)),next.expected);
  assert.throws(()=>checkFrame(before,frame(big,equipment(4,[[1,3]])),next.expected));
  checkFrame(before,frame(big),next.expected);
  assert.equal(plan(frame(big),goal).verifiedOutside,false);
});

test("盘内部分重叠，不抓空洞，松手对准包围盒", () => {
  const before = frame(equipment(3,[[1,1],[1,2]]));
  const {next} = plan(before,target([equipment(3,[[1,2],[1,3]])]));
  assert.equal(next.kind,"move");
  assert.deepEqual(next.to,[295,245]);
  assert.deepEqual(next.from,[145,245]);
});

test("复杂盘内冲突先拖回上方，屏外目标等待重新可见", () => {
  const goal = target([equipment(3,[[1,2],[1,3]])],[a()]);
  const before = frame(equipment(3,[[1,1],[1,2]]),a(3));
  const {next} = plan(before,goal);
  assert.equal(next.kind,"unload");
  checkFrame(before,frame(a(3)),next.expected);
  assert.equal(plan(frame(a(3)),goal).blocked,true);
  const after = frame(a(3),equipment(3,[]));
  assert.equal(plan(after,goal).next.kind,"cover");
  checkFrame(frame(a(3)),after);
});

test("上方未露全的目标不妨碍先摆其他可见装备", () => {
  const goal = target([a(1),b(2)]);
  const first = frame(b());
  const {next} = plan(first,goal);
  assert.equal(next.item.equipment_id,2);
  const after = frame(b(2),a());
  after.grid[0].bounds[0] += 2;
  checkFrame(first,after,next.expected);
  assert.equal(plan(after,goal).next.item.equipment_id,1);
  after.grid[0].bounds[0] += 10;
  assert.throws(()=>checkFrame(first,after,next.expected));
});
