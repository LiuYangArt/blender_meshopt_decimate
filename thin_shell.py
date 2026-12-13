# -*- coding: utf-8 -*-
"""Geometry-driven thin-shell (Solidify / Marvelous Designer) backface & rim stripper.

Headless-safe (no bpy.ops calls): operates purely on bmesh + Mesh data in world space,
preserving object transforms, UV layers, color attributes, and material slots.
"""

from dataclasses import dataclass
import math
import time
from typing import Dict, List, Optional, Set, Tuple

import bpy
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree


_FRONT_AXIS_VECTORS: Dict[str, Vector] = {
    "-Y": Vector((0.0, -1.0, 0.0)),
    "+Y": Vector((0.0, 1.0, 0.0)),
    "-X": Vector((-1.0, 0.0, 0.0)),
    "+X": Vector((1.0, 0.0, 0.0)),
    "+Z": Vector((0.0, 0.0, 1.0)),
    "-Z": Vector((0.0, 0.0, -1.0)),
}


@dataclass
class ThinShellResult:
    tris_before: int = 0
    tris_after: int = 0
    pairs_found: int = 0
    rims_dropped: int = 0
    faces_removed: int = 0
    elapsed_sec: float = 0.0
    strategy: str = "none"


def _partition_faces(
    bm: bmesh.types.BMesh,
    use_uv_seams: bool,
    sharp_rad: float,
) -> Tuple[List[int], List[List[bmesh.types.BMFace]]]:
    uv_layer = bm.loops.layers.uv.active if use_uv_seams else None
    n_faces = len(bm.faces)
    patch_of_face = [-1] * n_faces
    patches: List[List[bmesh.types.BMFace]] = []

    for f0 in bm.faces:
        if patch_of_face[f0.index] != -1:
            continue
        pid = len(patches)
        stack = [f0]
        patch_of_face[f0.index] = pid
        pfaces: List[bmesh.types.BMFace] = []
        while stack:
            f = stack.pop()
            pfaces.append(f)
            for loop in f.loops:
                e = loop.edge
                if len(e.link_faces) != 2:
                    continue
                f2 = e.link_faces[0] if e.link_faces[1] == f else e.link_faces[1]
                if patch_of_face[f2.index] != -1:
                    continue
                if uv_layer is not None:
                    u1 = {l2.vert.index: l2[uv_layer].uv for l2 in f.loops if l2.vert in e.verts}
                    u2 = {l2.vert.index: l2[uv_layer].uv for l2 in f2.loops if l2.vert in e.verts}
                    if any((u1[k] - u2[k]).length > 1e-4 for k in u1 if k in u2):
                        continue
                else:
                    if e.calc_face_angle(0.0) > sharp_rad:
                        continue
                patch_of_face[f2.index] = pid
                stack.append(f2)
        patches.append(pfaces)

    return patch_of_face, patches


