# Auto Video Edit 🎬

AI 全自动视频剪辑工具——专为 DJI 无人机风景素材设计。

**输入**：一堆原始 4K D-Log 素材 → **输出**：剪辑好、调过色、配好乐的 1080p 成品视频。

## 能力

- 🤖 **Qwen VL AI 筛选**：自动识别遮挡、倒置、模糊、过曝/欠曝废片
- 🔄 **倒置挽救**：90°/180° 翻转画面自动旋转校正
- 🎨 **D-Log 色彩还原**：DJI 官方 LUT + 10 种风格预设
- ✂️ **智能选段**：跳过片头尾，取中间稳定段
- 🎵 **自动配乐**：内置钢琴和弦背景音乐
- ⚡ **硬件加速**：macOS VideoToolbox 硬解 HEVC

## 快速开始

```bash
# 1. 安装依赖
pip install openai-whisper  # 可选：语音转写

# 2. 配置 API Key（用于 AI 画面分析）
echo "DASHSCOPE_API_KEY=sk-..." > .env
# 免费获取: https://dashscope.console.aliyun.com/apiKey

# 3. 准备素材
# 将视频按项目分文件夹，放入素材目录
# 示例: /Volumes/video/2025/4.4桐庐/DJI_xxx.MP4

# 4. 编辑 analyze_videos.py 中的 VIDEO_BASE 路径

# 5. 一键出片
./run.sh all          # 分析 + 渲染所有项目
./run.sh render 桐庐   # 只渲染指定项目
```

## 工作流程

```
./run.sh analyze --qwen    → AI 分析，过滤废片，生成 edit_decisions.json
./run.sh render            → 两遍渲染：逐片处理 → concat → 成品 MP4
```

## 生成背景音乐

```bash
# Am-F-C-G 钢琴和弦进行，96 秒
ffmpeg -f lavfi -i "aevalsrc='...':s=48000:d=8" \
  -f concat -i chords.txt -af "volume=8.0" music/piano_bg.wav
```

## 目录结构

```
├── analyze_videos.py     # 分析 + AI 过滤 + 选段
├── render_video.py       # 两遍渲染管线
├── qwen_analyzer.py      # Qwen VL API 封装
├── mp4_parser.py         # 快速 MP4 元数据解析
├── run.sh                # 便捷启动脚本
├── dji_dlog_to_rec709.cube  # DJI 官方 D-Log LUT
├── projects/             # 剪辑决策 JSON
├── music/                # 背景音乐
└── output/               # 渲染成品
```

## 调色风格

| 检测关键词 | 风格 | 适用场景 |
|-----------|------|---------|
| 西湖 | Bright & Airy | 明亮清新 |
| 桐庐/富春江 | Cinematic Landscape | 电影感山水 |
| 黑神话 | Moody Dark (博物馆版) | 室内展览 |
| 南麂岛 | Tropical Island | 海岛风光 |
| 黄公望 | Classical Chinese Painting | 古风雅致 |

## 技术细节

- **两遍渲染**：Pass 1 逐片处理避免 OOM，Pass 2 `-c:v copy` 无损拼接
- **硬件加速**：`-hwaccel videotoolbox` + `-ss` 快速 seek
- **AI 采样**：长视频每 30s 一帧，最多 20 帧，确保不遗漏问题片段
- **旋转校正**：Qwen 检测倾斜角度，ffmpeg `rotate` + `scale` 自动纠正
- **SMB 优化**：`-ss` before `-i` 跳过网络读取无关数据

## License

MIT
