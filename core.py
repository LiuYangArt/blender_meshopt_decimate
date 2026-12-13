# -*- coding: utf-8 -*-
"""Headless-safe core decimation engine (usable from UI operators or external scripts)."""

from dataclasses import dataclass, field, fields
import ctypes
import math
import time
from typing import Dict, List, Optional, Tuple

import bpy
import bmesh
import numpy as np

try:
    from . import native, presets, thin_shell
except ImportError:
    import native
    import presets
    import thin_shell


@dataclass
class MeshoptConfig:
    target_mode: str = "RATIO"  # "RATIO" or "TRIS"
    ratio: float = 0.25
    target_tris: int = 35000
    target_error: float = 0.25

    weld_ratio: float = 1e-4
    lock_border: bool = True
    prune: bool = False
    regularize: str = "LIGHT"  # "NONE", "LIGHT", "FULL"
    planar_first: bool = False
    planar_angle_deg: float = 1.0

    strip_thin_shell: bool = False
    thin_shell_max_thickness: float = 0.006  # meters in world space
    thin_shell_rim_area_ratio: float = 0.08
    thin_shell_front_axis: str = "-Y"

    uv_weight: float = 2.0
    normal_weight: float = 0.5
    normals_mode: str = "PRESERVE"  # "PRESERVE" or "ANGLE"
    smooth_angle_deg: float = 45.0
    use_update: bool = False

    protect_vertex_group: str = ""
    protect_mode: str = "LOCK"  # "LOCK" or "PRIORITY"
    protect_threshold: float = 0.5
    invert_vertex_group: bool = False

    @classmethod
    def from_preset(cls, preset_name: str, **overrides) -> "MeshoptConfig":
        params = presets.get_preset_params(preset_name)
        valid_keys = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in params.items() if k in valid_keys}
        kwargs.update({k: v for k, v in overrides.items() if k in valid_keys})
        return cls(**kwargs)


@dataclass
class DecimateResult:
    object_name: str
    tris_before: int = 0
    tris_after: int = 0
    ratio: float = 1.0
    elapsed_sec: float = 0.0
    parts_before: int = 0
    parts_after: int = 0
    biggest_part_before: int = 0
    biggest_part_after: int = 0
    biggest_part_ratio: float = 1.0
    boundary_edges_before: int = 0
    boundary_edges_after: int = 0
    result_error: float = 0.0
    uv_span: float = 0.0
    maxpart_warning: bool = False
    thin_shell_pairs_removed: int = 0
    thin_shell_tris_removed: int = 0
    skipped: bool = False
    message: str = ""


