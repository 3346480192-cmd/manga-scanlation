漫画汉化 Skill  |  Windows 10/11 x64 分卷版  |  v1.0.1

【从这里开始】
1. 只解压 MangaScanlation-01-Join.zip，放在短路径，例如 D:\MangaKit。
2. 双击 Start.cmd，按最终使用电脑的配置选择。先选硬件，再选是否带放大模型，最后选联网或本地。
   1 CPU 通用版，核显、无独显、配置不确定时选这个。功能相同，处理速度因电脑而异。
   2 CUDA 12.6，适配的 NVIDIA 显卡。GeForce 10 系选此项。
   3 CUDA 13.0，适配的 NVIDIA 显卡。RTX 50 系选此项。
   4 AMD ROCm 7.2.1 实验版，仅限官方支持的 Windows 11 硬件，不确定请选 CPU。
   5 历史包，仅供精确还原旧版 3.89 GB CUDA 13 ZIP，缺彩页放大模型。新用户请选择 1 至 4。
   6 已有引擎时可选择 CPU 或 GPU，然后选择试跑或安装。不下载引擎和模型。
3. 完整版含 16 个随包字体、LaMa、7 个黑白及 1 个彩色 2× 放大权重。
   放大模型由 the-database 提供，按 CC BY-NC-SA 4.0 授权，仅限非商业使用。
   有商用需求请选不带放大模型的版本，并另行核实其他第三方组件和素材授权。
4. 本步骤只生成文件夹。把 MangaScanlation-Full-设备 或 MangaScanlation-Standard-设备
   整个复制到目标机，运行里面的 Setup.cmd。不要在没有目标显卡的下载机上试装 GPU 版。
   目标机需要 Codex、VC++ x64 运行库和相应驱动。预留至少 25 GB 磁盘，建议用短路径。
5. 安装会核验文件，实际调用本地引擎试跑，已有同名技能不会被覆盖。不要在安装时浏览临时文件夹。
   安装后检查 tri\inpaint-001.png，三栏依次是「こんにちは」、已擦除净底、「你好呀」。
   新开 Codex 会话，输入「用 $manga-scanlation 试译 D:\漫画\第01话 的前两页，保留原图」。

【手动下载或离线组装】
其余分卷全部保留原文件名，不要解压。放在 Start.cmd 同一目录，或上一级目录。
本项目 v1.0.1 的两个附件
MangaScanlation-02-LaMa.zip
MangaScanlation-03-MangaJaNai-NC-SA.zip（不带放大模型时可省略）
https://github.com/3346480192-cmd/manga-scanlation/releases/tag/v1.0.1
引擎上游 v3.0.4 只选一个版本，CPU 只需 .001，其他版本需要同组 .001 和 .002。
https://github.com/hgmzhn/manga-translator-ui/releases/tag/v3.0.4
CPU 文件名为 manga-translator-cpu-v3.0.4.7z.001
显卡版文件名中 cpu 换成 cuda12.6、cuda13.0 或 rocm7.2.1。

【排错】
断网后再运行可续传。若文件校验失败，将损坏的文件另存，重新下载对应分卷。
不安装已有同名技能时可在成品目录执行 .\Setup.ps1 -CheckOnly 试跑。引擎与安装报告默认在
%LOCALAPPDATA%\MangaScanlation。没有对应硬件时请重新组装 CPU 版。
历史包输出 3,885,356,364 字节，SHA-256 为
16d2f025c2e5d31902e1fafc3f3ecd76f5ccf905f88073828ce6a13940226466
请将 LICENSE、MODELS.md 和 CC-BY-NC-SA-4.0.txt 与历史包一起保留，历史包内的许可链接指向不同分支。
引擎及附带字体由原作者提供，先确认适用授权，不要将合成后的整包再次公开上传。
食用手册 https://github.com/3346480192-cmd/manga-scanlation/blob/main/docs/guide.md
