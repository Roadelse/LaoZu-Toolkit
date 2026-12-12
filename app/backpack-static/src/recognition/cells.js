// 按 APK 空格和品阶底板判定棋盘格三态，复核受光空格的旋涡。2026-12-05

export const TILE = 64;
const EDGES = [[18, 5, 46, 12], [18, 52, 46, 59], [5, 18, 12, 46], [52, 18, 59, 46]];

export function measureQuality(tile, backgrounds) {
  const scores = {};
  for (const [grade, reference] of Object.entries(backgrounds)) {
    const fractions = EDGES.map(([left, top, right, bottom]) => {
      let support = 0;
      for (let y = top; y < bottom; y++) {
        for (let x = left; x < right; x++) {
          const i = 3 * (y * TILE + x);
          const error = Math.abs(tile[i] - reference[i]) + Math.abs(tile[i + 1] - reference[i + 1])
            + Math.abs(tile[i + 2] - reference[i + 2]);
          if (error <= 3 * 23) support++;
        }
      }
      return support / ((right - left) * (bottom - top));
    });
    fractions.sort((a, b) => b - a);
    scores[grade] = (fractions[0] + fractions[1]) / 2;
  }
  return scores;
}

function emptyEvidence(tile, reference) {
  const energy = [0, 0, 0];
  let original = 0;
  let darkened = 0;
  for (let y = 5; y < TILE - 5; y++) {
    for (let x = 5; x < TILE - 5; x++) {
      const i = 3 * (y * TILE + x);
      const red = Math.fround(tile[i] - reference[i]);
      const green = Math.fround(tile[i + 1] - reference[i + 1]);
      const blue = Math.fround(tile[i + 2] - reference[i + 2]);
      energy[0] += red * red;
      energy[1] += green * green;
      energy[2] += blue * blue;
      if (Math.max(Math.abs(red), Math.abs(green), Math.abs(blue)) <= 8) original++;
      if (Math.min(red, green, blue) < -10) darkened++;
    }
  }
  const area = (TILE - 10) ** 2;
  const partlyExposed = original / area > 0.10 && darkened / area < 0.04;
  return {
    rmse: Math.sqrt((energy[0] + energy[1] + energy[2]) / (3 * area)),
    partlyExposed,
    glow: partlyExposed && Math.min(...energy) / area < 100,
  };
}

/**
 * 在露出原色的点对上复核旋涡的横纵明暗变化。
 * < Last Update @ 2026-12-05 02:17:51 >
 *
 * CHANGELOG
 *   - 2026-12-05 同位置比较可见纹理，排除被光效抬亮的点。
 */
function matchesExposedSwirl(tile, reference) {
  const intensity = (pixels, index) => (pixels[index] + pixels[index + 1] + pixels[index + 2]) / 3;
  const intact = (index) => Math.max(
    Math.abs(tile[index] - reference[index]),
    Math.abs(tile[index + 1] - reference[index + 1]),
    Math.abs(tile[index + 2] - reference[index + 2]),
  ) <= 8;
  for (const [dx, dy] of [[4, 0], [0, 4]]) {
    const step = 3 * (dy * TILE + dx);
    let texture = 0;
    let matches = 0;
    for (let y = 16; y < 48 - dy; y++) {
      for (let x = 16; x < 48 - dx; x++) {
        const index = 3 * (y * TILE + x);
        const gradient = intensity(reference, index + step) - intensity(reference, index);
        if (Math.abs(gradient) < 5) continue;
        texture++;
        if (intact(index) && intact(index + step) &&
            Math.abs(intensity(tile, index + step) - intensity(tile, index) - gradient) < 3) matches++;
      }
    }
    if (!texture || 5 * matches < texture) return false;
  }
  return true;
}

export function inspectCell(tile, templates) {
  const empty = Object.entries(templates.empty).map(([kind, reference]) => [kind, emptyEvidence(tile, reference)]);
  empty.sort((a, b) => a[1].rmse - b[1].rmse);
  const [kind, best] = empty[0];
  const limit = kind === "expandable" ? 27 : 17;
  const scores = measureQuality(tile, templates.backgrounds);
  const qualitySupport = Math.max(...Object.values(scores)) / 0.15;
  const confirmedEmpty = (best.rmse <= limit && empty[1][1].rmse - best.rmse >= 4)
    || (kind === "available_empty" && (best.glow ||
      (best.partlyExposed && matchesExposedSwirl(tile, templates.empty[kind]))));
  const state = confirmedEmpty || qualitySupport < 1
    ? (kind === "available_empty" ? "available_empty" : "unavailable")
    : "occupied";
  return {
    badge_needed: !confirmedEmpty && qualitySupport < 1,
    empty_support: limit / Math.max(best.rmse, limit),
    quality_support: qualitySupport,
    state,
    subtype: state === "occupied" ? null : kind,
    available: state !== "unavailable",
    state_low_confidence: false,
    state_template_rmse: Object.fromEntries(empty.map(([name, {rmse}]) => [name, rmse])),
    quality_scores: scores,
    state_badge_reading: null,
  };
}

export function finishCell(result, badge) {
  const {badge_needed: badgeNeeded, empty_support: emptySupport, quality_support: qualitySupport, ...cell} = result;
  if (badgeNeeded) {
    cell.state_badge_reading = badge;
    const badgeSupport = badge.value == null ? 0 : badge.score / 0.75;
    cell.state_low_confidence = badgeSupport < 1;
    if (!cell.state_low_confidence || Math.max(qualitySupport, badgeSupport) > emptySupport) {
      cell.state = "occupied";
      cell.subtype = null;
      cell.available = true;
    }
  }
  return cell;
}
