# 离线资源来源与再分发范围

[使用手册](guide.md) · [分卷操作](offline.md) · [公开权重的 SHA-256](../migration/model-hashes.json) · [权重许可与署名](../migration/MODELS.md)

本项目按文件核对授权。项目代码与文档使用 [MIT](../LICENSE)，这项许可不覆盖所有下载内容。表中的“未镜像”表示未在本项目的发行附件中复制该文件，不表示原作者禁止所有使用。请以对应上游的许可为准。

## 哪些文件随项目提供

| 资源 | 核对依据 | 本项目的处理 |
| --- | --- | --- |
| 技能、脚本、测试与原创样张 | 本项目 MIT | 第 01 卷。源码也在仓库中 |
| 16 个便携字体文件 | 逐份检查字体声明和[文件哈希](../migration/font-hashes.json)。适用 [SIL OFL 1.1](https://openfontlicense.org/open-font-license-official-text/) | 第 01 卷。保留原字体、版权信息与许可，不单独销售 |
| `lama_large_512px.ckpt` | [dreMaz/AnimeMangaInpainting 原文件](https://huggingface.co/dreMaz/AnimeMangaInpainting/blob/ff1a30bac3d13d942ebac7532ccecfba784207a3/lama_large_512px.ckpt)，MIT，SHA-256 与上游一致 | 第 02 卷。附作者、来源、MIT 许可。和引擎内的 `lamalarge.onnx` 是不同文件 |
| 7 个黑白 MangaJaNai 2× 权重 | [作者发行的原始 ZIP](https://github.com/the-database/MangaJaNai/releases/download/1.0.0/MangaJaNai_V1_ModelsOnly.zip)，1200、1300、1400、1500、1600、1920、2048 七档均与上游解压后的字节一致 | 第 03 卷。非商业分享，保留署名和许可 |
| 彩页 `2x_IllustrationJaNai_V1_ESRGAN_120k.pth` | [同一发行版的彩色模型压缩包](https://github.com/the-database/MangaJaNai/releases/download/1.0.0/IllustrationJaNai_V1_ModelsOnly.zip)。实际解压并核对文件 SHA-256 | 第 03 卷。同上，独立于黑白模型 |

**关于第 03 卷**　作者 the-database 在 [1.0.0 标签中的 LICENSE](https://github.com/the-database/MangaJaNai/blob/1.0.0/LICENSE) 标明 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans)。这允许在遵循许可条件下非商业分享。保留署名、许可链接及声明，注明变更。如果分享改编成果，遵循相同方式共享条款。第 03 卷内权重未作修改。旧版离线包内的说明引用了上游主分支，漏列 SA，复原历史包时请同时保存第 01 卷里的更正说明。

不希望使用这套放大权重时，选 Standard。该选项不取第 03 卷，也不等于取得其他资源的商用授权。低清页如需放大，请另行选择和验证符合用途的替代方案。原尺寸 OCR、去字、嵌字与质检仍可使用。

## 为什么还需要引擎上游的文件

[官方 Windows 发行版 v3.0.4](https://github.com/hgmzhn/manga-translator-ui/releases/tag/v3.0.4) 是独立分发物。下表以历史 CUDA 13 包中实际文件为准。每个引擎变体按各自在上游公布的文件大小和 SHA-256 核对，不能拿某个仓库的代码许可推定所有字体、权重和二进制依赖也采用相同条款。

| 引擎内部资源 | 证据与边界 | 决定 |
| --- | --- | --- |
| `ocr_ar_48px.ckpt` | 与 [zyddnys 的 48px 模型](https://huggingface.co/zyddnys/manga-image-translator/blob/main/ocr_ar_48px.ckpt) 同一 SHA-256，模型库标为 GPL-3.0。若另发需满足该许可的适用义务 | 随上游获取，未镜像 |
| `detect-20241225.ckpt` 和 `ocr-ctc.ckpt` | [上游发布页](https://github.com/zyddnys/manga-image-translator/releases/tag/beta-0.3) 可查来源。未核实这两个权重各自完整的独立重发授权 | 未镜像 |
| `lamalarge.onnx` | 与第 02 卷的 MIT 模型不属于同一文件，未能确认这个 ONNX 转换件的授权链 | 未镜像 |
| 中、韩文 PP-OCRv5 ONNX | [官方中文模型](https://huggingface.co/PaddlePaddle/PP-OCRv5_server_rec_onnx/blob/main/inference.onnx)和[韩文模型](https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx/blob/main/inference.onnx)标注 Apache-2.0。引擎内两份 ONNX 的哈希分别与上述版本不一致，不能只凭同名确认是相同转换件 | 未镜像 |
| 识别字典、附带的语言模型、ONNX Runtime 示例、Python 和显卡运行组件 | 仅在引擎原分卷内使用，未对所有依赖逐一取得独立再发布依据 | 未镜像 |
| 引擎内置的 Microsoft YaHei、MS Gothic、Arial Unicode MS 等字体 | 在压缩包中核对了实际字体名称和版权信息。没有取得允许本项目另行捆绑这些字体的证明。参见[微软字体再分发说明](https://learn.microsoft.com/en-us/typography/fonts/font-faq) | 未镜像，和第 01 卷中的 OFL 字体分开处理 |

**核对记录**　[原包内资源摘要](assets-audit.json)只包含逻辑路径、大小和 SHA-256，不含模型或字体内容。历史 ZIP 中有一段连续数据，与引擎官网两卷按顺序拼接的内容完全相同。分卷工具排除了这一整段。用户从原项目获取引擎后才能在自己电脑上合并。请先确认自己有权使用相应资源，不要将合成后的整包当成本项目的 MIT 发行物再次公开分发。