def compute_mesh_topology_stats(mesh: bpy.types.Mesh) -> Tuple[int, int, int, int]:
    """Return (tris, parts_count, biggest_part_tris, boundary_edges)."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.faces.ensure_lookup_table()
    boundary_edges = sum(1 for e in bm.edges if e.is_boundary)
    seen = set()
    parts: List[int] = []
    tris = 0
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        stack = [f0]
        seen.add(f0.index)
        count = 0
        while stack:
            f1 = stack.pop()
            count += len(f1.verts) - 2
            for e in f1.edges:
                for f2 in e.link_faces:
                    if f2.index not in seen:
                        seen.add(f2.index)
                        stack.append(f2)
        parts.append(count)
        tris += count
    bm.free()
    biggest = max(parts) if parts else 0
    return tris, len(parts), biggest, boundary_edges


def _build_options_mask(cfg: MeshoptConfig) -> int:
    opts = 0
    if cfg.lock_border:
        opts |= native.LOCK_BORDER
    if cfg.prune:
        opts |= native.PRUNE
    if cfg.regularize == "LIGHT":
        opts |= native.REGULARIZE_LIGHT
    elif cfg.regularize == "FULL":
        opts |= native.REGULARIZE
    return opts


def _extract_vertex_group_weights(obj: bpy.types.Object, n_verts: int) -> Dict[int, Dict[int, float]]:
    """Return {group_index: {vert_index: weight}} for all vertex groups on obj."""
    if not obj.vertex_groups or n_verts == 0:
        return {}
    result: Dict[int, Dict[int, float]] = {}
    for v in obj.data.vertices:
        vi = v.index
        for g in v.groups:
            if g.weight > 0.0:
                result.setdefault(g.group, {})[vi] = g.weight
    return result


def decimate_object(
    obj: bpy.types.Object,
    cfg: MeshoptConfig,
    dll_path: Optional[str] = None,
) -> DecimateResult:
    """Decimate a Blender MESH object in-place using zeux/meshoptimizer."""
    if obj is None or obj.type != "MESH" or obj.data is None:
        return DecimateResult(object_name=obj.name if obj else "", skipped=True, message="Not a mesh object")

    lib = native.load_library(dll_path)

    # Make mesh data single-user if shared with other objects
    if obj.data.users > 1:
        obj.data = obj.data.copy()

    me: bpy.types.Mesh = obj.data
    tris_before, parts_before, biggest_before, bnd_before = compute_mesh_topology_stats(me)
    if tris_before <= 4:
        return DecimateResult(
            object_name=obj.name,
            tris_before=tris_before,
            tris_after=tris_before,
            parts_before=parts_before,
            parts_after=parts_before,
            biggest_part_before=biggest_before,
            biggest_part_after=biggest_before,
            boundary_edges_before=bnd_before,
            boundary_edges_after=bnd_before,
            skipped=True,
            message="Mesh too small to decimate",
        )

    if cfg.target_mode == "TRIS":
        target_tris = max(4, int(cfg.target_tris))
    else:
        ratio = max(0.001, min(1.0, float(cfg.ratio)))
        target_tris = max(4, int(round(tris_before * ratio)))

    if target_tris >= tris_before and not cfg.planar_first and cfg.weld_ratio <= 0.0 and not cfg.strip_thin_shell:
        return DecimateResult(
            object_name=obj.name,
            tris_before=tris_before,
            tris_after=tris_before,
            parts_before=parts_before,
            parts_after=parts_before,
            biggest_part_before=biggest_before,
            biggest_part_after=biggest_before,
            boundary_edges_before=bnd_before,
            boundary_edges_after=bnd_before,
            skipped=True,
            message="Already at or below target triangles",
        )

    t0 = time.perf_counter()

    # 0.5 Optional thin-shell backface & Solidify rim stripping (before weld/decimate)
    ts_pairs_removed = 0
    ts_tris_removed = 0
    if cfg.strip_thin_shell:
        ts_res = thin_shell.strip_thin_shell_backfaces(
            obj,
            max_thickness=float(cfg.thin_shell_max_thickness),
            rim_area_ratio=float(cfg.thin_shell_rim_area_ratio),
            front_axis=str(cfg.thin_shell_front_axis),
        )
        ts_pairs_removed = ts_res.pairs_found
        ts_tris_removed = max(0, ts_res.tris_before - ts_res.tris_after)
        me = obj.data

    # 1. Optional bmesh preprocessing (planar dissolve + weld), headless-safe
    if cfg.planar_first or cfg.weld_ratio > 0.0:
        bm = bmesh.new()
        bm.from_mesh(me)
        if cfg.planar_first and cfg.planar_angle_deg > 0.0:
            bmesh.ops.dissolve_limit(
                bm,
                angle_limit=math.radians(cfg.planar_angle_deg),
                verts=list(bm.verts),
                edges=list(bm.edges),
                delimit={"UV", "MATERIAL", "SHARP"},
            )
        if cfg.weld_ratio > 0.0:
            max_scale = max(abs(obj.scale[0]), abs(obj.scale[1]), abs(obj.scale[2]), 1e-9)
            diag = max(obj.dimensions) / max_scale
            if diag > 0.0:
                bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=diag * cfg.weld_ratio)
        bm.to_mesh(me)
        bm.free()
        me.update()

    # 2. Extract triangulated per-corner attributes
    me.calc_loop_triangles()
    lt = me.loop_triangles
    n_tris = len(lt)
    if n_tris == 0:
        return DecimateResult(object_name=obj.name, tris_before=tris_before, skipped=True, message="No triangles")

    # If planar/weld preprocessing already met or beat target_tris, skip edge-collapse pass
    if n_tris <= target_tris:
        if cfg.normals_mode == "ANGLE":
            me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), dtype=bool))
            bm = bmesh.new()
            bm.from_mesh(me)
            limit = math.radians(cfg.smooth_angle_deg)
            for e in bm.edges:
                if len(e.link_faces) == 2:
                    e.smooth = e.calc_face_angle(0.0) <= limit
            bm.to_mesh(me)
            bm.free()
            me.update()
        elapsed = time.perf_counter() - t0
        tris_after, parts_after, biggest_after, bnd_after = compute_mesh_topology_stats(me)
        total_ratio = tris_after / max(1, tris_before)
        biggest_ratio = biggest_after / max(1, biggest_before)
        return DecimateResult(
            object_name=obj.name,
            tris_before=tris_before,
            tris_after=tris_after,
            ratio=round(total_ratio, 4),
            elapsed_sec=round(elapsed, 4),
            parts_before=parts_before,
            parts_after=parts_after,
            biggest_part_before=biggest_before,
            biggest_part_after=biggest_after,
            biggest_part_ratio=round(biggest_ratio, 4),
            boundary_edges_before=bnd_before,
            boundary_edges_after=bnd_after,
            result_error=0.0,
            uv_span=0.0,
            maxpart_warning=(parts_before > 10) and (biggest_ratio < total_ratio * 0.5),
            thin_shell_pairs_removed=ts_pairs_removed,
            thin_shell_tris_removed=ts_tris_removed,
        )

    n_verts = len(me.vertices)
    n_loops = len(me.loops)
    n_corners = n_tris * 3

    # Capture vertex group names & weights after weld/planar
    vg_names = [vg.name for vg in obj.vertex_groups]
    vg_weights = _extract_vertex_group_weights(obj, n_verts)

    tri_loops = np.empty(n_corners, dtype=np.int32)
    lt.foreach_get("loops", tri_loops)

    loop_verts = np.empty(n_loops, dtype=np.int32)
    me.loops.foreach_get("vertex_index", loop_verts)
    corner_vidx = loop_verts[tri_loops]

    v_co = np.empty(n_verts * 3, dtype=np.float32)
    me.vertices.foreach_get("co", v_co)
    v_co = v_co.reshape(-1, 3)
    corner_pos = v_co[corner_vidx]

    c_norm = np.empty(n_loops * 3, dtype=np.float32)
    me.corner_normals.foreach_get("vector", c_norm)
    c_norm = c_norm.reshape(-1, 3)
    corner_norm = c_norm[tri_loops]

    # Extract ALL UV layers
    uv_layers_meta: List[Tuple[str, bool, bool, np.ndarray]] = []
    active_uv_corner: Optional[np.ndarray] = None
    uv_span = 0.0
    for uvl in me.uv_layers:
        uv_all = np.empty(n_loops * 2, dtype=np.float32)
        uvl.data.foreach_get("uv", uv_all)
        uv_all = uv_all.reshape(-1, 2)
        c_uv = uv_all[tri_loops]
        is_active = uvl == me.uv_layers.active
        uv_layers_meta.append((uvl.name, is_active, bool(uvl.active_render), c_uv))
        if is_active:
            active_uv_corner = c_uv
            uv_min = c_uv.min(axis=0)
            uv_max = c_uv.max(axis=0)
            uv_span = float(max(uv_max[0] - uv_min[0], uv_max[1] - uv_min[1], 1e-6))

    has_uv = active_uv_corner is not None
    if not has_uv:
        active_uv_corner = np.zeros((n_corners, 2), dtype=np.float32)

    # Extract ALL color attributes (CORNER and POINT domains)
    color_attrs_meta: List[Tuple[str, str, str, np.ndarray]] = []
    active_color_name = me.color_attributes.active_color.name if me.color_attributes.active_color else ""
    render_color_index = me.color_attributes.render_color_index
    render_color_name = (
        me.color_attributes[render_color_index].name
        if 0 <= render_color_index < len(me.color_attributes)
        else ""
    )
    for ca in me.color_attributes:
        if ca.domain == "CORNER":
            buf = np.empty(n_loops * 4, dtype=np.float32)
            ca.data.foreach_get("color", buf)
            c_col = buf.reshape(-1, 4)[tri_loops]
            color_attrs_meta.append((ca.name, ca.data_type, ca.domain, c_col))
        elif ca.domain == "POINT":
            buf = np.empty(n_verts * 4, dtype=np.float32)
            ca.data.foreach_get("color", buf)
            c_col = buf.reshape(-1, 4)[corner_vidx]
            color_attrs_meta.append((ca.name, ca.data_type, ca.domain, c_col))

    tri_mats = np.empty(n_tris, dtype=np.int32)
    lt.foreach_get("material_index", tri_mats)
    corner_mat = np.repeat(tri_mats, 3)

    # 3. Deduplicate attribute-vertices via meshopt_generateVertexRemap
    packed = np.empty(
        n_corners,
        dtype=[
            ("pos", np.float32, 3),
            ("norm", np.float32, 3),
            ("uv", np.float32, 2),
            ("mat", np.int32),
        ],
    )
    packed["pos"] = corner_pos
    packed["norm"] = corner_norm
    packed["uv"] = active_uv_corner
    packed["mat"] = corner_mat
    packed = np.ascontiguousarray(packed)

    remap = np.empty(n_corners, dtype=np.uint32)
    unique_count = lib.meshopt_generateVertexRemap(
        remap.ctypes.data,
        None,
        n_corners,
        packed.ctypes.data,
        n_corners,
        packed.strides[0],
    )

    uniq_idx = np.empty(unique_count, dtype=np.int64)
    uniq_idx[remap] = np.arange(n_corners, dtype=np.int64)

    u_pos = np.ascontiguousarray(corner_pos[uniq_idx], dtype=np.float32)
    u_norm = np.ascontiguousarray(corner_norm[uniq_idx], dtype=np.float32)
    u_uv_active = np.ascontiguousarray(active_uv_corner[uniq_idx], dtype=np.float32)
    u_mat = np.ascontiguousarray(corner_mat[uniq_idx], dtype=np.int32)
    u_orig_vidx = corner_vidx[uniq_idx]

    u_uv_layers = [(name, is_act, is_ren, c_uv[uniq_idx]) for (name, is_act, is_ren, c_uv) in uv_layers_meta]
    u_color_attrs = [(name, dtype, dom, c_col[uniq_idx]) for (name, dtype, dom, c_col) in color_attrs_meta]

    # 4. Build per-vertex lock/priority flags
    vertex_lock = np.zeros(unique_count, dtype=np.uint8)

    # Multi-material seam boundary protection
    if len(me.materials) > 1:
        mat_min = np.full(n_verts, 1 << 30, dtype=np.int32)
        mat_max = np.full(n_verts, -1, dtype=np.int32)
        np.minimum.at(mat_min, u_orig_vidx, u_mat)
        np.maximum.at(mat_max, u_orig_vidx, u_mat)
        multi_mat = mat_min[u_orig_vidx] != mat_max[u_orig_vidx]
        vertex_lock[multi_mat] |= native.VERTEX_LOCK

    # Optional Vertex Group protection (LOCK or PRIORITY)
    if cfg.protect_vertex_group and cfg.protect_vertex_group in obj.vertex_groups:
        vg_idx = obj.vertex_groups[cfg.protect_vertex_group].index
        v_w = np.zeros(n_verts, dtype=np.float32)
        for vi, w in vg_weights.get(vg_idx, {}).items():
            if 0 <= vi < n_verts:
                v_w[vi] = w
        u_w = v_w[u_orig_vidx]
        mask = u_w >= cfg.protect_threshold
        if cfg.invert_vertex_group:
            mask = ~mask
        flag = native.VERTEX_PRIORITY if cfg.protect_mode == "PRIORITY" else native.VERTEX_LOCK
        vertex_lock[mask] |= flag

    # 5. Prepare attribute weights & invoke meshoptimizer
    uv_w_eff = (float(cfg.uv_weight) / max(uv_span, 1.0)) if has_uv else 0.0
    norm_w = float(cfg.normal_weight)
    attr_weights = np.array([norm_w, norm_w, norm_w, uv_w_eff, uv_w_eff], dtype=np.float32)
    u_attrs = np.ascontiguousarray(np.hstack([u_norm, u_uv_active]), dtype=np.float32)

    indices = np.ascontiguousarray(remap, dtype=np.uint32)
    options = _build_options_mask(cfg)
    res_err = ctypes.c_float(0.0)
    lock_ptr = vertex_lock.ctypes.data if np.any(vertex_lock) else None

    use_update = bool(cfg.use_update) and len(uv_layers_meta) <= 1 and hasattr(lib, "meshopt_simplifyWithUpdate")
    if use_update:
        out_index_count = lib.meshopt_simplifyWithUpdate(
            indices.ctypes.data,
            n_corners,
            u_pos.ctypes.data,
            unique_count,
            12,
            u_attrs.ctypes.data,
            20,
            attr_weights.ctypes.data,
            5,
            lock_ptr,
            target_tris * 3,
            float(cfg.target_error),
            options,
            ctypes.byref(res_err),
        )
        out_indices = indices[:out_index_count]
        u_norm = u_attrs[:, :3]
        if len(u_uv_layers) == 1:
            name, is_act, is_ren, _ = u_uv_layers[0]
            u_uv_layers[0] = (name, is_act, is_ren, u_attrs[:, 3:5])
    else:
        dest = np.empty_like(indices)
        out_index_count = lib.meshopt_simplifyWithAttributes(
            dest.ctypes.data,
            indices.ctypes.data,
            n_corners,
            u_pos.ctypes.data,
            unique_count,
            12,
            u_attrs.ctypes.data,
            20,
            attr_weights.ctypes.data,
            5,
            lock_ptr,
            target_tris * 3,
            float(cfg.target_error),
            options,
            ctypes.byref(res_err),
        )
        # If topologically stuck (e.g. flat-shaded mesh where every edge is a normal seam),
        # retry with PERMISSIVE while protecting UV seams via VERTEX_PROTECT.
        if (
            out_index_count > target_tris * 3 * 1.15
            and res_err.value < float(cfg.target_error) * 0.5
            and not (options & native.PERMISSIVE)
        ):
            retry_lock = vertex_lock.copy()
            if has_uv:
                u_min_v = np.full(n_verts, 1e30, dtype=np.float32)
                u_max_v = np.full(n_verts, -1e30, dtype=np.float32)
                v_min_v = np.full(n_verts, 1e30, dtype=np.float32)
                v_max_v = np.full(n_verts, -1e30, dtype=np.float32)
                np.minimum.at(u_min_v, u_orig_vidx, u_uv_active[:, 0])
                np.maximum.at(u_max_v, u_orig_vidx, u_uv_active[:, 0])
                np.minimum.at(v_min_v, u_orig_vidx, u_uv_active[:, 1])
                np.maximum.at(v_max_v, u_orig_vidx, u_uv_active[:, 1])
                uv_seam = ((u_max_v[u_orig_vidx] - u_min_v[u_orig_vidx]) > 1e-4) | (
                    (v_max_v[u_orig_vidx] - v_min_v[u_orig_vidx]) > 1e-4
                )
                retry_lock[uv_seam] |= native.VERTEX_PROTECT
            retry_dest = np.empty_like(indices)
            retry_err = ctypes.c_float(0.0)
            retry_count = lib.meshopt_simplifyWithAttributes(
                retry_dest.ctypes.data,
                indices.ctypes.data,
                n_corners,
                u_pos.ctypes.data,
                unique_count,
                12,
                u_attrs.ctypes.data,
                20,
                attr_weights.ctypes.data,
                5,
                retry_lock.ctypes.data,
                target_tris * 3,
                float(cfg.target_error),
                options | native.PERMISSIVE,
                ctypes.byref(retry_err),
            )
            if 0 < retry_count < out_index_count:
                dest = retry_dest
                out_index_count = retry_count
                res_err = retry_err
        out_indices = dest[:out_index_count]

    out_tris = out_indices.reshape(-1, 3)

    # 6. Rebuild Blender Mesh cleanly
    if len(out_tris) == 0:
        return DecimateResult(
            object_name=obj.name,
            tris_before=tris_before,
            tris_after=0,
            elapsed_sec=round(time.perf_counter() - t0, 4),
            message="Simplifier returned 0 triangles",
        )

    used_uverts, inv_used = np.unique(out_tris, return_inverse=True)
    used_pos = u_pos[used_uverts]
    pos_view = np.ascontiguousarray(used_pos).view(np.dtype((np.void, 12))).ravel()
    _, pos_first_idx, pos_inv = np.unique(pos_view, return_index=True, return_inverse=True)
    b_verts = used_pos[pos_first_idx]
    b_orig_vidx = u_orig_vidx[used_uverts[pos_first_idx]]

    tri_bverts = pos_inv[inv_used].reshape(-1, 3)

    # Deduplicate degenerate and duplicate faces before from_pydata
    seen_faces = set()
    kept_mask = np.zeros(len(tri_bverts), dtype=bool)
    for fi, (a, b, c) in enumerate(tri_bverts):
        if a == b or b == c or c == a:
            continue
        ai, bi, ci = int(a), int(b), int(c)
        key = (ai, bi, ci) if ai < bi < ci else tuple(sorted((ai, bi, ci)))
        if key in seen_faces:
            continue
        seen_faces.add(key)
        kept_mask[fi] = True

    kept_bverts = tri_bverts[kept_mask]
    kept_uverts = out_tris[kept_mask]
    kept_mats = u_mat[kept_uverts[:, 0]]
    flat_uverts = kept_uverts.ravel()

    mats = [m for m in me.materials]
    orig_name = me.name

    new_me = bpy.data.meshes.new(orig_name + "_meshopt_tmp")
    new_me.from_pydata(b_verts.tolist(), [], kept_bverts.tolist())

    for m in mats:
        new_me.materials.append(m)
    if len(kept_mats) == len(new_me.polygons):
        new_me.polygons.foreach_set("material_index", kept_mats.astype(np.int32))

    # Restore all UV layers
    for name, is_act, is_ren, arr in u_uv_layers:
        uvl = new_me.uv_layers.new(name=name)
        uvl.data.foreach_set("uv", arr[flat_uverts].ravel())
        if is_act:
            new_me.uv_layers.active = uvl
        if is_ren:
            uvl.active_render = True

    # Restore all color attributes
    for name, dtype, dom, arr in u_color_attrs:
        ca = new_me.color_attributes.new(name=name, type=dtype, domain=dom)
        if dom == "CORNER":
            ca.data.foreach_set("color", arr[flat_uverts].ravel())
        else:
            ca.data.foreach_set("color", arr[used_uverts[pos_first_idx]].ravel())
    if active_color_name and active_color_name in new_me.color_attributes:
        new_me.color_attributes.active_color = new_me.color_attributes[active_color_name]
    if render_color_name and render_color_name in new_me.color_attributes:
        new_me.color_attributes.render_color_index = new_me.color_attributes.find(render_color_name)

    # Restore normals
    if cfg.normals_mode == "PRESERVE":
        loop_norms = u_norm[flat_uverts]
        nlen = np.linalg.norm(loop_norms, axis=1, keepdims=True)
        nlen = np.where(nlen > 1e-8, nlen, 1.0)
        loop_norms = loop_norms / nlen
        new_me.polygons.foreach_set("use_smooth", np.ones(len(new_me.polygons), dtype=bool))
        new_me.normals_split_custom_set(loop_norms.tolist())
    else:
        # Smooth by angle via bmesh sharp edge marking (no context/mode dependency)
        new_me.polygons.foreach_set("use_smooth", np.ones(len(new_me.polygons), dtype=bool))
        bm = bmesh.new()
        bm.from_mesh(new_me)
        limit = math.radians(cfg.smooth_angle_deg)
        for e in bm.edges:
            if len(e.link_faces) == 2:
                e.smooth = e.calc_face_angle(0.0) <= limit
        bm.to_mesh(new_me)
        bm.free()

    new_me.update()

    # Swap mesh data and keep original datablock name
    old_me = obj.data
    obj.data = new_me
    bpy.data.meshes.remove(old_me)
    new_me.name = orig_name

    # Restore vertex group definitions and weights onto surviving vertices
    if vg_names:
        for vg_name in vg_names:
            if vg_name not in obj.vertex_groups:
                obj.vertex_groups.new(name=vg_name)
    if vg_weights and obj.vertex_groups:
        for gi, vmap in vg_weights.items():
            if gi >= len(obj.vertex_groups):
                continue
            vg = obj.vertex_groups[gi]
            for new_vi, orig_vi in enumerate(b_orig_vidx):
                w = vmap.get(int(orig_vi))
                if w is not None:
                    vg.add([new_vi], w, "REPLACE")

    elapsed = time.perf_counter() - t0
    tris_after, parts_after, biggest_after, bnd_after = compute_mesh_topology_stats(obj.data)
    total_ratio = tris_after / max(1, tris_before)
    biggest_ratio = biggest_after / max(1, biggest_before)
    maxpart_warning = (parts_before > 10) and (biggest_ratio < total_ratio * 0.5)

    return DecimateResult(
        object_name=obj.name,
        tris_before=tris_before,
        tris_after=tris_after,
        ratio=round(total_ratio, 4),
        elapsed_sec=round(elapsed, 4),
        parts_before=parts_before,
        parts_after=parts_after,
        biggest_part_before=biggest_before,
        biggest_part_after=biggest_after,
        biggest_part_ratio=round(biggest_ratio, 4),
        boundary_edges_before=bnd_before,
        boundary_edges_after=bnd_after,
        result_error=round(float(res_err.value), 6),
        uv_span=round(uv_span, 3),
        maxpart_warning=maxpart_warning,
        thin_shell_pairs_removed=ts_pairs_removed,
        thin_shell_tris_removed=ts_tris_removed,
    )
