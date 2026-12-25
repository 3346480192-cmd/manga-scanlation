# 漫画汉化食用手册

[回到首页](../README.md) · [分卷安装与显卡选择](offline.md) · [旧版精简包](https://github.com/3346480192-cmd/manga-scanlation/releases/tag/v1.0.0) · [排版与修图规则](../references/scanlation-work-guide.md)

**新用户建议先下载 [01 启动卷](https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/MangaScanlation-01-Join.zip)，完整解压，运行 Start.cmd。** 不确定显卡时选择 CPU。个人非商业用途、新电脑没有引擎、准备电脑可以联网时，输入 **1 → 1 → 1** 即可生成 CPU 完整版。把整个 `MangaScanlation-Full-cpu` 文件夹带到目标电脑，双击 `Setup.cmd`。生成目录和真正安装是两个步骤。

## 先选一条路线

| 你的情况 | 从这里开始 |
| --- | --- |
| 电脑已经能运行 Manga Translator UI | 解压 01 后进入 Kit 目录[试跑](#step3)。已有 CPU 引擎请加 `-Cpu` |
| 只有核显、独显或不知道配置 | [分卷版设备表与安装方法](offline.md) |
| 想搬到不能联网的电脑 | 在联网电脑生成完整文件夹，或[手动下载分卷后离线组装](offline.md) |
| 使用旧版精简包 | [校验安装包](#step1) → [准备引擎与权重](#step2) → [试跑](#step3) |
| 已经装好了 | [开始汉化](#use) 或 [只返修一页](#repair) |
| 安装失败、缺字、没有出图 | [按现象排查](#trouble) |

目标电脑需要能使用 Codex、[微软 VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe) 和适配的驱动。完整安装建议预留至少 25 GB。Windows 上已验证 CPU、CUDA 12.6 和 CUDA 13.0 的本地样张流程。AMD ROCm 限兼容设备，未做 AMD 真机验证。

<a id="step1"></a>
## 1. 使用 v1.0.0 精简包

在 [v1.0.0 发行页](https://github.com/3346480192-cmd/manga-scanlation/releases/tag/v1.0.0)的 **Assets** 下取 `MangaScanlation-Windows-v1.0.0.zip` 和同名 `.sha256`。GitHub 自动生成的 **Source code** 供开发者阅读，不含打包清单和便携字体。

在下载目录打开 PowerShell，执行以下两行。第一行与第二行开头的 64 位十六进制值应一致，大小写无关。

```powershell
(Get-FileHash -Algorithm SHA256 -LiteralPath '.\MangaScanlation-Windows-v1.0.0.zip').Hash
Get-Content -LiteralPath '.\MangaScanlation-Windows-v1.0.0.sha256'
```

全部解压到短路径，如 `D:\MangaKit`。确认同一层看得到 `Setup.cmd`、`Setup.ps1`、`manifest.json` 和 `manga-scanlation` 目录。不要从压缩软件的预览窗口里启动。

<a id="step2"></a>
## 2. 准备引擎与权重

**已有兼容环境或已组装 Full 版可以跳过这一步。** 以下适用于自行配置引擎的用户。旧版精简包包含 Skill、安装脚本、检查工具和 16 个字体文件。

1. 从 [Manga Translator UI v3.0.4](https://github.com/hgmzhn/manga-translator-ui/releases/tag/v3.0.4) 下载匹配本机的同一套分卷。显卡选择参见[官方安装说明](https://hgmzhn.github.io/manga-translator-ui/zh/install/release-download)。例如 CUDA 13.0 需要同名的 `.7z.001` 和 `.7z.002`，两者放在一起，用 7-Zip 从第一卷解压即可。
2. 找到解压后的**引擎根目录**。便携版内有 `packaging\python\python.exe`，源码安装通常有 `.venv\Scripts\python.exe`。下面假设根目录是 `D:\manga-translator-ui`。请按实际位置替换。
3. **确认修图模型。** 实测的 v3.0.4 CUDA 13 分卷含有 `lamalarge.onnx`，本技能的样张使用 `lama_large_512px.ckpt`。两种文件不能靠改名互换。若新解压的引擎缺少后者，从 [dreMaz 的模型页](https://huggingface.co/dreMaz/AnimeMangaInpainting/blob/ff1a30bac3d13d942ebac7532ccecfba784207a3/lama_large_512px.ckpt) 下载原文件，核对后放到新引擎的 `models\inpainting\` 目录。不要覆盖已有文件。
4. **低清漫画另外准备放大权重。** 从 [MangaJaNai 1.0.0](https://github.com/the-database/MangaJaNai/releases/tag/1.0.0) 获取 7 个 `2x_MangaJaNai_*_V1_ESRGAN_*.pth` 和彩色 `2x_IllustrationJaNai_V1_ESRGAN_120k.pth`，放在 `models\upscaling\mangajanai\`。也可以从第 03 卷取得这 8 个文件。原尺寸处理可以跳过。放大权重含非商业用途限制，详见[核查表](resources.md)。

检测、OCR 和修图这三项是样张要用的基本权重。可先在 PowerShell 里检查。

```powershell
$engine = 'D:\manga-translator-ui'
$needed = @(
    'models\detection\detect-20241225.ckpt',
    'models\ocr\ocr_ar_48px.ckpt',
    'models\inpainting\lama_large_512px.ckpt'
)
foreach ($name in $needed) {
    $file = Join-Path $engine $name
    if (Test-Path -LiteralPath $file -PathType Leaf) { Get-Item -LiteralPath $file | Select-Object Name,Length }
    else { Write-Warning "缺少 $file" }
}
(Get-FileHash -LiteralPath (Join-Path $engine $needed[2]) -Algorithm SHA256).Hash
```

修图文件的预期 SHA-256 为 `11d30fbb3000fb2eceae318b75d9ced9229d99ae990a7f8b3ac35c8d31f2c935`。其余补充权重见[校验清单](../migration/model-hashes.json)。遇到不匹配时先停下核实版本和来源。

<a id="step3"></a>
## 3. 安装并试跑

双击 **Setup.cmd**。选择可信的引擎序号，或者粘贴引擎根目录，回车后等待。不要选择安装包目录、`python.exe` 本身或某个漫画文件夹。

如想先测试，或已有同名技能，在安装包根目录运行第一条命令即可。其余两条是互斥的安装方式。

```powershell
# 隔离试跑，保留报告，不注册技能
.\Setup.ps1 -Engine 'D:\manga-translator-ui' -CheckOnly

# 安装给当前用户，改用 D 盘保存报告
.\Setup.ps1 -Engine 'D:\manga-translator-ui' -DataDir 'D:\MangaData'

# 使用已安装好的 CPU 引擎
.\Setup.ps1 -Engine 'E:\manga-translator-cpu' -Cpu
```

试跑会生成原创小猫样张，在本地识别「こんにちは」，写入预设译文「你好呀」，再检查净底和成图。打开屏幕最后打印的 `tri\inpaint-001.png`。

![日文原图、空白净底、中文成图三栏实测](preview.png)

- **左栏**看日文字形和位置。**中栏**应擦干净，泡线不能断。**右栏**中文应清晰、居中，无乱码和重影。
- 再打开 `rendered\001.png` 检查完整画面。样张只验证固定输入，实际漫画仍需逐页校对。
- 默认安装在 `%USERPROFILE%\.codex\skills\manga-scanlation`。试跑通过才启用技能。关闭旧会话，新开一个 Codex 会话使用。
- 除非指定 `-DataDir`，每次报告都在 `%LOCALAPPDATA%\MangaScanlation\checks\` 下的独立目录。保留报告有助于排查失败步骤。

<a id="use"></a>
## 4. 开始汉化

把同一话原图放进一个单独目录，按阅读顺序命名为 `001.png`、`002.png` 等。原图和输出分开放。直接把下面的话发给 Codex，替换路径即可。

**第一次，先看两页效果**

> 用 $manga-scanlation 处理 D:\漫画\第01话 的 002 和 003 两页，翻成简体中文。保留原图，另建工作目录。先给我原图、净底、成图对照和不确定的地方，暂不跑整话。

**整话，带上人名约定**

> 用 $manga-scanlation 汉化 D:\漫画\第01话。人名沿用 D:\漫画\译名表.txt。先顺读全话再定稿。按页序交付单文件 HTML 阅读版、完整 ZIP 和发布记录。封面按原格式保留，无法确认的页标成待复核。

预期流程是盘点原图、提取文字、校对台本、检查蒙版、嵌字、看三栏、整话顺读、打包。图像引擎执行本地处理，中文理解和润色由会话完成。调用在线助手时，会话所需的材料仍可能发给模型服务。请只提供有权处理的内容，先确认隐私要求。

<a id="repair"></a>
## 5. 只返修一页

> 用 $manga-scanlation 返修上一轮第 006 页。沿用已选工程、工作图、净底和台本，右上两个连在一起的气泡先按原图判断是否分开。只改这一页，输出新旧对照和本轮检查结果，别覆盖已交付版本。

保留原始输入、工作图、工程目录、`review.json` 和前后验记录。单独一张成品图无法完整还原文字框、选版和蒙版。先看原图，再查净底和中文图，避免把中文自带的描边当成残字。

| 标记 | 怎么理解 |
| --- | --- |
| `accepted` | 已经人工看图确认的采用页 |
| `preserved` | 按原始文件保留的页面 |
| `needs_review` | 存在疑点，查看发布记录中的位置和原因 |
| `failed` | 处理失败，先查日志和缺失文件 |

<a id="offline"></a>
## 离线换机

优先使用[分卷生成器](offline.md)。在联网电脑上按目标电脑选型，下载并组装完整包。下方是旧版精简包用户的手工方法。

已经有 **v3.0.4 原始分卷**时，也可以在解压后的技能安装包根目录合并分卷，生成一个新目录。

```powershell
.\PrepareOffline.ps1 -Volumes 'D:\分卷' -Variant cuda13.0 -Out 'E:\MangaOffline'
```

`-Variant` 支持 `cpu`、`cuda12.6` 和 `cuda13.0`。脚本核对分卷大小和 SHA-256，目标目录必须尚不存在。**它不会下载缺失权重**。使用公开包时，请另外携带第 2 步的模型。若自动解压后的引擎缺少权重，先补到新引擎，再用 `-Engine` 指向该目录重试。离线图像处理与会话模型能否离线运行是两件事。

<a id="trouble"></a>
## 排错与回退

| 现象 | 下一步 |
| --- | --- |
| 目录中没有 Setup.cmd 或 manifest.json | 确认下载的是发行 ZIP，并已全部解压。不要直接在源码的 migration 目录运行。 |
| 目标已存在 | 用 `-CheckOnly` 先验证。升级前备份原目录，确认是否为目录联接，避免覆盖共享安装。 |
| 脚本被系统拦下 | 核实来源和哈希。遵循本机执行策略，无需关闭安全软件或修改全局策略。 |
| 解压后目录重命名提示拒绝访问 | 关闭正在浏览或扫描该临时目录的窗口，等占用解除后再试。不要把残缺目录直接当成安装成功。 |
| `engine_python_missing` 或 `python_dependencies` | 检查根目录，查看 `environment.json` 内的依赖错误，按引擎官方方式修复。 |
| `cuda_unavailable` | 检查驱动与引擎发行版，或明确选择 CPU 引擎和 `-Cpu`。 |
| `model_files_missing` | 核对第 2 步的文件名、大小和对应版本。预检只看库存，实际能否加载要看试跑。 |
| 字体缺字或错位 | 用[换机诊断命令](../references/windows-migration.md)查整句覆盖，重新选字体并检查竖排标点。 |
| 脚本显示成功，仍有日文、白洞或画线损伤 | 对照原图、净底、成图。先标待复核，必要时手工调整擦除范围。 |
| 想停用 | 关闭使用它的会话，将本次新装的技能目录移到技能搜索路径之外。保留引擎、原图和工程。 |

反馈问题时请附系统、设备、引擎版本、失败步骤和已脱敏的报错。不要上传账号信息、完整配置、未脱敏的报告或无授权原图。
