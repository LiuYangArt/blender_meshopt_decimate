# -*- coding: utf-8 -*-
"""MeshOpt Decimate — Attribute-aware mesh decimation powered by zeux/meshoptimizer."""

import bpy
from bpy.props import PointerProperty

from .operators import MESHOPT_OT_decimate
from .ui import MeshOptDecimateProps, VIEW3D_PT_meshopt_decimate

_CLASSES = (
    MeshOptDecimateProps,
    MESHOPT_OT_decimate,
    VIEW3D_PT_meshopt_decimate,
)


def _draw_object_context_menu(self, context):
    active = context.active_object
    if (
        context.mode == "OBJECT"
        and active is not None
        and active.type == "MESH"
        and active.select_get()
    ):
        self.layout.separator()
        op = self.layout.operator(
            MESHOPT_OT_decimate.bl_idname,
            text="MeshOpt Decimate",
            icon="MOD_DECIM",
        )
        op.use_scene_props = True


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.meshopt_decimate = PointerProperty(type=MeshOptDecimateProps)
    bpy.types.VIEW3D_MT_object_context_menu.append(_draw_object_context_menu)


def unregister():
    bpy.types.VIEW3D_MT_object_context_menu.remove(_draw_object_context_menu)
    if hasattr(bpy.types.Scene, "meshopt_decimate"):
        del bpy.types.Scene.meshopt_decimate
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
