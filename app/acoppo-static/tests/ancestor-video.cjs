// 在静态 HTTP 页面，用完整继承录屏验证解码、跨帧去重、粘贴及持久化。
// < Last Update @ 2026-12-08 22:04:24 >
//
// CHANGELOG
//   - 2026-12-08  验证顺序解码和默认四个帧识别 Worker。
//   - 2026-12-08  核对并行识别的使用情况和分段计时。
//   - 2026-12-08  核对悬浮名单里每位前辈的四个机缘槽位。
//   - 2026-12-08  验证悬停高亮机缘时显示正确的拥有者。
//   - 2026-12-08  核对识别出的昵称也使用粗圆字形。
//   - 2026-12-08  确认空槽四字都由带版本的游戏字库渲染。
//   - 2026-12-08  检查原始昵称裁片与游戏空槽素材。
//   - 2026-12-08  核对自动解析、已有机缘高亮和清除历史确认。
//   - 2026-12-07  验证透明昵称裁片、固定弹窗高度和两种排序。
//   - 2026-12-07  核对录屏解析中的昵称识别及清除历史。
//   - 2026-12-07  核对昵称 OCR、原图回查和刷新后的文本持久化。
//   - 2026-12-07  校验录屏昵称、系统界面字体和属性图标的并集及切换。
//   - 2026-12-07  覆盖示例 HEVC 录屏及其 66 位前辈。
const assert = require("node:assert/strict");
const {execFileSync, spawn} = require("node:child_process");
const {once} = require("node:events");
const {readFile} = require("node:fs/promises");
const {basename, resolve} = require("node:path");

const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const scrolling = process.argv[2] === "--1213";
const input = resolve(scrolling ? process.argv[3] || "Screenshot/houtian/后天机缘继承列表-1213.mp4" :
  process.argv[2] || ".local/后天机缘继承列表.mp4");
const expectedCount = scrolling ? 80 : 66;
const repo = resolve(__dirname, "../../..");
execFileSync("bash", [resolve(__dirname, "../prepare-assets.sh")], {stdio: "inherit"});
const server = spawn(process.env.PYTHON || "python3", ["-u", "-c", `
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
with ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler) as server:
    print(server.server_port, flush=True)
    server.serve_forever()
`], {cwd: repo, stdio: ["ignore", "pipe", "ignore"]});

