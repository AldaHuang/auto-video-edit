#!/usr/bin/env python3
"""
Qwen VL 智能视频分析器 — 用通义千问视觉模型分析画面内容质量。

检测能力：
  - 画面遮挡（手/衣物/物体遮挡镜头）
  - 对地/对天（误拍）
  - 过曝/欠曝
  - 构图质量
  - 运动模糊
  - 人物状态（不自然/路人闯入）
  - 综合废片判定

用法:
    python3 qwen_analyzer.py <video_file>
    python3 qwen_analyzer.py --batch <dir>

需要: DASHSCOPE_API_KEY 在 .env 文件中
"""

import subprocess
import sys
import os
import json
import base64
import re
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
FFMPEG = os.path.expanduser(
    "~/Library/Application Support/bilibili/ffmpeg/ffmpeg"
)

# 加载 .env
env_file = SCRIPT_DIR / ".env"
if env_file.exists():
    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")
API_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
MODEL = "qwen3-vl-flash"  # 快又便宜


def extract_frames(video_path: str, output_dir: str,
                   num_frames: int = 5) -> list[str]:
    """从视频均匀提取关键帧"""
    # 快速获取时长
    try:
        from mp4_parser import probe_video
        info = probe_video(video_path)
        duration = info.get("duration_sec", 0) if info else 0
    except Exception:
        duration = 0

    if duration <= 0:
        return []

    os.makedirs(output_dir, exist_ok=True)
    frames = []

    # 每 30 秒至少 1 帧，最少 5 帧，最多 20 帧
    interval = max(2, min(duration / 5, 30))
    positions = list(range(int(interval), int(duration), int(interval)))[:20]
    if len(positions) < 5:
        positions = [duration * p for p in [0.15, 0.3, 0.45, 0.6, 0.75, 0.9]][:max(5, num_frames)]
    for i, pos in enumerate(positions):
        pos = min(pos, duration - 0.5)
        out_file = os.path.join(
            output_dir,
            f"{Path(video_path).stem}_f{i}_{int(pos)}s.jpg"
        )
        cmd = [
            FFMPEG, "-y", "-ss", str(pos),
            "-i", video_path, "-vframes", "1",
            "-vf", "scale=1024:-1",
            out_file
        ]
        subprocess.run(cmd, capture_output=True, timeout=15)
        if os.path.exists(out_file) and os.path.getsize(out_file) > 1000:
            frames.append(out_file)

    return frames


def analyze_frames(frames: list[str], prompt: str = None) -> dict:
    """用 Qwen VL 分析画面"""
    if not API_KEY:
        return {"error": "DASHSCOPE_API_KEY 未设置"}
    if not frames:
        return {"error": "没有可分析的帧"}

    if prompt is None:
        prompt = (
            "你是专业视频质量审核员。分析这张视频截图，用 JSON 格式回答：\n"
            "{\n"
            '  "blocked": true/false,        // 画面是否被遮挡\n'
            '  "blocked_desc": "描述",        // 被什么遮挡\n'
            '  "pointing_ground": true/false, // 是否对地拍摄\n'
            '  "overexposed": true/false,\n'
            '  "underexposed": true/false,\n'
            '  "motion_blur": true/false,\n'
            '  "inverted": true/false,        // 画面是否倒置/翻转180度（硬废片）\n'
            '  "tilted": true/false,          // 画面是否明显倾斜（非水平）\n'
            '  "tilt_angle": 0,               // 倾斜角度（顺时针为正，0=水平，倒置=180）\n'
            '  "salvageable": true/false,     // 是否可通过旋转+裁切挽救（倒置→false）\n'
            '  "composition_ok": true/false,\n'
            '  "scene_type": "类型",          // 山/水/城市/森林/室内/人物/其他\n'
            '  "is_waste": true/false,        // 综合判定：是否废片\n'
            '  "confidence": 0.0-1.0,\n'
            '  "reason": "简短原因"\n'
            "}\n"
            "如果 salvageable=true，is_waste 应该为 false。"
            "只输出 JSON，不要其他内容。"
        )

    # 构建图片内容
    contents = [{"type": "text", "text": prompt}]
    for f in frames:
        with open(f, "rb") as fp:
            b64 = base64.b64encode(fp.read()).decode()
        contents.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"}
        })

    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": contents}],
        "temperature": 0.1,
    }

    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read())
    except Exception as e:
        return {"error": str(e)}

    if "choices" not in data:
        return {"error": f"API 返回异常: {json.dumps(data)[:300]}"}

    content = data["choices"][0]["message"]["content"]

    # 尝试解析 JSON
    try:
        # 提取 JSON 块
        json_match = re.search(r"\{[\s\S]*\}", content)
        if json_match:
            result = json.loads(json_match.group())
        else:
            result = {"raw_response": content}
    except json.JSONDecodeError:
        result = {"raw_response": content}

    result["_model"] = data.get("model", MODEL)
    result["_usage"] = data.get("usage", {})

    return result


def analyze_video(video_path: str) -> dict:
    """完整分析一个视频"""
    print(f"  🧠 Qwen 分析: {Path(video_path).name}")

    # 提取帧
    temp_dir = SCRIPT_DIR / "analysis" / "qwen_frames"
    frames = extract_frames(str(video_path), str(temp_dir))

    if not frames:
        return {"error": "无法提取帧", "is_waste": False}

    # AI 分析
    result = analyze_frames(frames)

    # 清理临时帧
    for f in frames:
        try:
            os.remove(f)
        except Exception:
            pass

    return result


def batch_analyze(directory: str) -> list[dict]:
    """批量分析目录下所有视频"""
    video_exts = {".mp4", ".mov", ".avi", ".m4v", ".mkv", ".MP4", ".MOV"}
    results = []

    files = sorted([f for f in Path(directory).iterdir()
                    if f.suffix in video_exts and f.is_file()])

    for f in files:
        result = analyze_video(str(f))
        result["_file"] = str(f)
        results.append(result)

        if result.get("is_waste"):
            print(f"    ❌ 废片: {result.get('reason', 'N/A')}")
        elif "error" not in result:
            print(f"    ✅ 可用: {result.get('scene_type', 'N/A')}")

    return results


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python3 qwen_analyzer.py <video_file>")
        sys.exit(1)

    if sys.argv[1] == "--batch" and len(sys.argv) > 2:
        results = batch_analyze(sys.argv[2])
        out_file = Path(sys.argv[2]) / "_qwen_report.json"
        with open(out_file, "w") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"\n报告: {out_file}")
        waste = sum(1 for r in results if r.get("is_waste"))
        print(f"废片: {waste}/{len(results)}")
    else:
        result = analyze_video(sys.argv[1])
        print(json.dumps(result, ensure_ascii=False, indent=2))
