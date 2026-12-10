# Wire protocol, version 1

**Status: LOCKED on 2026-12-06.** This file is the contract between the server
and the client. Neither side changes it alone. A change is proposed to the
orchestrator, who edits this file. The compatibility rules in §1.5 say which
changes need a new version byte.

One Python process in WSL2 does all physics. One browser page draws and plays
sound. They talk over one WebSocket on the loopback interface. Scripted tests
use exactly the same client-to-server messages as the browser.

The draft was reviewed once by an independent reviewer before the lock
(12 must-fix and 13 smaller findings, all taken).

## 1. Transport and common rules

### 1.1 Transport

| Item | Rule |
|---|---|
| HTTP | The server serves the client files at `/` and a health document at `/healthz` (JSON: `status`, `phase`, `progress`, `pid`, `port`, `protocol`, `build`). Client files are served with `Cache-Control: no-cache`. |
| Static files | Only files under the client directory. The resolved path is checked. No directory listing. No symlinks followed. |
| WebSocket | `ws://127.0.0.1:<port>/ws`. Binary messages only, one protocol message per WebSocket message. The client sets `binaryType = "arraybuffer"`. |
| Bind | Exactly `127.0.0.1`. Never `0.0.0.0`, and not the name `localhost`. Default port **47800**. A server start tries, in order: the port in `runs/server.json` if that file's PID is dead, 47800, then a free port. It writes the real one to `runs/server.json` (`pid`, `port`, `started`). The launcher opens `http://127.0.0.1:<port>/`. If the port changed after a restart, the launcher opens the new address. |
| Host | Every HTTP request and WebSocket handshake whose `Host` header is not `localhost:<port>` or `127.0.0.1:<port>` gets HTTP 403. |
| Origin | The handshake is refused with HTTP 403 unless `Origin` is `http://localhost:<port>` or `http://127.0.0.1:<port>`. `Origin: null` is always refused. A *missing* header is accepted only when the server was started with `--allow-no-origin` (scripted tests). The launcher never passes `--allow-no-origin` or `--test-commands`. |
| Limits | Inbound message ≤ 64 KiB. `INPUT` ≥ 72 bytes. `COMMAND` JSON ≤ 16 KiB. At most 240 client messages per second. A breach closes with code 4004. |
| Validation | Every float from the client must be finite. `ray_dir` and `cam_forward` are renormalised; a length under 0.5 drops the `INPUT`. `depth_offset` is clamped to ±3 m, and command values to their ranges. A rejected value never reaches the solver. |
| Clients | One controlling client at a time. A new connection replaces the old one, which is closed with code 4001. |
| Idle | While no client is connected the simulation pauses (the GPU is shared), and the pause is logged. |
| Byte order | Little-endian everywhere. |
| Alignment | Every numeric array starts at an offset that is a multiple of 4 from the start of the message, so the client can view it in place as a typed array. The two f64 fields sit on multiples of 8. Padding bytes are zero. |
| Units | Metres, seconds, kilograms, newtons. Right-handed, **Y up**. The room is centred on x = z = 0 with its floor at y = 0. Its box is `HELLO.room` and does not change during the session. The default room is x ∈ [−1.2, 1.2], y ∈ [0, 1.5], z ∈ [−0.8, 0.8]. The buddy faces +Z at rest. Its left is +X. The default camera looks toward −Z. |
| Quaternions | Order x, y, z, w. Unit length. They turn local coordinates into world coordinates. |

### 1.2 Message header (4 bytes, every message, both directions)

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | `version` | Protocol version. This document: **1**. A receiver that sees another value closes with code 4002. |
| 1 | u8 | `type` | Message type, see below. |
| 2 | u16 | `flags` | Per-type flags. Unused bits are zero. |

### 1.3 Message types

| Type | Name | Direction | Payload | When |
|---|---|---|---|---|
| 0x01 | `HELLO` | S→C | JSON | Once, first message after connect. |
| 0x02 | `TOPOLOGY` | S→C | binary | After `HELLO`, and whenever the surface changes and no diff is sent. |
| 0x03 | `SNAPSHOT` | S→C | binary | Once per tick. |
| 0x04 | `TOPO_DIFF` | S→C | binary | Optional, in place of `TOPOLOGY` for a small change. |
| 0x05 | `VERTEX_ATTR` | S→C | binary | When per-vertex colour data changes, at most 10 per second. |
| 0x06 | `SCENE` | S→C | JSON | After `HELLO`, and whenever props, bodies, unlocks or settings change. |
| 0x07 | `STATUS` | S→C | JSON | Loading progress, busy notices, errors. |
| 0x08 | `STATS` | S→C | JSON | Telemetry for the debug HUD, 4 per second, while debug is on. |
| 0x09 | `REPLY` | S→C | JSON | One per `COMMAND`, in `seq` order. |
| 0x0A | `METRICS` | S→C | JSON | Test mode only. Per-tick test measurements. |
| 0x81 | `INPUT` | C→S | binary | Pointer state, when any field changes, at most 120 per second. |
| 0x82 | `COMMAND` | C→S | u32 `seq` + JSON | Discrete actions and settings. |

A JSON payload is UTF-8 text that follows the header directly (after `seq` for
`COMMAND`).

### 1.4 Ticks, ordering and interpolation

A **tick** is one pass of the server loop, paced at `tick_hz` (60) per second
of wall time. `frame` counts ticks. Each tick adds
`time_scale × substeps_per_frame` to an accumulator and simulates its whole
part in substeps of `dt`. Zero substeps is legal in deep slow motion. If a tick
overruns, the next starts at once. The server never catches up by running more
than one tick's substeps: game time slows instead.

1. For each tick the server writes, back to back on the one socket: `SCENE` (if
   changed), `TOPOLOGY` or `TOPO_DIFF` (if changed), `VERTEX_ATTR` (if
   changed), then `SNAPSHOT`. A `SNAPSHOT` never names a prop, body or
   `topo_epoch` the client has not been sent.
2. `frame` never decreases, also across a rollback. It may skip.
3. The simulation thread hands each `SNAPSHOT` to the socket through a one-slot
   mailbox. If the previous `SNAPSHOT` is still unsent, it is dropped, its
   events go in front of the new one's, and `flags` bit 4 is set. No other
   message type is ever dropped.
4. If a `SNAPSHOT`'s `topo_epoch` or `n_verts` does not match the client's
   topology, the client handles its events and does not draw its positions. It
   keeps the last good frame on screen and sends `resync` once, and not again
   until a `TOPOLOGY` arrives. A `VERTEX_ATTR` of another epoch is ignored.
5. The client handles the events of every `SNAPSHOT` it receives, also of those
   it does not draw.
6. `SNAPSHOT.flags` bit 3 (*discontinuity*) is set on a rollback, `reset`,
   `heal`, `second_body`, `test_place`, and on the first snapshot after a full
   `TOPOLOGY` with new numbering. The client draws that snapshot with no
   interpolation from the one before (vertices, anchors, props, markers).
7. Otherwise the client interpolates between the last two snapshots on the
   `server_time` timeline. After a `TOPO_DIFF`, vertices below the old
   `n_verts` interpolate, and a new vertex starts from its `parent`'s previous
   position. Markers are matched across snapshots by (`kind`, `slot`), props by
   id.
8. The server sends no normals. The client computes them.

### 1.5 Compatibility

1. `HELLO` carries `"records": {"body": 16, "prop": 32, "marker": 28, "event": 44}`.
   Readers step through record arrays by these strides and read only the fields
   they know. A field may be added at the end of a record with no version
   change.
2. After its last array, a binary message may carry extension sections:
   `u16 id, u16 reserved, u32 byte_length`, then the payload, padded to 4.
   Readers skip unknown ids. New arrays are added only this way.
3. Readers ignore unknown JSON keys, event types, marker kinds, states, flag
   bits and `STATUS` phases.
4. The version byte changes only when an existing field changes size, offset or
   meaning.
5. `pos` always holds render-surface positions computed by the server. A fine
   embedded skin is evaluated on the server, or its embedding goes in an
   extension section. `pos` never changes meaning.

### 1.6 Connect sequence and lifecycle

1. The client connects. The server sends `HELLO`.
2. While the solver is not ready (kernel compilation at first start), the
   server sends `STATUS` with `phase: "loading"` and a `progress` from 0 to 1.
3. When ready the server sends `STATUS` `ready`, `SCENE`, `TOPOLOGY`,
   `VERTEX_ATTR`, then one `SNAPSHOT` per tick.
4. Close codes and what the client does:

| Code | Meaning | Client |
|---|---|---|
| 4001 | Replaced by a newer connection. | Shows "Open in another tab" with a button to take control. No automatic retry. |
| 4002 | Protocol version mismatch. | Reloads the page once. If the version still differs, shows an error. |
| 4003 | Reserved. | — |
| 4004 | Malformed message or limit breach. | Shows an error. No automatic retry. |
| other | Socket lost or server gone. | Shows a clear message and retries once per second. A fresh connection starts again at step 1. |

- If `HELLO.build` differs from the build the page was loaded with, the client
  reloads.
- When a connection closes or is replaced, the server releases all it held:
  grab (no anchor), held prop or bat (zero velocity), rays, blade path, buttons
  up. Pins, anchors, emitters and sticky planes stay.
- Before any pause in ticks over 100 ms (graph recapture, buffer growth, host
  rebuild), the server sends `STATUS {"phase": "busy", "detail": "…", "expected_ms": n}`
  and `{"phase": "ready"}` after it. The client draws a transition. If the
  socket is open, no `SNAPSHOT` came for 2 s and no `busy` was sent, the client
  shows "Server not responding".

## 2. Server to client

### 2.1 `HELLO` (0x01, JSON)

```json
{
  "protocol": 1,
  "game": "Squishy Studio",
  "build": "<short commit or 'dev'>",
  "tick_hz": 60,
  "dt": 0.0033333333,
  "substeps_per_frame": 5,
  "room": {"min": [-1.2, 0.0, -0.8], "max": [1.2, 1.5, 0.8]},
  "position_encoding": "f32",
  "quant": {"min": [-1.4, -0.2, -1.0], "max": [1.4, 1.7, 1.0]},
  "records": {"body": 16, "prop": 32, "marker": 28, "event": 44},
  "tearing": "none",
  "presets": [{"id": 0, "name": "Jelly"}, {"id": 1, "name": "Gummy"},
              {"id": 2, "name": "Rubber"}, {"id": 3, "name": "Dough"}],
  "default_preset": 1,
  "tools": [{"id": 0, "name": "grab", "tier": 1, "kind": "pointer"}],
  "anchors": ["head_centre", "eye_l", "eye_l_right", "eye_l_up",
              "eye_r", "eye_r_right", "eye_r_up",
              "mouth", "mouth_right", "mouth_up"],
  "limits": {"max_verts": 20000, "max_tris": 40000, "max_props": 32,
             "max_pins": 16, "max_bodies": 4},
  "speed_cap": 8.5,
  "impact_min": 0.02,
  "test_commands": false
}
```

- `position_encoding` is the default: `"f32"` or `"u16"` (the M1 fallback).
  `SNAPSHOT.flags` bit 0 is authoritative per message. Encoding:
  `q = clamp(round((p − min) / (max − min) × 65535), 0, 65535)` per axis with
  `quant.min` and `quant.max`. Decoding is the inverse.
- `room` is the room box of the session. It does not change during the
  session. The default room is the box in the example. A session can start with
  another width and height: width (x) 1.3 m to 2.4 m and height (y) 1.5 m to
  2.6 m in steps of 0.1 m, depth (z) 1.6 m, centred on x = z = 0, floor at
  y = 0. The web preview picks the room from the free space of the screen; the
  WebSocket server uses the default room unless it starts with `--room W,H`.
  For another room, `quant` is the room box with 0.2 m added on each side.
- `tearing` is `"none"`, `"A"`, `"B-fine"` or `"B"`.
- `presets` and `tools` list only what survived its gates. Ids are fixed (see
  §2.9) and never reused. A removed preset or toy is absent from the list.
- `anchors` gives the order of the anchor points of one buddy in every
  `SNAPSHOT`. Each feature has an origin, a point to its right and a point
  above it, so the client can rebuild a local frame as the head deforms.
- `limits.max_verts` and `limits.max_tris` are capacities for the session. The
  client allocates its GPU buffers once and uses a draw range.
- `impact_min` is the smallest impulse (N·s) that produces an impact event.

### 2.2 `TOPOLOGY` (0x02, binary)

The full render surface of all soft bodies. A full `TOPOLOGY` replaces
everything the client holds. It may renumber, add or remove vertices and
triangles. `flags` bit 1 set: numbering continues from the previous epoch
(vertex *i* below the old `n_verts` is the same vertex), so the client may
interpolate those vertices. Bit 1 clear: new numbering.

Between two full `TOPOLOGY` messages, `TOPO_DIFF` only appends vertices and
only appends or overwrites triangles. A removed triangle becomes `(0, 0, 0)`
with material 2. The server sends a full `TOPOLOGY` after: `resync`; a heal or
reset that restores cut geometry; `second_body`; a rollback to a state older
than the last topology change.

