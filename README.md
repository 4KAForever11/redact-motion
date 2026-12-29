# Redact Motion

Windows x64 简体中文视频打码工具。适合在本机框选人脸、车牌、文字或其他区域，调整轨迹后另存 H.264 MP4。当前为 [1.2.0 正式版](https://github.com/4KAForever11/redact-motion/releases/tag/v1.2.0)。

## 打码效果演示

[![Redact Motion 视频打码效果循环预览](docs/redacted-preview.webp)](https://github.com/4KAForever11/redact-motion/releases/download/v0.3.0/redacted.mp4)

[下载完整演示视频](https://github.com/4KAForever11/redact-motion/releases/download/v0.3.0/redacted.mp4)（MP4，4K，60 fps，约 19.5 秒，133 MiB）

## 开始使用

从 [GitHub Releases](https://github.com/4KAForever11/redact-motion/releases) 下载 win-x64.zip。完整解压，保留同目录的 _internal，再运行 RedactMotion.exe。便携版无需安装 Python 或单独安装 FFmpeg。未进行代码签名。

1. 打开或拖入视频。索引会按展示顺序完整解码。支持逐行、偶数尺寸、方形像素的 8 位 SDR 4:2:0 视频。横屏、直角旋转、变帧率均按原展示时刻处理。
2. 选择目标和形状，拖动画框。多边形逐点单击，双击闭合。拖动内部移动，拖动控制点改变形状。Shift 拖动可另画重叠框。滚轮缩放，右键拖动平移。眼睛按钮按住对照原片。
3. 设置入点和出点，两者都包含当前帧。后续帧拖动控制点会建立关键帧。仅修一帧时先勾选“仅修当前帧”。前追和反追使用光流，对低纹理或大位移需要补框。隐藏辅助线不影响导出，取消启用会停止打码。
4. 选择车牌、人脸或文字后可完整扫描。缺少模型时先确认下载，再次点击扫描。文字支持全部、关键词、大陆手机、邮箱以及指定字段。字段模式会把标签和可能的右侧、下方内容一起列为候选。扫描结果追加为可编辑轨迹。点击复核，逐个检查标记、前后帧、边界和漏检，必要时补画。同镜头内漏检时，软件会短暂扩大遮挡，最多补 3 帧且不超过 150 毫秒。复核窗口并排显示相邻三帧，按住对照可检查原片。选择“此帧无需遮挡”会仅排除当前轨迹的这一帧，之后可用“恢复本帧原轨迹”撤销排除。任何自动检测均可能漏检。
5. 保存工程为 .redact.json，重新打开时会检查原片指纹。工程含路径和坐标，请妥善保管。编辑暂停约 1.2 秒后，程序会将恢复副本写入 %LOCALAPPDATA%\RedactMotion\recovery。异常退出后再次打开程序可恢复。选择音轨或静音，导出 MP4。AAC 复制，其他音轨转 AAC 双声道。默认移除字幕、章节、封面和原标签。导出会重新解码检查，完成后请独立播放复查，特别留意音频中的隐私。

高隐私导出只允许纯色与合成格纹，待复核项会阻止导出。普通马赛克和模糊可能保留可辨认信息。预览播放不输出声音。

| 快捷键 | 操作 |
| --- | --- |
| 空格、左右键 | 播放暂停、逐帧 |
| I / O / K | 入点、出点、关键帧 |
| Ctrl+O / Ctrl+S | 打开、保存工程 |
| Ctrl+Z / Ctrl+Y | 撤销、重做 |
| F8 | 复核 |
| Esc | 取消当前绘制 |

## 预览与加速

- 点击时间尺直接定位，按住拖动可连续查看。左右方向键每次移动一帧，播放时按键会暂停。编辑数字时方向键仍用于移动光标。
- 拖动时由独立线程读取快速预览，连续移动时合并请求。滑块停留约 60 毫秒就提前解码原片，松手时复用正在进行的定位。定位时优先保留最近 3 个停留位置和相邻的原片帧，方便来回对照。该缓存独立于快速预览，最多保留 32 帧或 96 MiB 的图像数据。超出缓存范围时仍需重新解码。
- 带 B 帧的 H.264、HEVC 视频首次远跳时，预览解码器可跳过目标之前的非参考帧。接近目标时恢复正常解码并检查时间戳。GPU 优先传回目标帧，显示后再补充相邻帧缓存。加速幅度取决于编码方式、关键帧间隔和硬件。此优化只用于预览。
- 索引时生成内存预览，长边最多 768 像素，图像缓存上限 128 MiB，关闭素材后释放。快速预览可能有压缩和缩放误差。长视频缓存会变稀，拖动或等待定位时可能显示临近帧及其实际帧号。停下后自动恢复目标帧原图。复核边缘时请等到显示“原分辨率”。
- 播放跟随素材时间戳，负载较高时会跳过部分显示帧。逐帧检查用左右键。导出始终使用原片。
- 右下角默认“自动测速”。原片解码、预览合成、光流、完整扫描和导出分别选择设备。短片可以手动选择“GPU 优先”或“仅 CPU”。底栏显示原片预览解码器，悬停可查看合成设备。进度栏会显示实际使用的扫描或编码方式。
- 原片精确定位和需要解码的播放支持 D3D11VA、CUDA、DXVA2 硬件解码。跳过的帧留在显卡上，只取回目标帧及少量相邻帧。硬解不可用、出错或帧信息与索引不符时，使用 CPU 重试。自动模式使用最多 20 帧测速，部分显卡可能比 CPU 慢。拖动时的快速预览直接读取内存缩略图，由 CPU 合成遮挡。
- “GPU 优先”使用 OpenCL 进行预览合成和双向光流，使用 DirectML 加速人脸、车牌和文字扫描。模型不支持的部分算子仍可由 CPU 处理。GPU 初始化或推理失败时，扫描会用 CPU 重试当前帧。
- 导出时依次尝试 NVIDIA NVENC、Intel QSV、AMD AMF 和 Windows Media Foundation 硬件编码。自动模式用最多 24 帧比较可用硬件和 CPU 的编码耗时。硬件不可用时使用 libx264。编码或校验失败后可能从头重试，取消任务会停止重试。索引、扫描和导出时的源视频解码、导出遮挡绘制和成片校验仍在 CPU 上完成。
- 速度取决于显卡、驱动和素材。不同后端可能产生略有差异的检测框或画质，发布前请逐段复核。

## 离线模型

启动、编辑与导出在本机进行。只有确认安装模型后才联网获取该类权重，软件不上传视频。也可将已安装的模型文件夹复制到离线电脑的 %LOCALAPPDATA%\RedactMotion\models。支持通过环境变量 REDACT_MODELS 指定其他目录。face.onnx、plate.onnx、det.onnx 和 rec.onnx 对应人脸、车牌、文字检测及识别，逐项核对 SHA-256。出处见 [模型清单](src/redactor/models/manifest.json)。删除便携目录即可卸载，模型文件可单独删除。

## 开发与验证

在 Windows x64、Python 3.11 环境中执行以下 PowerShell 命令。请使用独立虚拟环境，避免同时安装 onnxruntime 与 onnxruntime-directml。

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock
.venv\Scripts\python.exe run.py
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe tests/fixtures/plate_reference.py
.venv\Scripts\python.exe scripts/fixture.py
.venv\Scripts\python.exe scripts/build.py
.venv\Scripts\python.exe scripts/smoke.py
```

完整 4K 回归将合成素材和成片写入 build/fixture。打包产物位于 dist。详见 [实测与限制](docs/TESTS.md) 和 [第三方说明](docs/THIRD_PARTY.md)。
