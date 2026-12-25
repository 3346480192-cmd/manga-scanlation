# Manga Scanlation · 漫画汉化

让 Codex 结合画面和上下文写中文台词，用本机 [Manga Translator UI](https://github.com/hgmzhn/manga-translator-ui) 识别原文、去字和嵌字。适合在 Windows 上试译几页、汉化整话，或只返修某个气泡。

**[下载 Windows 安装包](https://github.com/3346480192-cmd/manga-scanlation/releases/latest)　·　[中文食用手册](docs/guide.md)　·　[离线换机](docs/guide.md#offline)　·　[故障排查](docs/guide.md#trouble)**

## 先看效果

![原创样张实测，左为日文，中为去字净底，右为中文成图](docs/preview.png)

安装时会生成一张小猫漫画。左栏读出「こんにちは」，中栏检查日文是否擦净，右栏核对「你好呀」的位置。译文已预设，这个例子用来验收图像处理链路。

## 第一次使用

1. **准备引擎**　需要能使用 Codex 的 Windows 电脑。没有本地引擎时，先跟着[引擎与模型安装步骤](docs/guide.md#step2)准备，尤其检查修图权重。
2. **安装技能**　在发行页下载 `MangaScanlation-Windows-v1.0.0.zip` 和 `.sha256`。校验并全部解压，双击 `Setup.cmd`，选择引擎根目录。请勿把 GitHub 的 Source code 压缩包当成安装包。
3. **核对样张**　打开安装窗口提示的三栏图。确认无残字和破损后，新开 Codex 会话，粘贴下面这段话并替换目录。

> 用 $manga-scanlation 汉化 D:\漫画\第01话。先做第 002 和 003 页，译成自然的简体中文。保留原图，先给我看原图、净底和中文对照，暂不跑整话。

## 日常怎么用

| 目标 | 可以直接对 Codex 说 |
| --- | --- |
| 整话汉化 | 按原始页序汉化这一话，沿用前话译名，交付阅读版 HTML、完整 ZIP 和待复核页清单。 |
| 找漏译 | 逐页对照原图检查漏字，特别看小气泡、旁白和手写字，先报告页码和位置。 |
| 只改一页 | 第 006 页右上两句好像挤在同一个气泡里，按原图核对，只返修这一页并保留旧版。 |
| 换电脑 | 先检查解释器、模型和字体，用测试漫画走一遍流程，不动原来的工程。 |

## 能检查什么

- **连体气泡**　提示疑似合并的文字组，逐框确认拆分或保留的理由。
- **嵌字**　检查多列竖排齐顶、相邻字号、自动折行后的独行省略号和渲染写回。
- **修图**　按原图、净底、成图三栏核对残字、擦伤和压线。疑点保留为 `needs_review`。
- **返修**　结合 OCR 基线、编辑回执和采用版本，减少工程与成图错配。

## 适用范围

公开安装包带 16 个 OFL 字体文件。引擎、模型、显卡驱动和 Photoshop 不随公开包分发。图像处理在本机运行，翻译和润色由当前会话完成。使用在线助手前请确认内容权限与隐私要求。只处理你有权使用的素材。

大面积拟声字覆盖人物或网点时，去字仍可能损伤线稿。漏译、人物关系、语气和画面质量需要人工复核。自动检查通过不能替代看图。

## 深入阅读

[作业标准](references/scanlation-work-guide.md) · [命令与工程格式](references/schema_and_rules.md) · [换机诊断](references/windows-migration.md) · [开发与构建](docs/maintenance.md) · [模型来源与授权](migration/MODELS.md)

## 许可

本项目的原创代码和文档采用 [MIT 许可证](LICENSE)。随包字体遵循 [SIL OFL 1.1](migration/OFL.txt)，版权声明见发行包中的 `portable-fonts/OFL.txt`。外部引擎、模型和漫画素材遵循各自的许可。若用于商业项目，请单独核对资源授权，特别是 MangaJaNai 的非商业限制。
