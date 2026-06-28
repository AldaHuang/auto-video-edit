#!/usr/bin/env python3
"""
视频分析脚本 —— 扫描所有项目文件夹，分析视频元数据，生成剪辑决策 JSON。

用法:
    python3 analyze_videos.py                          # 分析所有项目
    python3 analyze_videos.py --project "4.4桐庐"      # 只分析指定项目
    python3 analyze_videos.py --dry-run                 # 仅扫描不生成配置
"""

import os
import re
import json
import sys
import subprocess
from pathlib import Path
from datetime import datetime

# ============================================================
# 配置
# ============================================================

VIDEO_BASE = "/Volumes/huangzihan_存储空间2/视频"
OUTPUT_DIR = Path(__file__).parent / "projects"
CONFIG_FILE = OUTPUT_DIR / "edit_decisions.json"

# 导入快速 MP4 解析器（无需 ffmpeg，只读文件尾部 ~8MB）
sys.path.insert(0, str(Path(__file__).parent))
from mp4_parser import probe_video

# ffmpeg 仅作为回退
FFMPEG = os.path.expanduser(
    "~/Library/Application Support/bilibili/ffmpeg/ffmpeg"
)

# 剪辑参数
CLIP_DURATION_MIN = 3.0       # 每段最短秒数
CLIP_DURATION_MAX = 12.0      # 每段最长秒数
CLIP_DURATION_TARGET = 7.0    # 目标每段秒数
TRIM_START_SKIP = 1.5         # 片头跳过（无人机起飞不稳）
TRIM_END_SKIP = 1.5           # 片尾跳过（降落/停止）
TRANSITION_DURATION = 1.0     # 转场时长（秒）
TARGET_TOTAL_DURATION = 75.0  # 目标成品总时长（秒）

# 根据场景关键词自动判定调色风格
STYLE_RULES = {
    "西湖": {
        "style": "Bright & Airy",
        "prompt": (
            "Lift shadows, add soft pastel tones, slightly warm,"
            " reduce contrast for dreamy quality. Clean, fresh, natural."
        ),
    },
    "西溪": {
        "style": "Natural Green",
        "prompt": (
            "Enhance natural greens, soft contrast, slightly desaturated"
            " for a calm wetland feel. Natural light, peaceful mood."
        ),
    },
    "桐庐": {
        "style": "Cinematic Landscape",
        "prompt": (
            "Rich cinematic grade with deep greens and warm earth tones."
            " Slight teal in shadows, golden warmth in highlights."
            " Film-like dynamic range."
        ),
    },
    "富春江": {
        "style": "Cinematic River",
        "prompt": (
            "Cinematic look with teal water tones and warm golden light."
            " Film-like contrast, rich shadows, natural skin tones."
        ),
    },
    "莫干山": {
        "style": "Mountain Cinematic",
        "prompt": (
            "Rich forest greens, deep shadows, natural contrast."
            " Slightly cool in the shadows, warm sunlight through trees."
            " Epic landscape feel."
        ),
    },
    "下渚湖": {
        "style": "Wetland Natural",
        "prompt": (
            "Natural greens and blues, soft light, lifted shadows."
            " Clean wetland aesthetic, vibrant but not saturated."
        ),
    },
    "阳陂湖": {
        "style": "Lake Natural",
        "prompt": (
            "Bright natural look, enhanced blues for water and sky."
            " Warm sunlight, clean reflections, peaceful mood."
        ),
    },
    "东吴": {
        "style": "Cultural Heritage",
        "prompt": (
            "Warm vintage-tinged grade, rich reds and golds."
            " Slightly faded film look, cultural atmosphere."
        ),
    },
    "黑神话": {
        "style": "Moody Dark",
        "prompt": (
            "Dark, dramatic, high contrast. Deep crushed blacks,"
            " desaturated with selective color pops. Cold blue-green tint."
            " Epic game-inspired cinematic look."
        ),
    },
    "南麂岛": {
        "style": "Tropical Island",
        "prompt": (
            "Vivid turquoise ocean blues, bright warm sand tones."
            " HDR-enhanced, vibrant but natural. Tropical paradise feel."
        ),
    },
    "黄公望": {
        "style": "Classical Chinese Painting",
        "prompt": (
            "Muted, elegant tones inspired by traditional Chinese landscape"
            " painting. Soft greens, misty greys, subtle warm earth."
            " Literati aesthetic, calm and refined."
        ),
    },
}