| Offset | Type | Field |
|---|---|---|
| 0 | header | `flags` bit 0: this message answers a `resync`. Bit 1: numbering continues. |
| 4 | u32 | `topo_epoch` — starts at 1, +1 per change, never decreases while the server runs, also across rollbacks |
| 8 | u32 | `n_verts` |
| 12 | u32 | `n_tris` |
| 16 | u32 | `n_bodies` |
| 20 | u32 | reserved (0) |
| 24 | u32[3·n_tris] | `tri` — vertex indices, wound so the normal points out of the material |
| … | f32[3·n_verts] | `rest_pos` — rest position, for shading and interior texturing |
| … | u32[n_verts] | `weld` — index of the representative vertex. Vertices with the same `weld` value are drawn as one (shared position average and shared normal). Identity when not welded. `weld[weld[i]] == weld[i]`. Intact seams of candidates B and B-fine use this. |
| … | u16[n_verts] | `piece` — connected-piece id, global across bodies. 0xFFFF: the vertex left the solver (parked). Ids change only with the epoch. Padded to 4. |
| … | u8[n_verts] | `body` — soft-body id. Padded to 4. |
| … | u8[n_verts] | `part` — body-part label (table in `SCENE`). Padded to 4. |
| … | u8[n_tris] | `tri_material` — 0 skin, 1 interior (a torn face), 2 hidden. Padded to 4. |

Each array begins at the next multiple of 4 after the one before it.

Normals: material-2 triangles add nothing. Normals are computed per material,
so the rim between skin and interior stays sharp (the client may duplicate rim
vertices locally).

### 2.3 `TOPO_DIFF` (0x04, binary)

Optional. Turns topology `from_epoch` into `to_epoch`. A client that is not at
`from_epoch` ignores the diff and follows rule 4 of §1.4. The server may always
send a full `TOPOLOGY` instead.

| Offset | Type | Field |
|---|---|---|
| 4 | u32 | `from_epoch` |
| 8 | u32 | `to_epoch` |
| 12 | u32 | `n_new_verts` (appended after the current last vertex) |
| 16 | u32 | `n_tri_set` |
| 20 | u32 | `n_vert_set` |
| 24 | u32 | `tear_id` — matches the `tear` event of the same tick. 0: the change is not a tear (seam heal, sliver, rollback). |
| 28 | f32[3·n_new_verts] | `rest_pos` of the new vertices |
| … | u32[n_new_verts] | `weld` of the new vertices |
| … | u32[n_new_verts] | `parent` — the existing vertex each new vertex was split from (start position for interpolation, start value for `VERTEX_ATTR`) |
| … | u32[5·n_tri_set] | records `(tri_index, a, b, c, material)` |
| … | u32[4·n_vert_set] | records `(vertex, weld, piece, body_part)` with `body_part = body | part << 8`. For old and new vertices. |

Apply in this order: append the new vertices; apply the triangle records in
array order; apply the vertex records in array order. An append record has
`tri_index` equal to the triangle count at the moment it is applied; a lower
index overwrites. Every new vertex has a vertex record. Where a vertex record
and the `weld` array disagree, the record wins.

### 2.4 `SNAPSHOT` (0x03, binary)

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | header | | `flags`: bit 0 positions are u16-quantised, bit 1 this tick was a hitch, bit 2 a rollback happened, bit 3 discontinuity (§1.4), bit 4 events carried over from a dropped snapshot |
| 4 | u32 | `frame` | Tick counter. Never decreases. May skip. |
| 8 | u32 | `topo_epoch` | Topology these positions belong to. |
| 12 | u32 | `last_input_seq` | Highest `seq` of an `INPUT` or `COMMAND` applied before this tick was simulated. |
| 16 | f64 | `sim_time` | Game time, seconds. |
| 24 | f64 | `server_time` | Server monotonic clock, seconds, at the end of the tick. The client's interpolation timeline. |
| 32 | f32 | `time_scale` | Requested scale. 1 at full speed. |
| 36 | f32 | `frame_ms` | Server wall time of this tick. |
| 40 | f32[3] | `gravity` | Live gravity vector, m/s². |
| 52 | u32 | `n_verts` | |
| 56 | u16 | `n_bodies` | |
| 58 | u16 | `n_anchors` | |
| 60 | u16 | `n_props` | |
| 62 | u16 | `n_markers` | |
| 64 | u16 | `n_events` | |
| 66 | u16 | `substeps` | Substeps simulated in this tick. |
| 68 | body[n_bodies] | 16 bytes each | see below |
| … | f32[3·n_verts] or u16[3·n_verts] | `pos` | Surface vertex positions, in topology order. Padded to 4. Parked vertices keep their last position. |
| … | f32[3·n_anchors] | `anchor` | Face anchor points, in `HELLO.anchors` order, for each `buddy` body in body order. |
| … | prop[n_props] | 32 bytes each | see below |
| … | marker[n_markers] | 28 bytes each | see below |
| … | event[n_events] | 44 bytes each | see below |
| … | | | extension sections (§1.5) |

When a piece leaves the solver, the same tick carries a `TOPO_DIFF` (or
`TOPOLOGY`) that sets its vertices' `piece` to 0xFFFF and its triangles'
material to 2. The `sliver` event only starts the particles.

**Body record (16 bytes)**

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | `body` id |
| 1 | u8 | `state`, §2.9 |
| 2 | u8 | `preset` id |
| 3 | u8 | `flags`: bit 0 grabbed, bit 1 torn, bit 2 touching a support, bit 3 pose rig active |
| 4 | f32 | `tear_progress` — largest value of the active tear criterion divided by its threshold, 0 to 1+ (candidate A: edge stretch; B and B-fine: mean principal stretch beside a seam; no tearing: boundary-edge stretch over the preset's tear stretch). Drives the stretch sound and the face. |
| 8 | f32 | `core_speed` — speed of the core piece's centre, m/s |
| 12 | u16 | `n_pieces` |
| 14 | u16 | `core_piece` — piece id of this body's core |

**Prop record (32 bytes).** Shape, size and colour of a prop are in `SCENE`.

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | `prop` id |
| 2 | u8 | `kind`, §2.9 |
| 3 | u8 | `flags`: bit 0 held by the cursor (kinematic), bit 1 asleep, bit 2 new (spawned or teleported this tick: do not interpolate) |
| 4 | f32[3] | position of the shape frame's origin (the geometric centre) |
| 16 | f32[4] | orientation quaternion of the shape frame |

The pose is of the shape frame given in `SCENE`: geometric centre, capsule
axis along local +Y. (MuJoCo quaternions are w-first, its capsules lie along
local Z, and a body frame may sit at the centre of mass: the server converts.)

**Marker record (28 bytes).** Things the client draws as gizmos.

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | `slot` |
| 2 | u16 | `kind`: 0 pin, 1 grab, 2 anchor left by a grab, 3 fan, 4 vortex, 5 ray hit (freeze or soften), 6 charge of a held prop (§8.3) |
| 4 | f32[3] | point on the body (emitter position; ray hit point) |
| 16 | f32[3] | spring target (emitter direction; ray start) |

**Event record (44 bytes).** Drives sound, particles and the face.

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | `type`, see table |
| 1 | u8 | `body` (0xFF none) |
| 2 | u16 | reserved |
| 4 | u32 | `a` |
| 8 | u32 | `b` |
| 12 | f32[3] | `pos`, world |
| 24 | f32[3] | `vec`, see table |
| 36 | f32 | `magnitude` |
| 40 | f32 | `param` |

Party code (u32): 0 none; `0x10000000 | plane` (room plane id, §2.9);
`0x20000000 | prop id`; `0x30000000 | body << 16 | piece`.

| `type` | Name | `a` | `b` | `vec` | `magnitude` | `param` |
|---|---|---|---|---|---|---|
| 1 | `impact` | soft party | other party | unit contact normal, into the soft body | impulse, N·s | relative speed, m/s |
| 2 | `tear` | `tear_id` | party of the new piece | unit normal of the new surface | new area, m² | tear progress at the tear |
| 3 | `state` | new state | old state | 0 | 0 | 0 |
| 4 | `tool` | tool id | 0 | direction | strength 0–1 | 0 |
| 5 | `heal` | 0 | 0 | 0 | 0 | 0 |
| 6 | `rollback` | cause: 1 tangle, 2 NaN, 3 runaway, 4 stretch | frame restored | 0 | 0 | 0 |
| 7 | `unlock` | tool id | 0 | 0 | 0 | 0 |
| 8 | `prop_spawn` | prop id | 0 | 0 | 0 | 0 |
| 9 | `prop_remove` | prop id | 0 | 0 | 0 | 0 |
| 10 | `sliver` | piece id before parking | 0 | mean velocity, m/s | volume, m³ | 0 |
| 11 | `prop_impact` | prop party | other party | unit normal | impulse, N·s | relative speed, m/s |

At most one `impact` or `prop_impact` per (`a`, `b`) per tick. The impulse is
summed over the tick's substeps, and `pos` is impulse-weighted. One is emitted
only when the impulse is at least `HELLO.impact_min`.

### 2.5 `VERTEX_ATTR` (0x05, binary)

| Offset | Type | Field |
|---|---|---|
| 4 | u32 | `topo_epoch` |
| 8 | u32 | `n_verts` |
| 12 | u8[4·n_verts] | per vertex: `frost`, `soften`, `glue`, `damage`, each 0–255 |

`glue` is the share of this vertex's contact held by a sticky plane (the client
draws goo). `damage` is progress toward a tear at this vertex.

### 2.6 `SCENE` (0x06, JSON)

```json
{
  "settings": {"preset": 1, "toughness": 1.0, "gravity_mode": "normal",
               "time_scale": 1.0, "debug": false},
  "bodies": [{"id": 0, "kind": "buddy", "anchor_first": 0}],
  "parts": ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"],
  "props": [{"id": 3, "kind": 0, "shape": "sphere", "size": [0.06, 0, 0],
             "round": 0.0, "colour": "#ff7a59"}],
  "unlocked_tools": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18],
  "sticky_surfaces": [0]
}
```

- `bodies[].kind` is `"buddy"` or `"ball"`. Only `buddy` bodies have anchors.
  `anchor_first` is the index of the body's first anchor in `SNAPSHOT.anchor`.
- `shape` is `"sphere"` (`size[0]` radius), `"box"` (half extents, `round` is
  the edge radius, included in the half extents) or `"capsule"` (`size[0]`
  radius, `size[1]` half length of the axis segment along local +Y).
- `sticky_surfaces` is an array of room plane ids (§2.9).
- The play room locks nothing (`docs/MVP.md`): `unlocked_tools` is every tool
  of the backend's `HELLO.tools`, from the first tick. A client does not store it.
  `settings.sandbox` is gone. A client ignores it if an older server sends it.

### 2.7 `STATUS` (0x07, JSON)

`{"phase": "loading" | "ready" | "busy" | "error", "progress": 0.4, "detail": "Compiling kernels", "expected_ms": 0, "notice": "optional short text for the player"}`

### 2.8 `STATS` (0x08), `REPLY` (0x09), `METRICS` (0x0A), JSON

`STATS` is free-form telemetry for the debug HUD. Keys the client may rely on:
`frame_ms_p50`, `frame_ms_p99`, `hitches`, `rollbacks`, `rollback_causes`,
`i_self`, `k_iters`, `k_burst_ticks`, `n_pieces`, `contact_pairs`,
`dat_refreshes`, `overflows`, `grace_pairs`, `gpu_mem_mb`, `host_rss_mb`,
`metrics_ms`.

`REPLY`, one per `COMMAND`, in `seq` order:
`{"seq": n, "ok": true, "frame": f, "error": "locked" | "range" | "unknown" | "test_off" | "busy", "result": {}}`.
`frame` is the first tick simulated after the command was applied. `error` is
absent when `ok` is true.

`METRICS`, test mode only, every `every` ticks after `test_metrics`:
`{"frame", "sim_time", "frame_ms", "metrics_ms", "i_self", "i_self_grace", "depth_mm", "depth_prop_mm", "inverted", "volume_ratio": [per body], "upright": [per body], "head_height": [per body], "ke": [per body], "ke_props": {"<prop id>": J}, "max_speed", "tear_progress", "seam_gap_max_mm", "grace_pairs", "grace_s_min_mm", "n_pieces", "contact_rows", "contact_pairs", "k_iters", "rollbacks", "nan", "step_ratio", "host_rss_mb", "gpu_mem_mb"}`.
The time to compute metrics goes in `metrics_ms` and is not counted in
`frame_ms`.

### 2.9 Fixed ids

**Tools** (`kind` says how the toy is used; a `command` toy has no pointer
action and is used through the command named beside it):

| Id | Name | Tier | Kind |
|---|---|---|---|
| 0 | `grab` | 1 | pointer |
| 1 | `poke` | 1 | pointer |
| 2 | `pin` | 1 | pointer |
| 3 | `ball` | 1 | pointer |
| 4 | `crate` | 1 | pointer |
| 5 | `bowling_ball` | 2 | pointer |
| 6 | `bat` | 2 | pointer |
| 7 | `gravity_flip` | 2 | command (`set_gravity` `flip`) |
| 8 | `zero_g` | 2 | command (`set_gravity` `zero`) |
| 9 | `slow_motion` | 2 | command (`set_time_scale`) |
| 10 | `fan` | 3 | pointer |
| 11 | `vortex` | 3 | pointer |
| 12 | `freeze_ray` | 3 | pointer |
| 13 | `soften_ray` | 3 | pointer |
| 14 | `sticky` | 3 | pointer |
| 15 | `blade` | 4 | pointer |
| 16 | `shockwave` | 4 | pointer |
| 17 | `heal` | 4 | command (`heal`) |
| 18 | `second_body` | 4 | command (`second_body`) |

