# Redact Motion v1.0.0 · Windows x64 正式版

下载 RedactMotion-1.0.0-win-x64.zip，完整解压后运行 RedactMotion.exe，保留同目录的 _internal。可用 .sha256 核对文件。程序未签名。扫描模型需按需安装。

- 完整扫描支持 DirectML，可调用 GPU 进行人脸、车牌检测和文字检测识别。
- 导出支持 H.264 硬件编码，可尝试 NVIDIA NVENC、Intel QSV、AMD AMF 和 Windows Media Foundation。遮挡绘制和成片校验仍在 CPU 完成。
- 右下角可选“自动测速”“GPU 优先”或“仅 CPU”。自动模式分别测试预览、追踪、扫描和编码。设备不可用时自动回退。任务栏显示扫描或编码所用的后端。
- 保留左右键逐帧查看、内存快速预览、双向追踪与三帧复核。

本机两种缩放下各通过 45 项测试。GTX 750 实测车牌推理受益于 GPU，4K 合成片导出使用 CPU 更快。性能随素材、驱动和设备变化。自动识别可能漏检，分享视频前请检查遮挡边界与音轨。

[使用说明](https://github.com/4KAForever11/redact-motion/blob/v1.0.0/README.md) · [实测记录](https://github.com/4KAForever11/redact-motion/blob/v1.0.0/docs/TESTS.md)
