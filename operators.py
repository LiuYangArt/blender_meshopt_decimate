# -*- coding: utf-8 -*-
"""Blender Operator for MeshOpt Decimate (GUI + scriptable bpy.ops.meshopt.decimate)."""

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)

from . import core, presets


def _on_op_preset_update(self, _context):
    if self.preset in presets.PRESETS:
        for k, v in presets.get_preset_params(self.preset).items():
            if hasattr(self, k):
                setattr(self, k, v)


def _backup_object(context, obj: bpy.types.Object) -> bpy.types.Object:
    col_name = "_MeshOpt_Backup"
    backup_col = bpy.data.collections.get(col_name)
    if backup_col is None:
        backup_col = bpy.data.collections.new(col_name)
        context.scene.collection.children.link(backup_col)
    backup_col.hide_viewport = True
    backup_col.hide_render = True

    dup = obj.copy()
    dup.data = obj.data.copy()
    dup.name = f"{obj.name}_Orig"
    dup.data.name = f"{obj.data.name}_Orig"
    backup_col.objects.link(dup)
    dup.hide_set(True)
    dup.hide_render = True
    return dup


class MESHOPT_OT_decimate(bpy.types.Operator):
    """Decimate selected mesh object(s) using zeux/meshoptimizer"""

    bl_idname = "meshopt.decimate"
    bl_label = "MeshOpt Decimate"
    bl_options = {"REGISTER", "UNDO"}

    use_scene_props: BoolProperty(
        name="Use Scene Panel Settings",
        default=False,
        options={"HIDDEN", "SKIP_SAVE"},
    )

    preset: EnumProperty(
        name="Preset",
        items=presets.PRESET_ENUM_ITEMS,
        default="STANDARD_SOFT",
        update=_on_op_preset_update,
    )

    target_mode: EnumProperty(
        name="Target Mode",
        items=[
            ("RATIO", "Ratio", "按原面数比例减面"),
            ("TRIS", "Target Triangles", "按目标三角面数减面"),
        ],
        default="RATIO",
    )
    ratio: FloatProperty(
        name="Ratio",
        default=0.25,
        min=0.005,
        max=1.0,
        subtype="FACTOR",
    )
    target_tris: IntProperty(
        name="Target Triangles",
        default=35000,
        min=4,
        max=50000000,
    )
    target_error: FloatProperty(
        name="Max Error",
        description="相对包围盒的最大允许误差（越小越保守，达到阈值自动停止减面）",
        default=0.25,
        min=0.0001,
        max=1.0,
        precision=4,
    )

    weld_ratio: FloatProperty(
        name="Weld Distance (x Diag)",
        description="减面前按包围盒对角线比例焊接重合点；双面薄布请设为 0",
        default=1e-4,
        min=0.0,
        max=0.05,
        precision=5,
        step=0.01,
    )
    lock_border: BoolProperty(
        name="Lock Border",
        description="锁定开放边界顶点防止拼接裂缝（多碎件植物请改用 Prune）",
        default=True,
    )
    prune: BoolProperty(
        name="Prune Small Parts",
        description="允许清理极小独立碎件（适合多部件植物/碎屑，避免闭合大件被压扁）",
        default=False,
    )
    regularize: EnumProperty(
        name="Regularize",
        items=[
            ("NONE", "None", "关闭三角规整"),
            ("LIGHT", "Light", "轻度减少细长针状三角形"),
            ("FULL", "Full", "强力规整三角形形状"),
        ],
        default="LIGHT",
    )
    planar_first: BoolProperty(
        name="Planar Dissolve First",
        description="先按角度合并共面冗余边（适合硬表面/建筑平板）",
        default=False,
    )
    planar_angle_deg: FloatProperty(
        name="Planar Angle",
        default=1.0,
        min=0.1,
        max=30.0,
        precision=2,
    )

    strip_thin_shell: BoolProperty(
        name="Strip Thin-Shell Backfaces",
        description="减面前自动剥离超薄 Solidify 双面布料的背面与封边，彻底消除薄布穿帮（UE 配合 Two-Sided 材质）",
        default=False,
    )
    thin_shell_max_thickness: FloatProperty(
        name="Max Shell Thickness",
        description="判定正反双壳配对的最大世界空间厚度（默认 6mm）",
        default=0.006,
        min=0.0005,
        max=0.1,
        precision=4,
        step=0.05,
        subtype="DISTANCE",
    )
    thin_shell_front_axis: EnumProperty(
        name="Front Axis",
        description="对称主布片保留优先朝向（默认 -Y 为 Blender/UE 正面）",
        items=[
            ("-Y", "-Y (Front)", "默认正面朝向 -Y"),
            ("+Y", "+Y (Back)", "保留朝向 +Y 的面"),
            ("-X", "-X", "保留朝向 -X 的面"),
            ("+X", "+X", "保留朝向 +X 的面"),
            ("+Z", "+Z (Up)", "保留朝向 +Z 的面"),
            ("-Z", "-Z (Down)", "保留朝向 -Z 的面"),
        ],
        default="-Y",
    )

    uv_weight: FloatProperty(
        name="UV Weight",
        description="UV 保护权重（内部已按 UV 跨度自动归一化）",
        default=2.0,
        min=0.0,
        max=20.0,
    )
    normal_weight: FloatProperty(
        name="Normal Weight",
        description="法线保护权重",
        default=0.5,
        min=0.0,
        max=10.0,
    )
    normals_mode: EnumProperty(
        name="Normals",
        items=[
            ("PRESERVE", "Preserve Original", "保留减面后存活顶点的原始自定义法线"),
            ("ANGLE", "Smooth by Angle", "按角度重新标记平滑/硬边"),
        ],
        default="PRESERVE",
    )
    smooth_angle_deg: FloatProperty(
        name="Smooth Angle",
        default=45.0,
        min=1.0,
        max=180.0,
    )
    use_update: BoolProperty(
        name="Optimize Vertex Positions (v1.3)",
        description="使用 meshopt_simplifyWithUpdate 原地微调顶点与 UV（仅单 UV 层生效）",
        default=False,
    )

    protect_vertex_group: StringProperty(
        name="Protect Vertex Group",
        description="保护指定顶点组内的区域",
        default="",
    )
    protect_mode: EnumProperty(
        name="Protect Mode",
        items=[
            ("LOCK", "Lock (Hard)", "完全锁定该顶点组内的顶点不动"),
            ("PRIORITY", "Priority (Soft)", "提高保留优先级但仍允许必要折叠"),
        ],
        default="LOCK",
    )
    protect_threshold: FloatProperty(
        name="Weight Threshold",
        default=0.5,
        min=0.001,
        max=1.0,
    )
    invert_vertex_group: BoolProperty(
        name="Invert Group",
        default=False,
    )

    keep_original: BoolProperty(
        name="Keep Original Backup",
        description="减面前在隐藏集合 _MeshOpt_Backup 中保留原模型副本",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            return False
        return any(o.type == "MESH" for o in context.selected_objects)

    def _sync_from_scene(self, context):
        p = getattr(context.scene, "meshopt_decimate", None)
        if p is None:
            return
        # Copy preset first without overwriting custom values
        self.preset = "CUSTOM"
        for attr in (
            "target_mode",
            "ratio",
            "target_tris",
            "target_error",
            "weld_ratio",
            "lock_border",
            "prune",
            "regularize",
            "planar_first",
            "planar_angle_deg",
            "strip_thin_shell",
            "thin_shell_max_thickness",
            "thin_shell_front_axis",
            "uv_weight",
            "normal_weight",
            "normals_mode",
            "smooth_angle_deg",
            "use_update",
            "protect_vertex_group",
            "protect_mode",
            "protect_threshold",
            "invert_vertex_group",
            "keep_original",
        ):
            setattr(self, attr, getattr(p, attr))

    def invoke(self, context, _event):
        if self.use_scene_props:
            self._sync_from_scene(context)
            self.use_scene_props = False
        return self.execute(context)

    def _build_config(self) -> core.MeshoptConfig:
        return core.MeshoptConfig(
            target_mode=self.target_mode,
            ratio=self.ratio,
            target_tris=self.target_tris,
            target_error=self.target_error,
            weld_ratio=self.weld_ratio,
            lock_border=self.lock_border,
            prune=self.prune,
            regularize=self.regularize,
            planar_first=self.planar_first,
            planar_angle_deg=self.planar_angle_deg,
            strip_thin_shell=self.strip_thin_shell,
            thin_shell_max_thickness=self.thin_shell_max_thickness,
            thin_shell_front_axis=self.thin_shell_front_axis,
            uv_weight=self.uv_weight,
            normal_weight=self.normal_weight,
            normals_mode=self.normals_mode,
            smooth_angle_deg=self.smooth_angle_deg,
            use_update=self.use_update,
            protect_vertex_group=self.protect_vertex_group,
            protect_mode=self.protect_mode,
            protect_threshold=self.protect_threshold,
            invert_vertex_group=self.invert_vertex_group,
        )

    def execute(self, context):
        if self.use_scene_props:
            self._sync_from_scene(context)
            self.use_scene_props = False

        targets = [o for o in context.selected_objects if o.type == "MESH"]
        if not targets:
            self.report({"WARNING"}, "请先选中至少一个 Mesh 物体")
            return {"CANCELLED"}

        cfg = self._build_config()
        total_before = 0
        total_after = 0
        total_sec = 0.0
        total_pairs_removed = 0
        warnings = []
        last_res = None

        for obj in targets:
            if self.keep_original:
                _backup_object(context, obj)
            res = core.decimate_object(obj, cfg)
            last_res = res
            total_before += res.tris_before
            total_after += res.tris_after
            total_sec += res.elapsed_sec
            total_pairs_removed += res.thin_shell_pairs_removed
            if res.maxpart_warning:
                warnings.append(
                    f"{res.object_name} (MaxPart {res.biggest_part_ratio * 100:.1f}% vs Total {res.ratio * 100:.1f}%)"
                )

        # Update scene panel summary
        p = getattr(context.scene, "meshopt_decimate", None)
        strip_tag = f" | 去背 {total_pairs_removed} 组" if total_pairs_removed > 0 else ""
        if p is not None and last_res is not None:
            pct = (total_after / max(1, total_before)) * 100.0
            if len(targets) == 1:
                p.last_summary = (
                    f"{last_res.tris_before:,} → {last_res.tris_after:,} ({pct:.1f}%) | "
                    f"{last_res.elapsed_sec:.2f}s | MaxPart {last_res.biggest_part_ratio * 100:.1f}%{strip_tag}"
                )
            else:
                p.last_summary = (
                    f"{len(targets)} 个物体: {total_before:,} → {total_after:,} ({pct:.1f}%) | {total_sec:.2f}s{strip_tag}"
                )
            p.last_warning = (
                "MaxPart 偏低，建议改用「多碎件 / 植物花盆」预设: " + ", ".join(warnings)
                if warnings
                else ""
            )

        if warnings:
            self.report(
                {"WARNING"},
                f"MeshOpt 完成: {total_before:,} → {total_after:,} ({total_sec:.2f}s{strip_tag})，但检测到闭合大件被压扁: {'; '.join(warnings)}",
            )
        else:
            self.report(
                {"INFO"},
                f"MeshOpt 完成 ({len(targets)} 物体): {total_before:,} → {total_after:,} tris ({total_sec:.2f}s{strip_tag})",
            )
        return {"FINISHED"}
