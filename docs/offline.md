# Windows 分卷版 · 在任意一台电脑准备，去目标电脑安装

[回到首页](../README.md) · [使用手册](guide.md) · [去发行页](https://github.com/3346480192-cmd/manga-scanlation/releases/tag/v1.0.1) · [模型许可核验](resources.md)

## 最短操作

1. 下载 **[01 启动卷](https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/MangaScanlation-01-Join.zip)** 和 [SHA256SUMS.txt](https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/SHA256SUMS.txt)。在下载目录运行 `Get-FileHash .\MangaScanlation-01-Join.zip`，对照校验表第一行。核对无误后，将 **01 完整解压** 到短路径，如 `D:\MangaKit`。
2. 双击 **Start.cmd**。先选目标电脑的配置，再选择是否包含放大模型，最后选联网补齐或只用本地文件。联网模式会从本项目及引擎的官方 GitHub Releases 获取缺失的分卷。无需提前安装 Python。
3. 把新生成的 **整个文件夹** 复制到目标电脑。例如选择 CPU 和完整版后，带走的是 `MangaScanlation-Full-cpu`。文件夹名以 `.building-` 加随机字符结尾表示组装尚未完成，请勿使用。
4. 在目标机内双击该目录的 **Setup.cmd**，等待试跑结束。看到安装成功后，查看三栏样张并新开 Codex 会话。[第一次怎么下指令](guide.md#use)

**举例**　如果你的目标电脑只有 Intel 核显，用途为个人非商业汉化，且准备文件的电脑能联网，依次输入 **1 → 1 → 1**。如果你要为另一台 NVIDIA 电脑备包，按那台机器的显卡和驱动选择，不要按下载电脑选。

## 怎么选设备

| 菜单 | 适合谁 | 引擎分卷 |
| --- | --- | --- |
| 1 · CPU | Intel 核显、无独显、显卡不受支持或配置不确定。速度取决于 CPU 和内存 | [CPU · 001](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-cpu-v3.0.4.7z.001) |
| 2 · CUDA 12.6 | 支持该版本的 NVIDIA 显卡，含 GeForce 10 系 | [001](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-cuda12.6-v3.0.4.7z.001) · [002](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-cuda12.6-v3.0.4.7z.002) |
| 3 · CUDA 13.0 | 支持 CUDA 13 的 NVIDIA 显卡。RTX 50 系请用此版并核对驱动 | [001](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-cuda13.0-v3.0.4.7z.001) · [002](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-cuda13.0-v3.0.4.7z.002) |
| 4 · ROCm 7.2.1 实验 | 仅限符合 [AMD Windows 兼容表](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/compatibility/compatibilityrad/windows/windows_compatibility.html) 的设备。没有 AMD 硬件实跑证据，拿不准请选 CPU | [001](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-rocm7.2.1-v3.0.4.7z.001) · [002](https://github.com/hgmzhn/manga-translator-ui/releases/download/v3.0.4/manga-translator-rocm7.2.1-v3.0.4.7z.002) |
| 5 · 历史包 | 需要逐字节还原早期 3.89 GB CUDA 13 ZIP。新安装优先选前四项 | 同 3 |
| 6 · 已有引擎 | 无需重新获取引擎。使用第 01 卷的 `Kit\Setup.cmd`，纯 CPU 引擎在 Kit 中运行 `.\Setup.ps1 -Cpu` | 无 |

硬件选择以[引擎上游说明](https://github.com/hgmzhn/manga-translator-ui#-快速开始)及本机试跑为准。上述部署脚本面向 Windows x64，未验证 Windows ARM、Linux、macOS；在这些系统上请勿运行 Windows 安装脚本。进程架构、驱动和内存不足都可能影响运行。

## 怎么选资源

| 选择 | 需要的项目分卷 | 内容 |
| --- | --- | --- |
| 1 · Full | 01、02、03 | 16 个便携字体、OCR、去字、嵌字、质检、黑白和彩色 2× 放大。放大权重仅限非商业使用 |
| 2 · Standard | 01、02 | 同样的技能与字体，不附第 03 卷的放大权重。适合原尺寸处理或另备授权资源的人 |

Full 的 CPU、CUDA 版用同一套汉化规则和权重。不同设备的耗时和像素可能不同。Standard 遇到低清页可能缺少放大模型，不应直接跳过画质检查。**不选第 03 卷也不代表其他组件均可商用。**

## 手动准备，完全离线组装

若网络不稳定或不希望脚本联网，先从上面的设备表取得一套 [v3.0.4 官方引擎分卷](https://github.com/hgmzhn/manga-translator-ui/releases/tag/v3.0.4)，再按用途下载项目资源。

- [01 · 工具、字体与合并脚本](https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/MangaScanlation-01-Join.zip)
- [02 · LaMa 修图模型](https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/MangaScanlation-02-LaMa.zip)
- [03 · 7 个黑白和 1 个彩色放大模型](https://github.com/3346480192-cmd/manga-scanlation/releases/download/v1.0.1/MangaScanlation-03-MangaJaNai-NC-SA.zip)（仅限非商业，见 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans)）

**只解压 01**。其余文件保留原名，放在 `Start.cmd` 同级或上一级。请勿直接用压缩软件拼接本项目三个 ZIP。它们按功能和授权拆分，组装脚本会核对每份原文件的长度和 SHA-256，并在本机组合。

```text
D:\MangaKit\
  Start.cmd
  Assemble.ps1
  parts.json
  Kit\
  frames\
  ...其他随卷文件
  MangaScanlation-02-LaMa.zip
  MangaScanlation-03-MangaJaNai-NC-SA.zip
  manga-translator-cpu-v3.0.4.7z.001
```

上面是 CPU 完整版的示例。双击 Start.cmd，依次输入 **1 → 1 → 2**。显卡版必须同时具备对应的两卷引擎。不要混用不同设备或不同版本的分卷。

## PowerShell 用法

在解压后的 01 目录运行。默认只读取本地文件。按需求选一行，不必依次执行。

```powershell
# 使用本地文件组装 CPU 完整版
.\Assemble.ps1 -Variant cpu

# 选择联网获取并组装 CUDA 13 完整版
.\Assemble.ps1 -Variant cuda13.0 -Download

# 从另一个目录取分卷，只准备原尺寸工作环境
.\Assemble.ps1 -Variant cuda12.6 -PartsDir 'D:\Volumes' -OutputDir 'E:\Kits' -SkipUpscale

# 还原历史文件，需要 CUDA 13 官方两卷及本项目的 02、03
.\Assemble.ps1 -Variant original
```

## 安装与诊断

- 建议组装和安装各预留至少 25 GB，优先用短路径、本地 NTFS 或 exFAT 盘。安装前准备 Codex、[VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe) 和适配驱动。离线包不会代办账号登录或提供离线对话模型。
- 默认用户级目录为 `%USERPROFILE%\.codex\skills\manga-scanlation`。默认引擎及报告放在 `%LOCALAPPDATA%\MangaScanlation`。空间不足时，在生成的文件夹中运行 `.\Setup.ps1 -DataDir 'D:\MangaData'`。
- 断网可重跑联网模式。若提示部分文件损坏，将该文件另存并重新获取；不要关闭哈希校验。脚本不会自动删除失败现场。若公司网络阻止 GitHub，请在获准的联网电脑备齐后再离线拷贝。
- Full 安装时额外生成黑白和彩色小图，要求两张都能解码并达到 640×880。原尺寸样张还会执行 OCR、写入、去字、渲染、前后质检和三栏图检查。CPU 模式可能需要数分钟。请根据 `checks` 下的 `result.json` 和各阶段日志判断进度。
- 装错驱动或引擎时请重新选择硬件。不覆盖当前技能，可以先在新包运行 `.\Setup.ps1 -CheckOnly`。若已经有其他版本，先备份旧目录，尤其注意目录联接，不要直接删除共享文件。
- 安装完成后不要移动引擎目录。换机请复制组装成功的整个文件夹重装，不要把旧电脑的 `runtime.local.json` 或 Python 虚拟环境直接搬过去。

## 旧包精确还原

菜单 5 只为需要复原旧环境的人保留。输出 `MangaScanlation-Offline-CUDA13-0035318.zip`，大小 **3,885,356,364 字节**，SHA-256 为 `16d2f025c2e5d31902e1fafc3f3ecd76f5ccf905f88073828ce6a13940226466`。这个版本缺少彩色 2× 权重，旧包内模型许可说明也漏列了 SA。请同时保留 01 内的 `MODELS.md`、`CC-BY-NC-SA-4.0.txt` 和 `LICENSE`。

本项目不镜像上游引擎的二进制和附带字体。个人在本机组装使用前请确认自身拥有适用授权。不要把生成的完整环境作为本项目 MIT 资源公开转传。详见[资源核验](resources.md)。
