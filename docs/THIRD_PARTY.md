# 第三方组件

1.0.0 便携包由 PyInstaller 目录模式生成。Python 及各依赖版本见 requirements.lock。打包时复制可用的上游许可证到 licenses，另附 docs/licenses 中的 GPLv3 和 LGPLv3 文本。

- CPython 3.11 使用 PSF License。源码见 https://github.com/python/cpython 。
- PySide6 Essentials、Shiboken6、Qt 使用动态库。按 LGPLv3 选项构建和使用，可替换、调试和重新链接这些库。源码见 https://download.qt.io/official_releases/QtForPython/ 和 https://download.qt.io/official_releases/qt/ 。
- PyAV 通过 DLL 使用 FFmpeg，配置见 licenses/ffmpeg-build.json。上游见 https://github.com/PyAV-Org/PyAV 和 https://ffmpeg.org/releases/ 。包含 x264、x265 等独立动态库。x264 和 x265 有 GPL 授权选项，代码见 https://code.videolan.org/videolan/x264 和 https://bitbucket.org/multicoreware/x265_git/ 。请保留第三方声明和可替换的动态库。商业分发前需另行评估编解码器、专利及对应源码提供义务。
- NumPy、SciPy 及随附数学库的条款详见各自的 licenses 文件。OpenCV headless 见 opencv-python-headless 下的第三方声明。ONNX Runtime 使用 DirectML 发行包，相关许可和第三方声明见 licenses/onnxruntime-directml。ONNX 用于调整人脸检测模型的输入输出尺寸，附带 ONNX、ml-dtypes、SymPy 和 mpmath 的上游许可。
- 图标来自 lucide-static 1.94.0，ISC 和 MIT，许可见 src/redactor/icons/LICENSE。PyInstaller 使用带引导程序例外的 GPL。
- 本包不内置模型权重。可选的 YuNet、Open Image Models YOLOv9 车牌模型和 RapidOCR 提供的 PP-OCRv4 由用户按需从原始托管方取得。模型使用及再分发需遵守各自上游条款。清单记录下载地址、校验值及输入输出格式。
