# CLAUDE.md — Auto Video Edit

AI-powered automatic video editing pipeline for DJI drone landscape footage.

## Architecture

```
素材文件夹
  ↓  mp4_parser.py (0.03s)      → 时长、分辨率等元数据
  ↓  qwen_analyzer.py            → Qwen VL 画面质量分析（遮挡/倒置/模糊/过曝）
  ↓  analyze_videos.py           → 自动过滤废片 + 智能选段 + 风格匹配
  ↓  render_video.py             → 两遍渲染：逐片处理 → concat
  ↓  output/<项目名>.mp4         → 成品（1080p H.264 + 音乐 + D-Log LUT）
```

## Core Files

| File | Purpose |
|------|---------|
| `analyze_videos.py` | Scan projects → AI quality filter → segment selection → edit decisions |
| `render_video.py` | Two-pass render: per-clip processing + concat + music |
| `qwen_analyzer.py` | Qwen VL API wrapper — frame extraction + content analysis |
| `mp4_parser.py` | Lightning-fast MP4 metadata parser (reads file tail only) |
| `run.sh` | Convenience launcher |

## Key Design Decisions

1. **Two-pass rendering**: Pass 1 processes each clip individually (avoiding OOM with complex filter chains on 4K source). Pass 2 concatenates with `-c:v copy`.

2. **Qwen VL for content**: Detects blocked views, inverted footage, motion blur, over/underexposure. High-density frame sampling for long videos (1 frame per 30s).

3. **DJI D-Log LUT**: Official `dji_dlog_to_rec709.cube` from DJI CDN, applied before any color grading.

4. **Inverted salvage**: Clips with 90°/180° inversion are rotated rather than discarded if content is salvageable.

5. **SMB-friendly**: `-hwaccel videotoolbox` + `-ss` before `-i` for fast seeking over network shares.

## Configuration

- `.env`: `DASHSCOPE_API_KEY=sk-...` (Qwen API key from dashscope.console.aliyun.com)
- `projects/edit_decisions.json`: Generated edit decisions (auto-created by `analyze_videos.py`)

## Color Grade Styles

Matched by project folder name keywords. See `render_video.py` `COLOR_GRADES` dict.

## Music

Place `.wav`/`.mp3` files in `music/`. Preferred: `piano_bg.wav`. Generated via ffmpeg chord progressions.
