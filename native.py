# -*- coding: utf-8 -*-
"""ctypes wrapper for zeux/meshoptimizer v1.3 native DLL."""

import ctypes
import os
from typing import Optional

# meshopt_Simplify* option flags (meshoptimizer.h v1.3)
LOCK_BORDER = 1 << 0
SPARSE = 1 << 1
ERROR_ABSOLUTE = 1 << 2
PRUNE = 1 << 3
REGULARIZE = 1 << 4
PERMISSIVE = 1 << 5
REGULARIZE_LIGHT = 1 << 6
PRESERVE_FOLDS = 1 << 7
ERROR_CLAMPED = 1 << 8

# meshopt_SimplifyVertex_* per-vertex lock flags
VERTEX_LOCK = 1 << 0
VERTEX_PROTECT = 1 << 1
VERTEX_PRIORITY = 1 << 2

_LIB_CACHE: Optional[ctypes.CDLL] = None


def default_dll_path() -> str:
    env_path = os.environ.get("MESHOPT_DECIMATE_DLL")
    if env_path and os.path.isfile(env_path):
        return env_path
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "meshoptimizer.dll")


def load_library(dll_path: Optional[str] = None) -> ctypes.CDLL:
    global _LIB_CACHE
    if _LIB_CACHE is not None and dll_path is None:
        return _LIB_CACHE

    path = dll_path or default_dll_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(f"meshoptimizer.dll not found at: {path}")

    lib = ctypes.CDLL(path)

    lib.meshopt_generateVertexRemap.argtypes = [
        ctypes.c_void_p,  # destination
        ctypes.c_void_p,  # indices (NULL for unindexed)
        ctypes.c_size_t,  # index_count
        ctypes.c_void_p,  # vertices
        ctypes.c_size_t,  # vertex_count
        ctypes.c_size_t,  # vertex_size
    ]
    lib.meshopt_generateVertexRemap.restype = ctypes.c_size_t

    lib.meshopt_simplify.argtypes = [
        ctypes.c_void_p,  # destination
        ctypes.c_void_p,  # indices
        ctypes.c_size_t,  # index_count
        ctypes.c_void_p,  # vertex_positions
        ctypes.c_size_t,  # vertex_count
        ctypes.c_size_t,  # vertex_positions_stride
        ctypes.c_size_t,  # target_index_count
        ctypes.c_float,   # target_error
        ctypes.c_uint,    # options
        ctypes.c_void_p,  # result_error
    ]
    lib.meshopt_simplify.restype = ctypes.c_size_t

    lib.meshopt_simplifyWithAttributes.argtypes = [
        ctypes.c_void_p,  # destination
        ctypes.c_void_p,  # indices
        ctypes.c_size_t,  # index_count
        ctypes.c_void_p,  # vertex_positions
        ctypes.c_size_t,  # vertex_count
        ctypes.c_size_t,  # vertex_positions_stride
        ctypes.c_void_p,  # vertex_attributes
        ctypes.c_size_t,  # vertex_attributes_stride
        ctypes.c_void_p,  # attribute_weights
        ctypes.c_size_t,  # attribute_count
        ctypes.c_void_p,  # vertex_lock
        ctypes.c_size_t,  # target_index_count
        ctypes.c_float,   # target_error
        ctypes.c_uint,    # options
        ctypes.c_void_p,  # result_error
    ]
    lib.meshopt_simplifyWithAttributes.restype = ctypes.c_size_t

    if hasattr(lib, "meshopt_simplifyWithUpdate"):
        lib.meshopt_simplifyWithUpdate.argtypes = [
            ctypes.c_void_p,  # indices (in-place)
            ctypes.c_size_t,  # index_count
            ctypes.c_void_p,  # vertex_positions (in-place)
            ctypes.c_size_t,  # vertex_count
            ctypes.c_size_t,  # vertex_positions_stride
            ctypes.c_void_p,  # vertex_attributes (in-place)
            ctypes.c_size_t,  # vertex_attributes_stride
            ctypes.c_void_p,  # attribute_weights
            ctypes.c_size_t,  # attribute_count
            ctypes.c_void_p,  # vertex_lock
            ctypes.c_size_t,  # target_index_count
            ctypes.c_float,   # target_error
            ctypes.c_uint,    # options
            ctypes.c_void_p,  # result_error
        ]
        lib.meshopt_simplifyWithUpdate.restype = ctypes.c_size_t

    if dll_path is None:
        _LIB_CACHE = lib
    return lib