DEFAULT_STYLE = {
    "style": "Cinematic Natural",
    "prompt": (
        "Natural cinematic look with balanced contrast."
        " Slightly warm highlights, clean shadows."
        " Vibrant but realistic colors."
    ),
}


# ============================================================
# 工具函数
# ============================================================

def analyze_video_file(filepath: str) -> dict | None:
    """
    快速获取视频元数据。
    优先使用轻量级 MP4 解析器（~0.05s），
    失败时回退到 ffmpeg。
    """
    filename = os.path.basename(filepath)
    size_mb = round(os.path.getsize(filepath) / (1024 * 1024), 1)

    # 尝试快速解析
    try:
        info = probe_video(filepath)
    except Exception:
        info = None

    if info and info.get("duration_sec", 0) > 0:
        # 规范化字段名
        result = {
            "file": filepath,
            "filename": filename,
            "size_mb": size_mb,
            "duration": info.get("duration_sec", 0),
            "width": info.get("width", 0),
            "height": info.get("height", 0),
            "fps": info.get("fps", 30),  # MP4 解析器暂不提取 fps，用默认值
            "codec": info.get("codec", "h265"),
        }
        return result

    # 回退到 ffmpeg（慢但可靠）
    print(f"  [回退] 使用 ffmpeg 分析: {filename}")
    return _analyze_with_ffmpeg(filepath, filename, size_mb)


