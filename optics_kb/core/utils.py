# -*- coding: utf-8 -*-
"""
_common/utils.py — 全工作流共享工具层（M1 单一事实源）。

统一收口：
  * Blender 路径探测（环境变量 -> PATH -> 默认安装目录）、版本号缓存、带 --python-exit-code 1 的无头执行器
  * Blender 安全清场（不调用 read_factory_settings，避免掐断 MCP socket）
  * 颜色换算（srgb_to_linear / hex_to_linear）与统一波长配色表（对齐 style_guide.md §4）
  * 文件哈希（sha256_file / sha256_image_pixels）、矩形交并比（box_iou）与路径解析
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

_BLENDER_VER_CACHE: str | None = None

DEFAULT_BLENDER_PATHS = [
    # Windows
    r"C:\Program Files\Blender Foundation\Blender 5.1\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe",
    # macOS
    "/Applications/Blender.app/Contents/MacOS/Blender",
    # Linux
    "/usr/local/bin/blender",
    "/usr/bin/blender",
    "/snap/bin/blender",
]

# 波长 (nm) -> sRGB Hex（单一事实源，与 style_guide.md §4 严格一致）
WAVELENGTH_PALETTE: list[tuple[int, str]] = [
    (380, "#8A5CF5"),   # UV 伪彩
    (405, "#7A2BFF"),   # 紫
    (445, "#2E6BFF"),   # 蓝
    (488, "#00A8E8"),   # 青蓝
    (532, "#19B34D"),   # 绿
    (589, "#E5A800"),   # 黄
    (633, "#E63B2E"),   # 红
    (780, "#D81E0E"),   # 近红外伪彩
    (800, "#D81E0E"),   # 800 nm Ti:sapphire 伪彩
    (1064, "#B5174F"),  # 1064 nm 伪彩
]


def configure_utf8_stdio() -> None:
    """Safely force UTF-8 encoding with replacement fallback on stdout/stderr.

    Prevents ``UnicodeEncodeError`` on English/Western Windows consoles whose
    default code page is ``cp1252`` when printing bilingual/scientific glyphs
    (Chinese text, ``→``, ``≤``, ``°``, ``Δ``, ``µ``, etc.). Safe under pytest
    capture, non-TTY pipes, and stream wrappers without ``reconfigure()``.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            enc = (getattr(stream, "encoding", None) or "").lower()
            if enc.replace("-", "") != "utf8" or getattr(stream, "errors", None) != "replace":
                reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def find_blender() -> str | None:
    """探测本机 Blender 可执行文件路径；未安装时返回 None（绝不返回不存在的假路径）。"""
    env = os.environ.get("BLENDER_EXE")
    if env:
        env = os.path.expandvars(os.path.expanduser(env))
        if os.path.isfile(env):
            return env
    found = shutil.which("blender")
    if found:
        return found
    for cand in DEFAULT_BLENDER_PATHS:
        if os.path.isfile(cand):
            return cand
    return None


