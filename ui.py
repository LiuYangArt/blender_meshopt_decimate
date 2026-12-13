# -*- coding: utf-8 -*-
"""Scene properties and 3D View N-panel for MeshOpt Decimate."""

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)

from . import presets


def _on_scene_preset_update(self, _context):
    if self.preset in presets.PRESETS:
        for k, v in presets.get_preset_params(self.preset).items():
            if hasattr(self, k):
                setattr(self, k, v)


class MeshOptDecimateProps(bpy.types.PropertyGroup):
    preset: EnumProperty(
        name="预设",
        items=presets.PRESET_ENUM_ITEMS,
        default="STANDARD_SOFT",
        update=_on_scene_preset_update,
    )

    target_mode: EnumProperty(
        name="目标模式",
        items=[
            ("RATIO", "比例", "按原面数比例减面"),
            ("TRIS", "目标面数", "按指定三角面数减面"),
        ],
        default="RATIO",
    )
    ratio: FloatProperty(
        name="保留比例",
        default=0.25,
        min=0.005,
        max=1.0,
        subtype="FACTOR",
    )
    target_tris: IntProperty(
        name="目标三角面",
        default=35000,
        min=4,
        max=50000000,
    )
    target_error: FloatProperty(
        name="误差上限",
        description="相对包围盒的最大允许误差，到达上限时自动停止减面",
        default=0.25,
        min=0.0001,
        max=1.0,
        precision=4,
    )

    show_advanced: BoolProperty(name="高级参数", default=False)
    weld_ratio: FloatProperty(
        name="焊接比例 (x对角线)",
        description="双面薄布（窗帘/毛毯）请设为 0",
        default=1e-4,
        min=0.0,
        max=0.05,
        precision=5,
        step=0.01,
    )
    lock_border: BoolProperty(name="锁定开放边界", default=True)
    prune: BoolProperty(name="清理小碎件 (Prune)", default=False)
    regularize: EnumProperty(
        name="三角规整",
        items=[
            ("NONE", "关闭", "不规整"),
            ("LIGHT", "轻度", "轻度减少针状三角形"),
            ("FULL", "强力", "强力规整三角形"),
        ],
        default="LIGHT",
    )
    planar_first: BoolProperty(name="先平面溶解 (Planar)", default=False)
    planar_angle_deg: FloatProperty(
        name="平面角度 (°)",
        default=1.0,
        min=0.1,
        max=30.0,
        precision=2,
    )

    strip_thin_shell: BoolProperty(
        name="薄壳去背面 + 封边",
        description="减面前自动剥离超薄 Solidify 双面布料的背面与封边（配合 UE 双面材质使用）",
        default=False,
    )
    thin_shell_max_thickness: FloatProperty(
        name="最大壳厚",
        description="判定双壳正反面配对的最大世界空间厚度（默认 6mm）",
        default=0.006,
        min=0.0005,
        max=0.1,
        precision=4,
        step=0.05,
        subtype="DISTANCE",
    )
    thin_shell_front_axis: EnumProperty(
        name="主正面朝向",
        description="对称主布片保留优先朝向（默认 -Y）",
        items=[
            ("-Y", "-Y (正面)", "默认正面朝向 -Y"),
            ("+Y", "+Y (背面)", "保留朝向 +Y 的面"),
            ("-X", "-X", "保留朝向 -X 的面"),
            ("+X", "+X", "保留朝向 +X 的面"),
            ("+Z", "+Z (朝上)", "保留朝向 +Z 的面"),
            ("-Z", "-Z (朝下)", "保留朝向 -Z 的面"),
        ],
        default="-Y",
    )

    uv_weight: FloatProperty(name="UV 权重", default=2.0, min=0.0, max=20.0)
    normal_weight: FloatProperty(name="法线权重", default=0.5, min=0.0, max=10.0)
    normals_mode: EnumProperty(
        name="法线处理",
        items=[
            ("PRESERVE", "保留原法线", "保留减面后存活顶点的原始法线"),
            ("ANGLE", "按角度重算", "按平滑角度重新标记硬边"),
        ],
        default="PRESERVE",
    )
    smooth_angle_deg: FloatProperty(name="平滑角度 (°)", default=45.0, min=1.0, max=180.0)
    use_update: BoolProperty(name="优化顶点/UV 位置 (v1.3)", default=False)

    protect_vertex_group: StringProperty(name="保护顶点组", default="")
    protect_mode: EnumProperty(
        name="保护方式",
        items=[
            ("LOCK", "硬锁定 (Lock)", "完全锁定顶点组内顶点"),
            ("PRIORITY", "高优先 (Priority)", "提高保留优先级"),
        ],
        default="LOCK",
    )
    protect_threshold: FloatProperty(name="权重阈值", default=0.5, min=0.001, max=1.0)
    invert_vertex_group: BoolProperty(name="反转选区", default=False)

    keep_original: BoolProperty(name="保留原模备份 (_MeshOpt_Backup)", default=False)

    last_summary: StringProperty(name="上次结果", default="")
    last_warning: StringProperty(name="上次预警", default="")


