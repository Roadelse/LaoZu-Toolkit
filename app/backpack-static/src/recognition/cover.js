// 按候选字段和格缝的总分搜索棋盘内完整占格覆盖。2026-12-02

function toMask(cells) {
  let bits = 0n;
  for (const [row, col] of cells) bits |= 1n << BigInt((row - 1) * 7 + col - 1);
  return bits;
}

function contested(best, alternative, candidates, occupied) {
  const key = (mask, id) => `${mask}/${id}`;
  const delta = new Map();
  for (const index of best) {
    const {mask, id} = candidates[index];
    delta.set(key(mask, id), mask);
  }
  for (const index of alternative) {
    const {mask, id} = candidates[index];
    const signature = key(mask, id);
    if (delta.has(signature)) delta.delete(signature);
    else delta.set(signature, mask);
  }
  let conflict = 0n;
  for (const bits of delta.values()) conflict |= bits;
  return occupied.filter((cell) => (conflict & cell.mask) !== 0n).map((cell) => cell.key);
}

export function chooseFullCover(input, cells, maxVisits) {
  const options = input.map(([nodes, score, id], index) => ({
    index, mask: toMask(nodes), id, score, density: score / nodes.length,
  }));
  const mask = toMask(cells);
  const occupied = cells.slice().sort(([ar, ac], [br, bc]) => ar - br || ac - bc).map((key) => {
    const bit = toMask([key]);
    return {key, mask: bit, candidates: options.filter(({mask}) => (mask & bit) !== 0n)
      .sort((a, b) => b.density - a.density)};
  });
  const pending = [{free: mask, chosen: [], rank: 0}];
  const prefixes = new Map();
  let best = [];
  let alternative = [];
  let bestRank = -Infinity;
  let visits = 0;
  let complete = 0;
  let tied = 0;
  while (pending.length && visits < maxVisits) {
    const {free, chosen, rank} = pending.pop();
    visits++;
    if (rank < (prefixes.get(free) ?? -Infinity)) continue;
    prefixes.set(free, rank);
    if (free === 0n) {
      complete++;
      if (rank > bestRank) {
        best = chosen;
        bestRank = rank;
        tied = 1;
        alternative = [];
      } else if (rank === bestRank) {
        tied++;
        alternative = chosen;
      }
      continue;
    }
    let next = null;
    let bound = rank;
    for (const cell of occupied) {
      if ((cell.mask & free) === 0n) continue;
      const legal = cell.candidates.filter(({mask}) => (mask & free) === mask);
      if (next === null || legal.length < next.length) next = legal;
      if (!legal.length) break;
      // 逐格独立取最高密度，得到剩余得分上界。
      bound += legal[0].density;
    }
    if (!next?.length || bound + 1e-9 < bestRank) continue;
    for (let i = next.length - 1; i >= 0; i--) {
      const candidate = next[i];
      pending.push({free: free ^ candidate.mask, chosen: [...chosen, candidate.index], rank: rank + candidate.score});
    }
  }
  const search = {visits, resolved_cells: best.length ? cells.length : 0, truncated: pending.length > 0,
    full_covers: complete, tied_best: tied};
  if (alternative.length) search.contested_cells = contested(best, alternative, options, occupied);
  return {best, search};
}
