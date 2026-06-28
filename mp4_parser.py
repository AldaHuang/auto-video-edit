#!/usr/bin/env python3
"""
轻量级 MP4/MOV 解析器 —— 只读文件头部/尾部获取元数据，不读整个文件。

MP4 文件结构:
    ftyp ... mdat (视频数据) ... moov (元数据)

moov 通常在文件尾部（DJI 无人机等）。通过读取尾部 ~2MB 即可获取所有元数据。

支持: MP4, MOV, HEVC/H.264/H.265 编码
"""

import os
import struct
from pathlib import Path


def read_be_int(data: bytes, offset: int, size: int) -> int:
    """读取大端序整数"""
    return int.from_bytes(data[offset:offset + size], "big")


def find_moov_offset(filepath: str) -> int | None:
    """
    在文件尾部查找 moov atom 的偏移量。
    先用暴力搜索，再用 atom 遍历验证。
    """
    file_size = os.path.getsize(filepath)

    # 策略 1: 在尾部 8MB 内搜索 "moov" 魔数
    # DJI 文件可能有很大的 mdat + free 区域，moov 在很后面
    search_size = min(8 * 1024 * 1024, file_size)

    with open(filepath, "rb") as f:
        f.seek(file_size - search_size)
        tail_data = f.read(search_size)

    # 暴力搜索 "moov" 标记
    moov_pos = tail_data.find(b"moov")
    if moov_pos >= 4:
        # 验证前面的 4 字节是大端序 size
        potential_size = read_be_int(tail_data, moov_pos - 4, 4)
        abs_offset = file_size - search_size + moov_pos - 4
        if 8 <= potential_size <= file_size - abs_offset:
            return abs_offset

    # 策略 2: 如果没找到 moov，用 atom 遍历（回退方案）
    idx = 0
    while idx < len(tail_data) - 8:
        size = read_be_int(tail_data, idx, 4)
        tag = tail_data[idx + 4:idx + 8].decode("ascii", errors="ignore")

        if tag == "moov":
            return file_size - search_size + idx

        if size == 0 or size > file_size:
            idx += 4
        else:
            idx += size

    return None


def parse_mvhd(data: bytes) -> dict:
    """解析 mvhd (Movie Header) atom"""
    version = data[0]
    if version == 1:
        # 64-bit 时间戳
        timescale = read_be_int(data, 20, 4)
        duration = read_be_int(data, 24, 8)
        offset = 32
    else:
        timescale = read_be_int(data, 12, 4)
        duration = read_be_int(data, 16, 4)
        offset = 20

    duration_sec = duration / timescale if timescale > 0 else 0

    # 速率
    rate = read_be_int(data, offset, 4)  # fixed point 16.16
    offset += 4

    return {
        "duration_sec": round(duration_sec, 2),
        "timescale": timescale,
        "rate": rate / 0x10000,
    }


def parse_tkhd(data: bytes) -> dict | None:
    """解析 tkhd (Track Header) atom 获取分辨率和轨道信息"""
    version = data[0]
    flags = data[1:4]

    if version == 1:
        track_id = read_be_int(data, 12, 4)
        width_offset = 84
        height_offset = 88
    else:
        track_id = read_be_int(data, 12, 4)
        width_offset = 76
        height_offset = 80

    # 宽高是 fixed point 16.16
    width_fp = read_be_int(data, width_offset, 4)
    height_fp = read_be_int(data, height_offset, 4)

    width = width_fp / 0x10000
    height = height_fp / 0x10000

    return {
        "track_id": track_id,
        "width": round(width),
        "height": round(height),
    }


def parse_stsd(data: bytes) -> dict:
    """解析 stsd (Sample Description) atom 获取编码信息"""
    # stsd 头: version(1) + flags(3) + entry_count(4) = 8 bytes
    entry_count = read_be_int(data, 4, 4)

    if entry_count == 0:
        return {}

    # 第一个 entry
    entry_offset = 8
    if entry_offset + 4 > len(data):
        return {}

    entry_size = read_be_int(data, entry_offset, 4)
    entry_data = data[entry_offset:entry_offset + entry_size]

    if len(entry_data) < 8:
        return {}

    codec_tag = entry_data[4:8].decode("ascii", errors="ignore")

    result = {"codec": codec_tag}

    # 对于 HEVC (hvc1/hev1)，从 hvcC atom 获取更多信息
    # 对于 AVC (avc1)，从 avcC atom 获取
    # 这里保持简单，只返回 codec tag

    return result


