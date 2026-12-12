// 预览已构建的背包优化和前辈机缘站点。
// < Last Update @ 2026-12-12 12:00:12 >
//
// CHANGELOG
//   - 2026-12-12 支持前辈机缘字库及子目录入口。
import {createReadStream} from "node:fs";
import {stat} from "node:fs/promises";
import {createServer} from "node:http";
import {extname, join, resolve, sep} from "node:path";
import {fileURLToPath} from "node:url";

const port = Number(process.argv[2] ?? 8782);
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("端口需在 1–65535 之间");
const root = resolve(fileURLToPath(new URL("../dist", import.meta.url)));
const types = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".json": "application/json", ".wasm": "application/wasm", ".png": "image/png",
  ".webp": "image/webp", ".woff2": "font/woff2", ".gz": "application/gzip",
  ".txt": "text/plain; charset=utf-8"};
const server = createServer(async (request, response) => {
  if (!["GET", "HEAD"].includes(request.method)) {
    response.writeHead(405, {allow: "GET, HEAD"}).end();
    return;
  }
  let path, info;
  try {
    const url = new URL(request.url, "http://localhost");
    const name = decodeURIComponent(url.pathname.slice(1));
    if (name === "acoppo") {
      response.writeHead(308, {location: "./acoppo/" + url.search}).end();
      return;
    }
    path = resolve(root, !name || name.endsWith("/") ? name + "index.html" : name);
    if (!path.startsWith(join(root, sep)) || path === join(root, ".assembly.json")) throw new Error("out of root");
    info = await stat(path);
    if (!info.isFile()) throw new Error("file required");
  } catch {
    response.writeHead(404).end();
    return;
  }
  response.writeHead(200, {"content-type": types[extname(path)] ?? "application/octet-stream",
    "content-length": info.size});
  if (request.method === "HEAD") response.end();
  else createReadStream(path).on("error", () => response.destroy()).pipe(response);
});
server.listen(port, "127.0.0.1", () => console.log(`http://127.0.0.1:${port}`));
