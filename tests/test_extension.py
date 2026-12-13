# -*- coding: utf-8 -*-
"""Headless Blender test suite for blender_meshopt_decimate."""

import math
import os
import sys

import bpy
import bmesh
import numpy as np

ADDON_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DORM_SRC = os.environ.get("MESHOPT_TEST_FBX_DIR", "")


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def test_standalone_core_import():
    """Verify core.py can be imported directly without enabling the extension (--factory-startup)."""
    if ADDON_ROOT not in sys.path:
        sys.path.insert(0, ADDON_ROOT)
    from core import MeshoptConfig, decimate_object

    reset()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32)
    obj = bpy.context.active_object
    cfg = MeshoptConfig.from_preset("STANDARD_SOFT", target_mode="RATIO", ratio=0.25)
    res = decimate_object(obj, cfg)
    assert not res.skipped, f"Unexpected skip: {res}"
    assert res.tris_before > 3000 and res.tris_after < res.tris_before * 0.4, f"Unexpected tris: {res}"
    print(f"[PASS] standalone_core_import: {res.tris_before} -> {res.tris_after} ({res.elapsed_sec:.3f}s)")


def test_multi_uv_and_vertex_color():
    """Verify multiple UV layers + CORNER and POINT vertex color attributes survive decimation."""
    from core import MeshoptConfig, decimate_object

    reset()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    obj = bpy.context.active_object
    me = obj.data
    uv2 = me.uv_layers.new(name="LightmapUV")
    uv2.active_render = False
    ca_corner = me.color_attributes.new(name="ColCorner", type="BYTE_COLOR", domain="CORNER")
    ca_point = me.color_attributes.new(name="ColPoint", type="FLOAT_COLOR", domain="POINT")
    ca_corner.data.foreach_set("color", np.full(len(me.loops) * 4, 0.5, dtype=np.float32))
    ca_point.data.foreach_set("color", np.full(len(me.vertices) * 4, 0.25, dtype=np.float32))

    cfg = MeshoptConfig.from_preset("STANDARD_SOFT", target_mode="RATIO", ratio=0.3)
    res = decimate_object(obj, cfg)
    out_me = obj.data
    assert len(out_me.uv_layers) == 2, f"Expected 2 UV layers, got {len(out_me.uv_layers)}"
    assert "LightmapUV" in out_me.uv_layers, "LightmapUV missing"
    assert "ColCorner" in out_me.color_attributes, "ColCorner missing"
    assert "ColPoint" in out_me.color_attributes, "ColPoint missing"
    buf = np.empty(len(out_me.loops) * 4, dtype=np.float32)
    out_me.color_attributes["ColCorner"].data.foreach_get("color", buf)
    assert abs(float(buf.mean()) - 0.5) < 0.05, f"ColCorner mean drifted: {buf.mean()}"
    print(f"[PASS] multi_uv_and_vertex_color: {res.tris_before} -> {res.tris_after}, UVs={list(out_me.uv_layers.keys())}")


def test_vertex_group_lock_and_priority():
    """Verify Vertex Group LOCK keeps protected vertices intact and preserves VG weights."""
    from core import MeshoptConfig, decimate_object

    reset()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    obj = bpy.context.active_object
    vg = obj.vertex_groups.new(name="KeepTop")
    top_ids = [v.index for v in obj.data.vertices if v.co.z > 0.5]
    vg.add(top_ids, 1.0, "REPLACE")
    top_count_before = len(top_ids)

    cfg = MeshoptConfig.from_preset(
        "STANDARD_SOFT",
        target_mode="RATIO",
        ratio=0.25,
        protect_vertex_group="KeepTop",
        protect_mode="LOCK",
        protect_threshold=0.5,
    )
    res = decimate_object(obj, cfg)
    top_after = sum(1 for v in obj.data.vertices if v.co.z > 0.5)
    assert top_after >= top_count_before * 0.95, f"Locked top vertices dropped: {top_count_before} -> {top_after}"
    assert "KeepTop" in obj.vertex_groups
    vg_idx = obj.vertex_groups["KeepTop"].index
    restored_weighted = sum(1 for v in obj.data.vertices if any(g.group == vg_idx and g.weight > 0.5 for g in v.groups))
    assert restored_weighted >= top_count_before * 0.9, f"VG weights not restored: {restored_weighted}/{top_count_before}"

    # Also test PRIORITY mode runs cleanly
    cfg_prio = MeshoptConfig.from_preset(
        "STANDARD_SOFT",
        target_mode="RATIO",
        ratio=0.5,
        protect_vertex_group="KeepTop",
        protect_mode="PRIORITY",
    )
    res2 = decimate_object(obj, cfg_prio)
    assert res2.tris_after > 0
    print(f"[PASS] vertex_group_lock_and_priority: top {top_count_before} -> {top_after} (restored VG={restored_weighted})")


