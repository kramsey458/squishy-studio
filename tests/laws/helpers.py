"""Small helpers shared by the law-kit tests."""
import numpy as np


def rotation(axis, angle) -> np.ndarray:
    axis = np.asarray(axis, np.float64)
    axis = axis / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def block_mesh(nx=5, ny=3, nz=3, h=0.02):
    """A box of (nx-1)(ny-1)(nz-1) cubes, each cut into 6 tets along its main diagonal
    (the 96-tet block of the research lab's plastic test with the defaults)."""
    g = np.stack(np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij"), -1).reshape(-1, 3)
    verts = g * h
    idx = lambda i, j, k: (i * ny + j) * nz + k  # noqa: E731
    perms = [(0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)]
    tets = []
    for i in range(nx - 1):
        for j in range(ny - 1):
            for k in range(nz - 1):
                for p in perms:
                    c = np.array([i, j, k])
                    path = [c.copy()]
                    for ax in p:
                        c = c.copy()
                        c[ax] += 1
                        path.append(c)
                    t = [idx(*q) for q in path]
                    d = np.linalg.det(np.stack([verts[t[a]] - verts[t[0]] for a in (1, 2, 3)], -1))
                    tets.append(t if d > 0 else [t[0], t[2], t[1], t[3]])
    return verts.astype(np.float64), np.array(tets, np.int64)


class LinearModel:
    """M x'' = -K x + f on 3N degrees of freedom: a chain of springs between N points (stiffness
    in each axis), optional anchor springs, and gravity. Exact solution by modes."""

    def __init__(self, n_points=4, anchored=True, seed=7):
        rng = np.random.default_rng(seed)
        L = np.zeros((n_points, n_points))
        for i in range(n_points - 1):
            k = 4.0 + 2.0 * rng.random()
            L[i, i] += k
            L[i + 1, i + 1] += k
            L[i, i + 1] -= k
            L[i + 1, i] -= k
        if anchored:
            L += np.diag(0.5 + 1.0 * rng.random(n_points))
        self.K = np.kron(L, np.eye(3))
        m = 0.5 + rng.random(n_points)
        self.m = np.repeat(m, 3)
        self.f = np.zeros(3 * n_points)
        self.f[1::3] = -9.81 * m
        self.x0 = rng.normal(size=3 * n_points) * 0.05
        self.v0 = rng.normal(size=3 * n_points) * 0.2
        self.anchored = anchored

    def solve(self, s):
        """Solver of eq. (1) of laws.time_stepping: (M / h^2 + K) x = M target / h^2 + f."""
        A = np.diag(self.m / s.h ** 2) + self.K
        return np.linalg.solve(A, self.m * s.target / s.h ** 2 + self.f)

    def exact(self, t):
        xeq = np.linalg.solve(self.K, self.f)
        s = 1.0 / np.sqrt(self.m)
        w2, Q = np.linalg.eigh(s[:, None] * self.K * s[None, :])
        w = np.sqrt(w2)
        z0 = Q.T @ ((self.x0 - xeq) / s)
        zd = Q.T @ (self.v0 / s)
        z = np.cos(w * t) * z0 + np.sin(w * t) / w * zd
        zv = -w * np.sin(w * t) * z0 + np.cos(w * t) * zd
        return xeq + s * (Q @ z), s * (Q @ zv)
