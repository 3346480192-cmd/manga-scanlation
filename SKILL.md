---
name: manga-scanlation
description: Use when the user asks for a Chinese manga scanlation, local cleanup and lettering, or a dedicated scanlation group member (漫画汉化、汉化组组员、修图嵌字). Side-by-side HTML reading editions use manga-reading.
---

# Manga scanlation

按原图翻译，OCR 供定位校对，本地引擎负责检测、去字和嵌字。首译到验收遵循[汉化组员作业标准](references/scanlation-work-guide.md)，配置与工程操作见[接口与校验契约](references/schema_and_rules.md)。

## Authorization and safety

换机先按[Windows 迁移指南](references/windows-migration.md)确定引擎和解释器。启动器与助手共用 `SCANLATION_ENGINE` 或技能根目录的 `runtime.local.json`，无绑定的旧安装沿用 `D:\manga-translator-ui`。首次使用运行 `preflight --require-ready` 和 `fonts`，按报告中的本机路径选字体。CPU 安装沿用部署时的设备设置。
所有引擎目录仅授权经已安装的守护入口加载和执行引擎。禁止直接检查受控源码、配置、字体、替换 YAML，禁止打开 `.env` 或 `config/config.json`、继承仓库配置或修改受控文件。守护入口默认允许引擎在 `result/` 生成运行日志、在 `models/` 写入本地推理所需公开权重。章节配置、复核包、工程和交付放在仓库外的任务目录，保留原图。通常无需复制 `runtime/` 或自建 `isolate.py`。当次明确要求安装目录零写入时，连日志也须放在目录外。
使用项目解释器和完整路径。引擎用 `python -X utf8 -I <skill>/scripts/run_local_guarded.py local ...`（隔离模式忽略 `PYTHONUTF8`），助手用 `python -X utf8 <skill>/scripts/scanlation_helper.py ...`，不加 `-I`，以便导入同目录的 `page_evidence`。守护入口屏蔽受保护文件、禁用 dotenv，并用全局 GPU 锁串行运行。禁止直接启动引擎模块。
所有处理限本地，保持 `translator.translator="none"`，禁止外部翻译、OCR、渲染、上色 API 和索取密钥。允许本地推理所需的公开权重下载。审计见 `config.parent.parent/evidence/guard.jsonl`；套接字钩子拦直接外连，本机代理仍可转发流量。

## Core working rules

- 整话先顺读再定稿，顺读原图和起草台本可在引擎提取期间进行。单页按需查看相邻原图。只将轻量复核包载入上下文；交给 `scanlation_helper.py` 的 `page_body` 保留工程外层路径键、旧列表和不透明字段。
- 默认使用 `translation` 与 `[BR]`；富文本限已验证的 `format/blocks`、`text/tcy` 子集。`schema/paragraphs` 会被拒绝，完整 Ruby 未验证。

## Short revisions

