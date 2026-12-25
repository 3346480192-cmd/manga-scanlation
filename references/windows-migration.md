# Windows 换机与故障排查

首次部署请使用迁移包根目录的 `Setup.cmd`，完整说明见随包的 `README.md`。这台电脑上的 `runtime.local.json` 只记录引擎目录、设备偏好和版本，不随新包迁移。

## 检查当前绑定

在 PowerShell 中执行下列命令。若技能安装在其他位置，先替换第一行。

```powershell
$skill = Join-Path $HOME '.codex\skills\manga-scanlation'
. (Join-Path $skill 'scripts\runtime.ps1')
& $scanlationPython -B -X utf8 $scanlationHelper preflight --require-ready
& $scanlationPython -B -X utf8 $scanlationHelper fonts --text '你好呀'
```

按进程变量 `SCANLATION_ENGINE`、本机绑定、旧路径 `D:\manga-translator-ui` 的顺序选引擎。只接受自己信任的绝对路径。改变引擎后重新加载上面的脚本。单次指定 `preflight --repo-root` 只检查该目录，不改变下一次调用。

单次使用 CPU 可以给 `prepare-configs` 加 `--no-gpu`。换机安装时选择 `-Cpu` 会保存偏好。临时设置 `$env:SCANLATION_CPU='1'` 使用 CPU，设置为 `'0'` 请求 GPU。已有工程配置不会自动改写。

## 如何理解报告

- `preflight` 默认输出诊断。使用 `--require-ready` 后，缺引擎解释器、依赖、所选 GPU、常用检测/OCR/修图权重或写权限会返回非零。权重按文件名和非零长度筛查，不验证能否加载。不同版本的文件名可能变化。
- `fonts` 列出指南提及的字体，依次查找便携目录、用户目录和 Windows 字体目录。可用 `--text` 过滤没有整句字符映射的字体。字库映射和实际排版效果仍需对照成图。已经保存的工程或复核包可能引用上一台电脑的绝对路径，重新选字体并重新预演。
- 真实测试生成原创单格样张，依次运行本地 OCR、带回执的试译写入、前验、净底修复、嵌字、后验和三栏对照。原文固定为「こんにちは」，预置中文为「你好呀」。只检验一条已知链路，不能由此推断翻译水平、低清超分效果、PSD 导出或其他模型可用。
- Full 版安装还会用 `--check-upscale` 加测黑白和彩色两个样本。需要两个输出均可解码、各自达到 640×880、非空且彩页仍有颜色。它只覆盖两种输入和实际加载的权重。整话第一张低清工作图还要单独验证 2× 尺寸和放大效果。重跑时使用新目录，保留失败现场。

```powershell
$out = Join-Path $env:LOCALAPPDATA ('MangaScanlation\checks\' + [guid]::NewGuid())
& $scanlationPython -B -X utf8 -I (Join-Path $skill 'scripts\migration_check.py') --out $out
Get-Content -LiteralPath "$out\result.json" -Raw -Encoding UTF8
```

只查看新目录的诊断和三栏，不读取引擎私有配置。现有守护入口、GPU 排队锁、手工校对及画面验收要求继续生效。
