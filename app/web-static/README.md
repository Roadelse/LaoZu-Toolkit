# 老祖工具箱静态站点

`app/backpack-static/` 和 `app/acoppo-static/` 可以各自预览。本站点把两者的静态文件组装到 `app/web-static/dist/`，并在发布副本中加入双向导航。

## 本地预览

Windows 运行 `app\web-static\start.bat`。如需重建背包，脚本使用[Windows 本机的 Emscripten](../backpack-static/README.md#构建与静态托管)。已有最新产物时直接用 Windows 环境组装和预览。

Linux 和 WSL 在仓库根目录运行以下命令。浏览器打开 `http://127.0.0.1:8782/`。首页是背包优化，`/acoppo/` 是前辈机缘。

```bash
bash app/web-static/start.sh
```

此命令使用 Node.js。首次启动、组装输入变更或发布文件缺失时会重新组装，其余情况直接复用 `dist/`。启动时检查背包素材、编译输入和产物，必要时调用背包构建脚本。两页的 HTML、CSS 和 JS 在组装时从源码复制。修改后重启预览并刷新浏览器。

## 发布到 GitHub Pages

首次推送后，在 GitHub 仓库的 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。随后打开 **Actions → Deploy static apps to GitHub Pages → Run workflow**，选默认分支手动运行一次。部署成功后，工作流的 `github-pages` 环境会显示站点地址。之后向默认分支推送静态站相关改动时，`.github/workflows/pages.yml` 会自动重新构建和发布。 [GitHub Pages 官方配置说明](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

工作流用 Python 3.13、Node.js 24 和 Emscripten 4.0.15 构建背包版 WASM 和网页素材，组装两页，再上传 `app/web-static/dist/` 供 Pages 部署。两个 `dist/` 都是构建产物，可以继续由 Git 忽略。

如果用一个独立仓库托管静态站源码，保留以下输入的相对路径。

- `.github/workflows/pages.yml` 和 `app/tool-nav.css`
- `app/backpack-static/src/`、`app/backpack-static/scripts/` 和 `app/backpack-static/requirements-build.txt`
- `app/acoppo-static/` 的 HTML、CSS、JS、`img/` 中的字体，以及录屏依赖准备脚本和锁文件所在的 `vendor-build/`
- `app/web-static/scripts/assemble.mjs` 和 `app/acoppo_assets.py`
- `component/__init__.py`、`component/common/` 下的 `__init__.py`、`catalog.py`、`asset_images.py`、`screenshot_archive.py`、`equipment_groups.py` 和 `evidence.py`，以及 `component/board_recognition/awakening_notice_glyphs.json` 和 `component/optimizer/bitboard.cpp`
- `assets/icon-laozu-toolbox.png`、`assets/catalog.json` 和 `assets/images.zip`，构建时自动解包并复制机缘底图与角标

服务版、QQ Bot、用户截图、APK 解包目录及本地缓存均可留在开发仓库。

## 本地生成发布目录

先按背包版的说明构建 `app/backpack-static/dist/`，然后在仓库根目录运行以下命令。组装使用 Node.js 和 Python 3。

```bash
node app/web-static/scripts/assemble.mjs
```

合并后的站点在 `app/web-static/dist/`。组装读取已构建的背包版和前辈机缘静态文件，并按 `assets/catalog.json` 中的 `acoppo.images` 映射复制底图与角标。单独启动机缘页时，启动脚本会将同一批图片复制到页面的 `img/`，这些副本由 Git 忽略。

首次组装或单独启动机缘页时，准备脚本通过 npm 和 curl 拉取固定版本的解码库与 OCR 文件，校验后生成 `app/acoppo-static/vendor/`。本地后续运行复用该目录。GitHub Actions 在组装站点时执行同一个脚本，发布产物包含浏览器所需的解码和识别文件。

组装时会将 `material/android-app-demo.mp4` 复制到站点的同名路径。更新视频后重新组装，Pages 工作流会检查视频是否存在。APK 通过 GitHub Releases 单独发布。

## 单独预览

| 应用 | 命令 | 本地入口 |
| --- | --- | --- |
| 背包优化 | `bash app/backpack-static/start.sh` | `http://127.0.0.1:8784/` |
| 前辈机缘 | `bash app/acoppo-static/start.sh` | `http://127.0.0.1:8783/` |
