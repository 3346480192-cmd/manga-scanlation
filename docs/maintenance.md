# 开发与发布

[使用手册](guide.md) · [助手命令与回执格式](../references/schema_and_rules.md)

## 从源码验证

在仓库根目录打开 PowerShell。下面的路径是示例，换成自己引擎环境中的解释器。测试用到 Python 3.12、Pillow、NumPy、OpenCV 和 fontTools。守护入口的测试用临时模拟引擎，不会启动真实 GPU 任务。

```powershell
$py = 'D:\manga-translator-ui\.venv\Scripts\python.exe'
& $py -B -X utf8 -m unittest discover -s tests -v
& $py -B -X utf8 -m unittest discover -s migration -v
```

- `scripts/scanlation_helper.py` 管理台本、蒙版预览、工程写入和质检。调用助手用 `-B -X utf8`。
- `scripts/run_local_guarded.py` 是本地引擎入口。调用引擎用 `-B -X utf8 -I`，保持 `translator=none`。
- `scripts/scanlation_runtime.py` 和 `scripts/runtime.ps1` 负责引擎路径。修改解释器布局时同步两处，再运行迁移测试。
- `scripts/migration_check.py` 生成测试图并通过真实引擎执行。请在[独立目录运行](../references/windows-migration.md)，不要复用上一轮样张。

## 构建发行包

构建需要 Git 仓库、干净的受控文件，以及匹配 [font-hashes.json](../migration/font-hashes.json) 的 16 份 OFL 字体。已有安装包可以使用解压后的 `manga-scanlation\portable-fonts` 目录。构建不会从网络下载资源。

```powershell
$fonts = 'D:\MangaKit\manga-scanlation\portable-fonts'
& $py -B -X utf8 migration\build_kit.py --fonts $fonts --out 'D:\Build\MangaScanlation-Windows.zip'
```

输出 ZIP 和 SHA-256 文件不能已存在。构建脚本从 Git 快照提取技能运行文件，将安装脚本转换成 Windows 格式，并附上字体的版权与许可。不要发布 `--trial` 生成的测试包。

若要为本人离线迁移补充资源，可加 `--volumes` 指向官方 CUDA 13.0 v3.0.4 分卷目录，或加 `--models` 指向符合[权重清单](../migration/model-hashes.json)的公开资源目录。该模式会核对每个文件的 SHA-256。请阅读[各模型的许可范围](../migration/MODELS.md)，勿把个人整包当成公开发行包。

## 提交前核对

1. 用原创样张或获准使用的素材复现问题。为修改添加正常案例和反例。
2. 运行上述两套测试。调整渲染或排版时，在相同输入上保留原图、净底、成图和耗时对照。
3. 分开说明自动检查和人工目检结果。确认没有把原图、模型、字体二进制、本机绑定或日志加入 Git。

## 复验分卷

Windows 测试会生成只有数个字节的模拟引擎分卷，单独执行组装脚本，不启动模拟文件。真实样张另见[验证记录](verification.md)。

`migration/split/build_parts.py` 只接受已核准的历史 ZIP。参数依次为原 ZIP、新输出目录、上游 1.0.0 的 LICENSE、彩色 2× 权重和已解压的精简包目录。构建前先从干净 Git 提交用上面的命令生成精简包。构建器会验证历史 ZIP、已知引擎跨度、权重与字体，排除全部引擎数据。发布前必须检查 01、02、03 清单，试跑四种组装，复原历史 ZIP 并核对完整哈希。

更换上游版本或发行标签时，重新审查授权、更新校验值与下载路径，并另建发行版本。不要直接把个人合成物或调试目录上传。
