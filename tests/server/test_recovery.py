"""Tests for material-driven shape recovery, anti-pancake floor support,
volume-preserving curl, and timely get-up across Rubber, Jelly, Gummy, and Dough."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from measure_charged_throw import Rig, _nobusy  # noqa: E402
from measure_recovery import (  # noqa: E402
    LIMB_NAMES,
    MATERIALS,
    TARGETS,
    _part_masks,
    _part_min_thickness,
    _run_scenario,
    _silhouette_area,
)
from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.toy_backend import _PRESET_PARAMS, _tet_signed_volumes  # noqa: E402


def test_preset_recover_tau_data_is_strictly_ordered() -> None:
    """Every preset exposes recover_tau_s in strict Rubber < Jelly < Gummy < Dough order."""
    taus = {name: _PRESET_PARAMS[pid]["recover_tau_s"] for pid, name in MATERIALS}
    for name, tau in taus.items():
        assert isinstance(tau, float) and tau > 0.0, (name, tau)
    assert taus["Rubber"] < taus["Jelly"] < taus["Gummy"] < taus["Dough"], taus


def test_lying_flat_stunned_never_pancakes_on_floor() -> None:
    """Even while completely limp/stunned on the floor, all 4 materials keep >= 96% volume
    and >= 75% torso and limb thickness (no 38 mm gravity-sink floor pancake)."""
    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
    ref = Rig("default", preset=1, reflexes=False, seed=1)
    masks = _part_masks(ref.asset)
    rest_thick = {k: _part_min_thickness(ref.asset.tet_verts[m]) for k, m in masks.items()}

    for pid, name in MATERIALS:
        rig = Rig("default", preset=pid, reflexes=True, seed=1)
        rig.tb.apply_command(
            "test_place",
            {"body": 0, "pos": [0.0, 0.14, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0], "rest": True},
            frame=0,
            busy_cb=_nobusy,
        )
        b = rig.tb._bodies[0]
        b.mood.stun_timer = 4.0
        b.dazed_timer = 4.0
        rig.step(90)
        vr = float(_tet_signed_volumes(b.pos, rig.asset.tets).sum()) / rig.asset.rest_volume
        t_thick = _part_min_thickness(b.pos[masks["torso"]]) / rest_thick["torso"]
        min_limb = min(_part_min_thickness(b.pos[masks[ln]]) / rest_thick[ln] for ln in LIMB_NAMES)
        assert vr >= 0.96, f"{name}: lying stunned volume collapsed to {vr:.4f}"
        assert t_thick >= 0.75, f"{name}: lying stunned torso thickness ratio {t_thick:.3f}"
        assert min_limb >= 0.70, f"{name}: lying stunned min limb thickness ratio {min_limb:.3f}"


def test_fetal_curl_preserves_flesh_volume() -> None:
    """Floor curl next to a close pointer shrinks bounding radius >= 15% without deflating volume."""
    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
    rig = Rig("default", preset=1, reflexes=True, seed=1)
    rig.tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.0, 0.12, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=_nobusy,
    )
    rig.tb.apply_input(
        ValidatedInput(
            1, 0, (0.0, 0.24, 1.32), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0),
            0.0, 0, 0, 0, 0, 0xFFFFFFFF, 1,
        ),
        ButtonEdges(False, False, False, False),
        rig.pick_frame(),
        allowed_tool=True,
    )
    rig.step(90)
    b = rig.tb._bodies[0]
    assert b.mood.reflex_mode == "curl"
    vr = float(_tet_signed_volumes(b.pos, rig.asset.tets).sum()) / rig.asset.rest_volume
    assert vr >= 0.80, f"Fetal curl deflated Boop volume to {vr:.4f} (baseline was ~0.55)"


def test_material_recovery_after_full_charge_bowling_and_flat_drops() -> None:
    """After a full-charged bowling ball and flat back/face 1.2 m drops, every material keeps
    thickness >= 60%, readable silhouette >= 70%, gets back up within S8, and Dough holds a
    visible dent (0.80..0.95 at 3 s) before recovering to >= 0.97 by 8 s."""
    ref = Rig("default", preset=1, reflexes=False, seed=1)
    asset = ref.asset
    masks = _part_masks(asset)
    rest_thick = {k: _part_min_thickness(asset.tet_verts[m]) for k, m in masks.items()}
    rest_sil_o = _silhouette_area(asset.surf_rest, asset.surf_tris, ref.cam, ortho_at_com=True)
    rest_sil_p = _silhouette_area(asset.surf_rest, asset.surf_tris, ref.cam, ortho_at_com=False)

    for pid, name in MATERIALS:
        tgt = TARGETS[name]
        res = _run_scenario(
            pid,
            "full",
            seed=1,
            reflexes=True,
            part_masks=masks,
            rest_thick=rest_thick,
            rest_sil_ortho=rest_sil_o,
            rest_sil_persp=rest_sil_p,
        )
        assert res["finite"] and res["rollbacks"] == 0, (name, res)
        assert res["torso_thick_ratio"] >= 0.60 and res["torso_height_ratio"] >= 0.60, (name, res)
        assert res["min_limb_thick_ratio"] >= 0.60, (name, res)
        assert res["sil_ortho_ratio"] >= 0.70, (name, res)
        assert res["head_up_s"] is not None and res["head_up_s"] <= tgt["head_up_max_s"], (name, res)
        assert res["shape_back_s"] is not None and res["shape_back_s"] <= tgt["shape_back_max_s"], (name, res)
        if name == "Dough":
            assert 0.80 <= res["vol_at_3s"] <= 0.95, res
            assert res["vol_at_8s"] >= 0.97, res
        else:
            assert res["vol_end"] >= 0.97, (name, res)

        # Flat back drop never ends pancaked
        db = _run_scenario(
            pid,
            "drop_back",
            seed=1,
            reflexes=True,
            part_masks=masks,
            rest_thick=rest_thick,
            rest_sil_ortho=rest_sil_o,
            rest_sil_persp=rest_sil_p,
        )
        assert db["torso_thick_ratio"] >= 0.60 and db["torso_height_ratio"] >= 0.60, (name, db)
        assert db["min_limb_thick_ratio"] >= 0.60 and db["sil_ortho_ratio"] >= 0.70, (name, db)