def probe_video(filepath: str) -> dict | None:
    """
    快速获取视频元数据（只读文件尾部 ~2MB）。
    比 ffmpeg/ffprobe 快得多，尤其适用于网络共享上的大文件。
    """
    if not os.path.exists(filepath):
        return None

    file_size = os.path.getsize(filepath)
    filename = os.path.basename(filepath)

    # 查找 moov atom
    moov_offset = find_moov_offset(filepath)
    if moov_offset is None:
        # 尝试在文件头部查找（faststart 文件）
        moov_offset = _find_moov_at_start(filepath)

    if moov_offset is None:
        return None

    # 读取 moov atom
    with open(filepath, "rb") as f:
        f.seek(moov_offset)
        moov_header = f.read(8)
        moov_size = read_be_int(moov_header, 0, 4)
        if moov_size == 0 or moov_size > file_size:
            moov_size = min(file_size - moov_offset, 2 * 1024 * 1024)
        f.seek(moov_offset)
        moov_data = f.read(moov_size)

    if len(moov_data) < 8:
        return None

    # 解析 moov 的子 atom
    info = {
        "file": filepath,
        "filename": filename,
        "size_mb": round(file_size / (1024 * 1024), 1),
    }

    offset = 8  # 跳过 moov header
    while offset < len(moov_data) - 8:
        atom_size = read_be_int(moov_data, offset, 4)
        atom_type = moov_data[offset + 4:offset + 8].decode(
            "ascii", errors="ignore"
        )

        if atom_size < 8:
            break

        atom_data = moov_data[offset + 8:offset + atom_size]

        if atom_type == "mvhd":
            mvhd_info = parse_mvhd(atom_data)
            info.update(mvhd_info)

        elif atom_type == "trak":
            # 解析轨道
            sub_offset = 0
            sub_data = atom_data
            while sub_offset < len(sub_data) - 8:
                sub_size = read_be_int(sub_data, sub_offset, 4)
                sub_type = sub_data[sub_offset + 4:sub_offset + 8].decode(
                    "ascii", errors="ignore"
                )
                if sub_size < 8:
                    break

                sub_atom_data = sub_data[
                    sub_offset + 8:sub_offset + sub_size
                ]

                if sub_type == "tkhd":
                    tkhd_info = parse_tkhd(sub_atom_data)
                    if tkhd_info:
                        # 视频轨道的宽高通常 > 100 (音频轨为 0)
                        if tkhd_info.get("width", 0) > 100:
                            info["width"] = tkhd_info["width"]
                            info["height"] = tkhd_info["height"]

                elif sub_type == "mdia":
                    # 在 mdia 中查找 minf -> stbl -> stsd 获取编码
                    codec = _find_codec_in_mdia(sub_atom_data)
                    if codec:
                        info["codec"] = codec

                sub_offset += sub_size

        offset += atom_size

    return info


def _find_moov_at_start(filepath: str) -> int | None:
    """在文件头部查找 moov atom（faststart 文件）"""
    try:
        with open(filepath, "rb") as f:
            header = f.read(64 * 1024)  # 读前 64KB

        idx = 0
        while idx < len(header) - 8:
            size = read_be_int(header, idx, 4)
            tag = header[idx + 4:idx + 8].decode("ascii", errors="ignore")
            if tag == "moov":
                return idx
            if size == 0 or size > 1024 * 1024:
                break
            idx += size
    except Exception:
        pass

    return None


def _find_codec_in_mdia(data: bytes) -> str | None:
    """在 mdia atom 中递归查找 stsd 获取编码"""
    offset = 0
    while offset < len(data) - 12:
        size = read_be_int(data, offset, 4)
        tag = data[offset + 4:offset + 8].decode("ascii", errors="ignore")
        if size < 8:
            break

        sub_data = data[offset + 8:offset + size]

        if tag == "minf":
            # 深入 minf -> stbl -> stsd
            return _find_codec_in_minf(sub_data)

        offset += size

    return None


def _find_codec_in_minf(data: bytes) -> str | None:
    """在 minf atom 中查找 stbl -> stsd -> codec"""
    offset = 0
    while offset < len(data) - 12:
        size = read_be_int(data, offset, 4)
        tag = data[offset + 4:offset + 8].decode("ascii", errors="ignore")
        if size < 8:
            break

        sub_data = data[offset + 8:offset + size]

        if tag == "stbl":
            return _find_codec_in_stbl(sub_data)

        offset += size

    return None


def _find_codec_in_stbl(data: bytes) -> str | None:
    """在 stbl atom 中查找 stsd -> 第一个 entry 的编码"""
    offset = 0
    while offset < len(data) - 12:
        size = read_be_int(data, offset, 4)
        tag = data[offset + 4:offset + 8].decode("ascii", errors="ignore")
        if size < 8:
            break

        sub_data = data[offset + 8:offset + size]

        if tag == "stsd":
            # stsd: version + flags + entry_count + entries
            if len(sub_data) > 16:
                entry_data = sub_data[8:]
                codec_tag = entry_data[4:8].decode("ascii", errors="ignore")
                return codec_tag

        offset += size

    return None


# ============================================================
# 测试
# ============================================================

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python3 mp4_parser.py <video_file>")
        sys.exit(1)

    filepath = sys.argv[1]
    print(f"分析: {filepath}\n")

    import time
    t0 = time.time()
    info = probe_video(filepath)
    elapsed = time.time() - t0

    if info:
        print(f"✅ 耗时: {elapsed:.3f}s")
        for k, v in info.items():
            print(f"   {k}: {v}")
    else:
        print(f"❌ 无法解析 (耗时: {elapsed:.3f}s)")
