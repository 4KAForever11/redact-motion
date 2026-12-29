# Redact Motion v1.2.0 · Windows x64 正式版

下载 RedactMotion-1.2.0-win-x64.zip，完整解压后运行 RedactMotion.exe，保留同目录的 _internal。可用 .sha256 核对文件。程序未签名，扫描模型按需安装。

- 4K 长视频首次远跳时，预览解码器可跳过目标前不参与后续预测的帧。接近目标后恢复正常解码，核对目标时间戳。
- GPU 优先传回目标画面，显示后再缓存邻近帧，减少首次定位等待。
- 拖动时间尺时，停留约 60 毫秒即开始预加载原片，原地松手会复用进行中的定位。

在含 B 帧的 10 分钟 4K H.264 测试片上，首次跳到三个未缓存位置，CPU 原分辨率预览从 1.15–1.22 秒降至 0.54–0.59 秒，GTX 750 的 D3D11VA 从 2.33–2.74 秒降至 0.65–0.68 秒。无 B 帧的演示片提升较小，建议保留自动测速。

两种界面缩放各通过 58 项测试。自动检测可能漏检，分享前请复核遮挡和音轨。

[使用说明](https://github.com/4KAForever11/redact-motion/blob/v1.2.0/README.md) · [实测记录](https://github.com/4KAForever11/redact-motion/blob/v1.2.0/docs/TESTS.md)
