#!/bin/bash
# ============================================================
# 自动视频剪辑工具 — 便捷启动脚本
# ============================================================
#
# 用法:
#   ./run.sh analyze              # 步骤1: 分析所有视频，生成剪辑决策
#   ./run.sh analyze 4.4桐庐      # 步骤1: 只分析指定项目
#   ./run.sh download-music       # 步骤2: 下载免费背景音乐
#   ./run.sh generate             # 步骤3: 在 Resolve 中生成项目（需先启动 Resolve）
#   ./run.sh generate 4.4桐庐     # 步骤3: 只生成指定项目
#   ./run.sh all                  # 一键: 分析 + 下载音乐（生成项目需要手动在 Resolve 中执行）
#
# ============================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# --- ffmpeg 路径 ---
export FFMPEG="$HOME/Library/Application Support/bilibili/ffmpeg/ffmpeg"

# --- DaVinci Resolve 环境变量 ---
export RESOLVE_SCRIPT_API="/Applications/DaVinci Resolve.app/Contents/Resources/Developer/Scripting"
export RESOLVE_SCRIPT_LIB="/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
export PYTHONPATH="$PYTHONPATH:$RESOLVE_SCRIPT_API/Modules/"

# --- 颜色输出 ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

banner() {
    echo ""
    echo -e "${BLUE}╔══════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║     🎬 自动视频剪辑工具                  ║${NC}"
    echo -e "${BLUE}╚══════════════════════════════════════════╝${NC}"
    echo ""
}

check_ffmpeg() {
    if [ ! -f "$FFMPEG" ]; then
        echo -e "${RED}❌ 找不到 ffmpeg: $FFMPEG${NC}"
        echo "   请确认 bilibili 客户端已安装"
        exit 1
    fi
}

check_resolve() {
    if [ ! -d "/Applications/DaVinci Resolve.app" ]; then
        echo -e "${RED}❌ 找不到 DaVinci Resolve${NC}"
        exit 1
    fi
}

case "${1:-help}" in
    analyze)
        check_ffmpeg
        shift
        banner
        echo -e "${GREEN}📊 步骤 1/3: 分析视频并生成剪辑决策${NC}"
        echo ""
        if [ -n "$1" ]; then
            python3 analyze_videos.py --project "$1"
        else
            python3 analyze_videos.py
        fi
        echo ""
        echo -e "${GREEN}✅ 分析完成！配置文件: projects/edit_decisions.json${NC}"
        echo ""
        echo "下一步:"
        echo "  1. 查看配置: cat projects/edit_decisions.json | python3 -m json.tool | less"
        echo "  2. 下载音乐: ./run.sh download-music"
        echo "  3. 生成项目: ./run.sh generate"
        ;;

    download-music)
        banner
        echo -e "${GREEN}🎵 步骤 2/3: 下载免费背景音乐${NC}"
        echo ""
        python3 download_music.py
        echo ""
        echo -e "${GREEN}✅ 音乐准备完成！${NC}"
        ;;

    render)
        check_ffmpeg
        shift
        banner
        echo -e "${GREEN}🎬 直接渲染视频（ffmpeg）${NC}"
        echo ""
        if [ -n "$1" ]; then
            python3 render_video.py --project "$1"
        else
            python3 render_video.py
        fi
        echo ""
        echo -e "${GREEN}✅ 渲染完成！输出目录: output/${NC}"
        ;;

    generate)
        check_resolve
        shift
        banner
        echo -e "${GREEN}🎬 步骤 3/3: 生成 DaVinci Resolve 工程${NC}"
        echo ""
        echo -e "${YELLOW}⚠️  请确保 DaVinci Resolve 正在运行并且已打开数据库！${NC}"
        echo ""
        if ! pgrep -x "Resolve" > /dev/null; then
            echo -e "${YELLOW}DaVinci Resolve 未运行。正在启动...${NC}"
            open -a "DaVinci Resolve"
            echo "等待 Resolve 启动 (60 秒，首次需要设置数据库)..."
            sleep 60
        fi
        if [ -n "$1" ]; then
            python3 generate_resolve_projects.py --project "$1"
        else
            python3 generate_resolve_projects.py
        fi
        echo ""
        echo -e "${GREEN}✅ 项目生成完成！请在 Resolve 中查看${NC}"
        ;;

    all)
        check_ffmpeg
        banner
        echo -e "${GREEN}🚀 一键运行: 分析 + 渲染所有项目${NC}"
        echo ""

        # 步骤 1: 分析
        echo -e "${BLUE}━━━ 步骤 1/3: 分析视频 ━━━${NC}"
        python3 analyze_videos.py
        echo ""

        # 步骤 2: 音乐
        echo -e "${BLUE}━━━ 步骤 2/3: 生成背景音乐 ━━━${NC}"
        if [ ! -f "music/ambient-nature.wav" ]; then
            python3 generate_ambient.py 180
        else
            echo "✅ 已有背景音乐"
        fi
        echo ""

        # 步骤 3: 渲染
        echo -e "${BLUE}━━━ 步骤 3/3: 渲染视频 ━━━${NC}"
        python3 render_video.py
        echo ""

        echo -e "${GREEN}✅ 全部完成！视频在 output/ 目录${NC}"
        ;;

    config)
        # 查看配置
        if [ -f "projects/edit_decisions.json" ]; then
            python3 -c "
import json
with open('projects/edit_decisions.json') as f:
    data = json.load(f)
print(f'生成时间: {data[\"generated_at\"]}')
print(f'项目总数: {data[\"total_projects\"]}')
print()
for p in data['projects']:
    t = p['timeline']
    print(f'  {p[\"name\"]}')
    print(f'    片段: {t[\"total_clips\"]} | 时长: {t[\"total_duration\"]}s | 风格: {p[\"color_grade\"][\"style\"]}')
"
        else
            echo -e "${RED}配置文件不存在，请先运行: ./run.sh analyze${NC}"
        fi
        ;;

    help|--help|-h)
        banner
        echo "用法: ./run.sh <命令> [参数]"
        echo ""
        echo "命令:"
        echo "  analyze [项目名]       分析视频并生成剪辑决策"
        echo "  render [项目名]         直接用 ffmpeg 渲染成品视频 ⭐推荐"
        echo "  download-music          下载免费背景音乐"
        echo "  generate [项目名]       生成 DaVinci Resolve 工程 (需 Resolve 运行)"
        echo "  all                     分析 + 渲染 所有项目 (一键出片)"
        echo "  config                  查看当前剪辑配置"
        echo "  help                    显示此帮助"
        echo ""
        echo "快速开始:"
        echo "  ./run.sh all                         # 一键出片"
        echo "  ./run.sh analyze && ./run.sh render   # 分步执行"
        echo "  ./run.sh render 4.4桐庐               # 只渲染桐庐"
        echo ""
        echo "项目列表:"
        echo "  2025: 9.27 黑神话 / 11.09西溪湿地"
        echo "  2026: 2.25阳陂湖 / 3.29富春江 / 4.4桐庐 / 4.6黄公望隐居地"
        echo "        4.26东吴文化公园 / 5.1莫干山下渚湖 / 5.4富春江"
        echo "        5.17西湖 / 5.22温州南麂岛"
        ;;

    *)
        echo "未知命令: $1"
        echo "运行 ./run.sh help 查看帮助"
        exit 1
        ;;
esac
