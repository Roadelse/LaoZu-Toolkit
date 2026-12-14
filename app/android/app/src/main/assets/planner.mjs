// Coordinates stay in original screenshot pixels throughout.
const midpoint = ([l,t,r,b]) => [Math.round((l+r)/2), Math.round((t+b)/2)];
const order = ([r,c],[y,x]) => r-y || c-x;
const key = item => JSON.stringify([item.equipment_id, item.awakening]);
const stamp = i => key(i) + ":" + i.at;
const deployed = items => items.filter(i => i.at.length);
const signature = items => JSON.stringify(deployed(items).map(stamp).sort());
const inventory = items => JSON.stringify(items.map(key).sort());
const centered = boxes => midpoint([Math.min(...boxes.map(b=>b[0])), Math.min(...boxes.map(b=>b[1])),
  Math.max(...boxes.map(b=>b[2])), Math.max(...boxes.map(b=>b[3]))]);

export function observe(scene) {
  if (!scene.can_optimize) throw Error(scene.reason || "无法识别棋盘");
  if (scene.status !== "ok" || scene.items.some(i => i.awakening == null || !i.equipment_id))
    throw Error("识别或觉醒有待确认，仅供手动摆放");
  const grid = scene.board.cells;
  const items = scene.items.map(i => {
    const points = i.cells.map(midpoint);
    const at = i.source === "outside" ? [] : points.map(([x,y]) => {
      const cell = grid.find(({bounds:[l,t,r,b]}) => x>=l && x<r && y>=t && y<b);
      if (cell?.state !== "occupied") throw Error("装备与棋盘位置不一致");
      return [cell.row, cell.col];
    }).sort(order);
    // Touch a solid tile near the centre, even if the centre itself is a hole.
    const [cx,cy] = centered(i.cells);
    const distance = ([x,y]) => Math.hypot(x-cx,y-cy);
    return {...i, at, from:points.sort((a,b)=>distance(a)-distance(b))[0]};
  });
  const geometry = JSON.stringify([scene.image.width, scene.image.height,
    grid.map(c => [c.row,c.col,c.state === "unavailable"])]);
  const outside = items.find(i => !i.at.length);
  const upperY = outside ? centered(outside.cells)[1] : Math.round(grid[0].bounds[1]/2);
  return {items, grid, geometry, state: signature(items), upper:[Math.round(scene.image.width/2),upperY]};
}

function unload(current,item) {
  return {kind:"unload", item, from:item.from, to:current.upper, blockers:[],
    expected:signature(current.items.filter(i=>i!==item))};
}

function placement(current,item,goal) {
  const cells = new Set(goal.at.map(String));
  const boxes = goal.at.map(rc => {
    const cell = current.grid.find(c => String([c.row,c.col]) === String(rc));
    if (!cell || cell.state === "unavailable") throw Error("目标格不可用");
    return cell.bounds;
  });
  const blockers = current.items.filter(i => i !== item && i.at.some(c => cells.has(String(c))));
  const swap = item.at.length && blockers.length === 1 && String(blockers[0].at) === String(goal.at);
  // Avoid ambiguous board-to-board collisions. Return the source to the strip first.
  if (item.at.length && blockers.length && !swap) return unload(current,item);
  const kind = swap ? "swap" : blockers.length ? "cover" : "move";
  const predicted = current.items.map(i => i === item ? goal :
    blockers.includes(i) ? {...i,at:swap ? item.at : []} : i);
  const expected = blockers.length > 1 ? {fixed:deployed(predicted).map(stamp), optional:blockers.map(key)}
    : signature(predicted);
  return {kind,item,goal,from:item.from,to:centered(boxes),blockers,expected};
}

export function plan(current, target) {
  if (target.expanded_cells.length) throw Error("请手动扩格后重新识别");
  const goals = target.placements.map(i => ({...i, at:[...i.cells].sort(order)}));
  if (current.state === signature(goals)) {
    return {done:true, pending:[], verifiedOutside:inventory(current.items.filter(i=>!i.at.length)) === inventory(target.unplaced)};
  }
  const free = new Set(current.items);
  const pending = goals.filter(g => {
    const match = [...free].find(i => stamp(i) === stamp(g));
    if (match) free.delete(match);
    return !match;
  });
  // Rebind only the next move. Other copies may be off-screen or have new IDs.
  const moves = pending.flatMap(goal => [...free].filter(i => key(i) === key(goal))
    .map(item => placement(current,item,goal)));
  if (!pending.length) moves.push(unload(current,deployed([...free])[0]));
  if (!moves.length) return {pending, blocked:true};
  const priority = m => {
    if (m.kind === "unload") return 100;
    if (m.kind === "swap") return 50;
    if (m.kind === "cover") return 10 + m.blockers.length;
    return m.item.at.length ? 1 : 0;
  };
  moves.sort((a,b)=>priority(a)-priority(b));
  return {pending,next:moves[0],blocked:false};
}

export function checkFrame(previous, frame, expected = previous.state) {
  if (previous.geometry !== frame.geometry || previous.grid.some((cell,i) =>
    cell.bounds.some((v,j) => Math.abs(v-frame.grid[i].bounds[j]) > 3)))
    throw Error("棋盘位置、尺寸或锁格变化，请重新优化");
  if (typeof expected === "string" && expected === frame.state) return;
  if (frame.state === previous.state) throw Error("画面未变化，游戏可能未接收拖动");
  if (typeof expected === "object") {
    // Multiple displaced pieces may remain on the board. Only those pieces can vary.
    const fixed = [...expected.fixed], optional = [...expected.optional];
    const remaining = deployed(frame.items).filter(i => {
      const index = fixed.indexOf(stamp(i));
      if (index < 0) return true;
      fixed.splice(index,1);
      return false;
    });
    if (!fixed.length && remaining.every(i => {
      const index = optional.indexOf(key(i));
      if (index < 0) return false;
      optional.splice(index,1);
      return true;
    })) return;
  }
  throw Error("装备位置或觉醒与预期不符，请检查背包");
}
