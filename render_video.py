#!/usr/bin/env python3
"""两遍渲染管线：逐片处理 → Concat → 加音乐"""

import os, sys, json, subprocess, shutil
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
CONFIG_FILE = SCRIPT_DIR / "projects" / "edit_decisions.json"
OUTPUT_DIR = SCRIPT_DIR / "output"
TEMP_DIR = SCRIPT_DIR / "temp"
MUSIC_DIR = SCRIPT_DIR / "music"
FFMPEG = os.path.expanduser("~/Library/Application Support/bilibili/ffmpeg/ffmpeg")
DLUT_PATH = str(SCRIPT_DIR / "dji_dlog_to_rec709.cube")

COLOR_GRADES = {
    "Natural Green": "eq=saturation=1.1:contrast=1.05:brightness=0.02",
    "Lake Natural": "eq=saturation=1.08:contrast=1.03:brightness=0.02",
    "Cinematic Landscape": "eq=saturation=1.05:contrast=1.1:brightness=-0.02,colorbalance=rh=0.03:gh=-0.02:bh=-0.05",
    "Cinematic River": "eq=saturation=1.05:contrast=1.08,colorbalance=rh=0.02:bh=-0.04",
    "Mountain Cinematic": "eq=saturation=1.1:contrast=1.12,colorbalance=gs=0.05",
    "Moody Dark": "eq=saturation=0.95:contrast=1.05:brightness=0.04:gamma=1.0",
    "Bright & Airy": "eq=saturation=1.05:contrast=0.92:brightness=0.04:gamma=1.05",
    "Tropical Island": "eq=saturation=1.2:contrast=1.08,colorbalance=rs=0.04:bs=0.08",
    "Cultural Heritage": "eq=saturation=0.85:contrast=1.0:gamma=1.08,colorbalance=rs=0.1:gs=0.03:bs=-0.05",
    "Classical Chinese Painting": "eq=saturation=0.7:contrast=0.88:gamma=1.12:brightness=0.02",
    "Wetland Natural": "eq=saturation=1.05:contrast=1.0:gamma=1.05",
    "Cinematic Natural": "eq=saturation=1.05:contrast=1.05",
}

def get_color_filter(style_name: str) -> str:
    return COLOR_GRADES.get(style_name, "eq=saturation=1.0:contrast=1.02")

def find_music() -> str | None:
    if not MUSIC_DIR.exists(): return None
    for name in ["piano_bg.wav", "cinematic_bg_loud.wav", "cinematic_bg.wav"]:
        p = MUSIC_DIR / name
        if p.exists(): return str(p)
    for f in MUSIC_DIR.iterdir():
        if f.suffix.lower() in {".mp3", ".wav", ".m4a", ".aac"}: return str(f)
    return None

def render_project(project: dict) -> bool:
    name = project["name"]
    timeline = project["timeline"]
    clips = project["clips"]
    fps = timeline.get("fps", 30)
    color_style = project.get("color_grade", {}).get("style", "")
    color_filter = get_color_filter(color_style)
    has_lut = os.path.exists(DLUT_PATH)

    print(f"\n{'='*60}")
    print(f"🎬 {name}: {len(clips)}片段, {timeline['total_duration']}s, 🎨{color_style}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    output_file = OUTPUT_DIR / f"{name}.mp4"

    # === Pass 1: 逐片段处理 ===
    temp_files = []
    for i, clip in enumerate(clips):
        tf = TEMP_DIR / f"{name}_p{i:03d}.mp4"
        fname = clip.get("filename", "")
        start = clip["seg_start"]
        dur = clip["seg_duration"]

        lut = f",lut3d=file='{DLUT_PATH}'" if (has_lut and fname.upper().startswith("DJI_")) else ""
        tilt = clip.get("tilt_angle", 0) or 0
        inverted = clip.get("inverted", False)
        if inverted and abs(tilt) < 1:
            tilt = 180  # Qwen 检测到倒置但没给角度
        if abs(tilt) > 0.5:
            rot = f",rotate={-tilt}*PI/180:c=black,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2"
        else:
            rot = ""

        # 统一：LUT (4K) → 缩放 (1080p) → 旋转 → 调色
        vf = (f"setpts=PTS-STARTPTS"
              f"{lut}"
              f",scale=1920:1080:force_original_aspect_ratio=decrease,"
              f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1"
              f"{rot}"
              f",{color_filter},fps={fps},format=yuv420p")

        r = subprocess.run([FFMPEG, "-y",
            "-hwaccel", "videotoolbox",  # macOS 硬解 HEVC
            "-ss", str(start),           # 快速 seek 跳过前面
            "-i", clip["file"],
            "-t", str(dur),              # 只读需要的长度
            "-vf", vf, "-an",
            "-c:v", "libx264", "-crf", "18", "-preset", "fast",
            str(tf)],
            capture_output=True, text=True, timeout=600)
        if r.returncode == 0 and tf.exists():
            temp_files.append(str(tf))

    if not temp_files:
        print(f"   ❌ 片段全部失败"); return False
    print(f"   Pass1: {len(temp_files)}/{len(clips)} 片段")

    # === Pass 2: Concat + 音乐（无损拼接，不加滤镜）===
    concat_list = TEMP_DIR / f"{name}_list.txt"
    with open(concat_list, "w") as f:
        for tf in temp_files: f.write(f"file '{tf}'\n")

    cmd2 = [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list)]
    music = find_music()
    if music:
        cmd2.extend(["-i", music, "-map", "0:v", "-map", "1:a", "-af", "volume=2.0",
                     "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest"])
        print(f"   🎵 {os.path.basename(music)}")
    else:
        cmd2.extend(["-map", "0:v", "-an"])

    cmd2.extend(["-c:v", "copy", str(output_file)])
    r2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=60)
    if r2.returncode == 0 and output_file.exists():
        size = output_file.stat().st_size / 1024 / 1024
        print(f"   ✅ {size:.1f}MB")
        shutil.rmtree(TEMP_DIR, ignore_errors=True)
        return True
    else:
        print(f"   ❌ Pass2: {r2.stderr[-200:] if r2.stderr else 'N/A'}"); return False

def main():
    pf = None
    for i, a in enumerate(sys.argv):
        if a == "--project" and i+1 < len(sys.argv): pf = sys.argv[i+1]
    with open(CONFIG_FILE) as f: data = json.load(f)
    projects = data.get("projects", [])
    if pf: projects = [p for p in projects if pf in p["name"]]
    ok = sum(1 for p in projects if render_project(p))
    print(f"\n✅ {ok}/{len(projects)}")

if __name__ == "__main__":
    main()