async function run() {
  let browser;
  try {
    const [port] = await once(server.stdout, "data");
    const origin = "http://127.0.0.1:" + String(port).trim();
    browser = await chromium.launch({executablePath: process.env.LAOZU_CHROMIUM});
    const page = await browser.newPage({viewport: {width: 1440, height: 960}});
    await page.route("**/img/game-fzcy.woff2", route => route.abort());
    const outside = [];
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    page.on("request", request => {
      if (request.method() !== "GET" || !request.url().startsWith(origin + "/")) outside.push(request.url());
    });
    await page.goto(origin + "/app/acoppo-static/");
    const open = () => page.getByRole("button", {name: "前辈清单", exact: true}).click();
    const dialog = page.getByRole("dialog", {name: "前辈机缘"});
    const ownedToggle = page.getByRole("checkbox", {name: "高亮前辈已有机缘"});
    assert(await ownedToggle.isDisabled());
    await open();
    await dialog.waitFor();
    if (process.argv[2] === "--screenshots") {
      const files = ["8FDFC11A30AE1CD87012215CE2AAD009", "B1B58D84ADAE8B4674AD55DC52EF3051",
        "ECECC52B2D39B8E9D66B856D7D054446"].map(name => resolve(repo, "Screenshot/houtian", name + ".jpg"));
      const stored = () => page.evaluate(() => JSON.parse(localStorage.getItem("acoppo:ancestor-list:v1")));
      const ready = () => page.locator("#ancestor-progress").waitFor({state: "hidden"});
      await page.locator("#ancestor-video").setInputFiles(files.slice(0, 2));
      await ready();
      const first = await stored();
      assert.equal(first.ancestors.length, 2);
      await page.reload();
      await open();
      await dialog.waitFor();
      assert.match(await page.locator("#ancestor-summary").innerText(), /解析时间/);
      await page.evaluate(async names => {
        const transfer = new DataTransfer();
        for (const name of names) {
          const blob = await (await fetch("/Screenshot/houtian/" + name)).blob();
          transfer.items.add(new File([blob], name, {type: blob.type}));
        }
        document.dispatchEvent(new ClipboardEvent("paste", {clipboardData: transfer}));
      }, files.slice(1).map(file => basename(file)));
      await ready();
      const saved = await stored();
      assert(saved.savedAt > first.savedAt);
      assert.match(await page.locator("#ancestor-status").innerText(), /新增 1 位，重复 1 位/);
      assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage.getItem("acoppo:ancestor-list:v1"))
        .ancestors.map(card => [card.nickname, card.element, ...card.slots.map(id => byId.get(id).name)])), [
        ["限8", "体", "裂魂刀枪", "御幡小成", "青芒枯荣", "剑御小成"],
        ["后胚", "体", "罗汉金刚", "异窍", "御窍", "健美先生"],
        ["后胚御锤体", "体", "锤魂撼岳", "千机异胎", "贴身保镖", "博浪锤胎"],
      ]);
      assert(saved.ancestors.every(card => card.portrait.startsWith("data:image/jpeg")));
      assert.deepEqual(outside.filter(url => url.startsWith("http")), []);
      assert.deepEqual(pageErrors, []);
      // 验证真实缺口保留提示和定位时间，旧版清单没有时间也可恢复。
      for (const locations of [["16.2 秒附近"], undefined]) {
        await page.evaluate(gapLocations => {
          const key = "acoppo:ancestor-list:v1";
          localStorage.setItem(key, JSON.stringify({...JSON.parse(localStorage.getItem(key)), gaps: 1, gapLocations}));
        }, locations);
        await page.reload();
        await open();
        await dialog.waitFor();
        const warning = await page.locator("#ancestor-status").innerText();
        assert.match(warning, /1 处可能漏掉前辈/);
        assert.equal(warning.includes("16.2 秒附近"), !!locations);
      }
      console.log("弟子截图多选、粘贴、刷新、去重和解析时间验证通过。");
      return;
    }
    const cancelScan = page.getByRole("button", {name: "取消解析", exact: true});
    const clearHistory = page.getByRole("button", {name: "清除历史数据", exact: true});
    assert.equal(await page.getByRole("button", {name: "解析录屏", exact: true}).count(), 0);
    await page.locator("#ancestor-video").setInputFiles(input);
    assert.equal(await page.locator("#ancestor-filename").textContent(), basename(input));
    await cancelScan.waitFor();
    assert(await clearHistory.isDisabled());
    assert(await page.locator("#ancestor-threads").isDisabled());
    await page.waitForFunction(() => document.getElementById("ancestor-progress").value > .05);
    await cancelScan.click();
    await cancelScan.waitFor({state: "hidden"});
    assert.match(await page.locator("#ancestor-status").textContent(), /已取消解析/);

    const video = (await readFile(input)).toString("base64");
    await page.evaluate(encoded => {
      const transfer = new DataTransfer();
      const bytes = Uint8Array.from(atob(encoded), character => character.charCodeAt(0));
      transfer.items.add(new File([bytes], "粘贴的录屏.mp4", {type: "video/mp4"}));
      document.activeElement.dispatchEvent(new ClipboardEvent("paste", {
        clipboardData: transfer, bubbles: true, cancelable: true,
      }));
    }, video);
    assert.equal(await page.locator("#ancestor-filename").textContent(), "粘贴的录屏.mp4");
    await cancelScan.waitFor();
    assert(await clearHistory.isDisabled());
    await cancelScan.waitFor({state: "hidden", timeout: 120000});
    const profile = await page.evaluate(() => performance.getEntriesByName("acoppo:ancestor-video").at(-1)?.detail);
    assert(profile?.frames > 0 && profile.matchedFrames > 0);
    assert(["webcodecs", "wasm"].includes(profile.decodePath));
    const workerCount = await page.evaluate(() => typeof OffscreenCanvas === "function" ? 4 : 0);
    if (scrolling && profile.decodePath === "webcodecs") {
      assert(profile.copiedFrames > 0 && profile.skippedFrames > 0, JSON.stringify(profile));
      assert.equal(profile.copiedFrames + profile.skippedFrames, profile.frames);
    }
    assert.equal(profile.workers, workerCount);
    assert.equal(profile.workerFrames, profile.workers ? profile.matchedFrames : 0);
    assert(profile.badgeMs > 0 && profile.termMs > 0 && profile.ocrMs > 0);
    const timing = page.locator("#ancestor-timing");
    assert(await timing.isVisible() && !await timing.evaluate(node => node.open));
    assert(await page.locator("#ancestor-threads").isEnabled());
    await timing.locator("summary").click();
    assert.match(await timing.innerText(), /解码等待/);
    await timing.locator("summary").click();
    const report = await page.evaluate(() => {
      const data = JSON.parse(localStorage.getItem("acoppo:ancestor-list:v1"));
      if (!data) throw new Error(document.getElementById("ancestor-status").textContent);
      return {gaps: data.gaps, cards: data.ancestors.map(card => ({
        ...card, names: card.slots.map(value => byId.get(value)?.name ?? value),
        levels: card.slots.map(value => byId.get(value)?.level ?? -1),
      }))};
    });
    const {cards} = report;
    assert.equal(report.gaps, 0);
    assert.doesNotMatch(await page.locator("#ancestor-status").textContent(), /可能漏掉前辈|未确认重叠/);
    assert.equal(cards.length, expectedCount);
    assert(cards.every(card => card.element && card.portrait && card.slots.every(value => value !== null)));
    assert(cards.every(card => !("nicknamePixels" in card) &&
      (card.nickname ? !card.nicknameImage : card.nicknameImage?.startsWith("data:image/"))));
    const recognized = cards.filter(card => card.nickname).length;
    assert(recognized >= (scrolling ? expectedCount : 60), await page.locator("#ancestor-status").textContent());
    assert.deepEqual(cards.slice(0, 5).map(card => card.nickname), scrolling ?
      ["火胚限4", "后胚趁虚刀", "后胚御锤体", "后胚趁虚刀", "后胚趁虚刀"] :
      ["火胚限4", "3回雷神枪", "哪吒火", "后胚", "临时"]);
    assert.equal(await page.getByRole("button", {name: "识别昵称", exact: true}).count(), 0);
    assert.equal(cards.flatMap(card => card.slots).filter(value => value === "empty").length, scrolling ? 64 : 51);
    assert.deepEqual(cards[0].names, ["剑乐小成", "枪乐通神", "异窍", "刀异双绝"]);
    if (scrolling) {
      assert.deepEqual(cards[26].names, ["御道灵种", "逆鳞御胎", "御锤小成", "体育委员"]);
      assert.deepEqual(cards[29].names, ["基建狂魔", "御窍", "不动如山", "泥地打滚"]);
      assert.deepEqual(cards.at(-1).names, ["锤幡小成", "empty", "empty", "empty"]);
      assert.equal(cards[3].nickname, cards[4].nickname);
      assert.notDeepEqual(cards[3].names, cards[4].names);
    } else {
      assert.deepEqual(cards[34].names, ["御道灵种", "御窍", "基建狂魔", "锤道果"]);
      assert.deepEqual(cards[65].names, ["锤魂撼岳", "empty", "empty", "empty"]);
      // 两位同名金系前辈的头像和词条不同，连续滚动也应各保存一条。
      assert.equal(cards[6].element, "金");
      assert.equal(cards[7].element, "金");
      assert.notDeepEqual(cards[6].names, cards[7].names);
    }

    await page.reload();
    assert(await ownedToggle.isEnabled());
    const owned = [...new Set(cards.flatMap(card => card.slots.filter(Number.isInteger)))];
    const nodes = page.locator("#trees [data-node]");
    const treeCards = page.locator("#trees .tree-card");
    const checkHighlight = async terms => {
      const result = await nodes.evaluateAll((elements, {owned, terms}) => {
        const lookup = new Set(owned);
        let lit = 0;
        let muted = 0;
        let correct = true;
        for (const element of elements) {
          const id = Number(element.dataset.node);
          const visible = lookup.has(id) && (!terms.length || terms.some(term => byId.get(id).terms.has(term)));
          if (visible) lit++;
          else muted++;
          correct &&= element.classList.contains("effect-muted") === !visible;
        }
        return {lit, muted, correct};
      }, {owned, terms});
      assert(result.correct && result.lit > 0 && result.muted > 0, JSON.stringify({terms, result}));
    };
    const treeCount = await treeCards.count();
    await ownedToggle.check();
    assert.equal(await treeCards.count(), treeCount);
    await checkHighlight([]);
    const ownerPanel = page.locator("#fate-owners");
    const tag = id => page.locator(`#trees [data-node="${id}"] .fate-tag`);
    const ownersFor = id => cards.filter(card => card.slots.includes(id));
    const sharedId = owned.find(id => ownersFor(id).length > 1);
    assert(sharedId);
    await tag(sharedId).hover();
    await ownerPanel.waitFor();
    const checkEffect = async id => {
      assert(await ownerPanel.isVisible());
      assert.equal(await ownerPanel.locator("#fate-effect").innerText(),
        await page.evaluate(value => byId.get(Number(value)).effect, id));
    };
    await checkEffect(sharedId);
    const visibleOwners = () => ownerPanel.locator(".fate-owner").evaluateAll(rows => rows.map(row => ({
      portrait: row.querySelector(".ancestor-portrait").getAttribute("src"),
      nickname: row.querySelector(".ancestor-nickname")?.textContent ?? null,
      nicknameImage: row.querySelector(".ancestor-name")?.getAttribute("src") ?? null,
      slots: [...row.querySelector(".ancestor-slots").children].map(slot => slot.textContent),
    })));
    const expectedOwners = id => ownersFor(id).map(({portrait, nickname, nicknameImage, names}) => ({
      portrait, nickname: nickname ?? null, nicknameImage: nicknameImage ?? null,
      slots: names.map(name => name === "empty" ? "仙缘不足" : name),
    }));
    assert.deepEqual(await visibleOwners(), expectedOwners(sharedId));
    await ownerPanel.hover();
    assert(await ownerPanel.isVisible());
    const cropId = cards.find(card => card.nicknameImage)?.slots.find(Number.isInteger);
    if (cropId) {
      await tag(cropId).hover();
      assert.deepEqual(await visibleOwners(), expectedOwners(cropId));
    }
    await page.mouse.move(1, 1);
    await ownerPanel.waitFor({state: "hidden"});

    const effects = ["暴击", "攻击"];
    for (const name of effects) await page.getByRole("button", {name, exact: true}).click();
    await checkHighlight(effects);
    assert.equal(await treeCards.count(), treeCount);
    const dimmedOwned = await nodes.evaluateAll((items, ids) =>
      items.find(item => item.classList.contains("effect-muted") &&
        ids.includes(Number(item.dataset.node)))?.dataset.node, owned);
    assert(dimmedOwned);
    await tag(dimmedOwned).hover();
    await checkEffect(dimmedOwned);
    assert((await visibleOwners()).length > 0);
    const hideTrees = page.getByRole("checkbox", {name: "隐藏无匹配词条的树"});
    await hideTrees.check();
    const termTreeCount = await treeCards.count();
    assert(termTreeCount < treeCount);
    await ownedToggle.uncheck();
    assert.equal(await treeCards.count(), termTreeCount);
    await hideTrees.uncheck();
    await page.getByRole("button", {name: "清除词条筛选", exact: true}).click();
    await tag(sharedId).hover();
    await checkEffect(sharedId);
    assert.deepEqual(await visibleOwners(), []);
    await ownedToggle.check();

    await open();
    await page.waitForFunction(count => document.querySelectorAll(".ancestor-card").length === count, expectedCount);
    assert.equal(await page.locator(".ancestor-card-title .ancestor-nickname").count(), recognized);
    assert.equal(await page.locator(".ancestor-card-title .ancestor-name").count(), expectedCount - recognized);
    assert.equal(await page.locator(".ancestor-card-title .equipment-badge").count(), 0);
    const displayedNames = await page.locator(".ancestor-name").evaluateAll(images =>
      Promise.all(images.map(async image => {
        await image.decode();
        return image.src;
      })));
    assert.deepEqual(displayedNames.sort(), cards.flatMap(card => card.nicknameImage ? [card.nicknameImage] : []).sort());

    const glyphs = await page.context().newCDPSession(page);
    await page.evaluate(() => document.fonts.ready);
    await glyphs.send("DOM.enable");
    await glyphs.send("CSS.enable");
    const {root} = await glyphs.send("DOM.getDocument");
    for (const selector of ["#ancestors-open", "#ancestors-title", ".ancestor-file", "#ancestor-status"]) {
      const {nodeId} = await glyphs.send("DOM.querySelector", {nodeId: root.nodeId, selector});
      const {fonts} = await glyphs.send("CSS.getPlatformFontsForNode", {nodeId});
      assert(fonts.length > 0 && fonts.every(font => !font.isCustomFont), JSON.stringify({selector, fonts}));
    }
    const {nodeIds: nicknameNodes} = await glyphs.send("DOM.querySelectorAll", {
      nodeId: root.nodeId, selector: ".ancestor-nickname",
    });
    for (const nodeId of nicknameNodes) {
      const {fonts} = await glyphs.send("CSS.getPlatformFontsForNode", {nodeId});
      assert(fonts.length && fonts.every(font => font.familyName === "FZCuYuan-M03S" && font.isCustomFont),
        JSON.stringify(fonts));
    }
    for (const selector of [
      ".ancestor-slots .fate-tag:not(.ancestor-slot-empty)", ".ancestor-slot-empty:not(.pending)",
    ]) {
      const {nodeId} = await glyphs.send("DOM.querySelector", {nodeId: root.nodeId, selector});
      const {fonts} = await glyphs.send("CSS.getPlatformFontsForNode", {nodeId});
      const label = await page.locator(selector).first().textContent();
      assert.deepEqual(fonts.map(font => [font.familyName, font.isCustomFont, font.glyphCount]),
        [["FZCuYuan-M03S", true, [...label].length]], JSON.stringify({selector, fonts}));
    }
    assert(await page.evaluate(() => {
      const fate = getComputedStyle(document.querySelector(".ancestor-slots .fate-tag:not(.ancestor-slot-empty)"));
      const empty = getComputedStyle(document.querySelector(".ancestor-slot-empty:not(.pending)"));
      return empty.backgroundImage.includes("/img/citiaodi_none.png") &&
        ["fontFamily", "fontWeight", "fontSize", "lineHeight"].every(key => fate[key] === empty[key]);
    }));

    const element = name => page.locator("#ancestor-element").getByRole("button", {name, exact: true});
    const visibleCards = () => page.locator(".ancestor-card").count();
    const matchingCards = (...elements) => cards.filter(card => elements.includes(card.element)).length;
    const height = await dialog.evaluate(node => node.offsetHeight);
    const clearElement = page.getByRole("button", {name: "清除属性筛选", exact: true});
    assert(await clearElement.isDisabled());
    assert.equal(await page.locator("#ancestor-element button").count(), 8);
    await element("金").click();
    assert.equal(await visibleCards(), matchingCards("金"));
    assert.equal(await element("木").getAttribute("aria-pressed"), "false");
    assert(await element("木").evaluate(button => button.classList.contains("is-muted")));
    await element("火").click();
    assert.equal(await visibleCards(), matchingCards("金", "火"));
    await element("金").click();
    assert.equal(await visibleCards(), matchingCards("火"));
    await element("木").click({modifiers: ["Control"]});
    assert.equal(await visibleCards(), matchingCards("木"));
    assert.equal(await dialog.evaluate(node => node.offsetHeight), height);
    await clearElement.click();
    assert.equal(await visibleCards(), expectedCount);
    assert(await clearElement.isDisabled());
    await element("木").click();
    await page.keyboard.press("Escape");
    assert.equal(await visibleCards(), expectedCount);
    assert(await dialog.isVisible());

    const sortRule = page.getByRole("combobox", {name: "排序规则"});
    const reverse = page.getByRole("button", {name: "反转排序", exact: true});
    const ranked = cards.map(card => {
      const count = card.levels.filter(level => level >= 0).length;
      const [ordinary, good, superior] = [0, 1, 2].map(grade => card.levels.filter(level => level === grade).length);
      return {count, quality: 25 * superior + 5 * good + ordinary,
        slots: card.names.map(name => name === "empty" ? "仙缘不足" : name)};
    });
    const displayedSlots = () => page.locator(".ancestor-slots").evaluateAll(rows =>
      rows.map(row => [...row.children].map(slot => slot.textContent)));
    for (const rule of ["count", "quality"]) {
      await sortRule.selectOption(rule);
      assert.deepEqual(await displayedSlots(), [...ranked].sort((a, b) => b[rule] - a[rule]).map(card => card.slots));
      await reverse.click();
      assert.equal(await reverse.getAttribute("aria-pressed"), "true");
      assert.deepEqual(await displayedSlots(), [...ranked].sort((a, b) => a[rule] - b[rule]).map(card => card.slots));
      await reverse.click();
    }

    await page.evaluate(() => localStorage.setItem("acoppo:test-independent-key", "retain"));
    page.once("dialog", async confirm => {
      assert.equal(confirm.type(), "confirm");
      await confirm.dismiss();
    });
    await clearHistory.click();
    assert.equal(await visibleCards(), expectedCount);
    page.once("dialog", confirm => confirm.accept());
    await clearHistory.click();
    assert.equal(await visibleCards(), 0);
    await page.getByRole("button", {name: "关闭前辈机缘"}).click();
    assert(await ownedToggle.isDisabled());
    assert.equal(await page.locator("#trees .effect-muted").count(), 0);
    assert.deepEqual(await page.evaluate(() => [
      localStorage.getItem("acoppo:ancestor-list:v1"),
      localStorage.getItem("acoppo:test-independent-key"),
    ]), [null, "retain"]);
    await page.reload();
    assert(await ownedToggle.isDisabled());
    await open();
    await clearHistory.waitFor();
    assert.equal(await visibleCards(), 0);
    assert.deepEqual(outside.filter(url => !url.startsWith("blob:" + origin + "/") && !url.startsWith("data:")), []);
    assert.deepEqual(pageErrors, []);
    console.log(`前辈录屏验证通过，${cards.length} 位前辈，${cards.length * 4} 个槽位，刷新恢复及属性筛选正常。`);
    console.log("录屏自动解析输出", recognized, "条昵称文字，已有机缘高亮和清除历史确认正常。");
  } finally {
    await browser?.close();
    server.kill();
  }
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