A command for a locked toy gets `REPLY` `error: "locked"`. `INPUT.tool` must be
an unlocked pointer tool, else its presses are ignored.

**Presets:** 0 Jelly, 1 Gummy, 2 Rubber, 3 Dough.

**Buddy states:** 0 idle (stand and breathe), 1 look, 2 lean, 3 flinch,
4 dazed, 5 get_up, 6 limp (pose weights zero, a ragdoll), 7 held, 8 airborne,
9 frozen, 10 happy.

**Room planes:** the planes are at the `HELLO.room` values. 0 floor
y = `room.min[1]`, 1 ceiling y = `room.max[1]`, 2 wall x = `room.min[0]`,
3 wall x = `room.max[0]`, 4 back wall z = `room.min[2]`, 5 front wall
z = `room.max[2]` (the camera side; the client does not draw it). In the
default room: y = 0, y = 1.5, x = −1.2, x = +1.2, z = −0.8, z = +0.8.

**Prop kinds:** 0 ball, 1 crate, 2 bowling_ball, 3 bat, 4 test (shape from
`test_spawn`). Prop ids are u16, given in rising order and never reused while
the server runs (wrap at 65535, skip live ids).

## 3. Client to server

`seq` is one counter shared by `INPUT` and `COMMAND`. It starts at 1 for each
connection and rises by 1 per message. The server applies every message, in
`seq` order, at the start of the next tick and echoes the highest applied value
in `SNAPSHOT.last_input_seq`.

**Latency probe.** For a `seq`: from `performance.now()` at send to the first
`requestAnimationFrame` that draws with a `SNAPSHOT` whose
`last_input_seq ≥ seq` as an interpolation end with weight > 0. The client also
records the receive time of that snapshot.

The headless physics tests may hand the same message bytes to the server in
process (`Server.handle(bytes)`) with `--pace free` (ticks back to back) or
`--pace step`. The WebSocket adds nothing to their meaning. E2E always uses the
socket.

### 3.1 `INPUT` (0x81, binary, 72 bytes)

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | header | | |
| 4 | u32 | `seq` | |
| 8 | u32 | `client_ms` | Client clock, milliseconds, wraps. Logged only. |
| 12 | f32[3] | `ray_origin` | Camera position. |
| 24 | f32[3] | `ray_dir` | Unit vector through the cursor. |
| 36 | f32[3] | `cam_forward` | Unit view direction. |
| 48 | f32 | `depth_offset` | Absolute: metres along `cam_forward` since the current press, 0 at each press (mouse wheel). |
| 52 | u16 | `buttons` | Game actions, not raw mouse buttons: bit 0 act, bit 1 cancel. Other bits 0. |
| 54 | u16 | `modifiers` | Bit 0 shift (leave an anchor when a grab is released), bit 1 ctrl, bit 2 alt. |
| 56 | u8 | `tool` | Active tool id. |
| 57 | u8[3] | reserved | |
| 60 | u32 | `view_frame` | `frame` of the newest `SNAPSHOT` drawn when this input was made. The server picks against its stored surface positions and prop poses of that tick (it keeps at least 8 ticks; older means current). |
| 64 | u32 | `pick_vertex` | 0xFFFFFFFF: pick with the ray. Otherwise the surface vertex a press attaches to (a touch press, a mouse press on a moving Boop where he was drawn a moment before, tests). |
| 68 | u32 | `pick_epoch` | Topology epoch of `pick_vertex`. On mismatch the server picks with the ray. |

Rules:

- Button bits are compared with the previous `INPUT`: each 0→1 is a press and
  each 1→0 a release, in message order, so a press and a release in one tick
  both act. The pointer fields of the last `INPUT` applied in a tick drive the
  target for every substep of that tick.
- The server does all picking: it casts the ray against the bodies and props as
  they were at `view_frame`. The client draws its cursor and held-tool gizmo
  locally with no delay.
- Drag target = the current ray's intersection with the plane through
  *P* + `depth_offset`·`cam_forward` with normal `cam_forward` (both from the
  current `INPUT`). *P* is the picked point as it was at `view_frame`. If the
  ray is parallel to the plane or meets it behind `ray_origin`, the target does
  not move.
- A `tool` change takes effect at the next press. On window blur or lost
  pointer capture the client sends `buttons` = 0.
- Camera controls stay in the client and are never sent.
- The release velocity of a grab or a held prop is the target's velocity over
  the last 3 ticks of game time, capped at the speed cap.

Meaning of *act*, by tool:

| Tool | Press | Hold | Release |
|---|---|---|---|
| `grab` | Pick the nearest surface vertex under the ray and attach the grab spring. | The spring target follows the drag target. | Release (a throw). With shift held, leave an anchor pin at the last target. |
| `poke` | A short capped impulse at the hit point along the ray. | — | — |
| `pin` | Toggle a pin at the hit vertex. | — | — |
| `ball`, `crate`, `bowling_ball` | Spawn the prop at the ray's first hit in the room, or pick an existing prop. | A held prop follows the drag target, kinematic, at capped speed. | Release with the capped velocity. |
| `bat` | The bat appears at the cursor, kinematic. | Follows the drag target at capped speed. | Disappears. |
| `fan`, `vortex` | Place the emitter, or pick it. | Aim it. | Leave it in place. A press and release on it without a move removes it. |
| `freeze_ray`, `soften_ray` | Start the ray. | Affects tets near the hit point. | Stop. |
| `sticky` | Toggle stickiness of the whole room plane under the ray. | — | — |
| `blade` | Start a cut path. | Raise damage along the path through the body. | End the path. |
| `shockwave` | A radial impulse at the hit point. | — | — |

*Cancel* always ends the current action with no throw and no anchor.

### 3.2 `COMMAND` (0x82)

Bytes 4–7 are `seq` (u32). A UTF-8 JSON object follows: `{"cmd": "<name>", ...}`.
Every command gets one `REPLY`.

| `cmd` | Arguments | Effect |
|---|---|---|
| `set_preset` | `preset` (id), `body` (optional, default all) | Switch material live. |
| `set_toughness` | `value` 0.7–1.2 | Scale tear stretch. |
| `set_gravity` | `mode`: `"normal"`, `"flip"`, `"zero"` | Live gravity. |
| `set_time_scale` | `value` 0.1–1.0 | Slow motion. |
| `reset` | `body` (optional, default all) | Buddy back to the start pose, intact. With no `body`: props, pins and emitters cleared too. Settings kept. |
| `heal` | `body` (optional, default all) | Reassemble the buddy. |
| `clear_props` | — | Remove all props. |
| `clear_pins` | — | Remove all pins and anchors. |
| `clear_tools` | — | Remove all emitters and sticky planes. |
| `second_body` | `on` | Add or remove the second buddy (or its replacement). |
| `set_sandbox` | `on` | Accepted with no effect: every tool is open (§2.6). |
| `restore_unlocks` | `tools` (ids) | Accepted with no effect on the server: every tool is open (§2.6). The client sends every `HELLO.tools` id once, for the WebGPU page's in-browser hub, which still starts with a short list. |
| `set_debug` | `on` | Start or stop `STATS`. |
| `resync` | — | Ask for a full `TOPOLOGY`, `VERTEX_ATTR` and `SCENE`. |
| `client_stats` | `frame_ms_p95`, `latency_ms_p50`, `latency_ms_p95` | The client reports its own numbers, once a second. Logged only. |

**Test commands.** Accepted only when the server was started with
`--test-commands` (`HELLO.test_commands` is then `true`); otherwise `REPLY`
`error: "test_off"`. They let the scripted tests set up and measure a scene
through the same interface.