def _find_shell_pairs(
    bm: bmesh.types.BMesh,
    patch_of_face: List[int],
    patches: List[List[bmesh.types.BMFace]],
    face_centers_w: List[Vector],
    face_normals_w: List[Vector],
    face_areas_w: List[float],
    kd: KDTree,
    max_thickness: float,
) -> Tuple[List[Tuple[int, int]], List[float], List[Vector], List[Vector], Vector]:
    p_area: List[float] = []
    p_centroid: List[Vector] = []
    p_avgn: List[Vector] = []
    total_area = 0.0
    mesh_center = Vector((0.0, 0.0, 0.0))

    for pfaces in patches:
        area = 0.0
        csum = Vector((0.0, 0.0, 0.0))
        nsum = Vector((0.0, 0.0, 0.0))
        for f in pfaces:
            a = face_areas_w[f.index]
            area += a
            csum += face_centers_w[f.index] * a
            nsum += face_normals_w[f.index] * a
        p_area.append(area)
        c = csum / max(area, 1e-12)
        p_centroid.append(c)
        p_avgn.append(nsum.normalized() if nsum.length > 1e-12 else Vector((0.0, 0.0, 1.0)))
        total_area += area
        mesh_center += c * area
    mesh_center /= max(total_area, 1e-12)

    max_patch_area = max(p_area) if p_area else 0.0
    min_sheet_area = max(1e-5, max_patch_area * 0.03)

    pair_votes: Dict[int, int] = {}
    for pid, pfaces in enumerate(patches):
        if len(pfaces) < 4 or p_area[pid] < min_sheet_area:
            continue
        step = max(1, len(pfaces) // 200)
        sampled = pfaces[::step]
        hits: Dict[int, int] = {}
        for f in sampled:
            c = face_centers_w[f.index]
            n = face_normals_w[f.index]
            for _co, fi2, _dist in kd.find_range(c, max_thickness):
                pid2 = patch_of_face[fi2]
                if pid2 == pid or p_area[pid2] < min_sheet_area:
                    continue
                if face_normals_w[fi2].dot(n) < -0.65:
                    hits[pid2] = hits.get(pid2, 0) + 1
                    break
        if hits:
            best_pid2, best_cnt = max(hits.items(), key=lambda kv: kv[1])
            if best_cnt / len(sampled) >= 0.55:
                pair_votes[pid] = best_pid2

    paired: Set[int] = set()
    shell_pairs: List[Tuple[int, int]] = []
    for a, b in pair_votes.items():
        if a in paired or b in paired:
            continue
        if pair_votes.get(b) == a:
            area_ratio = min(p_area[a], p_area[b]) / max(p_area[a], p_area[b], 1e-12)
            if area_ratio >= 0.75:
                paired.add(a)
                paired.add(b)
                shell_pairs.append((a, b))

    return shell_pairs, p_area, p_centroid, p_avgn, mesh_center


def strip_thin_shell_backfaces(
    obj: bpy.types.Object,
    max_thickness: float = 0.006,
    rim_area_ratio: float = 0.08,
    sharp_angle_deg: float = 75.0,
    front_axis: str = "-Y",
) -> ThinShellResult:
    """Detect and strip opposite-normal thin double-shell backfaces and Solidify rim strips in-place.

    Pass 1 partitions by UV seams (ideal for Marvelous Designer / ArchViz cloth without shattering creases).
    If Pass 1 finds no pairs (e.g. Blender Solidify modifier where UVs were not split across the rim),
    Pass 2 falls back to sharp dihedral angle partitioning (`sharp_angle_deg`).
    If neither pass finds thin-shell pairs within `max_thickness` (meters in world space), the mesh is untouched.
    """
    t0 = time.perf_counter()
    if obj is None or obj.type != "MESH" or obj.data is None:
        return ThinShellResult()

    me: bpy.types.Mesh = obj.data
    tris_before = sum(len(p.vertices) - 2 for p in me.polygons)
    if tris_before < 8 or max_thickness <= 0.0:
        return ThinShellResult(tris_before=tris_before, tris_after=tris_before)

    mw = obj.matrix_world.copy()
    det = abs(mw.to_3x3().determinant())
    if det < 1e-18:
        return ThinShellResult(tris_before=tris_before, tris_after=tris_before)
    mw_n = mw.to_3x3().inverted_safe().transposed()
    scale_area = det ** (2.0 / 3.0)

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    n_faces = len(bm.faces)
    if n_faces < 8:
        bm.free()
        return ThinShellResult(tris_before=tris_before, tris_after=tris_before)

    face_centers_w = [mw @ f.calc_center_median() for f in bm.faces]
    face_normals_w = [(mw_n @ f.normal).normalized() for f in bm.faces]
    face_areas_w = [f.calc_area() * scale_area for f in bm.faces]

    kd = KDTree(n_faces)
    for i, c in enumerate(face_centers_w):
        kd.insert(c, i)
    kd.balance()

    sharp_rad = math.radians(sharp_angle_deg)
    has_uv = bm.loops.layers.uv.active is not None

    strategy = "none"
    shell_pairs: List[Tuple[int, int]] = []
    patch_of_face: List[int] = []
    patches: List[List[bmesh.types.BMFace]] = []
    p_area: List[float] = []
    p_centroid: List[Vector] = []
    p_avgn: List[Vector] = []
    mesh_center = Vector((0.0, 0.0, 0.0))

    if has_uv:
        pof_uv, pts_uv = _partition_faces(bm, use_uv_seams=True, sharp_rad=sharp_rad)
        sp_uv, pa_uv, pc_uv, pn_uv, mc_uv = _find_shell_pairs(
            bm, pof_uv, pts_uv, face_centers_w, face_normals_w, face_areas_w, kd, max_thickness
        )
        if sp_uv:
            strategy = "uv_islands"
            patch_of_face, patches = pof_uv, pts_uv
            shell_pairs, p_area, p_centroid, p_avgn, mesh_center = sp_uv, pa_uv, pc_uv, pn_uv, mc_uv

    if not shell_pairs:
        pof_sh, pts_sh = _partition_faces(bm, use_uv_seams=False, sharp_rad=sharp_rad)
        sp_sh, pa_sh, pc_sh, pn_sh, mc_sh = _find_shell_pairs(
            bm, pof_sh, pts_sh, face_centers_w, face_normals_w, face_areas_w, kd, max_thickness
        )
        if sp_sh:
            strategy = "sharp_edges"
            patch_of_face, patches = pof_sh, pts_sh
            shell_pairs, p_area, p_centroid, p_avgn, mesh_center = sp_sh, pa_sh, pc_sh, pn_sh, mc_sh

    if not shell_pairs:
        bm.free()
        return ThinShellResult(
            tris_before=tris_before,
            tris_after=tris_before,
            elapsed_sec=round(time.perf_counter() - t0, 4),
            strategy="none",
        )

    # Select which side to keep for each detected thin-shell pair
    front_pref = _FRONT_AXIS_VECTORS.get(front_axis, _FRONT_AXIS_VECTORS["-Y"])
    max_patch_area = max(p_area) if p_area else 0.0
    pair_mids = [(a, b, (p_centroid[a] + p_centroid[b]) * 0.5) for a, b in shell_pairs]
    small_mids = [m for a, b, m in pair_mids if max(p_area[a], p_area[b]) < max_patch_area * 0.5]
    pocket_center = sum(small_mids, Vector((0.0, 0.0, 0.0))) / len(small_mids) if small_mids else mesh_center

    keep_pids: Set[int] = set()
    drop_pids: Set[int] = set()

    for a, b, mid in pair_mids:
        aa, ab = p_area[a], p_area[b]
        na, nb = p_avgn[a], p_avgn[b]
        is_main = max(aa, ab) >= max_patch_area * 0.5

        if abs(aa - ab) / max(aa, ab, 1e-12) > 0.015:
            keep, drop = (a, b) if aa > ab else (b, a)
        elif is_main:
            keep, drop = (a, b) if na.dot(front_pref) >= nb.dot(front_pref) else (b, a)
        else:
            out_v = mid - pocket_center
            sa, sb = out_v.dot(na), out_v.dot(nb)
            if abs(sa - sb) > 0.005:
                keep, drop = (a, b) if sa > sb else (b, a)
            else:
                keep, drop = (a, b) if na.dot(front_pref) >= nb.dot(front_pref) else (b, a)

        keep_pids.add(keep)
        drop_pids.add(drop)

    # Identify and drop thin Solidify rim/cap strips bridging or detached from paired shells
    adj: Dict[int, Set[int]] = {i: set() for i in range(len(patches))}
    for e in bm.edges:
        if len(e.link_faces) == 2:
            p1 = patch_of_face[e.link_faces[0].index]
            p2 = patch_of_face[e.link_faces[1].index]
            if p1 != p2:
                adj[p1].add(p2)
                adj[p2].add(p1)

    max_keep_area = max((p_area[k] for k in keep_pids), default=0.0)
    rims_dropped = 0
    for pid, pfaces in enumerate(patches):
        if pid in keep_pids or pid in drop_pids:
            continue
        neighbors = adj[pid]
        touches_pair = bool(neighbors & (keep_pids | drop_pids))
        ref_area = max(
            (p_area[n] for n in neighbors if n in keep_pids or n in drop_pids),
            default=max_keep_area,
        )
        is_rim = touches_pair and p_area[pid] < ref_area * rim_area_ratio
        is_detached_rim = (not touches_pair) and p_area[pid] < min(0.02, max_keep_area * 0.02)
        if is_rim or is_detached_rim:
            drop_pids.add(pid)
            rims_dropped += 1

    faces_to_del = [f for pid in drop_pids for f in patches[pid]]
    faces_removed = len(faces_to_del)
    if faces_to_del:
        bmesh.ops.delete(bm, geom=faces_to_del, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    bm.normal_update()
    bm.to_mesh(me)
    bm.free()

    # Clear stale custom split normals without bpy.ops and ensure smooth shading on surviving cloth
    custom_norm_attr = me.attributes.get("custom_normal")
    if custom_norm_attr is not None:
        me.attributes.remove(custom_norm_attr)
    if len(me.polygons) > 0:
        me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), dtype=bool))
    me.update()

    tris_after = sum(len(p.vertices) - 2 for p in me.polygons)
    return ThinShellResult(
        tris_before=tris_before,
        tris_after=tris_after,
        pairs_found=len(shell_pairs),
        rims_dropped=rims_dropped,
        faces_removed=faces_removed,
        elapsed_sec=round(time.perf_counter() - t0, 4),
        strategy=strategy,
    )