class VIEW3D_PT_meshopt_decimate(bpy.types.Panel):
    bl_label = "MeshOpt Decimate"
    bl_idname = "VIEW3D_PT_meshopt_decimate"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MeshOpt"

    def draw(self, context):
        layout = self.layout
        p = context.scene.meshopt_decimate
        active = context.active_object

        # Preset
        box = layout.box()
        box.prop(p, "preset", text="预设")
        if p.preset in presets.PRESETS:
            row = box.row()
            row.scale_y = 0.85
            row.label(text=presets.PRESETS[p.preset]["description"], icon="INFO")

        # Target budget
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(p, "target_mode", expand=True)
        if p.target_mode == "RATIO":
            col.prop(p, "ratio")
        else:
            col.prop(p, "target_tris")
        col.prop(p, "target_error")

        # Thin-Shell Preprocessing (Quick Access)
        ts_box = layout.box()
        ts_box.prop(p, "strip_thin_shell", icon="MOD_SOLIDIFY")
        if p.strip_thin_shell:
            ts_col = ts_box.column(align=True)
            ts_col.prop(p, "thin_shell_max_thickness")
            ts_col.prop(p, "thin_shell_front_axis")

        # Vertex Group Protection
        vg_box = layout.box()
        vg_box.label(text="局部保护 (Vertex Group)", icon="GROUP_VERTEX")
        if active is not None and active.type == "MESH":
            vg_box.prop_search(p, "protect_vertex_group", active, "vertex_groups", text="顶点组")
        else:
            vg_box.prop(p, "protect_vertex_group", text="顶点组")
        if p.protect_vertex_group:
            row = vg_box.row(align=True)
            row.prop(p, "protect_mode", text="")
            row.prop(p, "invert_vertex_group", text="反转", toggle=True)
            vg_box.prop(p, "protect_threshold")

        # Collapsible Advanced settings
        adv = layout.box()
        row = adv.row()
        row.prop(
            p,
            "show_advanced",
            icon="TRIA_DOWN" if p.show_advanced else "TRIA_RIGHT",
            emboss=False,
        )
        if p.show_advanced:
            c = adv.column(align=True)
            c.prop(p, "weld_ratio")
            row = c.row(align=True)
            row.prop(p, "lock_border")
            row.prop(p, "prune")
            c.prop(p, "regularize")
            c.separator()
            c.prop(p, "planar_first")
            if p.planar_first:
                c.prop(p, "planar_angle_deg")
            c.separator()
            c.prop(p, "uv_weight")
            c.prop(p, "normal_weight")
            c.prop(p, "normals_mode")
            if p.normals_mode == "ANGLE":
                c.prop(p, "smooth_angle_deg")
            c.prop(p, "use_update")

        # Execution
        layout.prop(p, "keep_original")
        row = layout.row()
        row.scale_y = 1.4
        op = row.operator("meshopt.decimate", text="MeshOpt Decimate", icon="MOD_DECIM")
        op.use_scene_props = True

        # Last run feedback
        if p.last_summary:
            res_box = layout.box()
            res_box.label(text=p.last_summary, icon="CHECKMARK")
            if p.last_warning:
                warn_row = res_box.row()
                warn_row.alert = True
                warn_row.label(text=p.last_warning, icon="ERROR")