def test_hardsurface_planar_and_angle_normals():
    """Verify HARDSURFACE preset (planar_first + high normal weight + ANGLE normals)."""
    from core import MeshoptConfig, decimate_object

    reset()
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    obj = bpy.context.active_object
    mod = obj.modifiers.new("sub", "SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    mod.render_levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    cfg = MeshoptConfig.from_preset("HARDSURFACE", target_mode="RATIO", ratio=0.1, normals_mode="ANGLE")
    res = decimate_object(obj, cfg)
    assert res.tris_after <= 24, f"Planar cube should collapse cleanly, got {res.tris_after}"
    print(f"[PASS] hardsurface_planar_and_angle_normals: {res.tris_before} -> {res.tris_after}")


def test_strip_thin_shell_synthetic_and_noop():
    """Verify thin-shell backface stripping removes Solidify backface+rim and is a no-op on thick solids."""
    from core import MeshoptConfig, decimate_object

    # 1. Synthetic wavy cloth plane with 2mm Solidify modifier (tests sharp-edge fallback strategy)
    reset()
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=32, y_subdivisions=32, size=2.0)
    obj = bpy.context.active_object
    # Rotate plane upright facing -Y and add gentle wave folds
    obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    for v in obj.data.vertices:
        v.co.y += 0.08 * math.sin(v.co.x * 6.0)
    mod = obj.modifiers.new("solid", "SOLIDIFY")
    mod.thickness = 0.002  # 2mm thin shell
    mod.offset = 0.0
    bpy.ops.object.modifier_apply(modifier=mod.name)

    tris_solid = sum(len(p.vertices) - 2 for p in obj.data.polygons)
    cfg = MeshoptConfig.from_preset("THIN_CLOTH_SINGLE", target_mode="RATIO", ratio=0.2)
    res = decimate_object(obj, cfg)
    assert res.thin_shell_pairs_removed >= 1, f"Expected >=1 thin-shell pair removed, got {res}"
    assert res.thin_shell_tris_removed > tris_solid * 0.45, f"Backface+rim not stripped enough: {res}"
    assert res.tris_after > 0 and res.tris_after <= int(tris_solid * 0.25), f"Unexpected tris after: {res}"
    # Verify remaining normals consistently point toward -Y (no opposite-normal duplicate layer)
    neg_y = sum(1 for p in obj.data.polygons if p.normal.y < 0.0)
    assert neg_y == len(obj.data.polygons), f"Expected all surviving faces facing -Y, got {neg_y}/{len(obj.data.polygons)}"
    print(
        f"[PASS] strip_thin_shell_synthetic: {tris_solid} -> stripped -{res.thin_shell_tris_removed} "
        f"(pairs={res.thin_shell_pairs_removed}) -> {res.tris_after} tris"
    )

    # 2. Regular thick solid sphere (radius 1.0m) must NOT be stripped
    reset()
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1.0)
    sphere = bpy.context.active_object
    cfg_noop = MeshoptConfig.from_preset("THIN_CLOTH_SINGLE", target_mode="RATIO", ratio=0.3)
    res_noop = decimate_object(sphere, cfg_noop)
    assert res_noop.thin_shell_pairs_removed == 0, f"Thick sphere falsely stripped: {res_noop}"
    assert res_noop.thin_shell_tris_removed == 0, f"Thick sphere falsely stripped tris: {res_noop}"
    assert res_noop.tris_after > 0 and res_noop.tris_after < res_noop.tris_before * 0.5
    print(f"[PASS] strip_thin_shell_noop_on_solid: {res_noop.tris_before} -> {res_noop.tris_after} (pairs=0)")


