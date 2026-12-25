# 漫画汉化 Skill · Windows 换机手册

**先看[中文食用手册](https://github.com/3346480192-cmd/manga-scanlation/blob/main/docs/guide.md)**。若手头只有第 01 卷并且没有引擎，请先在上一层双击 `Start.cmd`。已有组装好的 Full 或 Standard 文件夹，就把它整体复制到目标机再执行本目录下的 `Setup.cmd`。精简包用户请检查引擎的 `models\inpainting\lama_large_512px.ckpt`，不要把其他格式改名替代。

给使用 Codex 的 Windows 用户。迁移包保留原来的中文校润、连体气泡、齐顶、字号和省略号规则。翻译由当前会话完成，图像处理走本机 Manga Translator UI 守护入口。安装脚本不收集账号、密钥或原机漫画。

## 第一次用

1. 检查压缩包与同名 `.sha256` 文件是否匹配。可在 PowerShell 运行 `Get-FileHash .\文件名.zip` 对比。只运行来源可信的包。
2. 右键把 ZIP 全部解压到短路径，如 `D:\MangaKit`。不要在压缩包内部启动。确认这台电脑已经能运行 Codex，并已装好 [微软 VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe) 和相应显卡驱动。
3. 双击 **Setup.cmd**。有 `offline\engine.7z` 的整包会解压独立引擎。精简包会列出常见位置，选择可信引擎的序号，或粘贴包含 `.venv` 或 `packaging\python` 的引擎根目录。若没有引擎，先按[官方说明](https://hgmzhn.github.io/manga-translator-ui/zh/install/release-download)获取匹配的[发行包](https://github.com/hgmzhn/manga-translator-ui/releases)，把分卷放在一起，从 `.001` 解压。
4. 等待样张完成。打开窗口最后打印的 `tri\inpaint-001.png`，由左向右应看到日文「こんにちは」、干净的空白、中文「你好呀」。再看 `rendered` 里的小猫、边框和气泡有没有破损。
5. 看到安装成功后，新开一个 Codex 会话。可以直接说「用 manga-scanlation 汉化 D:\漫画\第1话，保留原图，先检查环境」。

默认安装到 `%USERPROFILE%\.codex\skills\manga-scanlation`。一旦目标已存在就停止，不替换原版或目录联接。字体直接从技能目录读取，不写入系统字体库。安装过程会校验清单，试跑通过才登记技能。没有上报、上传或自动提交功能。

## 遇到问题

| 现象 | 处理 |
| --- | --- |
| 目标已存在 | 用下面的 `-CheckOnly` 做隔离测试。不要覆盖原安装。 |
| Windows 阻止脚本 | 确认 SHA-256 和来源后，若 ZIP 属性中有“解除锁定”，在本地策略允许时勾选，再解压。无需修改全局执行策略。 |
| 找不到引擎 | 选择引擎根目录，不能选 `python.exe` 或 `models` 子目录。不要整拷别的电脑的 `.venv`。 |
| `cuda_unavailable` | 检查驱动和引擎版本。也可用兼容 CPU 的引擎并明确加 `-Cpu`，通常更慢。 |
| `python_dependencies` | 查看 `environment.json` 的 `gpu.dependency_errors`，用对应引擎的官方安装程序修复环境。 |
| OCR、渲染或后验失败 | 打开 `result.json` 查看失败步骤，再看同名 `.stderr`、`.log` 或 `.json`。先核对引擎接口和模型，勿跳过校验。 |
| 净底、标点、字形异常 | 先停在样张。看三栏和整图，再用 `fonts --text` 对照本机字体。 |
| 低清放大缺模型 | 完整版会实测黑白和彩色两张图。查看 `upscale.log`、`upscale.stderr` 和 `large` 目录。精简版默认只验原尺寸正文，另具备放大模型时可加 `-CheckUpscale`。 |

## 可选命令

在解压目录的 PowerShell 中运行。每次只选一条，把示例引擎路径换成本机真实目录。

```powershell
# 先试跑，不注册技能
.\Setup.ps1 -Engine 'E:\漫画工具\manga-translator-ui' -CheckOnly
# 指定引擎和工作目录，默认安装给当前用户
.\Setup.ps1 -Engine 'E:\漫画工具\manga-translator-ui' -DataDir 'E:\MangaData'
# 仅当使用支持 CPU 的引擎时
.\Setup.ps1 -Engine 'E:\manga-translator-cpu' -Cpu
```

`-Destination` 可指定一个尚不存在的安装路径。`-NonInteractive` 不经菜单选择，只使用明确指定的引擎或随包新建的独立引擎。已设置的 `SCANLATION_ENGINE` 和 `SCANLATION_CPU` 会影响后续使用，换机请先检查旧值。

默认数据目录是 `%LOCALAPPDATA%\MangaScanlation`。每轮在 `checks` 下生成一个独立子目录，含样张、工程、蒙版、净底、成图、前后验和耗时。失败时会保留暂存目录以供排查。勿把这些含本机路径的报告当作迁移包再分发。

## 离线与授权范围

精简包可以在联网电脑上另配离线引擎。先从[官方 v3.0.4](https://github.com/hgmzhn/manga-translator-ui/releases/tag/v3.0.4) 下载所选版本的全部原始分卷到一个目录，保留原文件名，在解压后的精简包根目录运行下面的命令。它先核对官方逐卷哈希，再生成新的离线目录，不安装软件。将输出目录完整拷到新电脑，再运行其中的 `Setup.cmd`。

```powershell
.\PrepareOffline.ps1 -Volumes 'D:\分卷' -Variant cuda13.0 -Out 'E:\MangaOffline'
```

可选 `cpu`、`cuda12.6`、`cuda13.0` 和实验性的 `rocm7.2.1`，根据硬件和驱动选择。CPU 分卷会自动启用 CPU 模式。精简包的 PrepareOffline 只合并已有内容。要加入配套模型请用第 01 卷的 Start.cmd。

**分卷版**含 LaMa 修图权重。Full 版再加 7 个黑白 MangaJaNai 2× 权重和 1 个彩色 IllustrationJaNai 2× 权重，限非商业用途。Standard 不带这些放大权重。模型来源见 `offline/MODELS.md`。引擎解压时只向新目录补齐文件，不写现有引擎。请勿公开转传本地组装好的整包。

- 精简包供已有兼容引擎的电脑使用。完整包会额外携带校验过的官方引擎发行资源，请先确认显卡和驱动适配。包内目录和版本以 `manifest.json` 为准。建议预留至少 20 GB 空间。
- 技能带 16 个 [SIL OFL 1.1 字体文件](https://openfontlicense.org/open-font-license-official-text/)，版权和许可见 `manga-scanlation\portable-fonts\OFL.txt`。单独从上游取得的引擎及内置字体另有授权条件。请勿将其视作 MIT 或 OFL 资源。
- 更多命令见[换机排查指南](https://github.com/3346480192-cmd/manga-scanlation/blob/main/references/windows-migration.md)，离线副本在安装包的 `manga-scanlation\references\windows-migration.md`。试跑不会验证其他章节的画质、模型翻译能力或 PSD 导出。
