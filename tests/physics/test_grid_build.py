"""The grid build of a self-contact refresh (``SimSettings.grid_side`` and
``grid_sort``; third_party/nedo/PATCHES.md, attempt 4 of M1). A smaller table
and the counting-sort scatter must give the same pairs as the build of the
release. GPU tests: they are skipped where CUDA is absent."""
import numpy as np
import pytest

from physics import scenes as S
from physics.meshes import tet_ball
from physics.sim import SimSettings, make_sim

pytestmark = pytest.mark.gpu

BUILDS = ((64, "stable"), (32, "stable"), (64, "scatter"), (32, "scatter"), (16, "scatter"), (8, "scatter"))


def _settings(**changes) -> SimSettings:
    base = dict(iterations=10, query_radius=0.020, filter_rings=1, body_contact_stiffness=1.0e4,
                young_modulus=30000.0, graph_pair_reserve=(1 << 15, 1 << 16))
    return SimSettings().with_(**{**base, **changes})


def _pair_sets(sim, positions, side, sort):
    """The pairs of one detection as two sorted arrays of keys."""
    import torch

    detector = sim.solver.detector
    detector.grid_log_side = side.bit_length() - 1
    detector.grid_scatter = sort == "scatter"
    detector.query_key = None                           # a new query: it reads the two values above
    pairs = detector.detect(positions, sim.settings.query_radius, capture=False)
    assert detector.captured_query.scatter == (sort == "scatter")
    assert detector.captured_query.log_side == side.bit_length() - 1
    big = 1 << 24
    vt = pairs.vertex_ids.to(torch.int64) * big + pairs.face_ids.to(torch.int64)
    low = torch.minimum(pairs.edge_a, pairs.edge_b).to(torch.int64)
    high = torch.maximum(pairs.edge_a, pairs.edge_b).to(torch.int64)
    return vt.sort().values.cpu().numpy(), (low * big + high).sort().values.cpu().numpy()


def _folded(sim, offset):
    """The rest shape pressed flat to 30% along z and bent, so that far parts of the surface come inside the
    query radius, and moved by ``offset`` (a table that wraps must not care where the body is)."""
    import torch

    rest = sim.state.positions.clone()
    centre = rest.mean(0)
    local = rest - centre
    local[:, 2] *= 0.3
    local[:, 1] += 0.8 * local[:, 0] ** 2 / max(float(local[:, 0].abs().max()), 1e-6)
    return (local + centre + torch.tensor(offset, dtype=rest.dtype, device=rest.device)).contiguous()


@pytest.mark.parametrize("offset", [(0.0, 0.0, 0.0), (-37.3, 12.9, 4.1)])
def test_every_grid_build_gives_the_same_pairs(warp_device, offset):
    settings = _settings()
    sim = make_sim(S.proxy_scene("T1", tet_ball(radius=0.12, levels=3), settings, analytic=True), settings)
    positions = _folded(sim, offset)
    reference = _pair_sets(sim, positions, *BUILDS[0])
    assert len(reference[0]) > 500 and len(reference[1]) > 500, [len(part) for part in reference]
    for side, sort in BUILDS[1:]:
        vt, ee = _pair_sets(sim, positions, side, sort)
        assert np.array_equal(vt, reference[0]), (side, sort, len(vt), len(reference[0]))
        assert np.array_equal(ee, reference[1]), (side, sort, len(ee), len(reference[1]))
        assert len(np.unique(vt)) == len(vt) and len(np.unique(ee)) == len(ee)


def test_a_throw_runs_the_same_with_the_scatter_build(warp_device):
    """The solver of the game with the small table and the scatter: the graph uses them, and a throw at a wall
    ends where the build of the release puts it."""
    ends = []
    for side, sort in ((64, "stable"), (32, "scatter")):
        settings = _settings(grid_side=side, grid_sort=sort)
        scene = S.proxy_scene("T3", tet_ball(radius=0.12, levels=2), settings, speed=6.0, analytic=True)
        sim = make_sim(scene, settings)
        for _ in range(45):
            sim.step(settings.substeps())
        assert sim.is_finite()
        query = sim.solver.iteration_graph.query
        assert query.scatter == (sort == "scatter") and query.log_side == side.bit_length() - 1
        mass = sim.vertex_mass.double().cpu().numpy()
        ends.append((mass[:, None] * sim.positions.double().cpu().numpy()).sum(0) / mass.sum())
    assert np.linalg.norm(ends[0] - ends[1]) < 0.01, ends


def test_a_wrong_grid_setting_is_refused(warp_device):
    for changes in (dict(grid_side=48), dict(grid_side=128), dict(grid_sort="quick")):
        settings = _settings(**changes)
        with pytest.raises(ValueError):
            make_sim(S.proxy_scene("T1", tet_ball(radius=0.12, levels=2), _settings(), analytic=True), settings)