| `cmd` | Arguments (default) | Effect |
|---|---|---|
| `test_seed` | `seed` | Seed every random source, then reset the world and the settings to defaults. Starts a new command-log segment. |
| `test_pause` | `on` | Stop or restart the wall-clock loop. While paused, messages queue. |
| `test_step` | `frames` | While paused, run exactly that many ticks. Queued messages apply before the first. `REPLY` comes after the last. |
| `test_place` | `body` (0), `pos`, `orient` (identity), `vel` ([0,0,0]), `rest` (true) | Put the body in its rest shape (if `rest`), rotated by `orient`, with its rest-frame origin (sole level, between the feet) at `pos`. Sets *discontinuity*. |
| `test_launch` | `body` (0), `vel` | Give the whole body a velocity, capped at the speed cap. |
| `test_spawn` | `kind`, or `shape` + `size` + `round`; `pos`, `orient`, `vel`, `mass`, `kinematic` | Spawn a prop exactly. `result.prop` is its id. |
| `test_move_prop` | `prop`, `pos`, `orient`, `vel` | Drive a kinematic prop. |
| `test_pin` | `slot`, `body`, `set` (a vertex-set name of the buddy's metadata, or a part name) or `vertex`, `target`, `weight` | Set a pin slot. Weight 0 frees it. |
| `test_vertex_set` | `body`, `set` | `result.vertices` = topology indices of the surface vertices in the set; `result.centroid`. |
| `test_pose` | `on` | Pose springs on or off. |
| `test_metrics` | `every` (0 stops) | Start or stop `METRICS`. |
| `test_rollback` | `cause` | Force one rollback. |
| `test_shutdown` | — | Clean exit. Tests never kill the process. |

## 4. Command log

The server records every session to `runs/sessions/<stamp>.cmdlog`, one JSON
object per line. The first line holds the seed, the settings, the build and
the room box (`room`, the same values as `HELLO.room`). A replay needs a
backend with the same room.
Each later line holds the tick at which a message was applied and the message
itself (`INPUT` decoded to JSON). Connection open and close (`seq` restarts),
rollbacks with cause, and `test_*` commands are logged too. A replay applies
each message before its recorded tick, through the same entry point, and with
the seed reproduces the session. The log holds no personal data and no absolute
path.

## 5. Process contract (launcher and server)

- **Entry point.** `scripts/run_server.sh`, run inside WSL from the project
  root. It activates the environment and runs the server as the foreground
  command of its `wsl.exe` process. Flags: `--port N`, `--pace wall|free|step`
  (default `wall`), `--test-commands`, `--allow-no-origin`, `--seed N`,
  `--room W,H` (room width and height in m; default: the default room),
  `--client-dir PATH` (default `client/`, which holds `index.html`).
- **Early HTTP.** HTTP and the WebSocket are up within 5 s of process start,
  before kernel compilation. Until the solver is ready, `/healthz` and `STATUS`
  report `phase: "loading"` with a `progress`.
- **PID file.** `runs/server.json` is written when HTTP is up and removed on a
  clean exit. A new start stops a stale server of its own that the file names.
- **Exit.** `SIGTERM`, `SIGINT` or `test_shutdown` gives a clean exit with
  code 0.
- **Launcher.** One file the player double-clicks. It starts
  `wsl.exe [-d <distribution>] --cd <project> -- bash scripts/run_server.sh`
  with no visible console, waits for `runs/server.json` and `/healthz`, opens
  the default browser at `http://127.0.0.1:<port>/` as soon as HTTP is up (the
  page shows the loading progress), shows progress itself during first-start
  kernel compilation, and restarts a dead server. The distribution is the
  default one unless the environment variable `SQUISHY_WSL_DISTRO` names
  another. The launcher holds no absolute path: it finds the project from its
  own location.
- **Benchmark flag.** While a timing benchmark runs, the file
  `runs/BENCH_ACTIVE` exists and its modification time is refreshed at least
  every 60 s. A file older than 5 minutes is stale. While it is fresh, nobody
  starts a browser, a test run or another heavy job.

## 6. Additions for the force economy (additive, version 1)

> The play room pays no money (`docs/MVP.md`, 2026-12-07). The room server
> (`ServerCore`) sends no `reward` events and no `SCENE.economy`, and it refuses
> `buy` and `restore_economy` as `unknown`. This section stays as the record of
> the wire for the Range, which carries all pay.

The force economy (`docs/GAME.md`, `server/economy.py`) adds one event type,
one `SCENE` field, two commands and one `REPLY` error. All are additive: the
protocol version stays 1, and a client that does not know them ignores them
(§1.5). The server owns the money, as it owns the unlocks (§2.6).

### 6.1 Event type 12 `reward`

One act of force earned money. The server sends it in the `SNAPSHOT` of the
tick that closed the act. A hit closes at most `hit_window_s` (0.1 s) after its
first contact.

| Field | Value |
|---|---|
| `body` | the body that earned it |
| `a` | bits 0..15: reasons (table below). Bits 16..23: hits in the combo (0..255). Bits 24..31: freshness, 0..255, 255 = full pay (the same act again pays less). Read it unsigned. |
| `b` | money after this reward, in cents (u32) |
| `pos` | where: the impulse-weighted contact point of a hit, else the body centre |
| `vec` | a hit or a push: (impulse N·s, closing speed m/s, energy J). A stretch: (peak stretch over the tear limit, 0, strain energy J or 0). A tear: (new area m², 0, 0). A flight: (0, 0, 0). |
| `magnitude` | the money of this reward, in dollars (f32; the server's ledger keeps whole cents) |
| `param` | force in N (0 for a stretch, a tear or a flight) |

Reasons (`a` bits 0..15):

| Bit | Name | Meaning |
|---|---|---|
| 0 | `HIT` | a contact with a party (a room plane, a prop, another body) |
| 1 | `PUSH` | a push with no contact party (poke, a velocity change by a tool) |
| 2 | `STRETCH` | a stretch that ended |
| 3 | `TEAR` | new surface from a tear |
| 4 | `NEW_WAY` | a first: a way found, a combination or a challenge (pays once) |
| 5 | `RECORD` | a personal record was beaten |
| 6 | `COMBO` | part of a combo (hits less than 0.6 s apart) |
| 7 | `AIR` | after a flight. Without `HIT`, `PUSH`, `STRETCH` or `TEAR`: a flight ended (a record or a challenge) |
| 8 | `TIRED` | freshness under 0.5: this act was done many times lately |
| 9 | `IDLE` | the player gave no input for long, so the pay is lower |
| 10..15 | — | reserved, 0 |

Events of type 12 never change the physics. Sound, particles and the face
ignore them.

### 6.2 `SCENE.economy`

```json
"economy": {
  "version": 1, "active": true, "currency": "$",
  "money_cents": 1240, "earned_cents": 5240,
  "next": 5,
  "shop": [{"id": 5, "name": "bowling_ball", "tier": 2, "category": "toy",
            "price": 40, "hint": "Throw a heavy bowling ball.", "icon": "bowling",
            "owned": false, "available": true}],
  "records": {"force_n": 4422.66, "speed_ms": 11.43},
  "record_units": {"force_n": "N", "speed_ms": "m/s"},
  "discoveries": {"found": [{"key": "hit:wall:head", "name": "Head vs a wall"}], "total": 106},
  "challenges": [{"key": "feat:flight_2", "name": "Keep Boop off the ground for 2 s", "done": false}],
  "restored": true,
  "save": {"format": "squishy-economy", "v": 1, "...": "§6.4"}
}
```

- `active` is false in Sandbox: nothing pays, nothing is recorded.
- `shop` holds every entry in price order, the free ones too. `category` is
  `tool`, `toy` or `law` (later also `material`, `room`, `cosmetic`). An entry
  with `available: false` is planned: it shows on the ladder and cannot be
  bought yet.
- `next` is the id of the cheapest entry not owned and available, or null.
- A `SCENE` comes after each purchase, restore or new discovery. A change of
  records only comes at most every 2 s of game time.

### 6.3 Commands

| `cmd` | Arguments | Effect |
|---|---|---|
| `buy` | `tool` (id) | Buy a shop entry with money. On success: `REPLY` `ok` with `result` `{"tool", "price", "money_cents"}`, an `unlock` event (type 7) and a `SCENE` with the new `unlocked_tools`. An entry already owned: `ok` with `{"owned": true}` and no charge. Too little money: error `funds`, `result` `{"tool", "price", "money_cents"}`. An unknown id or a planned entry: error `range`. |
| `restore_economy` | `save` (object, §6.4), `replace` (bool, default false) | Give back a saved economy. Without `replace`: the first call of a server run adds the save to what this run has earned (money adds, records take the larger, lists join); a later call is `ok` with `{"applied": false}`. With `replace` (an import): money, records and discoveries are replaced at any time. A bought thing is never taken away: `owned` is always joined. A save that is not an object, of another `format` or with a bad `v`: error `range`. |

`restore_unlocks` (§3.2) now joins its list to the current unlocks, so a
restore that comes after a purchase keeps the bought tool.

New `REPLY` error: `funds` (not enough money for `buy`).

### 6.4 The save

The save is a small JSON object. The server sends it in `SCENE.economy.save`.
The client keeps it (`localStorage` key `squishy_economy_v1`, the one before a
loss in `squishy_economy_v1_backup`) and gives it back with `restore_economy`
after each `HELLO`.

```json
{"format": "squishy-economy", "v": 1,
 "money_cents": 1240, "earned_cents": 5240, "spent_cents": 4000,
 "owned": [5], "records": {"force_n": 4422.66},
 "discoveries": ["hit:wall:head", "ctx:air", "feat:force_2k"],
 "buddy": {}}
```

- `v` only goes up. A load runs the migrations from `v` to the current
  version, and a save is never written with a lower `v` than the one loaded.
- A load never drops a field: a field it does not know is kept and written
  back. `buddy` is the place for Boop's own state (mood, memory). The client
  owns it, and the server only keeps it.
- Discovery keys: `hit:<other>:<part>`, `ctx:<context>`,
  `with:<other>:<context>` (two things together) and `feat:<challenge>`. A key
  the client does not know shows as its key.
- Export as text: `SQUISHY-SAVE-1 ` and then the base64 of the UTF-8 JSON. An
  import also takes the plain JSON.

## 7. Additions for body reflexes and mood (additive, version 1)

Active body reflexes and server-tracked mood add one `SCENE.settings` key, one
optional `SCENE` array, and one `COMMAND`. All are additive: the protocol
version stays 1, and a client that does not know them ignores them (§1.5).

### 7.1 `SCENE.settings.reflexes` and `SCENE.mood`

- `SCENE.settings.reflexes` (bool, default `true`): whether server-side body
  reflexes (pointer cower, pre-impact brace, floor scramble/curl, gentle-touch
  lean) are enabled. Setting it `false` disables active reflex goal offsets for
  isolated physics tests.
- `SCENE.mood` (optional array, one object per soft body in body order):

```json
"mood": [
  {"body": 0, "fear": 0.15, "trust": 0.55, "stun": 0.0, "mode": "idle"}
]
```

| Field | Type | Meaning |
|---|---|---|
| `body` | int | soft-body id |
| `fear` | float `[0, 1]` | acute + recent-hit fear level; rises on hard hits and fast looming pointers, decays with calm time |
| `trust` | float `[0, 1]` | gentle-interaction trust level; rises with calm time and gentle touch, falls on hard hits |
| `stun` | float `>= 0` | remaining post-hit limp/stun window in seconds (`0` when active) |
| `mode` | string | active reflex regime: `"idle"`, `"cower"`, `"brace"`, `"stunned"`, `"scramble"`, `"curl"`, or `"affectionate"` |

`SCENE` is emitted when a body's `mode` changes or when `fear` or `trust` moves
by at least `0.05`, rate-limited to at most once every `0.25 s` of `sim_time`
(deterministic under command-log replay).

### 7.2 Command `set_reflexes`

| `cmd` | Arguments | Effect |
|---|---|---|
| `set_reflexes` | `on` (bool) | Enable or disable server body reflexes live. Emits `SCENE`. Kept across `reset`; reset to `true` on `test_seed`. |

### 7.3 Commands `set_body2`, `set_air` and `air_puff`

Body 2 (server/body2.py) is Boop's soft body in the room and on the Range: he
keeps his volume under a squash, his skin is a membrane, and a hard hit sends a
pressure wave through him. Body 1 is the fallback behind the switch.
`SCENE.settings` carries `body2` (bool) and `air` (number).

| `cmd` | Arguments | Effect |
|---|---|---|
| `set_body2` | `on` (bool) | Turn Body 2 on or off (off: Body 1 in the room and on the Range). Emits `SCENE`. Kept across `reset`. A backend starts with it on. |
| `set_air` | `air` (number, 0.3 to 2.0) | Body 2's target volume as a part of the rest volume: 1 is Boop, 2 a balloon, 0.3 a flat Boop. The body goes there in about 0.6 s. Emits `SCENE`. Kept across `reset`. Error `range` outside the limits. |
| `air_puff` | `on` (bool) | The air key (the page's D key; server/body2_air.py). `on` true: Boop breathes in and puffs up to air 1.8 while his lung lasts (2.5 s), then blows out by himself. `on` false: he blows the air out, lies flat for 0.7 s (a pancake as deep as the puff was big) and breathes back to `air`. A puffed Boop is light and bounces; a flat Boop slides and splats. In the room and in flight on the Range (on the Far Field a flat Boop also skims the pond); the Range's page sends it only in flight (at the launcher D pans the view). On the Range it acts for a player who owns the Balloon (§10.10). Each new body at the Range's launcher has a full lung. No effect with Body 1. Emits nothing. `reset` empties the key and fills the lung. |

## 8. Additions for the charged throw (additive, version 1)

A prop tool (ball 3, crate 4, bowling ball 5, §2.9) can throw harder. The
player presses on the aim point and holds the pointer still. The charge rises
with the hold time. At the release, the prop flies at the aimed point at the
charged speed. There is no new message and no new command: the server measures
the hold from the `INPUT` messages that it already gets. The protocol version
stays 1. A client that does not know these additions ignores them (§1.5).

### 8.1 The gesture

- Press: a fresh prop spawns as before. The server keeps the aimed point on
  Boop. The aimed point follows the part of Boop that was pressed.
- Hold: the server counts real seconds from the press. That is game time
  divided by the time scale, so slow motion does not slow the charge. The count
  uses ticks only, so command-log replay gives the same charge.
- A release before `tap_s` (0.15 s) is the tap throw of before, bit for bit.
- A release at or after `tap_s` is a charged throw.
  `charge = clamp((hold - tap_s) / ramp_s, 0, 1)`. The charge is 1 at
  `full_s` (1.05 s).
- If the pointer moves the held prop more than `hold_radius_m` (0.06 m on the
  drag plane) from its press point, the press is a carry. The charge stops for
  that press, and the release is the carry and fling of before. At the default
  camera distance (about 3.9 m) 0.06 m is about 0.9 degrees of view, or about
  30 px at 1280 x 720.
- Launch speed: `at_zero + charge * (at_full - at_zero)` m/s up to `full_s`.
- Overcharge: a still hold past `full_s` goes on. The speed grows by e for
  each `over_s` (0.8 s) more, from `at_full` up to `speed_cap` (the one safety
  limit, 400 m/s, `server/limits.py`). There is no felt cap in the play room.
- The server aims the prop so that its first touch on Boop is near the aimed
  point. It knows Boop's surface, so it can change the centre line by up to one
  prop radius when the straight centre aim touches another part first.

### 8.2 `HELLO.charged_throw`

```json
"charged_throw": {
  "tap_s": 0.15, "ramp_s": 0.9, "full_s": 1.05, "hold_radius_m": 0.06,
  "speed_cap": 400.0, "sane_speed": 32.0, "over_s": 0.8,
  "skin": 0.25, "marker_kind": 6,
  "props": [{"kind": 0, "tool": 3, "at_zero": 6.2, "at_full": 30.0, "size_max": 4.0, "radius": 0.065, "mass": 0.85},
            {"kind": 1, "tool": 4, "at_zero": 5.4, "at_full": 26.0, "size_max": 2.0, "radius": 0.085, "mass": 2.4},
            {"kind": 2, "tool": 5, "at_zero": 5.8, "at_full": 32.0, "size_max": 3.0, "radius": 0.095, "mass": 7.5}],
  "prop_size": [0.25, 4.0],
  "flight": {"drag": 0.9985}
}
```

| Field | Meaning |
|---|---|
| `tap_s` | a release before this hold time (s) is a tap |
| `ramp_s` | hold time (s) from charge 0 to charge 1 |
| `full_s` | `tap_s + ramp_s`: the hold time of full charge |
| `hold_radius_m` | a press that moves the prop more than this (m, drag plane) is a carry |
| `speed_cap` | the one safety limit (m/s) of a launch: no player reaches it as a felt cap |
| `sane_speed` | past this speed (m/s) a throw is absurd: the client draws the aim in the danger style |
| `over_s` | past `full_s`, the speed grows by e for each `over_s` (s) more |
| `props[]` | per prop kind (§2.9): its tool, the speed at charge 0 and at charge 1 (m/s). `size_max`: the largest size of the kind (§8.5). `radius` (m, a box: its largest half side) and `mass` (kg): the prop at size 1. |
| `prop_size` | the smallest size of a thrown prop and the largest of all kinds (§8.5) |
| `flight` | `drag`: a free prop's velocity is multiplied by it each substep. The aim line flies its prop with it, with the substep `HELLO.dt`, gravity and the room's fans (§11.4), so the line is the path of the prop. |
| `skin` | after a swept contact, the prop stops this fraction of its radius inside the surface |
| `marker_kind` | the marker kind of the charge (6) |

`HELLO.speed_cap` (15 m/s in the stand-in) is now only the speed past which a
prop gets the swept contact of §8.4. All motion in the room, of props, of the
hand and of Boop, is limited only by the safety limit `charged_throw.speed_cap`.
Boop's vertices also keep a shape speed of 21 m/s relative to his centre of
mass (`server/limits.py`, `BODY_SHAPE_SPEED_MS`). The body as a whole can fly
at the safety limit.

### 8.3 Marker kind 6 `charge`

While a prop tool is held still past `tap_s`, each `SNAPSHOT` has one marker
record for it:

| Field | Value |
|---|---|
| `slot` | the prop id |
| `kind` | 6 |
| point | the aimed point on Boop (it follows Boop) |
| target | x: charge 0 to 1, y: launch speed at this hold (m/s, past `at_full` in the overcharge), z: hold time (s) |

The marker ends at the release, or when the press becomes a carry.

### 8.4 Fast props

A charged prop faster than `HELLO.speed_cap` gets swept contact with Boop and
the room. Each substep, the server finds the first time at which the prop
touches a surface point of Boop (sphere or box against points) and moves the
prop back to that time, `skin` of a radius inside the surface. The normal
contact then gives the reduced-mass impulse. The room box keeps the prop inside. The cap of such a prop only goes down. When
the prop is at the normal cap or slower, it is a normal prop again.

### 8.5 Command `throw_prop`

| `cmd` | Arguments | Effect |
|---|---|---|
| `throw_prop` | `kind` (`0` ball, `1` crate, `2` bowling ball), `pos` (`[x,y,z]` m), `vel` (`[vx,vy,vz]` m/s), optional `size`, optional `aim` | Spawns and launches a prop from `pos` (clamped inside the room box shrunk by prop radius) with velocity `vel` (capped to the safety limit `HELLO.charged_throw.speed_cap`). Launches faster than `HELLO.speed_cap` enter the same fast-prop swept-contact path (§8.4). Returns `result: {prop, speed, size}` and emits `SCENE` and `EV_TOOL`. |

`size` is the player's size of the prop (1 when it is missing): its radius (a
box: its half sides) times `size`, its mass times `size`³. The server holds it
from `prop_size[0]` to the kind's `size_max`, and the radius to 0.45 of the
smaller of the room's height and depth. `result.size` is the size it used. A
size that is not a positive number gives `error: "range"`.

`aim` is `{vertex, epoch, target, t}`: the slingshot aimed at surface vertex
`vertex` (the global surface index, topology `epoch`) of the Boop that the
client drew, and expects the prop there, at `target` (`[x,y,z]` m), after `t`
seconds (0 < t ≤ 2). The client draws Boop a frame or more behind the server.
The server makes the same guess with its own Boop: the vertex now, plus Boop's
velocity times `t` (and gravity while he is in the air). It moves `vel` by the
difference over the flight, with the drag of the flight. A still Boop gives no
change. A broken `aim`, or a difference of more than 0.8 m, leaves `vel` as
sent. An `aim` that is not an object gives `error: "range"`. A side slingshot
sends no `aim`.

## 10. Additions for the Range (additive, version 1)

The Range (`docs/RANGE.md`, the design of record; `server/range_world.py`) is a
play mode that the player enters on purpose. The right wall of the room opens
onto a row of hand-made stunt rigs (six stages). In each rig the player launches
Boop with a launcher to break a barrier or ring a bell, and Boop must stay
whole. The Range carries all pay and progress of the game: its wallet is the
one money (the play room pays nothing, §6). The Range adds `HELLO` fields, a
`SCENE` field, commands and one event type. All are additive: the protocol version stays 1, and a client that does
not know them ignores them (§1.5). When the Range is off, the room and its
physics are exactly as before.

### 10.1 `HELLO.range`

```json
"range": {
  "open_x": 1.2, "rig_gap_m": 2.0, "stand_x_m": -0.8, "view_m": [10.0, 5.625],
  "measures": ["distance_m", "max_height_m", "top_speed_mps", "air_time_s", "bounces", "peak_force_n"],
  "levels": [{"key": "s1", "name": "Cardboard Door", "goal_text": "Break the door. Stay whole.",
              "size": [12.0, 5.5], "launch": [0.0, 0.0],
              "pieces": [{"id": 1, "key": "door", "kind": "barrier", "pos": [8.0, 3.0], "angle": 1.5708,
                          "length": 6.0, "r": 0.12, "goal": true,
                          "params": {"need_n": 1200.0, "mat": "cardboard"}}, ...],
              "pay": {"rate": 10, "first": 50, "repeat": 5}}, ...],
  "launchers": ["sling", "cannon"],
  "cannon": {"stroke_m": 0.3},
  "seat": {"sling": {"pouch": [0.0, 0.55], "sit_m": 0.12},
           "cannon": {"pivot": [-0.05, 0.3], "seat_m": 0.1, "back_m": 0.5, "front_m": 0.28,
                      "radius_m": 0.24, "margin_m": 0.03},
           "clear_m": 0.02, "com_h_m": 0.204},
  "sling_stroke_m": [[18.0, 0.45], [22.0, 0.6], [26.0, 0.65]],
  "pushed_parts": {"sling": ["torso"], "cannon": ["torso", "pelvis"]},
  "pull_min": 0.08, "angle_deg": [-30.0, 85.0],
  "angle_deg_by_launcher": {"sling": [0.0, 85.0], "cannon": [-30.0, 45.0]},
  "launcher_pick_from": 3, "material_from": 5,
  "parts": {"names": ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"],
            "core": ["head", "pelvis", "torso"],
            "limit_jkg": {"head": 40.0, ...}, "tear_limit": {"arm_l": 3.4, ...},
            "gear": {"head": "range_gear_head", ...}, "surf_part": "4444...3333"},
  "load": {"crush_ticks": 3, "tear_ticks": 2, "steps": [0.5, 0.6, 0.7, 0.75, 0.8, 0.9]},
  "fail_end_s": 1.2
}
```

| Field | Meaning |
|---|---|
| `open_x` | x of the open wall (m) |
| `rig_gap_m` | from the open wall to a rig's x = 0 (m). A rig's y = 0 is the floor. |
| `stand_x_m` | where the server keeps Boop's rest body from the launcher's x = 0 (m) in the room phase. The page draws him in the launcher's seat from the first frame (a render transform), and the launch starts from the seat. |
| `view_m` | the play view, width and height at Boop's plane (m) |
| `levels` | the six stages in order: the still overview's `size` (m), where Boop stands (`launch`, rig coordinates: y is the top of a ledge), the pieces in the room builder's schema (`pos` is the centre, `angle` in radians, `r` the kind's radius; barriers and targets are goals with `params.need_n`, in N: the impulse need is `need_n` × 1/30 s), and the pay ($) |
| `launchers` | the launcher keys. The Spring Cannon comes free with the clear of stage 2. |
| `cannon` | the Spring Cannon's stroke (m): a full charge draws its plate back by this much |
| `seat` | where a launch starts. `seat_pose` (server/range_world.py, and `seatPose` in client/src/range_logic.js) gives Boop's centre from the launcher's x = 0 and his turn: in the Sling's pouch (`pouch` plus `sit_m`, drawn back along the aim by the pull times the stroke, never under `com_h_m` + `clear_m`), or head first in the cannon's trough (`seat_m` from the `pivot` along the barrel, which rises on its post at low angles). The page draws him there before the release; the server starts the launch with the rest body moved (and turned) there, so the release has no jump. |
| `sling_stroke_m` | each Sling tier's top speed (m/s) and its fixed stroke (m), as pairs |
| `pushed_parts` | the parts that each launcher's plate pushes (the Sling's pouch holds the chest) |
| `angle_deg_by_launcher` | each launcher's aim range (deg); `angle_deg` is the range of both |
| `pull_min`, `angle_deg` | the shortest pull that launches, the aim's range (degrees, + is up) |
| `launcher_pick_from`, `material_from` | the stage (1-based) from which the page shows the launcher pick and the material swatches |
| `parts` | Boop's parts, the core parts (a knock-out), each part's bare crush limit (J/kg) and each limb's tear limit (stretch ratio), the boost of each part's gear, and the part of each surface vertex (one digit for each vertex of `SNAPSHOT` body 0). `surf_part` is `""` when the `HELLO` went out before the server had loaded Boop (the web preview's worker: the page connects during the load). Then the next `SCENE.range` carries `surf_part` (§10.2). |
| `load` | the crush mean (ticks), the tear hold (ticks), the shares of a limit at which event 7 comes |
| `fail_end_s` | the time between a knock-out or a pop and the card (s) |

The lane: the floor goes on along the whole lane. The ceiling (plane 1) is
open (sky) and the right wall (§2.9 plane 3) is open while the Range is on.

### 10.2 `SCENE.range`

```json
"range": {
  "on": true, "phase": "tally", "open_x": 1.2, "rig_x": 3.2, "hold": false,
  "objects": [], "best": {"distance_m": 11.4, ...}, "runs": 3,
  "level": 0, "levels_open": 2, "launcher": "sling", "launchers": ["sling", "cannon"],
  "kit": {"levels": {}, "tiers": {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 0, "chestpad": 0},
          "launch_speed_max_mps": 18.0, "power_mps": {"sling": 18.0, "cannon": 18.0},
          "pull_length_m": 0.45, "gear": {"range_gear_head": 1.6, "range_gear_legs": 1.0, "range_gear_body": 1.0},
          "limits": {"head": 64.0, ...}, "tear_limits": {"leg_l": 3.0, ...},
          "launch_zone": {"sling": {"risk": 0.73, "hurt": 0.83, "part": "torso", "safe_mps": 14.9, "whole": false,
                                    "angles": [[0.0, 0.74, 0.84], [45.0, 0.73, 0.83], [85.0, 0.73, 0.83]]}}},
  "broken": ["door"], "met": ["door"], "best_goal": {"s1/door": 1031.6},
  "run": {"id": 4, "launcher": "sling", "hurt": false},
  "last_run": {...}
}
```

- `run.hurt`: a part gave out in this run (a knock-out or a pop). On a long
  course (`course`) the run then goes on until the limp body rests, at most
  14 s (`server/range_flight.py` `LONG_FAIL_END_S`); the page's bar gives no
  best for it. `field_best_m` (the Open Field) is set at the end of a whole
  run only: a hurt run never sets it.

- `phase`: `off` (the sandbox), `room` (Boop stands at the launcher; a run
  starts at `range_launch`), `flight` (a run is on; `run` is present) or
  `tally` (the run ended; `last_run` holds it).
- `rig_x`: the world x of the stage's x = 0. `level`: the stage (0-based);
  `levels_open`: the stages the player may pick (the cleared ones and the next).
- `launcher`: the launcher of the next launch; `launchers`: the ones the kit has.
- `kit`: the kit in real units: each launcher's speed at a full pull, the Sling
  band, the gear factor of each part group, and each part's limit with its gear.
  `kit.tiers`: the tier of each kit row that these values match now (the
  server's KIT is the one home of the tier values); the page draws the gear and
  the tier marks from it. `kit.levels` is set only by the test hook `range_kit`.
- `kit.launch_zone` (2026-12-08): for each launcher that he owns, the part of
  the pull where the launch itself hurts him with the gear and the material
  now (`server/range_launch.py`). `hurt`: the pull where it starts (1: no pull
  hurts him). `risk`: the pull where a part passes 75 % of its limit. `part`:
  the part that gives out first. `safe_mps`: the fastest launch that leaves
  him whole. `angles`: `[angle deg, risk, hurt]` for each measured aim angle.
  The page takes a straight line between the two angles next to the aim.
  `risk` and `hurt` at the top are the lowest of all the angles. A launcher
  with no measured load has no entry, and the page then shows no zone.
- `broken`, `met`: this run's goals (piece keys). `best_goal`: the best hit on
  each goal of each stage, `"<stage>/<piece>"`, in N.
- `surf_part`: only when the `HELLO` went out with an empty
  `range.parts.surf_part` (§10.1), and only after Boop is loaded: the part of
  each surface vertex, as in §10.1. The client uses it in place of the
  `HELLO`'s. A `HELLO` after the load has it. Once a `HELLO` went out without
  it, each later `SCENE.range` of that server carries it (about 1.5 kB).
- A `SCENE` comes when the Range turns on or off, when a run starts or ends, and
  after each command of §10.3 that changes something.

### 10.3 Commands

| `cmd` | Arguments | Effect |
|---|---|---|
| `range` | `on` (bool) | Turn the Range on (`phase` `room`, Boop at the launcher of the stage) or off. Off puts Boop back in the room (discontinuity) and closes the wall. |
| `range_level` | `level` (int, optional), `launcher` (`sling` or `cannon`, optional) | Pick an open stage (a fresh rig, Boop at its launcher, discontinuity) and/or the launcher. An unopened stage or a launcher the kit has not: error `range`. |
| `range_launch` | `dir` ([x, y], any length), `pull` (0 to 1), `launcher` (optional), `hold` (optional bool: the Space key is down in the pull, and the spread is on from the start for a player who owns the Spread) | Only in `room`. Boop starts from one exact rest pose, moved into the launcher's seat (§10.1 `seat`: the pouch or the trough, drawn back by the pull; discontinuity); the launcher's plate pushes its `pushed_parts` over its fixed stroke like a released spring (a real contact; the Sling's 0.45 to 0.65 m, the Spring Cannon's 0.30 m). Exit speed = the launcher's speed at a full pull × `pull`. The angle is clamped to the launcher's `angle_deg_by_launcher`. A pull under `pull_min`: `result` `{"launched": false}`. Else `{"launched": true, "speed_mps", "angle_deg", "launcher", "stroke_m"}`. The run starts now. |
| `range_hold` | `on` (bool) | Spread while true, tuck (a head-first dart along the flight) while false. Only in `flight`, and not after a knock-out. On the Range it acts for a player who owns the Spread (§10.10). For other players `result.hold` is false. |
| `range_end` | none | End the run now (`end` `tap`). `result` `{"ended": bool}`. |
| `range_again` | `next` (bool, optional) | Back to the launcher (`phase` `room`) with a fresh rig and one exact rest pose: the same launch gives the same run. `next`: the next stage when it is open. |
| `range_kit` | any of `sling`, `cannon`, `helmet`, `kneepads`, `chestpad`, `glide` (levels), a pose row (`pose_spread`, `pose_ball`, `pose_brace`, `pose_air`: 0 or 1), `open` (stages open), `carry` (bool) | A test hook: set the kit with no money. The hook gives each pose that the command does not name. `glide` sets the wings on each stage (the wallet's Glide Suit acts on the long courses only). `open` also opens each long course. `carry: false` makes each try start on whole barriers (the stage proofs); `true` is the game's rule (barriers keep their damage). The wallet sets the kit again after a buy, a restore or a stage cleared (§10.7). `result` `{"kit": {...}}` as in §10.2. Works at any time. |
| `range_buy` | `key` (a kit key or a toy key) | Buy the next tier with the wallet's money (§10.7). A toy key buys the toy's next step (§10.8). `result` `{"range": key, "level", "price", "money_cents"}`. Error `range` if the key is not for sale or at its top, `funds` if the wallet is short. |
| `range_equip` | `key` (a kit key), `level` (int) | Wear a tier that the wallet owns (the shop, §10.7): from the row's `wear_min` to its owned level. Gear's level 0 takes it off. No money moves; a buy wears its new tier. The kit and Boop's seat follow at once. `result` `{"range": key, "worn", "level"}`. Error `range` for a tier not owned or under `wear_min`. |
| `range_restore` | `best`, `best_goal` (the records, as in §10.2), `wallet` (optional: the save blob of §10.7) | Restore a save. Records keep the larger value. The wallet loads once per server session; a later or broken blob changes nothing. `result` `{"restored": true, "wallet": bool, "money_cents"}`. |

`range_hold`, `range_end`, `range_again`, `range_launch` need the Range on
(else error `range`). `range_level`, `range_kit`, `range_buy`, `range_equip`
and `range_restore` work at any time.

### 10.4 The run record

At the end of each run `SCENE.range.last_run` holds it (and event 13 with `a`
= 2). The client hook `window.__squishyRange.onRunEnd(cb)` gives it to other
modules.

```json
{"id": 3, "end": "rest", "level": "s1", "level_index": 0, "launcher": "sling",
 "launch": {"pull": 0.85, "angle_deg": 20.0, "speed_mps": 11.9},
 "result": "clear", "part": "", "why": "", "passed": "", "piece": "", "share": 1.0, "part_share": 0.0, "gave": [],
 "goals": [{"key": "door", "kind": "barrier", "need_n": 1200.0, "force_n": 1200.0, "met": true, "hits": 1}],
 "crush": {"head": 6.1, ...}, "crush_share": {...}, "tear": {"leg_l": 1.21, ...}, "tear_share": {...},
 "launch_crush": 0.31, "launch_crush_jkg": 18.4, "limits": {...}, "tear_limits": {...},
 "measures": {"distance_m": 9.1, ...}, "records": [], "time_s": 2.3,
 "pay": {"run": 4, "lines": [...], "total_cents": 5000, "walls_before": 0, "money_cents": 5000}}
```

- `result`: `clear` (every goal met and Boop whole), `weak` (a goal not met),
  `ko` (a core part gave out) or `pop` (a limb gave out). A knock-out or a pop
  wins over a met goal: only a whole Boop clears.
- `part`, `why`: the part that gave out and how (`crush`, `tear`, `crush_launch`
  in the launcher); for a weak run `why` is `short` (no hit on the goal),
  `over` (past it) or `soft` (a hit under the need), and `piece` names the goal.
- `passed`: for a run with `why` `over`, the side on which he passed the goal:
  `over` or `under` (the height of his centre where he passed its far side,
  against the middle of the goal). Empty in each other run.
- `share`: the part of the goal reached (1 for a clear); it sets the pay.
- `goals[].force_n`: the best hit, the impulse into the face over a 0.1 s
  window divided by 1/30 s (N). A barrier breaks in the substep where it
  reaches `need_n`; the impulse past the need goes back to Boop.
- `crush`: each part's peak crush (J/kg): the mean elastic energy over 3 ticks
  plus half the square of the part's contact impulse over 3/60 s per kg of Boop.
  `tear`: each limb's peak stretch held 2 ticks. `launch_crush_jkg`: the trunk's
  peak crush during the launcher's push.
- `end`: `rest`, `gave` (`fail_end_s` after a knock-out or a pop), `out` (past
  the rig), `tap` or `time`. A run that ends under 2 m with no goal met and
  nothing given out is no run: no record, no pay, `phase` back to `room`, and
  event 13 with `a` = 4.

- `pay`: what the wallet paid for this run, as `SCENE.range.wallet.last` (§10.7).

### 10.5 Event type 13 `range`

| Field | Value |
|---|---|
| `body` | 0 |
| `a` | 1 = run start, 2 = run end, 3 = bounce, 4 = no run (under 2 m), 5 = goal hit, 6 = a part gave out, 7 = a part's load passed a step, 8 = the launcher's push ended |
| `b` | the run id |
| `pos` | Boop's centre |
| `vec` | 1 to 4, 8: Boop's velocity. 5: [piece id, 1 if met, best hit N]. 6: [part index, 1 knock-out / 0 pop, 1 crush / 2 tear]. 7: [part index, strain, limit]. |
| `magnitude` | start: the speed (m/s). End, no run: the distance (m). Bounce: the speed. 5: hit / need. 6, 7: strain / limit. 8: the trunk's crush share of the launch. |
| `param` | the number of runs done |

Events of type 13 never change the physics.

### 10.6 Positions far from the room

`SNAPSHOT` positions in `f32` (§2.1) carry the rigs. The `u16` encoding
(`quant` is the room box) cannot: use `f32` with the Range.

### 10.7 `SCENE.range.wallet` and the Range's buys

The Range's wallet (`server/range_wallet.py`) holds the money in whole cents and
the player's progress: the kit levels, the clears and the runs. It pays each run
as the run ends (`docs/RANGE.md` section 7). Nothing else pays.

```json
"wallet": {
  "currency": "$", "money_cents": 5000, "earned_cents": 5000,
  "kit": [{"key": "helmet", "name": "Helmet", "tier": "Hard Hat", "kind": "gear", "parts": ["head"],
           "level": 1, "worn": 1, "wear_min": 0, "top": 2, "value": 1.6, "now": "x1.6", "price": 150.0,
           "text": "...", "tiers": [{"level": 0, "name": "", "value": 1.0, "now": "none", "price": null,
           "free_at": null}, {"level": 1, "name": "Hard Hat", "value": 1.6, "now": "x1.6", "price": 15.0,
           "free_at": null}, ...]}, ...],
  "levels": [{"key": "s1", "name": "Cardboard Door", "cleared": 1, "open": true,
              "pay_rate": 10, "pay_first": 50, "pay_repeat": 5}, ...],
  "open": 2, "walls_broken": 1, "runs": 4, "last_fail": "weak_sling",
  "goals": {"tracks": [{"key": "distance", "name": "Distance", "unit": "m", "text": "...", "count": false,
                        "streak": false, "now": 0, "best": 17.97, "medals": 1,
                        "tiers": [{"tier": 1, "medal": "bronze", "at": 15.0, "dollars": 3.0, "got": true}, ...],
                        "next": {"medal": "silver", "at": 30.0, "more": 12.03, "share": 0.198,
                                 "text": "13 m more for the silver distance medal"}}, ...],
            "nearest": {"track": "distance", "medal": "silver", ...}, "medals": 3, "medals_max": 24},
  "next": [{"key": "kneepads", "name": "Kneepads", "tier": "Foam Pads", "kind": "gear", "level": 1,
            "now": "none", "next": "x1.45", "now_v": 1.0, "next_v": 1.45, "parts": ["leg_l", "leg_r"],
            "price": 55.0, "runs": 2, "text": "..."}, ...],
  "launcher_pick_from": 3, "material_from": 5, "fill": "air", "fills": [...],
  "last": {"run": 4, "lines": [{"kind": "first", "key": "s1", "text": "Cardboard Door: first clear", "cents": 5000}],
           "total_cents": 5000, "walls_before": 0, "money_cents": 5000},
  "restored": true,
  "save": {"format": "squishy-range-wallet", "version": 1, "cents": 5000, "earned_cents": 5000,
           "spent_cents": 0, "progress": {"kit": {}, "cleared": {"s1": 1}, "runs": 4, "worn": {"sling": 0}}}
}
```

A launcher row of `wallet.kit` has `"use"` (2026-12-08, `server/range_progress.py`
`launcher_use`): what its next tier gives him with the gear that he owns, or `null` at the top
tier. `{"safe_now", "safe_next"}`: the fastest launch that leaves him whole, now and with the tier
(m/s). `"grows"`: that speed grows by 5 % or more at the usual aim. `"pull_hurt"`: his last pull
with this launcher is in the tier's hurt zone. `"use"`: the tier is of use now (`grows`, or not
`pull_hurt`). `"held"`: the gear row that holds the tier back (empty when it is of use, or when
no gear for sale covers the part). A launcher row of `wallet.next` has `"use"`, `"held"`,
`"safe_now"` and `"safe_next"` too. A launcher of no use goes last in `wallet.next`, and its
`held` gear takes its place.

`SCENE.range.damage` (barriers keep their damage, 2026-12-08): one entry for each barrier that
stands and has a crack, by its piece key: `{"pid", "share", "t", "side"}` is the crack of this
run's hardest hit (`share` 0: none yet; `t` in m from the piece's middle). A barrier that keeps
damage from failed tries of its stage also has `"carry"` (a share of its whole need, 0.70 at
most), `"marks"` (the kept cracks, `[t, share, side]` each, six at most), `"need_n"` (the force
that it needs now) and `"need_base"` (its whole need). The save keeps it in
`progress.damage`: `{"<stage>/<piece>": {"carry", "marks"}}`. A clear of the stage removes its
entries. `last_run.goals[].need_n` is the need of that run.

- `kit`: each row, its level, value and the price of the next tier (null at
  the top or not for sale: the Spring Cannon's first tier is the clear of
  stage 2). `worn`: the tier that the player wears (the owned level unless he
  chose a lower one in the shop, `range_equip`; the kit's physics use it).
  `wear_min`: the lowest tier he can wear (a launcher's first real tier, gear's
  0: none). `tiers`: the whole ladder for the shop, each tier's name, value and
  price (null: tier 0, or not for sale; `free_at`: the stage whose clear gives
  it). `line`: the tier's own plain line, when the row has one. `dream`: true
  for a dream item (a far goal; the shop's shelf marks it).
- `levels`: the stages, their clears and pay. `walls_broken`: the stages
  cleared in order from the first.
- `next`: the run card's two buys. The buy that answers the last failure comes
  first when the wallet holds it (`last_fail`: the part that gave out, or
  `weak_<launcher>`), then the cheapest; the launcher that the last run did not
  use comes after the gear. `runs`: the failed runs of the newest stage that
  each still needs (0 when the money is there). `now_v` and `next_v`: the
  value now and after the buy (gear: the factor on the parts' limits; a
  launcher: its top speed in m/s), for the card's plain line ("His legs get 45%
  tougher.", "Launches him 22% faster."). `now` and `next` are the same values
  as short text (kept for old pages).
- `courses`: one row for each long course, `{"key", "name", "cleared", "open",
  "opens_after"}`. A course opens when the first `opens_after` stages are
  cleared (the Open Field 2, the Greenhouse 3, the Brick Viaduct 6). `range_level` with a
  `course` that is not open gives the error `range` with `{"locked": key}`.
  `SCENE.range.courses_open` lists the keys of the open courses (it also
  follows the test hook `range_kit` `open`). The long courses use the
  wallet's kit and pay like a stage (2026-12-08): `free_kit` and `no_pay` in
  the course rows of `HELLO.range.courses` are false.
- `toys`: the Toys shelves (§10.8), one row for each toy in the form of a
  `kit` row: `kind` `"toy"`, `level` (the step that the player owns), `value`
  (the count of that step), `price` (of the next step, null at the top),
  `tiers` (each step's `value`, `price`, `line` and `helps_from`: the first
  stage where it helps). `worn` is the level and `wear_min` is 0: a toy is
  not worn.
- The kit row `glide` (kind `flight`) is for sale when a long course is open.
  Its tiers carry a `line` (the plain words of the tier).
- `last.lines` on a course with no goal (the Open Field): one line for each
  measure that paid, `kind` `distance` or `air`, with the measure in `value`.
- `last.lines`: the pay of the last run (`kind` `first`, `clear` or `test`), in
  cents. `total_cents` is the wallet's gain.
- `goals` (the goal ladders, 2026-12-08, `server/range_goals.py`): four
  tracks (`distance`, `force`, `air`, `landing`), each with four medals. A
  track has its `best`, the `medals` paid, its `tiers` and its `next` medal
  (null at the top). `landing` counts clean landings in a row (`streak`
  true): `best` is the longest row, `now` is the row at this time, and its
  `next` counts from `now`. `nearest` is the next medal with the largest
  share of its step done (null before a track has a value): the card's one
  line. A new medal pays one time, with its run: one
  line in `last.lines` of the `kind` `medal`, with the track in `key`, the
  tier (1 to 4) in `value` and the medal's name in `text`. The save keeps
  `progress.goals`: `{"best": {track: value}, "medals": {track: count},
  "streak": {"landing": row}}`.
- Pay: a clear pays the first-clear prize, then the repeat prize. A fail on a
  stage not cleared pays the rate × the share (at least 0.4); on a cleared
  stage half the repeat prize × the share. A knock-out and a pop pay the same
  as a weak run. No run (under 2 m) pays nothing.
- `save`: the blob that the client keeps in `localStorage` (key
  `squishy_range_v1`, with the records `best` and `best_goal`) and sends back
  with `range_restore` on the next connect. The format name is the one of
  `client/src/range_money.js`. The money of a restore is the saved money plus
  what this server session earned before it; the kit levels and the clears are
  the larger of the two. `progress.worn` (only when a worn tier is under the
  owned one) keeps the shop's choice.

The Range's limits stay its own: the room's safety limit (`server/limits.py`,
400 m/s) never changes a Range launch. While the Range is on, a vertex keeps
the Range's absolute limit (60 m/s), the rollback guard is 80 m/s, the whole
body's spin keeps 14 rad/s, and `test_launch` / `test_place` cap at
`HELLO.limits.range_launch_max_mps` (40 m/s).

### 10.8 The toy box (`HELLO.range.toybox`, `SCENE.range.toybox`)

One inventory of toys for the Range and the room (`server/toybox.py`,
`docs/worklog/toybox.md`). A course toy stands on the floor of the stage that
shows (rig y = 0), in the middle of the lane, at a rig x that the player picks.

- `HELLO.range.toybox`: `order` (the tray's order), `toys` (by key: `name`,
  `does`, `where` (`course` or `body`), `count` (the free set of a new save),
  `spots` (the cost of the toy: the spots that it takes of a stage's build),
  `half_x` (m on the floor), `range` (the numbers of its physics on the
  Range), `room` (the numbers of its room piece)), `gap_m` (free floor between
  two toys), `room_scale` (a room toy is the Range toy at this scale).
- `SCENE.range.toybox`: the build of the stage that shows: `stage` (its key),
  `slots` (the spots of its build, 0 for no build), `used` (the spots that
  its toys take now, on the course and on Boop), `no_place` ([[x0, x1], ...]
  rig x spans where no toy may stand), `x_min`, `x_max`, `pieces`
  ([{`id`, `toy`, `x`}]), `pack` (the body toys strapped on), `owned` (the
  count of each toy: the wallet's Toys shelves, §10.7), `body` (the body toys on Boop now: `balloons` `"lift"`
  or `""`, `rocket` `""`, `"ready"` or `"burn"`, `popped` and `burns`: counts
  that go up at each pop and each burn, for the sounds), `spent` (the ids of
  the springs that fired in this run, for the dark deck).
- A spring is a flat `pad` row with `params.kick` (m/s): it kicks Boop along
  its face normal (straight up) at that speed, or faster when he comes in
  fast, up to the pad limit. Two rubber `plank` rows (`range.ramp` m long)
  go from the floor to the two ends of the plate. On the Range a spring fires
  one time in each run. After it fires, it is `spent` until the next launch or
  `range_again`. In the room a spring fires each time.
- A body toy goes on Boop at the launch and comes off at the run's end. The
  balloons carry his weight and pull his climb speed to `body.rise` m/s for
  `body.secs` s, then they pop. The rocket's burn pushes him along his body
  (pelvis to head) at `body.accel` m/s² for `body.secs` s.

| `cmd` | Arguments | Effect |
|---|---|---|
| `toy_place` | `toy`, `x` (rig x) | Only in `room`. The toy goes on the stage's course when it fits (§ above). The stage's space is built again with it. `result` `{"piece": {id, toy, x}}`. Error `range` when it does not fit, no spot or no toy is left. |
| `toy_move` | `id`, `x` | Only in `room`. Moves a placed toy when it fits there. |
| `toy_take` | `id` | Only in `room`. The toy goes back to the box. |
| `toy_pack` | `toy`, `on` (bool) | Only in `room`. Puts a body toy in the pack for the next runs, or takes it out. A body toy takes its spots of the build. Error `range` when the spots that are free are fewer. With the Range off: the toy goes on Boop at once, or comes off (§11.5). |
| `toy_fire` | none | In `flight` (or with the Range off): starts the burn of a strapped rocket to the end of its fuel. The page holds `range_burn` (§10.11) instead. `result` `{"fired": bool}`. |

The build of each stage stays for `range_again` and for each return to the
stage. The same build and the same pull give the same run.

Toys cost (2026-12-09). Each toy takes spots of the build of a stage: a fan, a
bounce pad, a mattress, a spring and the balloons take 1 spot each, and the
rocket takes 2. A toy on Boop takes spots as a toy on the course does. A
stage that teaches one pose has 0 spots.

The course `greenhouse` (`range_level` with `course: "greenhouse"`) is the
stage that needs a build. A low roof over the launch keeps each pull flat. The
glass roof (the `barrier` `glass`, 1100 N) is above the far half of the lane.
It opens after 3 stages. The wallet's kit and pay apply, as on the other long
courses. 2 toy spots.

The toys are for sale on the Toys shelves of the Shop (`SCENE.range.wallet.toys`,
`range_buy` with a toy key). A new save owns the free set: one fan, one bounce
pad, one mattress and one spring. The wallet's save keeps `progress.toys`
(`{"<toy>": level}`, levels over 0 only). A restore keeps the larger level of
each toy. When the owned count of a toy goes down, the newest placed toys of
that kind go back to the box, and a body toy with none owned leaves the pack.

The same toys go in the play room through the room builder (§11.5): a
`place_piece` with `toy` in place of `kind`. One inventory: the owned count of
a toy is the limit on each stage. In the room, a toy that the player owns has
no count: only `max_pieces` limits it (2026-12-08, §11.5).

### 10.9 The Far Field (2026-12-09)

The Open Field is the Far Field (`docs/RANGE.md` section 11). All of this is
additive. The code is `server/range_far.py`.

**The solver's frame.** On the Far Field the solver's body moves back by a
multiple of 512 m when it is more than 1,100 m past the launcher, and its
height moves in steps of 128 m. A `f64` origin keeps what was taken. Each
place in a `SNAPSHOT` is in the solver's frame: `pos`, the anchors, the props,
the slabs, the lost limbs and each event. The true place is the place in the
snapshot plus the origin (`x0`, `y0`) of the same snapshot. A snapshot after
a move of the origin has the discontinuity flag. The origin is 0 on each other
course and in the room.

**The extension `0x0103`** (§1.5) is in each `SNAPSHOT` while the Far Field is
the course. Its body has 52 bytes, little endian:

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | `f64` | `x0` | The origin's distance (m): add it to each x of this snapshot. |
| 8 | `f64` | `y0` | The origin's height (m): add it to each y. |
| 16 | `f32` | `tense` | 0 (limp) to 1 (tense). |
| 20 | `f32` | `stretch` | The drawn stretch of his body along his path: 1 is none. |
| 24 | `f32` | `catch` | The share of a catch that is done (0 to 1), or -1. |
| 28 | `f32` | `rho` | The air's density as a share of the ground's. |
| 32 | `f32` | `speed` | His speed (m/s). |
| 36 | `f32` | `rail` | The share of the rail that is done (0 to 1), or -1. |
| 40 | `u8` | `band` | The band under him: an index into `HELLO.range.far.band_ids`. |
| 41 | `u8` | `flags` | 1 touch, 2 on water, 4 in a jelly hill, 8 in an updraft, 16 a skid, 32 the ball is ready (the key is down and he is stiff enough: a touchdown is a pop), 64 a pop (for 0.2 s after it). |
| 42 | `u8` | `catch_lap` | The lap of the catcher of the last catch. |
| 43 | `u8` | `catch_idx` | Its index in the lap. |
| 44 | `f32` | `e` | The spring back of the last touchdown (0 to about 1). |
| 48 | `i8` | `gale` | The highest cloud deck under him, or -1. |
| 49 | `u8` | `gust` | The strength of the wind over the field: 255 is full, 0 is none. |
| 50 | `u8` | `crew` | The Band Crew's level in this try (0 to 3): which laps have catchers. |
| 51 | 1 byte | | Zero. |

**`HELLO.range.far`** is the layout, as data: `from_m` (the yard's end),
`lap0_m` and `lap_grow` (the laps), `bands` (`[kind, from, to]` as shares of a
lap), `band_ids`, `chimney`, `catchers` (`[share of the lap, height factor]`)
and `catch` (`h0`, `h_grow`, `r_share`, `laps`, `crew_at_km`, `crew_dv_gain`,
`crew_gain_from_lap`, `crew_wind_s`, `dv0`, `dv_grow`, `angle_deg`, `pull_s`), `hill`, `pond`,
`air`, `gale` (`floor_m`, `per_m`, `knee_m`, `low_per_m`, `ramp_m`, `sink`,
`down`, `down_full`, `gust_s`, `fade_s`), `cloud_decks`, `rail` (`gain`,
`len_m`, `names` for each tier), `landmarks` (`[distance m, kind]`),
`stretch` and `ext_id`. The page computes each place from these numbers and
draws it. It holds no copy of them.

**The command `range_tense`**, with `on` (bool): the Far Field's ball (the
page's A key) while true, limp while false. It acts in `flight` on the Far
Field only, not after a knock-out, and for a player who owns the Ball
(§10.10). `result` `{"tense": bool}`. While it is true and his level is 0.5
or more (flag 32), a touchdown is a pop (flag 64). There is no release to
time. While it is true he does not spread: the ball has no glide.

**The command `range_act`** (Boop acts, `docs/RANGE.md` section 12), with
`act` (`curl` or `brace`) and `on` (bool): the act's key is down while true.
It works at any time, also with the Range off (the play room). On the Range
it acts in `flight` on each course but the Far Field, and a key that is down
through the launch holds. A held `curl` is the ball: each hit on a surface
ends in a pop, with no release. A held `brace` stops dead and counts 2 times
on a goal. On the Range the act needs its pose (`curl`: the Ball, `brace`:
the Brace, §10.10). For other players `result.on` is false. `result`
`{"act": name, "on": bool}`. Another name gives the error `no such act`.

A course row of `HELLO.range.courses` can have `no_pay` (true): a training
stage. It pays nothing and is no goal of the track. No course has it now:
the Wall Kick (`wallkick`) had it in its first build and pays now (§10.10).

**`range_kit`** also takes `rail` (0 to 3) and `crew` (0 to 3: the Band
Crew's level, which wins over the odometer until the free kit ends). The
wallet's row `rail` (§10.7) has the tiers Hop Rail, Zip Rail and Sky Rail.
The rail acts on the Far Field only.

**`field_sections`** of the Field's course row is the count of repeating
sections that the page draws: the launch yard only. The bands start at
`from_m`.

**The goals** (§10.7) have a fifth track, `far`, and a sixth, `moves`
(§10.10).

**The Band Crew.** `wallet.goals.crew` is `{"odo_m", "level", "top",
"next_m", "more_m", "share", "levels": [{"level", "at_m", "text", "got"}]}`:
the Far Field's odometer (m), the crew's level, the odometer value of the
next level (null at the top), what is missing for it, the share of that step
that is done, and each level with its line. A run that reaches a level has
one line in `last.lines` of the `kind` `crew`, with `key` `crew`, the level
in `value`, its line in `text` and no money. The save keeps the odometer as
`progress.goals.odo_m` (a merge keeps the larger one). The crew's level of a
try is in the extension (`crew`): with level `n`, the laps `laps` to
`laps + n - 1` have catchers too, the `dv` of each band in the lap
`crew_gain_from_lap` (3) and in each later lap is `1 + n × crew_dv_gain`
times as large, and each catch makes the gust `n × crew_wind_s` longer. The
bands of the laps before `crew_gain_from_lap` are the same at each level.

### 10.10 Boop acts, the poses and their stages (2026-12-09)

The design is `docs/RANGE.md` section 12. The command is `range_act` (§10.9).

**The extension `0x0104`** (§1.5) is in each `SNAPSHOT` while an act is live
(a key is down, a level is not zero, or a pop runs), and for 0.5 s after
that. It is in no other snapshot: a page that gets none shows no act. Its
body has 8 bytes:

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | `u8` | `curl` | The level of the ball (the curl): 0 to 255 is 0 to 1. |
| 1 | `u8` | `brace` | The level of Brace. |
| 2 | `u8` | `pop` | The pop of now: 255 at its start, 0 at its end. |
| 3 | `u8` | `store` | The energy of the squash that a pop gives back: 255 is 150 J or more. |
| 4 | `u8` | `flags` | 1 the ball is ready (the key is down and the curl is deep enough: the next hit ends in a pop), 2 the ball's key is down, 4 the Brace key is down. |
| 5 | `u8` | `pops` | The count of pops, modulo 256. A change is a new pop. |
| 6 | `u8` | `power` | The energy that the pop of now gave back: 255 is 150 J or more. |
| 7 | 1 byte | | Zero. |

The page shows these on his body only (`client/src/act_fx.js`). A replay
frame has no acts.

**The poses are rows of the kit** (`wallet.kit`, §10.7) with the `kind`
`pose`: `pose_spread`, `pose_ball`, `pose_brace` and `pose_air`. Each has
one tier to buy. A pose row has four fields more:

- `hold`: the key of the pose on the page (`Space`, `A`, `S`, `D`).
- `for_sale` (bool): the player can buy it now. The poses come one at a
  time.
- `after` (a course key, or `""`): the pose is for sale after the first
  clear of this course.
- `teach` (a course key): the stage that teaches the pose. It opens with the
  buy.

The kit's boosts `range_pose_spread`, `range_pose_ball`, `range_pose_brace`
and `range_pose_air` are 0 or 1. On the Range the commands `range_hold`,
`range_act`, `range_tense` and `air_puff` do nothing for a pose that the
player does not own. With the Range off (the play room) each pose acts. The
row `glide` is for sale after the Spread.

**The stages of the poses** are course rows (`updraft`, `wallkick`, `gong`,
`float`, `backdoor`, `highpad`) with the `mode` `stage`. These fields of a
course row belong to them:

- `opens_with` (a course key, or `""`): the course opens when the first
  `opens_after` stages are cleared and the course `opens_with` is cleared one
  time or more.
- `needs` (a pose row's key, or `""`): the course opens for a player who
  owns this pose.
- `goal_card` (bool): the card of a clear names the course. A failed try
  shows the plain fact of the run, as on each other course. The card gives
  no advice.
- `free_kit` (true on the four stages that teach): the stage lends its kit
  (`default_kit`). The poses are not lent.

`HELLO.range.courses` has each. A `courses` row of the wallet has
`opens_with` and `needs`.

**The goal track `moves`** (§10.7) counts the stages of the poses that the
player cleared: 1, 2, 4 and 6 give its medals.

**The piece kind `plate`** is a steel wall: hard, with almost no spring back
and no goal. It has the fields of a `plank` and the material `steel`. No
stage uses it now.

### 10.11 Runs with picks (2026-12-10)

The design is `docs/worklog/picks-1.md`. The rules are `server/range_run.py`. The powers are
`server/range_powers.py`.

**The command `range_run`** (`op` and its fields). It works with the Range on, and not in a
flight. `restore` also works with the Range off.

| `op` | Fields | What it does |
|---|---|---|
| `start` | `seed` (int, optional) | A new run: its chain of six challenges. The first challenge opens. With a best run of 3 or more, the run starts with a pick. |
| `pick` | `id` (a power of the offer) | Takes the power. The next challenge opens. |
| `quit` | none | Ends the run now. It pays what it cleared. |
| `close` | none | After the end: back to the stage that he left for the run. |
| `restore` | `meta` (object) | The browser's saved meta: `runs`, `best`, `wins`, `unlocked`. The larger of each number stays. |
| `test` | `chain`, `powers` (lists of keys) | Test hook, as `range_kit`: a run with this chain and these powers. |

In a run, `range_level` with `level` or `course` is refused (`"run"`). `range_again` is refused
between the challenges. `range_again` in a flight ends the launch: it is a try.

**`SCENE.range.runmode`**: `state` (`off`, `play`, `pick` or `over`), `meta` (as above, and
`start_pick`), `pool` and `pool_max` (the powers that he can get). With a run also: `index`,
`count`, `chain` (`key`, `tier`, `kind`), `cleared`, `tries_left`, `tries_max`, `powers` and
`offer` (cards: `id`, `name`, `words`, `look`, `tags`; an offer card also has `pairs`), `combos`,
`name`, `fx` (the sum of the powers), `offer_start`, `won`, `pay_cents`, `new_powers`, `judge`
(the last try: `cleared`, `share`, `tries_left`, `state`) and `challenge` (`key`, `tier`, `kind`,
`name`, `goal_text`, `goal`).

`SCENE.range.last_run.runmode` is the judge of that launch. The pay of a run comes once, at its
end, in `last_run.pay` with the line kind `run` (and `first` for a won run).
### 10.12 The flight you steer (2026-12-10)

The design is `docs/RANGE.md` section 14. The code is `server/range_pilot.py`.

**The command `range_pitch`**, with `v` (number, -1 to 1): the tip keys.
+1 is nose up, -1 is nose down, 0 is no key. It acts while he is spread in
flight. It does nothing for a player who does not own the Spread. The run's
end lets go of it. `result` `{"pitch": number}`.

**The command `range_burn`**, with `on` (bool): the burn key. The rocket on
his back burns while it is on and fuel is left. It acts in `flight`, and with
the Range off (the play room) it acts at once. The run's end lets go of it.
`toy_fire` (§10.8) still burns all the fuel of a strapped rocket.

**The kit row `booster`** (`kind` `flight`, boost `range_booster`, 0 to 3):
the rocket of the Far Field. A run on the Far Field straps it at the launch
when the tier is 1 or more. It stays on his back after its fuel ends. The
tiers are in `HELLO.range.pilot.booster` (`tiers`: `[fuel s, push m/s²]`,
`names`, `low`: the fuel share that blinks).

**The glide rows** (`HELLO.range.glide_tiers`) have two fields more:
`control` (the authority of the tip keys) and `stall` (the stall angle in
degrees).

**The extension `0x0105`** (§1.5) is in each `SNAPSHOT` in flight on the
Range, and while a rocket is on his back (also in the play room). Its body
has 8 bytes:

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | `i8` | `pitch` | The tip of now: -127 to 127 is -1 to 1. |
| 1 | `u8` | `stall` | The stall that shows on his body: 0 to 255 is 0 to 1. |
| 2 | `u8` | `fuel` | The fuel share of the rocket: 0 to 255 is 0 to 1. |
| 3 | `u8` | `flags` | 1 the rocket burns, 2 a rocket is on his back, 4 a tip key is down, 8 he is spread. |
| 4 | `u8` | `tier` | The booster tier (0 none). A toy rocket on a stage is 1. |
| 5 | `u8` | `deploy` | How much of the wing is open: 0 to 255 is 0 to 1. |
| 6 | 2 bytes | | Zero. |

The page shows the fuel on the rocket (its lamp rings) and on the Boost chip
of the top band. A replay frame has no pilot.

## 11. Additions for the room builder (additive, version 1)

In the play room, the player can make the room larger and put pieces in it
(planks, pegs, spike boards, and the fans, pads, mattresses and springs of the
toy box, §11.5). There is no new message type:
`SCENE` gets two fields and there are six new commands. The protocol version
stays 1. A client that does not know these additions ignores them (§1.5).
The play room pays nothing: no command in this section gives money, rank or a
goal (docs/GAME.md). The right wall stays the door to the Range. The Range does
not use this section.

### 11.1 `SCENE.room`

```json
"room": {
  "min": [-4.8, 0.0, -0.8], "max": [4.8, 3.0, 0.8],
  "max_width": 19.2, "max_height": 4.5, "max_pieces": 120,
  "kinds": {"plank": {"r": 0.025, "lo": 0.12, "hi": 4.0, "d": 0.6}, "...": {}},
  "tune": {"size": [0.5, 6.0], "power": {"fan": [0.05, 150.0], "pad": [0.1, 4.0]},
           "fan": {"reach": 2.6, "mouth_w": 0.16, "spread": 0.12,
                   "force_prop": 24.0, "centre_k": 22.0, "lat_damp": 3.0}}
}
```

| Field | Meaning |
|---|---|
| `min`, `max` | the live room box (m). The width grows by the same distance to the left and to the right of x = 0. The floor and the depth do not change. |
| `max_width`, `max_height` | the largest room: 8 times the width and 3 times the height of the start room (`HELLO.room`), not more than 19.2 m and 7.8 m |
| `max_pieces` | the safety limit of the piece count (120) |
| `kinds` | the shape of each kind: `r` half thickness (m), `lo` and `hi` the length range (m), `d` the default length (m) |
| `tune` | the safety limits of a piece's `size` and of the `power` of a fan and a pad (§11.4), and the air of a size 1 fan on a prop (`fan`: the client's aim line flies a prop through it) |

`HELLO.room` stays the start room. The client keeps its camera fit on the start
room and moves the view along the live room (the side scroll is a client
matter: it eases, with a speed limit and an acceleration limit, and it does not
shake).

### 11.2 `SCENE.pieces`

An array. Each piece:

| Field | Meaning |
|---|---|
| `id` | an integer, unique in the room |
| `kind` | `plank`, `peg`, `spikes`, `pad` or `fan` |
| `pos` | `[x, y]`: the centre (m) |
| `angle` | rad: the axis is u = (cos a, sin a), the face normal is n = (-sin a, cos a) |
| `length` | m (0 for a peg) |
| `on` | false when the piece is outside the live room (after the room got smaller). Such a piece does nothing until the room is large again. |
| `size` | the player's size of the piece (§11.4), 1 for the piece of before |
| `power` | a fan and a pad only: the player's strength (§11.4), 1 for the piece of before |

The contact shape of a piece is a 2D capsule (a segment of `length` along u,
radius `r`) or a circle (a peg), through the full depth of the room. Each piece
acts on Boop and on each prop. A fast point gets a swept test, so a body at
34 m/s or a prop at 400 m/s does not go through a piece.

| Kind | What it does |
|---|---|
| `plank` | a solid board |
| `peg` | a rod in the back wall with a high grip: Boop can hang on it |
| `spikes` | a board with spikes on both faces. A hit faster than 0.7 m/s holds the touched flesh for 0.75 s. A hard pull tears Boop free. |
| `pad` | a bouncy board: it returns 1.3 times the closing speed (at least 3.6 m/s), up to 15 m/s (each times its `power`) |
| `fan` | air along n, to 2.6 m from the fan (times its `size`). It pulls a body to the axis of the jet. |

An impact on a piece is an `impact` or `prop_impact` event (§2.4). Boop or the
prop is party `a`. The piece is party `b`: `0x10000000 | (256 + id)`.

### 11.3 Commands

| `cmd` | Arguments | Effect |
|---|---|---|
| `set_room` | `width`, `height` (m) | Sets the live room, from the start room to `max_width` x `max_height`. Boop and the props move inside the new box. Returns `result` = `SCENE.room`. Out of range: `error: "range"`. |
| `place_piece` | `kind`, `pos` (`[x, y]`), `angle` (rad), `length` (m), optional `size` and `power`. A toy: `toy` and `pos` | Adds a piece. The server holds the centre inside the live room and the length in its range. Returns `result: {id}` and a `TOOL` event (`a` = 256 + the kind's index in `kinds`, `b` = 1). At `max_pieces`: `error: "range"`, `result: {reason: "max_pieces"}`. With `toy` (§11.5): the toy stands on the floor at `pos[0]`, with the optional `size`, `power` and `angle` of a fan or a pad. When the player owns none of it: `error: "range"`, `result: {reason: "no_toys"}`. |
| `move_piece` | `id`, and any of `pos`, `angle`, `length`, `size`, `power` | Moves or changes a piece. What it does not name stays. It lets go of what its spikes hold. The client sends it a few times a second while the player drags a piece, so Boop feels the piece move. |
| `remove_piece` | `id` | Removes a piece. A `TOOL` event with `b` = 2. |
| `clear_pieces` | none | Removes all pieces. `result: {removed}`. |
| `restore_build` | `room` (`{width, height}`), `pieces` (`[{kind, pos, angle, length, size?, power?}]`) | Sets the room and puts the pieces of a save (the client keeps it in `localStorage`). It does not hold a piece inside the room: a piece outside is off (`on: false`). Returns `result: {placed, room}`. |

Each command sends a new `SCENE`. A bad value gives `error: "range"`. These
commands are normal commands: they work in all play modes of the room and
need no unlock.

### 11.4 Size and power of a piece

The player sets the size of each piece and the strength of each fan and pad
(the owner, 2026-12-07). Both are scale factors of the kind's own numbers. 1
is the piece of before, and a save or a command without them gets 1.

| Field | Effect |
|---|---|
| `size` | A plank, a spike board and a pad: the thickness `r` times `size` (their ends set the length). A peg: the radius. A fan: the whole fan, and its air reaches `size` times as far and is `size` times as wide. |
| `power` | A fan: the push of its air on Boop and on a prop, times `power`. A pad: its kick, its gain and its top speed, times `power` (never over the safety limit of a vertex). Other kinds have no `power`. |

The server holds `size` and `power` inside `SCENE.room.tune` (safety limits of
the stand-in, not felt caps: docs/MVP.md). A value that is not a positive
number gives `error: "range"`. A stage piece of the Range has neither: the
Range does not change.

### 11.5 The toys of the toy box in the room

A toy of the toy box (§10.8) in the room is a room piece with `params.toy`
(the toy's key): the fan is a room `fan` (its jet), the bounce pad is a room
`pad` that throws along its face, the mattress is a `foam` piece (a core under
a soft shell of `params.soft` m). Each toy is the Range toy at `room_scale`. It
stands on the floor, inside the room. A pad throws toward the middle of the
room (`params.side`: 1 to +x, -1 to -x).

- The room has no count for a toy that the player owns (2026-12-08). The
  player can put it in the room as many times as `max_pieces` lets. A toy with
  none owned gets `no_toys`. The Range keeps the owned count on each stage.
- A toy fan and a toy pad take `size` and `power` (§11.4), and a fan also
  `angle`. `size` scales the whole toy (the length of a pad too), up to the
  size that fills the room's width. A fan's `angle` aims its air, up to 60
  degrees (1.0472 rad) from straight up. The fan stands on the floor at each
  angle. The spring and the mattress have no tune.
- `move_piece` on a toy reads `pos[0]`, and on a fan or a pad also `size`,
  `power` and `angle`. The toy stays on the floor.
- `restore_build` stands each saved toy (an item with `params.toy`) on the
  floor again with its tune, when the player owns at least one.
- The client makes a fan and a pad only as toys (2026-12-08). The `fan` and
  `pad` kinds with no `params.toy` stay in the protocol: the fan and the pad
  of an old save load as they were (place, aim, size and strength).
- `SCENE.room.toys`: `owned` (the count of each toy, the same as
  `SCENE.range.toybox.owned`) and `used` (the toys in the room, by key).
  `SCENE.room.kinds` lists `foam` while a mattress stands in the room.
  `SCENE.room.toys.body`: the body toys on Boop in the room (the same fields
  as `SCENE.range.toybox.body`). It is empty while the Range is on.
- The spring is a flat room `pad` with `params.kick` (m/s).
- The balloons and the rocket: `toy_pack` and `toy_fire` (§10.8) with the
  Range off. The balloons lift him at once. The rocket burns while the page
  holds `range_burn` on (§10.11). `toy_fire` still burns all of its fuel.
