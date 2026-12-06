# Changes to the vendored NeDO source

Source: `github.com/zhojyu/nedo` at commit
`d8584335350e9171096d852378e55f47f60b82b8` (short `d858433`), Apache-2.0.
The files were written with `git archive` of that commit. There is no nested
`.git` folder.

## Files left out

| Path | Reason |
|---|---|
| `assets/teaser.jpg` | A picture for the upstream README. The game does not use it. The link to it in `README.md` is therefore broken here. |

The example data (`nedo-examples`, a separate download) and the paper are not
part of the upstream repository and are not vendored.

## Files added

| Path | Reason |
|---|---|
| `PATCHES.md` | This list. |

## Files changed

None. Every other file is byte-identical to the pinned commit. Checkpoint
`checkpoints/2026-12-05.pt` has sha256
`2be06733c735120e89ad008b1a79e216290a3026db9b83d5cb6389e06b3c498f`.

To check: `python scripts/verify_vendor.py`. It compares every file here with
`requirements/nedo-vendor.sha256`, the sha256 list of the pinned commit. That
list was written from a clone of upstream, not from this folder. A file
changed on purpose goes in the table above and in `PATCHED` in that script.
