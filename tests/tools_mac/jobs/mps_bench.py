"""Small-network training speed on the Apple GPU (mps) against the CPU: a test job for the Mac lab.

A plain MLP learns a fixed random smooth function of synthetic inputs (regression, Adam, MSE). The main run trains the
tiny network for --main-s seconds on mps and --cpu-s seconds on the CPU. A sweep then times larger networks and
batches for --sweep-s seconds each, on both devices. The numbers: optimizer steps a second, samples a second, the
final loss, and the peak memory (process RSS, and the MPS driver memory).

    python mps_bench.py --main-s 120 --cpu-s 60 --sweep-s 15 --out out/mps.json
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time

import torch
import torch.nn as nn


def peak_rss_mb() -> float | None:
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(r / 1048576 if sys.platform == "darwin" else r / 1024, 1)
    except ImportError:
        return None


def mlp(d_in: int, width: int, depth: int, d_out: int) -> nn.Module:
    layers, d = [], d_in
    for _ in range(depth):
        layers += [nn.Linear(d, width), nn.SiLU()]
        d = width
    layers.append(nn.Linear(d, d_out))
    return nn.Sequential(*layers)


def sync(dev: str) -> None:
    if dev == "mps":
        torch.mps.synchronize()


def train(dev: str, width: int, depth: int, batch: int, seconds: float, d_in: int = 64, d_out: int = 16,
          seed: int = 0) -> dict:
    g = torch.Generator().manual_seed(seed)
    w_true = torch.randn(d_in, d_out, generator=g) / d_in ** 0.5
    net = mlp(d_in, width, depth, d_out).to(dev)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    n_params = sum(p.numel() for p in net.parameters())
    # A pool of synthetic batches on the device, so the timing is the training and not the host copy.
    pool = []
    for _ in range(8):
        x = torch.randn(batch, d_in, generator=g)
        pool.append((x.to(dev), torch.sin(x @ w_true).to(dev)))
    for i in range(5):                                   # warm-up (kernels, allocator)
        x, y = pool[i % 8]
        loss = nn.functional.mse_loss(net(x), y)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
    sync(dev)
    steps, t0 = 0, time.perf_counter()
    first_loss = None
    while True:
        x, y = pool[steps % 8]
        loss = nn.functional.mse_loss(net(x), y)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        steps += 1
        if steps % 50 == 0:
            sync(dev)
            if first_loss is None:
                first_loss = float(loss)
            if time.perf_counter() - t0 >= seconds:
                break
    sync(dev)
    dt = time.perf_counter() - t0
    out = {"device": dev, "width": width, "depth": depth, "batch": batch, "params": n_params, "seconds": round(dt, 2),
           "steps": steps, "steps_per_s": round(steps / dt, 1), "samples_per_s": round(steps * batch / dt),
           "loss_at_50": round(first_loss, 5) if first_loss is not None else None, "loss_end": round(float(loss), 5),
           "peak_rss_mb": peak_rss_mb()}
    if dev == "mps":
        out["mps_driver_mb"] = round(torch.mps.driver_allocated_memory() / 1048576, 1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--main-s", type=float, default=120.0)
    ap.add_argument("--cpu-s", type=float, default=60.0)
    ap.add_argument("--sweep-s", type=float, default=15.0)
    ap.add_argument("--out", default="out/mps.json")
    a = ap.parse_args()
    threads = int(os.environ.get("BOOP_THREADS", "0") or 0)
    if threads:
        torch.set_num_threads(threads)
    devices = ["mps"] if torch.backends.mps.is_available() else []
    devices.append("cpu")
    rep = {"host": platform.platform(), "python": sys.version.split()[0], "torch": torch.__version__,
           "mps_available": torch.backends.mps.is_available(), "cpu_threads": torch.get_num_threads(),
           "main": [], "sweep": []}
    print(json.dumps({k: rep[k] for k in ("torch", "mps_available", "cpu_threads")}), flush=True)
    # The main run: a tiny network (3 x 256, about 150 k parameters), batch 1024.
    for dev in devices:
        r = train(dev, 256, 3, 1024, a.main_s if dev == "mps" else a.cpu_s)
        rep["main"].append(r)
        print(json.dumps(r), flush=True)
    # The sweep: what size is still worth the GPU.
    for width, depth, batch in ((256, 3, 256), (256, 3, 8192), (1024, 4, 1024), (2048, 4, 4096)):
        for dev in devices:
            r = train(dev, width, depth, batch, a.sweep_s)
            rep["sweep"].append(r)
            print(json.dumps(r), flush=True)
    rep["peak_rss_mb"] = peak_rss_mb()
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
