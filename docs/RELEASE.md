# Redact Motion 0.2.0 · Windows x64 预览版

下载 RedactMotion-0.2.0-win-x64.zip，完整解压后运行 RedactMotion.exe，保留同目录的 _internal。可用附带的 .sha256 核对下载文件。程序未进行数字签名。

- 新增三帧局部复核、单帧排除与恢复、字段标签扫描和异步定位。
- 同一镜头中，短暂漏检时最多追加 3 帧遮挡，时间上限 150 毫秒。请复核所有补框及镜头边界。
- 简体中文桌面编辑器。支持矩形、椭圆、四边形、多边形、多轨关键帧、仅修一帧、双向光流和工程恢复。
- 可按需安装人脸、车牌及文字检测模型。无模型也能手动打码。视频保留在本地。
- 支持纯色、合成格纹、普通马赛克和模糊。高隐私模式仅允许前两项。
- 原分辨率 H.264 MP4 输出，可选音轨或静音。编码后重新解码核对。

本机 31 项测试通过，另跑通 4K 60 fps 合成视频 1,168 帧导出及 EXE 后台任务。自动分析可能漏检，使用前请阅读 [使用说明](https://github.com/4KAForever11/redact-motion/blob/v0.2.0/README.md) 和 [实测边界](https://github.com/4KAForever11/redact-motion/blob/v0.2.0/docs/TESTS.md)。
