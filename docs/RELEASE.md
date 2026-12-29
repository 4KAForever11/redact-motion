# Redact Motion v1.1.0 · Windows x64 正式版

下载 RedactMotion-1.1.0-win-x64.zip，完整解压后运行 RedactMotion.exe，保留同目录的 _internal。可用 .sha256 核对文件。程序未签名，扫描模型按需安装。

- 拖动进度条时，独立线程从内存读取带遮挡的预览，不用等待上一次原片定位结束。松手后立即请求目标帧，迟到的缩略图不会覆盖原分辨率画面。
- 来回跳转时优先缓存最近 3 个停留位置。4K 合成片在 3 个远端位置间重复跳转，第二轮原分辨率画面就绪时间从约 812–830 毫秒降至 11–12 毫秒。
- 原片预览支持 D3D11VA、CUDA 和 DXVA2 硬件解码。默认按素材测速，也可选“GPU 优先”或“仅 CPU”。底栏显示解码器。设备异常时自动用 CPU 重试。

本机 4K 演示片缓存覆盖全部帧，五次大幅拖动的快速预览用时 3.3–10.8 毫秒。GTX 750 实测 D3D11VA 可用，自动测速选择了更快的 CPU。首次远跳、长视频和不同设备的表现会有差异。请等到显示“原分辨率”再检查边缘。

两种界面缩放下各通过 54 项测试。自动识别可能漏检，分享视频前请复核遮挡范围及音轨。

[使用说明](https://github.com/4KAForever11/redact-motion/blob/v1.1.0/README.md) · [实测记录](https://github.com/4KAForever11/redact-motion/blob/v1.1.0/docs/TESTS.md)