def _analyze_with_ffmpeg(filepath: str, filename: str, size_mb: float) -> dict | None:
    """使用 ffmpeg 获取视频元数据（回退方案）"""
    cmd = [FFMPEG, "-i", filepath, "-f", "null", "-"]
    try:
        file_size = os.path.getsize(filepath)
        timeout = max(60, file_size // (10 * 1024 * 1024))
        timeout = min(timeout, 120)
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
        stderr = result.stderr

        info = {
            "file": filepath,
            "filename": filename,
            "size_mb": size_mb,
        }

        dur_match = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", stderr)
        if dur_match:
            h, m, s, ms = map(int, dur_match.groups())
            info["duration"] = h * 3600 + m * 60 + s + ms / 100.0
        else:
            info["duration"] = 0.0

        video_match = re.search(
            r"Stream #\d+:\d+.*Video:.*?, (\d+)x(\d+).*?, ([\d.]+) fps",
            stderr
        )
        if video_match:
            w, h, fps = video_match.groups()
            info["width"] = int(w)
            info["height"] = int(h)
            info["fps"] = float(fps)
        else:
            res_match = re.search(r"(\d{3,4})x(\d{3,4})", stderr)
            if res_match:
                info["width"] = int(res_match.group(1))
                info["height"] = int(res_match.group(2))
            fps_match = re.search(r"([\d.]+) fps", stderr)
            if fps_match:
                info["fps"] = float(fps_match.group(1))

        codec_match = re.search(r"Video: (\w+)", stderr)
        if codec_match:
            info["codec"] = codec_match.group(1)

        return info

    except Exception as e:
        print(f"  [警告] ffmpeg 分析失败 {filename}: {e}")
        return None


def detect_style(folder_name: str) -> dict:
    """根据文件夹名自动判定调色风格"""
    for keyword, style_info in STYLE_RULES.items():
        if keyword in folder_name:
            return style_info
    return DEFAULT_STYLE


def decide_segments(clips: list[dict]) -> list[dict]:
    """
    根据视频元数据决定每段的选取策略。

    策略：
    - 短视频 (< CLIP_DURATION_MIN + trim): 用全部
    - 中等视频: 取中间的目标时长
    - 长视频: 取中间偏后的部分（风景航拍一般中间最稳）
    - 如果项目总素材太多，按文件大小优先选最好的片段
    """
    segments = []

    for clip in clips:
        dur = clip.get("duration", 0)
        if dur <= 0:
            continue

        usable_start = TRIM_START_SKIP
        usable_end = dur - TRIM_END_SKIP
        usable_dur = usable_end - usable_start

        if usable_dur <= CLIP_DURATION_MIN:
            # 太短，用全部（不跳过首尾）
            seg_start = 0
            seg_dur = dur
        elif usable_dur <= CLIP_DURATION_TARGET:
            # 中等长度，跳过首尾，用剩余
            seg_start = usable_start
            seg_dur = usable_dur
        else:
            # 长的，取中间段落
            seg_start = usable_start + (usable_dur - CLIP_DURATION_TARGET) / 2
            seg_dur = CLIP_DURATION_TARGET

        # 确保不超出范围
        seg_start = max(0, seg_start)
        seg_dur = min(seg_dur, dur - seg_start)
        seg_dur = max(CLIP_DURATION_MIN, seg_dur)
        seg_dur = min(seg_dur, CLIP_DURATION_MAX)

        # 从 Qwen 分析中传递额外字段
        qwen = clip.get("qwen", {})
        segments.append({
            "file": clip["file"],
            "filename": clip["filename"],
            "tilt_angle": qwen.get("tilt_angle", clip.get("tilt_angle", 0)),
            "inverted": qwen.get("inverted", clip.get("inverted", False)),
            "salvageable": qwen.get("salvageable", False),
            "size_mb": clip.get("size_mb", 0),
            "duration": dur,
            "width": clip.get("width", 1920),
            "height": clip.get("height", 1080),
            "fps": clip.get("fps", 30),
            "codec": clip.get("codec", "h264"),
            "seg_start": round(seg_start, 2),
            "seg_duration": round(seg_dur, 2),
        })

    return segments


def optimize_segments(segments: list[dict], target_total: float) -> list[dict]:
    """
    如果总时长超标，按优先级裁剪：
    1. 优先保留文件大（画质好）的片段
    2. 缩短每段到最小长度
    3. 如果还不够，减少片段数量
    """
    total = sum(s["seg_duration"] for s in segments)

    if total <= target_total:
        return segments

    # 按文件大小降序排列（大文件 = 可能更好的素材）
    sorted_segs = sorted(segments, key=lambda s: s["size_mb"], reverse=True)

    # 从最小的开始缩减
    for seg in reversed(sorted_segs):
        if total <= target_total:
            break
        reduction = min(
            seg["seg_duration"] - CLIP_DURATION_MIN,
            total - target_total
        )
        if reduction > 0:
            seg["seg_duration"] -= reduction
            seg["seg_duration"] = round(seg["seg_duration"], 2)
            total -= reduction

    # 如果还是超过，移除片段（保留足够多的过渡时间）
    result = []
    current_total = 0
    for seg in sorted_segs:
        needed = target_total - current_total
        if needed <= 0:
            break
        if seg["seg_duration"] >= CLIP_DURATION_MIN:
            effective_dur = seg["seg_duration"] + TRANSITION_DURATION
            if current_total + effective_dur > target_total + 5:
                # 截断最后一段
                seg["seg_duration"] = max(
                    CLIP_DURATION_MIN,
                    target_total - current_total - TRANSITION_DURATION
                )
            result.append(seg)
            current_total += seg["seg_duration"] + TRANSITION_DURATION

    # 恢复原始顺序
    file_order = {s["file"]: i for i, s in enumerate(segments)}
    result.sort(key=lambda s: file_order.get(s["file"], 999))

    return result


def analyze_project(folder_path: str) -> dict | None:
    """分析单个项目文件夹"""
    folder_name = os.path.basename(folder_path)

    # 跳过非项目文件夹
    if folder_name in ("CacheClip", ".gallery", "test", "音频", "音乐"):
        return None

    print(f"\n{'='*60}")
    print(f"📁 项目: {folder_name}")
    print(f"   路径: {folder_path}")

    # 查找视频文件
    video_exts = {".mp4", ".mov", ".avi", ".m4v", ".mkv", ".MP4", ".MOV"}
    video_files = []
    for f in sorted(os.listdir(folder_path)):
        full = os.path.join(folder_path, f)
        if os.path.isfile(full):
            ext = os.path.splitext(f)[1]
            if ext in video_exts:
                video_files.append(full)

    if not video_files:
        print(f"   [跳过] 未找到视频文件")
        return None

    print(f"   找到 {len(video_files)} 个视频文件")

    # 分析每个视频
    clips = []
    skip_quality = "--skip-quality" in sys.argv
    use_qwen = "--qwen" in sys.argv
    rejected_count = 0
    qwen_rejected = 0

    print(f"   找到 {len(video_files)} 个视频文件")

    for vf in video_files:
        info = analyze_video_file(vf)
        if info:
            clips.append(info)
            print(f"   📹 {info['filename']}: "
                  f"{info.get('duration', '?')}s, "
                  f"{info.get('width', '?')}x{info.get('height', '?')}, "
                  f"{info['size_mb']}MB")

    if not clips:
        print(f"   [跳过] 无法分析任何视频")
        return None

    # 质量分析（方案1: ffmpeg 量化指标）
    if not skip_quality and len(clips) > 0:
        print(f"\n   🔍 质量分析中...")
        from quality_analyzer import analyze_quality

        quality_results = []
        for clip in clips:
            q = analyze_quality(clip["file"])
            clip["quality"] = q
            quality_results.append(q)

            verdict_icon = {"excellent": "✅", "good": "👍",
                           "poor": "⚠️", "reject": "❌"}.get(q["verdict"], "")
            if q["verdict"] in ("reject", "poor") and q.get("issues"):
                issues_str = "; ".join(q["issues"][:2])
                print(f"      {verdict_icon} {clip['filename']}: "
                      f"{q['score']:.0f}分/{q['verdict']} — {issues_str}")

        # 过滤废片
        good_clips = [c for c in clips
                      if c.get("quality", {}).get("verdict") != "reject"]
        rejected_count = len(clips) - len(good_clips)
        if rejected_count > 0:
            print(f"   🗑️  自动过滤 {rejected_count} 个废片:")
            for c in clips:
                if c.get("quality", {}).get("verdict") == "reject":
                    print(f"      ❌ {c['filename']} "
                          f"(得分: {c['quality']['score']:.0f})")
            clips = good_clips

        if not clips:
            print(f"   [跳过] 所有视频质量不合格")
            return None

    # Qwen AI 内容分析（--qwen 启用）
    if use_qwen and clips:
        print(f"\n   🧠 AI 内容分析中 (通义千问)...")
        from qwen_analyzer import analyze_video as qwen_analyze

        for clip in clips:
            try:
                qr = qwen_analyze(clip["file"])
                clip["qwen"] = qr
                # 传递倾斜角度给渲染器
                if qr.get("tilt_angle"):
                    clip["tilt_angle"] = qr["tilt_angle"]
                if qr.get("inverted"):
                    clip["inverted"] = True
                    if not qr.get("tilt_angle"):
                        clip["tilt_angle"] = 180
                # 倒置 + 不可挽救 → 废片；倒置 + 可挽救 → 保留（渲染时旋转180°）
                if qr.get("inverted") and not qr.get("salvageable"):
                    qr["is_waste"] = True
                # salvageable 的片段不标记为废片
                if qr.get("salvageable") and qr.get("is_waste"):
                    qr["is_waste"] = False
                if qr.get("is_waste"):
                    qwen_rejected += 1
                    print(f"      ❌ {clip['filename']}: {qr.get('reason', '废片')}")
            except Exception as e:
                print(f"      ⚠️  {clip['filename']}: AI分析失败 - {e}")

        # 过滤 AI 判定的废片
        if qwen_rejected > 0:
            good_clips = [c for c in clips
                          if not c.get("qwen", {}).get("is_waste")]
            print(f"   🗑️  AI过滤 {qwen_rejected} 个废片")
            if good_clips:
                clips = good_clips
            else:
                print(f"   [跳过] AI判定所有视频不合格")
                return None

    # 决策选段
    segments = decide_segments(clips)
    segments = optimize_segments(segments, TARGET_TOTAL_DURATION)

    # 检测风格
    style = detect_style(folder_name)

    # 计算总时长
    total_dur = sum(s["seg_duration"] for s in segments)
    transitions = max(0, len(segments) - 1) * TRANSITION_DURATION
    final_dur = total_dur + transitions

    # 判定分辨率（取多数）
    widths = [s["width"] for s in segments if s.get("width")]
    heights = [s["height"] for s in segments if s.get("height")]
    proj_w = max(set(widths), key=widths.count) if widths else 3840
    proj_h = max(set(heights), key=heights.count) if heights else 2160

    # 限制最大 4K
    if proj_w > 3840:
        proj_w = 3840
        proj_h = 2160

    # 帧率
    fps_list = [s["fps"] for s in segments if s.get("fps")]
    proj_fps = max(set(fps_list), key=fps_list.count) if fps_list else 29.97

    project_config = {
        "name": folder_name,
        "source_path": folder_path,
        "created_at": datetime.now().isoformat(),
        "timeline": {
            "width": proj_w,
            "height": proj_h,
            "fps": round(proj_fps, 2),
            "total_clips": len(segments),
            "total_duration": round(final_dur, 1),
            "transition_duration": TRANSITION_DURATION,
        },
        "color_grade": style,
        "clips": segments,
    }

    quality_note = ""
    if rejected_count > 0:
        quality_note = f" (过滤 {rejected_count} 废片)"
    print(f"   ✂️  选取 {len(segments)} 个片段{quality_note}, "
          f"成品约 {final_dur:.0f} 秒")
    print(f"   🎨 调色风格: {style['style']}")

    return project_config


def main():
    dry_run = "--dry-run" in sys.argv
    project_filter = None

    for i, arg in enumerate(sys.argv):
        if arg == "--project" and i + 1 < len(sys.argv):
            project_filter = sys.argv[i + 1]

    # 扫描所有项目文件夹
    all_projects = []

    for year_dir in ["2025", "2026"]:
        year_path = os.path.join(VIDEO_BASE, year_dir)
        if not os.path.isdir(year_path):
            continue

        for folder_name in sorted(os.listdir(year_path)):
            folder_path = os.path.join(year_path, folder_name)
            if not os.path.isdir(folder_path):
                continue

            if project_filter and project_filter not in folder_name:
                continue

            if dry_run:
                # 只数文件
                video_exts = {".mp4", ".mov", ".avi", ".m4v", ".mkv"}
                count = sum(
                    1 for f in os.listdir(folder_path)
                    if os.path.splitext(f)[1].lower() in video_exts
                )
                print(f"[{count} videos] {folder_name}")
                continue

            config = analyze_project(folder_path)
            if config:
                all_projects.append(config)

    if dry_run:
        return

    # 保存配置
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at": datetime.now().isoformat(),
            "video_base": VIDEO_BASE,
            "total_projects": len(all_projects),
            "projects": all_projects,
        }, f, ensure_ascii=False, indent=2)

    print(f"\n{'='*60}")
    print(f"✅ 分析完成!")
    print(f"   共 {len(all_projects)} 个项目")
    print(f"   配置文件: {CONFIG_FILE}")

    # 摘要
    print(f"\n📋 项目摘要:")
    for p in all_projects:
        print(f"   {p['name']}: {p['timeline']['total_clips']} 片段, "
              f"{p['timeline']['total_duration']:.0f}s, "
              f"🎨 {p['color_grade']['style']}")


if __name__ == "__main__":
    main()
