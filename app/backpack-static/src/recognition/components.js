// 逐个访问八连通区域。回调返回后，队列缓冲区会被下一区域复用。2026-12-02
export function visitComponents(mask, width, height, visit) {
  const queue = new Int32Array(mask.length);
  for (let start = 0; start < mask.length; start++) {
    if (!mask[start]) continue;
    mask[start] = 0;
    queue[0] = start;
    let end = 1;
    for (let i = 0; i < end; i++) {
      const point = queue[i];
      const x = point % width;
      const y = Math.floor(point / width);
      for (let row = Math.max(0, y - 1); row <= Math.min(height - 1, y + 1); row++) {
        for (let col = Math.max(0, x - 1); col <= Math.min(width - 1, x + 1); col++) {
          const next = row * width + col;
          if (!mask[next]) continue;
          mask[next] = 0;
          queue[end++] = next;
        }
      }
    }
    visit(queue.subarray(0, end));
  }
}