def test_real_dorm_samples():
    """Test THIN_CLOTH, THIN_CLOTH_SINGLE, STANDARD_SOFT, MULTIPART_FOLIAGE presets on optional local FBX assets."""
    from core import MeshoptConfig, decimate_object

    cases = [
        ("SM_AI_vol8_03_curtain_02.fbx", "THIN_CLOTH", 35000, None),
        ("SM_AI_vol8_03_curtain_02.fbx", "THIN_CLOTH_SINGLE", 25000, None),
        ("SM_AI_vol8_03_sofa_01.fbx", "STANDARD_SOFT", 40000, {"weld_ratio": 1e-3}),
        ("SM_AI_vol8_03_flower_a_13.fbx", "MULTIPART_FOLIAGE", 15000, None),
    ]
    for fname, preset_name, target_tris, extra in cases:
        fpath = os.path.join(DORM_SRC, fname)
        if not os.path.isfile(fpath):
            print(f"[SKIP] Missing sample: {fpath}")
            continue
        reset()
        bpy.ops.import_scene.fbx(filepath=fpath, use_custom_normals=True)
        objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        overrides = dict(target_mode="TRIS", target_tris=target_tris)
        if extra:
            overrides.update(extra)
        cfg = MeshoptConfig.from_preset(preset_name, **overrides)
        res = decimate_object(objs[0], cfg)
        assert res.tris_after > 0 and res.tris_after <= target_tris * 1.15, f"Unexpected tris on {fname}: {res}"
        if preset_name == "MULTIPART_FOLIAGE":
            assert res.biggest_part_ratio >= 0.4, f"Flowerpot crushed! {res}"
        if preset_name == "THIN_CLOTH_SINGLE":
            assert res.thin_shell_pairs_removed == 4, f"Expected 4 shell pairs on curtain, got {res}"
            assert res.parts_after == 4, f"Expected 4 clean parts on stripped curtain, got {res}"
        print(
            f"[PASS] real_sample {fname} ({preset_name}): {res.tris_before} -> {res.tris_after} "
            f"in {res.elapsed_sec:.2f}s | MaxPart={res.biggest_part_ratio*100:.1f}% | "
            f"strip_pairs={res.thin_shell_pairs_removed} | err={res.result_error}"
        )


def test_extension_register_operator_and_backup():
    """Verify full Blender extension registration, bpy.ops.meshopt.decimate, keep_original, and unregister."""
    import importlib

    parent = os.path.dirname(ADDON_ROOT)
    pkg_name = os.path.basename(ADDON_ROOT)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    mod = importlib.import_module(pkg_name)
    mod.register()
    try:
        reset()
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=5)
        obj = bpy.context.active_object
        before = len(obj.data.polygons)
        ret = bpy.ops.meshopt.decimate(
            preset="STANDARD_SOFT",
            target_mode="RATIO",
            ratio=0.2,
            keep_original=True,
        )
        assert ret == {"FINISHED"}, f"Operator failed: {ret}"
        after = len(obj.data.polygons)
        assert after < before * 0.3, f"Operator did not decimate: {before} -> {after}"
        backup_col = bpy.data.collections.get("_MeshOpt_Backup")
        assert backup_col is not None and len(backup_col.objects) == 1, "Backup object missing"
        assert bpy.context.scene.meshopt_decimate.last_summary != "", "last_summary not populated"
        print(
            f"[PASS] extension_operator_and_backup: {before} -> {after}, "
            f"summary='{bpy.context.scene.meshopt_decimate.last_summary}'"
        )

        # Also verify THIN_CLOTH_SINGLE through Operator + scene sync
        reset()
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=16, y_subdivisions=16, size=2.0)
        cloth = bpy.context.active_object
        cloth.rotation_euler = (math.radians(90.0), 0.0, 0.0)
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
        solid_mod = cloth.modifiers.new("solid", "SOLIDIFY")
        solid_mod.thickness = 0.002
        bpy.ops.object.modifier_apply(modifier=solid_mod.name)
        bpy.context.scene.meshopt_decimate.preset = "THIN_CLOTH_SINGLE"
        assert bpy.context.scene.meshopt_decimate.strip_thin_shell is True
        bpy.context.scene.meshopt_decimate.target_mode = "RATIO"
        bpy.context.scene.meshopt_decimate.ratio = 0.25
        ret2 = bpy.ops.meshopt.decimate(use_scene_props=True)
        assert ret2 == {"FINISHED"}, f"THIN_CLOTH_SINGLE operator failed: {ret2}"
        assert "去背" in bpy.context.scene.meshopt_decimate.last_summary, (
            f"Expected strip tag in summary: {bpy.context.scene.meshopt_decimate.last_summary}"
        )
        print(f"[PASS] operator_thin_cloth_single: summary='{bpy.context.scene.meshopt_decimate.last_summary}'")
    finally:
        mod.unregister()
        assert not hasattr(bpy.types.Scene, "meshopt_decimate"), "Scene property leaked after unregister"


if __name__ == "__main__":
    test_standalone_core_import()
    test_multi_uv_and_vertex_color()
    test_vertex_group_lock_and_priority()
    test_hardsurface_planar_and_angle_normals()
    test_strip_thin_shell_synthetic_and_noop()
    test_real_dorm_samples()
    test_extension_register_operator_and_backup()
    print("\nALL_TESTS_PASSED")