一两页小修先同看原图、净底、当前成图和复核包，只为仍有疑点处裁原尺寸局部。沿用同环境同配置的成功预检。返修沿用上轮已验的工程与工作图时复用风险复核结果。换用其他工程，或工程内容（含蒙版）、工作图、框 ID 有变，仅对变更页重跑 `mask-preview --risk`。每轮只暂存就绪页及匹配工程，按[返修与字号复核](references/schema_and_rules.md#chapter-qc-and-repairs)做渲染前后双扫。多页可合批，逐页验实际 PNG（输出可能嵌套）。孤页、混合锁字号与 PSD 几何取单图渲染。

## Efficient processing from raw images

整话、单页和小修默认沿用同一流程。同一代理统筹全话译名、口吻、字体与字号，禁止拆页交多个代理各自定稿。每会话处理 1–2 话，控制上下文体积，跨会话带上已确认的术语和回执。

1. 按原话页序盘点。将[整页保留图](references/scanlation-work-guide.md#泡外文字与拟声词)按原名原格式复制到 `保留原图`，与原文件或 ZIP 解压后的原条目核对 SHA-256，再用 `record-page --output <交付> --image <原始源文件> --stage preserved --png <原格式副本>` 登记。正文按 Phase 0 单独准备工作输入。
2. 工作图验完尺寸、定名后立即启动提取，提取完成即建立[只读 OCR 基线](references/schema_and_rules.md#chapter-qc-and-repairs)。对首轮渲染拟用工程运行 `mask-preview --risk`，按当前 OCR ID 核对蒙版与 `column_hints`，先判连体泡各瓣，再分列和齐顶。命中框逐个拆分或填明有图据的 `column_reason`，未处理会在写入前被拦。换工程重查变更页。全话可每组 3–4 页顺读，首轮标齐应译漏字（含动作字）、贴边长句、独列省略号和易伤画线，高密格、回忆小字和白底去字疑点按 1:1 核验。先立轻量角色声线卡，再按原意起草独立的纯中文台本。初稿写完就盖住日文，按对话顺序只读中文，重写一遍定意。两遍都不混入坐标、字体、蒙版或 `[BR]`。
3. 台本定意后按[翻译和校对](references/scanlation-work-guide.md#翻译和校对)清标点，依泡宽在语义断点排 `[BR]`，首轮就分好贴边长句。拟改形先用 `mask-preview --review` 干跑，最终编辑版本已验可复用。几何、蒙版或输入变更须重新干跑。将分列后的 `translation`、字体和核准的蒙版编辑集中用 `apply-review --record-edits` 写入工程，核对 `column_reviews`、外环和独列点数。重打包做 pre-QC，留存含原译文和竖排省略号预期写法的报告。干跑和前验逐框复核 `alignment_hints` 与横排 `ellipsis_line_hints`，竖排确认齐顶或记录例外，横排检查独行省略号的间距。逐页验新 PNG、工程写回和 post-QC，复查自动折行后的齐顶和独行省略号提示，查看 `refit_hints` 和三栏报告的 `size_hints`，结合整页复核，本批出齐后按页序顺读整页，用 `inpaint-preview --rendered` 逐项查压画、非纯白底和本轮改蒙版区域，有编辑记录时用 `--edits` 绑定采用轮次。返修只暂存问题页及匹配工程、缓存和恢复记录，用 `apply-review --record-edits --ocr-baseline <ocr.json> --applied <采用的post.json>` 修订，重复 pre-QC、渲染和 post-QC。

## Phase 0 — Preflight, image inspection, optional preprocessing

新环境或运行配置有变时运行 `preflight`；需要 PSD 时加 `--check-ps`，实测模型加载、写盘与导出。Photoshop 不可用时可交图/工程或用 `--psd-script-only` 生成 JSX。
按自然顺序盘点缺页、重页、跨页和长条。输出与预览须放输入树外，助手仅排除 `manga_translator_work`。检查可用的 `rearrange_*.png` 和跨页读序，已有成品须复核后再采用。

待译正文按原图像素判断：短边 <1100 或长边 <1500 就先做本地 MangaJaNai 2x，两边均达标直接用原尺寸。整页 `preserved` 始终交付原始字节。
运行 `prepare-configs` 后直接使用任务目录生成的 `upscale_only.json`（默认 `upscale.upscaler="mangajanai"`、`upscale.upscale_ratio=2`，按黑白/彩页与分辨率自动选 2x 权重；本机实测黑白与彩页 836×1200 均输出 1672×2400、827×1048 输出 1654×2096）。仅在显式回退 Real-CUGAN 时，须另行固定 2x 权重如 `upscale.realcugan_model="2x-denoise3x"` 防掉进 4x。
守护目录命令 `local -i <raw> -o <out> --config <任务配置>/upscale_only.json -v` 以名为 `raw` 的三页输入目录实测写到 `<out>/raw/<原stem>.png`，同层另有 `translation_map.json`。按成功清单解码、逐页验宽高恰为原图两倍，只把核准 PNG 按原 stem 整理到独立干净输入目录。高清正文按原字节补入，检查 stem 唯一。最后把正文工作图与保留页原始路径一起交给 `resume-status --input <paths...>`，再按原话页序核对清单。
从提取、只读基线、复核坐标、渲染到 PSD 与正文回执始终绑定这份定名工作图。保存原文件与工作图哈希以便复核。提取和渲染配置的 `upscale_ratio` 保持 `null`。

## Phase 1 — Safe configuration and local extraction

用 `prepare-configs --work-dir <配置目录>` 生成三份独立配置，按需选 GPU、格式与互斥 PSD 选项。经守护入口 `local -i <工作输入> --config <配置目录>/extract_raw.json -v` 提取。流程开关在 `cli.*`。逐页查成功数及工程，必要时查看 `bboxes.png`；引擎退出 0 仍可能有失败页。

## Phase 2 — Review pack and series glossary

`pack-review --input <工作输入> --out <复核包>` 可加 `--series-glossary`。核对筛选后页数，按键协调术语冲突。改 OCR 用 `text`；`bbox` 是已有框几何摘要。路径、工程哈希、零基 ID 与结构编辑见[复核格式](references/schema_and_rules.md#actual-review-schema)。

## Phase 3 — Image-grounded translation and lettering

逐格对图，按[修图](references/scanlation-work-guide.md#修图)核对高危蒙版与框尾漏线，结合[泡外文字与拟声词](references/scanlation-work-guide.md#泡外文字与拟声词)决定擦除或保留。按[翻译和校对](references/scanlation-work-guide.md#翻译和校对)先立角色声线卡，独立起草纯中文台本，再盖住日文顺读中文、重写定意。定意后才清标点，按[嵌字](references/scanlation-work-guide.md#嵌字)为首轮选字体、依泡宽分列。

## Phase 4 — Apply, static QC, render, optional PSD

`apply-review` 校验路径和哈希、备份并逐文件原子写回。保留已停用的 `originals/<stem>_original.json.source.bak`。每次应用后立刻重打包；哈希过期须重新匹配当前 ID。
渲染前做 `qc-check`，清零错误并逐项复核告警；需要阻断告警时用 `--strict`。经守护入口 `local -i <工作输入> -o <输出> --config <配置目录>/render_from_json.json -v` 出图，逐页核对文件，登记 `rendered`。单图模式保留与对应工程、配置匹配的几何记录。
请求 PSD 时，先单图渲染取本轮 `evidence/<stem>-render-geometry.json`，再经守护入口 `--export-existing <工作图> --config <渲染配置>` 导出。单独设置 `export_editable_psd=true` 不足以导出。重开 PSD 查原生文本层、⁉、数字方向和回退，单列 PSD 缺陷，交付已看过的引擎 PNG。

## Phase 5 — Visual QC, bounded repair, delivery

本批成图和三栏全部出齐后，依[交付检查](references/scanlation-work-guide.md#交付检查)按页序合批顺读整页，逐项看齐 `inpaint-preview --rendered` 的 1:1 三栏；仍有疑点时可对单页加 `--all`，额外局部裁图只用于尚未查清的位置。只给目检通过的成图登记 `accepted`。返修只选受影响页，可用 `--only-pages <stem>`，按[小修流程](#short-revisions)暂存和渲染。仅复用与源图、蒙版匹配的底图并查缓存日志。
每页最多两轮自动返修，选较好的整套检查点回存至登记路径。`record-page` 记录实际阶段，恢复时查 `resume-status`。按 `accepted`、`preserved`、`failed` 或 `needs_review` 汇报；列明遗留页格、影响与严重程度。从 `成品`、`返修/成品` 或 `保留原图` 按源序每页选一个已验文件。依[交付说明](references/scanlation-work-guide.md#交付说明)逐页核验单文件内嵌 WebP 阅读版与平铺 ZIP。