def parse_blender_version(ver_str: str) -> tuple[int, int] | None:
    """从 'Blender 5.1.0 (...)' 提取 (major, minor)。"""
    import re  # noqa: PLC0415
    m = re.search(r"Blender\s+(\d+)\.(\d+)", ver_str or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def get_blender_version(blender_exe: str | None = None) -> str:
    global _BLENDER_VER_CACHE
    if blender_exe is None and _BLENDER_VER_CACHE is not None:
        return _BLENDER_VER_CACHE
    exe = blender_exe or find_blender()
    if not exe:
        if blender_exe is None:
            _BLENDER_VER_CACHE = "not_installed"
        return "not_installed"
    try:
        proc = subprocess.run(
            [exe, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=15,
        )
        lines = (proc.stdout or "").splitlines()
        ver = lines[0].strip() if lines else "unknown"
    except Exception:                 # noqa: BLE001
        ver = "unknown"
    if blender_exe is None:
        _BLENDER_VER_CACHE = ver
    return ver


def require_blender(min_version: tuple[int, int] = (5, 0)) -> str:
    """确认 Blender >= min_version 可用，否则抛出含跨平台安装与 BLENDER_EXE 指引的清晰异常。"""
    exe = find_blender()
    if not exe:
        raise RuntimeError(
            "Blender >= {maj}.{min} is required for 3D scene building/rendering, "
            "but no Blender executable was found on PATH or standard install locations.\n"
            "Fix:\n"
            "  1. Install Blender >= {maj}.{min} from https://www.blender.org/download/\n"
            "  2. Either add `blender` to PATH, or set BLENDER_EXE:\n"
            "     - Windows (PowerShell): $env:BLENDER_EXE = \"C:\\Program Files\\Blender Foundation\\Blender 5.1\\blender.exe\"\n"
            "     - macOS:                export BLENDER_EXE=\"/Applications/Blender.app/Contents/MacOS/Blender\"\n"
            "     - Linux:                export BLENDER_EXE=\"/usr/bin/blender\""
            .format(maj=min_version[0], min=min_version[1])
        )
    ver_str = get_blender_version(exe)
    parsed = parse_blender_version(ver_str)
    if parsed is not None and parsed < min_version:
        raise RuntimeError(
            f"Found {ver_str} at '{exe}', but blender-optics-fig requires "
            f"Blender >= {min_version[0]}.{min_version[1]}.\n"
            "Please upgrade Blender (https://www.blender.org/download/) or point BLENDER_EXE to Blender 5.0+."
        )
    return exe


def run_blender_script(
    script_code: str,
    blend_in: str | None = None,
    min_version: tuple[int, int] = (5, 0),
) -> tuple[int, str]:
    """统一无头执行 Blender Python 脚本，强制 --python-exit-code 1 防止异常静默 exit 0。"""
    exe = require_blender(min_version=min_version)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8", newline="\n") as f:
        f.write(script_code)
        tmp_py = f.name
    try:
        cmd = [exe, "-b"]
        if blend_in:
            cmd.append(blend_in)
        cmd.extend(["--python-exit-code", "1", "-P", tmp_py])
        proc = subprocess.run(
            cmd, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        return proc.returncode, out
    finally:
        if os.path.exists(tmp_py):
            os.remove(tmp_py)


def clear_blender_scene() -> None:
    """在 Blender 进程内安全清场（绝不调用 read_factory_settings）。"""
    import bpy  # noqa: PLC0415
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for block in (bpy.data.meshes, bpy.data.curves, bpy.data.materials,
                  bpy.data.cameras, bpy.data.lights):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


def eval_blender_tris(objs) -> int:
    """在 Blender 进程内统计一组网格对象经修改器求值后的总三角面数。"""
    import bpy  # noqa: PLC0415
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    total = 0
    for ob in objs:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        total += sum(max(0, len(p.vertices) - 2) for p in me.polygons)
        eo.to_mesh_clear()
    return total


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(srgb_to_linear(int(h[i:i + 2], 16) / 255.0) for i in (0, 2, 4))


def wavelength_to_hex(nm: float) -> str:
    """将波长（nm）映射为统一科研配色 sRGB Hex（THz >= 50 µm 默认伪彩橙 #F08C00）。"""
    if nm >= 50000:
        return "#F08C00"
    if nm <= 380:
        return "#8A5CF5"
    best = min(WAVELENGTH_PALETTE, key=lambda kv: abs(kv[0] - nm))
    return best[1]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_image_pixels(path: str) -> str:
    """对解码后的 RGBA 像素字节求 sha256（剥离 PNG 动态文本元数据）。"""
    from PIL import Image  # noqa: PLC0415
    with Image.open(path) as im:
        return hashlib.sha256(im.convert("RGBA").tobytes()).hexdigest()


def box_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def resolve_path(p: str | None, base_dir: str, root_dir: str | None = None) -> str | None:
    if not p:
        return None
    expanded = os.path.expandvars(os.path.expanduser(p))
    if os.path.isabs(expanded):
        return os.path.normpath(expanded)
    cand = os.path.normpath(os.path.join(base_dir, expanded))
    if os.path.exists(cand) or not root_dir:
        return cand
    return os.path.normpath(os.path.join(root_dir, expanded))


def relpath_safe(path: str, start: str) -> str:
    """Return a POSIX-style relative path when on the same drive/mount, else basename."""
    try:
        return os.path.relpath(path, start).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")
