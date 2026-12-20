# Redact Motion 0.3.0 · Windows x64 预览版

下载 RedactMotion-0.3.0-win-x64.zip，完整解压后运行 RedactMotion.exe。保留同目录的 _internal，可用 .sha256 核对文件。程序未签名。

- 左右方向键逐帧查看，点击时间尺直接定位，拖动时合并过期请求。数字输入框保留光标操作。
- 新增内存快速预览，停下后恢复目标帧原图。长视频拖动时可能显示临近帧，精细复核请等待“原分辨率”。导出仍使用原片。
- 新增自动测速、GPU 优先和仅 CPU。支持 OpenCL 遮挡预览合成及双向光流，设备不可用时回退。视频解码、模型扫描和导出仍使用 CPU。
- 更新目标工具、轨迹属性、时间尺和播放控制。

本机 4K 60 fps 合成片跳转，旧版原图约 694 至 723 毫秒，新版首张快速预览约 14 至 25 毫秒，最后一次原图恢复约 0.8 秒。性能随素材及设备变化。

自动追踪可能失效，发布视频前请检查漏检、遮挡边界和音轨。详见[使用说明](https://github.com/4KAForever11/redact-motion/blob/v0.3.0/README.md)和[实测边界](https://github.com/4KAForever11/redact-motion/blob/v0.3.0/docs/TESTS.md)。
