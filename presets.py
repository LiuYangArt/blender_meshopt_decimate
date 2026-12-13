# -*- coding: utf-8 -*-
"""Production-tested presets for ArchViz / GameAsset decimation."""

from typing import Dict, Any

PRESETS: Dict[str, Dict[str, Any]] = {
    "STANDARD_SOFT": {
        "label": "常规 / 软包",
        "description": "沙发、靠垫、扶手椅等常规高面资产：轻度焊接 + 锁定开放边界 + 轻度三角规整",
        "strip_thin_shell": False,
        "thin_shell_max_thickness": 0.006,
        "weld_ratio": 1e-4,
        "lock_border": True,
        "prune": False,
        "regularize": "LIGHT",
        "planar_first": False,
        "planar_angle_deg": 1.0,
        "uv_weight": 2.0,
        "normal_weight": 0.5,
        "target_error": 0.25,
    },
    "THIN_CLOTH": {
        "label": "双面薄布",
        "description": "窗帘、床单、毛毯等双层布料（保留双面）：关闭焊接防正反面焊穿产生非流形边",
        "strip_thin_shell": False,
        "thin_shell_max_thickness": 0.006,
        "weld_ratio": 0.0,
        "lock_border": True,
        "prune": False,
        "regularize": "NONE",
        "planar_first": False,
        "planar_angle_deg": 1.0,
        "uv_weight": 2.0,
        "normal_weight": 0.5,
        "target_error": 0.25,
    },
    "THIN_CLOTH_SINGLE": {
        "label": "薄布转单面 (去背面)",
        "description": "1~5mm Solidify 超薄窗帘/床单：自动剥离背面与封边再减面，根治背面穿帮（配 UE 双面材质）",
        "strip_thin_shell": True,
        "thin_shell_max_thickness": 0.006,
        "weld_ratio": 0.0,
        "lock_border": True,
        "prune": False,
        "regularize": "NONE",
        "planar_first": False,
        "planar_angle_deg": 1.0,
        "uv_weight": 2.0,
        "normal_weight": 0.5,
        "target_error": 0.25,
    },
    "MULTIPART_FOLIAGE": {
        "label": "多碎件 / 植物花盆",
        "description": "含大量独立碎件+大闭合件的模型（如盆栽植物）：开启 Prune 清理碎件，避免大件被压扁",
        "strip_thin_shell": False,
        "thin_shell_max_thickness": 0.006,
        "weld_ratio": 1e-4,
        "lock_border": False,
        "prune": True,
        "regularize": "LIGHT",
        "planar_first": False,
        "planar_angle_deg": 1.0,
        "uv_weight": 2.0,
        "normal_weight": 0.5,
        "target_error": 0.25,
    },
    "HARDSURFACE": {
        "label": "硬表面",
        "description": "家具框架、灯具、建筑构件：先按 1° 平面溶解共面冗余边，再用高法线权重减面",
        "strip_thin_shell": False,
        "thin_shell_max_thickness": 0.006,
        "weld_ratio": 1e-4,
        "lock_border": True,
        "prune": False,
        "regularize": "LIGHT",
        "planar_first": True,
        "planar_angle_deg": 1.0,
        "uv_weight": 1.5,
        "normal_weight": 1.0,
        "target_error": 0.15,
    },
}

PRESET_ENUM_ITEMS = [
    ("STANDARD_SOFT", PRESETS["STANDARD_SOFT"]["label"], PRESETS["STANDARD_SOFT"]["description"]),
    ("THIN_CLOTH", PRESETS["THIN_CLOTH"]["label"], PRESETS["THIN_CLOTH"]["description"]),
    ("THIN_CLOTH_SINGLE", PRESETS["THIN_CLOTH_SINGLE"]["label"], PRESETS["THIN_CLOTH_SINGLE"]["description"]),
    ("MULTIPART_FOLIAGE", PRESETS["MULTIPART_FOLIAGE"]["label"], PRESETS["MULTIPART_FOLIAGE"]["description"]),
    ("HARDSURFACE", PRESETS["HARDSURFACE"]["label"], PRESETS["HARDSURFACE"]["description"]),
    ("CUSTOM", "自定义", "手动调整各项高级参数"),
]


def get_preset_params(name: str) -> Dict[str, Any]:
    if name not in PRESETS:
        raise KeyError(f"Unknown preset: {name!r}. Valid: {list(PRESETS.keys())}")
    return dict(PRESETS[name])
