import {execFile, execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {copyFile, mkdir, mkdtemp, readFile, rename, rm, stat, writeFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";
import {promisify} from "node:util";
import {gzipSync} from "node:zlib";

const source = dirname(fileURLToPath(import.meta.url));
const vendor = join(source, "../vendor");
const stamp = join(vendor, ".prepared.json");
const buildInputs = [
  "prepare.mjs", "package.json", "package-lock.json", "decoder-entry.js",
  "video-sources.txt", "ocr-sources.txt",
];
const model = "https://huggingface.co/PaddlePaddle/PP-OCRv6_tiny_rec_onnx/resolve/2612ab37152ae0a677521bae4e1e3d4fb4cf7c30";
const onnx = "https://raw.githubusercontent.com/microsoft/onnxruntime/v1.22.0";
const run = promisify(execFile);

function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

async function download(url, digest) {
  const {stdout} = await run("curl", ["-fsSL", "--retry", "2", "--max-time", "90", url], {
    encoding: "buffer",
    maxBuffer: 16 * 1024 * 1024,
  });
  if (sha256(stdout) !== digest) throw new Error(`下载内容校验失败：${url}`);
  return stdout;
}

async function isPrepared(id) {
  try {
    const previous = JSON.parse(await readFile(stamp, "utf8"));
    if (previous.id !== id) return false;
    const matches = await Promise.all(Object.entries(previous.files).map(async ([path, size]) => {
      const info = await stat(join(vendor, path));
      return info.isFile() && info.size === size;
    }));
    return matches.every(Boolean);
  } catch (error) {
    if (error.code !== "ENOENT" && !(error instanceof SyntaxError)) throw error;
    return false;
  }
}

async function prepare() {
  const inputs = await Promise.all(buildInputs.map(name => readFile(join(source, name))));
  const id = sha256(JSON.stringify(inputs.map(sha256)));
  if (await isPrepared(id)) return;

  console.log("正在准备机缘录屏的解码与昵称识别依赖…");
  const work = await mkdtemp(join(source, "../.local-vendor-"));
  let esbuild;
  try {
    await Promise.all(buildInputs.map(name => copyFile(join(source, name), join(work, name))));
    const npmArgs = ["ci", "--ignore-scripts", "--no-audit", "--no-fund"];
    // Windows 的 npm.cmd 需要由命令解释器启动。
    if (process.platform === "win32") {
      execFileSync("cmd.exe", ["/d", "/c", "npm.cmd", ...npmArgs], {cwd: work, stdio: "inherit"});
    } else {
      execFileSync("npm", npmArgs, {cwd: work, stdio: "inherit"});
    }
    const require = createRequire(join(work, "package.json"));
    esbuild = require("esbuild");
    const {parse} = require("yaml");
    const modules = join(work, "node_modules");

    const [bundle, weights, config, ortLicense, ortNotices, paddleLicense] = await Promise.all([
      esbuild.build({
        absWorkingDir: work, entryPoints: ["decoder-entry.js"], bundle: true,
        platform: "browser", format: "esm", minify: true, legalComments: "inline", write: false,
      }),
      download(`${model}/inference.onnx`, "9ef676d6ed3c88256a2d92c640c44f25b0c40947e111b14b8be8f594091563e6"),
      download(`${model}/inference.yml`, "66170210bad538e83fff3c4a3867e547d6bf20b50d64b20347c4b913f3034ea1"),
      download(`${onnx}/LICENSE`, "2f07c72751aed99790b8a4869cf2311df85a860b22ded05fa22803587a48922c"),
      download(`${onnx}/ThirdPartyNotices.txt`, "e9e90971a8e75a9a8ac0c6412e29c1202d079998389915aa485f46c816c3b4cc"),
      download("https://www.apache.org/licenses/LICENSE-2.0.txt", "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
    ]);

    const characters = parse(config.toString("utf8")).PostProcess.character_dict;
    const wasm = await readFile(join(modules, "onnxruntime-web/dist/ort-wasm-simd-threaded.wasm"));
    const files = {
      "video/decoder.mjs": bundle.outputFiles[0].contents,
      "nickname-ocr/characters.json": JSON.stringify(["", ...characters, " "]) + "\n",
      "nickname-ocr/pp-ocrv6-tiny-rec.onnx.gz": gzipSync(weights, {level: 9}),
      "nickname-ocr/ort-wasm-simd-threaded.wasm.gz": gzipSync(wasm, {level: 9}),
      "nickname-ocr/LICENSE-ONNXRUNTIME": ortLicense,
      "nickname-ocr/ONNXRUNTIME-NOTICES.txt": ortNotices,
      "nickname-ocr/LICENSE-PADDLEOCR": paddleLicense,
    };
    const copies = {
      "video/LICENSE-MEDIABUNNY": "node_modules/mediabunny/LICENSE",
      "video/LICENSE-HEVCJS": "node_modules/@hevcjs/core/LICENSE",
      "video/decode-worker.js": "node_modules/@hevcjs/mediabunny-plugin/dist/decode-worker.js",
      "video/hevc-decode.js": "node_modules/@hevcjs/core/wasm/hevc-decode.js",
      "video/hevc-decode.wasm": "node_modules/@hevcjs/core/wasm/hevc-decode.wasm",
      "video/SOURCES.txt": "video-sources.txt",
      "nickname-ocr/SOURCES.txt": "ocr-sources.txt",
      "nickname-ocr/ort.wasm.min.mjs": "node_modules/onnxruntime-web/dist/ort.wasm.min.mjs",
      "nickname-ocr/ort-wasm-simd-threaded.mjs": "node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.mjs",
    };
    for (const [path, input] of Object.entries(copies)) files[path] = await readFile(join(work, input));

    // 所有文件准备成功后，再原子替换正式目录中的各个文件。
    const sizes = {};
    for (const [path, bytes] of Object.entries(files)) {
      const staged = join(work, "output", path);
      await mkdir(dirname(staged), {recursive: true});
      await writeFile(staged, bytes);
      sizes[path] = Buffer.byteLength(bytes);
    }
    for (const path of Object.keys(files)) {
      const target = join(vendor, path);
      await mkdir(dirname(target), {recursive: true});
      await rename(join(work, "output", path), target);
    }
    const completed = join(work, "prepared.json");
    await writeFile(completed, JSON.stringify({id, files: sizes}));
    await rename(completed, stamp);
  } finally {
    // Windows 下先释放 esbuild.exe，再清理临时安装目录。
    await esbuild?.stop();
    await rm(work, {recursive: true, force: true, maxRetries: 5});
  }
}

try {
  await prepare();
} catch (error) {
  console.error(`准备机缘录屏依赖失败：${error.message}`);
  process.exitCode = 1;
}
