"""Replay the Android panel with a fake native bridge and compare with the static site."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

android = Path(__file__).resolve().parents[1]
site = android.parent / "backpack-static/dist"
examples = sorted((android.parents[1] / "Screenshot/example").glob("*"))
panel = android / "app/src/main/assets"
engine = android / "app/build/engine"


def serve(route):
    path = route.request.url.split("https://helper.invalid/")[-1]
    if path.startswith("frame/"):
        file = examples[int(path.split("/")[1]) - 1]
    elif path.startswith("desktop/"):
        file = site / path[8:]
    else:
        file = panel / path
        if not file.is_file():
            file = engine / path
    if file.is_file():
        route.fulfill(path=file, content_type={".js":"text/javascript", ".mjs":"text/javascript",
            ".wasm":"application/wasm"}.get(file.suffix))
    else:
        route.abort()


def replay_video(page, directory):
    video = android.parents[1] / ".local/背包摆放操作-1214.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf",
                    "fps=1:start_time=0", str(directory / "%02d.png")], check=True)
    examples[:] = sorted(directory.glob("*.png"))
    page.evaluate("""async () => {
      const {observe,plan,checkFrame} = await import("./planner.mjs");
      const api = await import("./engine.js");
      async function read(n) {
        return observe(await api.analyzeScreenshot(await (await fetch("./frame/"+n+"/0")).blob()));
      }
      const target = frame => ({expanded_cells:[],unplaced:[],
        placements:frame.items.filter(i=>i.at.length).map(i=>({...i,cells:i.at}))});
      const left = await read(12), right = await read(15), hammer = await read(18);
      const placed = await read(21), beforeBelt = await read(24), belt = await read(27);
      checkFrame(left,right);
      checkFrame(right,hammer);
      if (!plan(left,target(placed)).blocked) throw Error("off-screen hammer");
      const move = plan(hammer,target(placed)).next;
      if (move.kind !== "cover" || move.item.equipment_id !== 130806 ||
          Math.abs(move.to[0]-562)>3 || Math.abs(move.to[1]-1727)>3) throw Error("hammer centre");
      checkFrame(hammer,placed,move.expected);
      const next = plan(beforeBelt,target(belt)).next;
      if (next.kind !== "cover" || next.item.equipment_id !== 120803) throw Error("belt");
      checkFrame(beforeBelt,belt,next.expected);
      if (!plan(belt,target(await read(30))).blocked) throw Error("off-screen armour");
    }""")
    print("Video replay passed")


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width":360,"height":640})
    page.route("**/*", serve)
    page.on("pageerror", lambda e: print("ERROR", e))
    page.on("console", lambda m: print(m.text) if m.type == "error" else None)
    page.add_init_script("""window.Native={
      finish(t){window.finished=t},start(...args){window.started=args},
      drag(...args){window.lastDrag=args},exit(){window.exited=true}
    }""")
    page.goto("https://helper.invalid/index.html")
    page.wait_for_function("!!window.begin")
    if "--video" in sys.argv:
        with TemporaryDirectory() as folder:
            replay_video(page, Path(folder))
        browser.close()
        sys.exit(0)
    page.evaluate("""() => {
      const click = s=>document.querySelector(s).click();
      click('[value=deep]');
      click('[value=attack]');
      click('#faster');
      if (window.started || document.querySelector('#goals').hidden) throw Error("mode");
      click('#start');
      if (started.join()!=="deep,300,300,90,50") throw Error("timings");
      click('#reset');
      click('[value=quick]');
      click('#exit');
      if (!exited) throw Error("exit");
    }""")
    for n, file in enumerate(examples, 1):
        result = page.evaluate("""async n => {
          const api = await import("./engine.js"), desktop = await import("./desktop/engine.js");
          const file = await (await fetch("./frame/"+n+"/0")).blob();
          const bitmap=await createImageBitmap(file,{colorSpaceConversion:"none",premultiplyAlpha:"none"});
          const canvas=new OffscreenCanvas(bitmap.width,bitmap.height);
          const ctx=canvas.getContext("2d",{willReadFrequently:true});
          ctx.drawImage(bitmap,0,0);
          bitmap.close();
          const pixels=ctx.getImageData(0,0,canvas.width,canvas.height);
          const a = await api.analyzeScreenshot(pixels), b = await desktop.analyzeScreenshot(file);
          if(JSON.stringify([a.items,a.board])!==JSON.stringify([b.items,b.board])) throw Error("recognition");
          const opts={mode:"quick",objective:"resonance",seconds:1,hidden:[],additions:[],allow_expansion:false};
          const [x,rawPreview] = await api.optimizeScreenshot(a.id,opts);
          const [y,filePreview] = await desktop.optimizeScreenshot(b.id,opts);
          if(JSON.stringify(x.before.scores)!==JSON.stringify(y.before.scores)) throw Error("scores");
          if(JSON.stringify(x.after)!==JSON.stringify(y.after)) throw Error("layout");
          const digest=async blob=>String(new Uint8Array(await crypto.subtle.digest("SHA-256",await blob.arrayBuffer())));
          if(await digest(rawPreview)!==await digest(filePreview)) throw Error("preview");
          const {observe,plan}=await import("./planner.mjs");
          const {templates,verify}=await import("./verify.mjs");
          const view=observe(a), cache=await templates(pixels,view);
          const empty={placements:[],unplaced:[],expanded_cells:[]};
          const unchanged=await verify(pixels,cache,view,null,empty,{});
          if (unchanged?.state!==view.state) throw Error("fast preflight");
          const next=plan(view,x.after).next;
          if (next && await verify(file,cache,view,next,empty,{})) throw Error("accepted failed drag");
          document.querySelector("[name=budget]").click();
          begin(n,"quick");
          await frameReady(n,"quick",0);
          const breakdown = document.querySelector("#breakdown").textContent;
          for (const label of ["识别算法合计","识别以外合计","截图与读取","求解搜索","预览出图与结果传递"]) {
            if (!breakdown.includes(label)) throw Error("profile "+label);
          }
          if (n===1) {
            const auto=document.querySelector("#auto");
            if (!auto.getClientRects().length) throw Error("auto unavailable");
            window.started=null;
            auto.click();
            if (window.started?.[0]!=="auto") throw Error("one click auto start");
            window.lastDrag=null;
            begin(n,"auto");
            if (window.lastDrag) throw Error("drag before verification");
            await frameReady(n,"auto",0);
            if (window.lastDrag?.[0]!==n) throw Error("missing automatic drag");
            cancelTask("paused",false);
          }
          return [finished, a.items.length, document.querySelector("#status").innerText,
            document.querySelector("#move").innerText,document.querySelector("#result").hidden];
        }""", n)
        print(n, file.name, result, flush=True)
        assert result[0] == n and not result[-1] and result[3]
    browser.close()
