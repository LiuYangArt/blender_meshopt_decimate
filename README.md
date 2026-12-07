# MeshOpt Decimate (Blender Extension)

基于 [zeux/meshoptimizer](https://github.com/zeux/meshoptimizer) v1.3 的属性感知减面插件，面向 Unreal Engine Nanite 资产管线与高面 ArchViz 模型减面。零第三方 pip 依赖，同时支持 Blender 视口交互与无 UI 批处理脚本调用。

## 安装方式

1. 从 [Releases](https://github.com/LiuYangArt/blender_meshopt_decimate/releases) 下载最新的 `meshopt_decimate-1.0.0.zip`（Windows x64）。
2. 直接将 `.zip` 拖入 Blender 4.2+ / 5.2+ 视口，或在 **Edit → Preferences → Get Extensions → Install from Disk** 安装启用。

## 功能特点

- **UV / 法线感知减面**：调用 `meshopt_simplifyWithAttributes`（可选 v1.3 `meshopt_simplifyWithUpdate`），自动按 UV 跨度归一化权重，保留多套 UV、顶点色与自定义法线。
- **多材质槽自动保边**：材质交界顶点自动加锁防开缝。
- **Vertex Group 局部保护**：支持 `LOCK`（硬锁定）与 `PRIORITY`（高优先保留）两种模式。
- **4 套实战预设**：
  - `常规 / 软包`（`STANDARD_SOFT`）：沙发、靠垫、扶手椅。
  - `双面薄布`（`THIN_CLOTH`）：窗帘、床单、毛毯（`weld=0`，防止薄布正反面焊穿导致 UV 穿插）。
  - `多碎件 / 植物花盆`（`MULTIPART_FOLIAGE`）：开启 `Prune`，避免闭合大件被压扁。
  - `硬表面`（`HARDSURFACE`）：先 `1°` 平面溶解，再用高法线权重减面。
- **MaxPart 预警**：减面后自动检测最大连通件保留比，及时提醒异常塌陷。

## GUI 入口

1. 3D 视图右侧 N 面板 → **MeshOpt** 标签页。
2. Object 模式下选中 Mesh 物体 → 右键菜单 → **MeshOpt Decimate**。

## 批处理 / 后台脚本调用方式

### 方式 1：无 UI 直接导入 `core.py`（推荐，`--factory-startup` 下也可用）

```python
import sys
sys.path.insert(0, r"<path/to/blender_meshopt_decimate>")
from core import MeshoptConfig, decimate_object

cfg = MeshoptConfig.from_preset("THIN_CLOTH", target_mode="TRIS", target_tris=35000)
res = decimate_object(obj, cfg)
print(res.tris_before, "->", res.tris_after, f"MaxPart={res.biggest_part_ratio:.2%}")
```

### 方式 2：通过已启用的 Blender Operator 调用

```python
bpy.ops.meshopt.decimate(
    preset="MULTIPART_FOLIAGE",
    target_mode="TRIS",
    target_tris=15000,
)
```

## 重新编译 `bin\meshoptimizer.dll`

如需升级到最新 `zeux/meshoptimizer`，在安装了 Visual Studio C++ Build Tools 的 Windows 机器上双击运行 `scripts\build_dll.bat` 即可。
