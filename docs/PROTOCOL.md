# Wire protocol, version 1

**Status: DRAFT. Not locked.** The orchestrator locks this file at the start of
M1. After the lock, neither the server side nor the client side changes it
alone: a change is proposed to the orchestrator, who edits this file and bumps
the version byte when the change is not backward compatible.

One Python process in WSL2 does all physics. One browser page draws and plays
sound. They talk over one WebSocket on the loopback interface. Scripted tests
use exactly the same client-to-server messages as the browser.

## 1. Transport

| Item | Rule |
|---|---|
| HTTP | The server serves the client files at `/` and a health document at `/healthz` (JSON: `status`, `phase`, `progress`, `pid`, `port`, `protocol`). |
| WebSocket | `ws://<host>:<port>/ws`, binary frames only. One message per WebSocket frame. |
| Bind | Loopback only. Default port **47800**. If it is busy, the server takes a free port and writes the real one to `runs/server.json` (`pid`, `port`, `started`). |
| Origin | The server rejects a WebSocket whose `Origin` header is not `http://localhost:<port>` or `http://127.0.0.1:<port>`. A client with no `Origin` header is accepted only when the server was started with `--allow-no-origin` (scripted tests). |
| Clients | One controlling client at a time. A new connection replaces the old one, which is closed with code 4001. |
| Byte order | Little-endian everywhere. |
| Alignment | Every numeric array starts at an offset that is a multiple of 4 from the start of the message, so the client can view it in place as a typed array. Padding bytes are zero. |
| Units | Metres, seconds, kilograms. Right-handed, **Y up**. The room is centred on x = z = 0 with its floor at y = 0: x ∈ [−1.2, 1.2], y ∈ [0, 1.5], z ∈ [−0.8, 0.8]. The buddy faces +Z at rest. The default camera looks toward −Z. |

### Message header (4 bytes, every message, both directions)

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | `version` | Protocol version. This document: **1**. A receiver that sees another value closes with code 4002. |
| 1 | u8 | `type` | Message type, see below. |
| 2 | u16 | `flags` | Per-type flags. Unused bits are zero. |

### Message types

| Type | Name | Direction | Payload | When |
|---|---|---|---|---|
| 0x01 | `HELLO` | S→C | JSON | Once, first message after connect. |
| 0x02 | `TOPOLOGY` | S→C | binary | After `HELLO`, and whenever the surface topology changes and no diff is sent. |
| 0x03 | `SNAPSHOT` | S→C | binary | Every simulated frame (60 per second of game time). |
| 0x04 | `TOPO_DIFF` | S→C | binary | Optional, in place of `TOPOLOGY` for a tear. |
| 0x05 | `VERTEX_ATTR` | S→C | binary | When per-vertex colour data changes, at most 10 per second. |
| 0x06 | `SCENE` | S→C | JSON | After `HELLO`, and whenever props, bodies, unlocks or settings change. |
| 0x07 | `STATUS` | S→C | JSON | Loading progress, notices, errors. |
| 0x08 | `STATS` | S→C | JSON | Telemetry for the debug HUD, 4 per second. |
| 0x81 | `INPUT` | C→S | binary | Pointer state, at most 120 per second. |
| 0x82 | `COMMAND` | C→S | u32 `seq` + JSON | Discrete actions and settings. |

A JSON payload is UTF-8 text that follows the header directly. Receivers ignore
JSON keys they do not know.

### Connect sequence

1. The client connects. The server sends `HELLO`.
2. While the solver is not ready (kernel compilation at first start), the server
   sends `STATUS` with `phase: "loading"` and a `progress` from 0 to 1.
3. When ready the server sends `SCENE`, `TOPOLOGY`, `VERTEX_ATTR`, then one
   `SNAPSHOT` per frame.
4. If the socket drops, the client shows a clear message and retries once per
   second. A fresh connection always starts again at step 1.

## 2. Server to client

### 2.1 `HELLO` (0x01, JSON)

```json
{
  "protocol": 1,
  "game": "Squishy Studio",
  "build": "<short commit or 'dev'>",
  "tick_hz": 60,
  "room": {"min": [-1.2, 0.0, -0.8], "max": [1.2, 1.5, 0.8]},
  "position_encoding": "f32",
  "quant": {"min": [-1.4, -0.2, -1.0], "max": [1.4, 1.7, 1.0]},
  "tearing": "none",
  "presets": [{"id": 0, "name": "Jelly"}, {"id": 1, "name": "Gummy"}],
  "default_preset": 1,
  "tools": [{"id": 0, "name": "grab", "tier": 1}],
  "anchors": ["eye_l", "eye_l_right", "eye_l_up", "eye_r", "eye_r_right", "eye_r_up",
              "mouth", "mouth_right", "mouth_up", "head_centre"],
  "limits": {"max_verts": 65535, "max_props": 32, "max_pins": 16, "max_bodies": 4},
  "speed_cap": 10.0,
  "test_commands": false
}
```

- `position_encoding` is `"f32"` or `"u16"` (the M1 fallback). With `"u16"`,
  each coordinate is `quant.min + (value / 65535) * (quant.max - quant.min)`.
- `tearing` is `"none"`, `"A"`, `"B-fine"` or `"B"`.
- `presets` and `tools` list only what survived its gates. `anchors` gives the
  order of the anchor points in every `SNAPSHOT`. Anchors repeat per buddy body
  in body order.

### 2.2 `TOPOLOGY` (0x02, binary)

The full render surface of all soft bodies. Vertex and triangle numbering is
**stable**: a later message never renumbers. Vertices are only appended. A
removed triangle is overwritten with `(0, 0, 0)`.

| Offset | Type | Field |
|---|---|---|
| 0 | header | `flags` bit 0: this message answers a `resync` command |
| 4 | u32 | `topo_epoch` (starts at 1, +1 per change) |
| 8 | u32 | `n_verts` |
| 12 | u32 | `n_tris` |
| 16 | u32 | `n_bodies` |
| 20 | u32 | reserved (0) |
| 24 | u32[3·n_tris] | `tri` — vertex indices, wound so the normal points out of the material |
| … | f32[3·n_verts] | `rest_pos` — rest position, for shading and interior texturing |
| … | u32[n_verts] | `weld` — index of the representative vertex. Vertices with the same `weld` value are drawn as one (shared position average and shared normal). Identity when not welded. Intact seams of candidates B and B-fine use this. |
| … | u16[n_verts] | `piece` — connected-piece id, 0 is the core piece of body 0. Padded to 4. |
| … | u8[n_verts] | `body` — soft-body id. Padded to 4. |
| … | u8[n_verts] | `part` — body-part label (table in `SCENE`). Padded to 4. |
| … | u8[n_tris] | `tri_material` — 0 skin, 1 interior (a torn face), 2 hidden. Padded to 4. |

Each array begins at the next multiple of 4 after the one before it.

### 2.3 `TOPO_DIFF` (0x04, binary)

Optional. Turns topology `from_epoch` into `to_epoch`. A client that is not at
`from_epoch` ignores the diff and sends the `resync` command. The server may
always send a full `TOPOLOGY` instead.

| Offset | Type | Field |
|---|---|---|
| 4 | u32 | `from_epoch` |
| 8 | u32 | `to_epoch` |
| 12 | u32 | `n_new_verts` (appended after the current last vertex) |
| 16 | u32 | `n_tri_set` |
| 20 | u32 | `n_vert_set` |
| 24 | u32 | `tear_id` (matches the `tear` event in the snapshot of the same frame) |
| 28 | f32[3·n_new_verts] | `rest_pos` of the new vertices |
| … | u32[n_new_verts] | `weld` of the new vertices |
| … | u32[5·n_tri_set] | records `(tri_index, a, b, c, material)`. `tri_index` equal to the current `n_tris`, `n_tris + 1`, … appends. A lower index overwrites. |
| … | u32[4·n_vert_set] | records `(vertex, weld, piece, body_part)` where `body_part = body | part << 8`. Applies to old and new vertices. |

### 2.4 `SNAPSHOT` (0x03, binary)

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | header | | `flags` bit 0: positions are u16-quantised. Bit 1: this frame was a hitch. Bit 2: a rollback happened this frame. |
| 4 | u32 | `frame` | Server frame counter. |
| 8 | u32 | `topo_epoch` | Topology these positions belong to. |
| 12 | u32 | `last_input_seq` | Highest `seq` of an `INPUT` or `COMMAND` applied before this frame was simulated. |
| 16 | f32 | `sim_time` | Game time in seconds. |
| 20 | f32 | `time_scale` | 1 at full speed. Lower in slow motion or when the server is behind. |
| 24 | f32 | `frame_ms` | Server wall time of this frame. |
| 28 | f32[3] | `gravity` | Live gravity vector, m/s². |
| 40 | u32 | `n_verts` | |
| 44 | u16 | `n_bodies` | |
| 46 | u16 | `n_anchors` | |
| 48 | u16 | `n_props` | |
| 50 | u16 | `n_markers` | |
| 52 | u16 | `n_events` | |
| 54 | u16 | reserved | |
| 56 | body[n_bodies] | 16 bytes each | see below |
| … | f32[3·n_verts] or u16[3·n_verts] | `pos` | Surface vertex positions, in topology order. Padded to 4. A vertex that left the solver (a sliver) keeps its last position. |
| … | f32[3·n_anchors] | `anchor` | Face anchor points, in `HELLO.anchors` order per buddy body. |
| … | prop[n_props] | 32 bytes each | see below |
| … | marker[n_markers] | 28 bytes each | see below |
| … | event[n_events] | 24 bytes each | see below |

**Body record (16 bytes)**

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | `body` id |
| 1 | u8 | `state`: 0 idle, 1 look, 2 lean, 3 flinch, 4 dazed, 5 get_up, 6 limp, 7 held, 8 airborne, 9 frozen, 10 happy |
| 2 | u8 | `preset` id |
| 3 | u8 | `flags`: bit 0 grabbed, bit 1 torn, bit 2 touching a support, bit 3 pose rig active |
| 4 | f32 | `stretch` — largest boundary-edge stretch ratio divided by the current tear stretch, 0 to 1+. Drives the stretch sound and the face. |
| 8 | f32 | `core_speed` — speed of the core piece's centre, m/s |
| 12 | u16 | `n_pieces` |
| 14 | u16 | reserved |

**Prop record (32 bytes).** Shape, size and colour of a prop are in `SCENE`.

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | `prop` id |
| 2 | u8 | `kind` (table in `SCENE`) |
| 3 | u8 | `flags`: bit 0 held by the cursor (kinematic), bit 1 asleep |
| 4 | f32[3] | position of the centre |
| 16 | f32[4] | orientation quaternion, order x, y, z, w |

**Marker record (28 bytes).** Things the client draws as gizmos.

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | `slot` |
| 2 | u16 | `kind`: 0 pin, 1 grab, 2 anchor left by a grab, 3 tool emitter (fan, vortex) |
| 4 | f32[3] | point on the body (or emitter position) |
| 16 | f32[3] | spring target (or emitter direction) |

**Event record (24 bytes).** Drives sound, particles and the face.

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | `type`, see table |
| 1 | u8 | `subject` — body id or low byte of a prop id |
| 2 | u16 | `aux` |
| 4 | f32[3] | world position |
| 16 | f32 | `magnitude` |
| 20 | f32 | `param` |

| `type` | Name | `magnitude` | `param` | `aux` |
|---|---|---|---|---|
| 1 | `impact` | impulse, N·s | relative speed, m/s | other party: 0 room, else prop id + 1 |
| 2 | `tear` | area of the new faces, m² | stretch at the tear | `tear_id` (low 16 bits) |
| 3 | `state` | 0 | 0 | new state |
| 4 | `tool` | strength 0–1 | 0 | tool id |
| 5 | `heal` | 0 | 0 | 0 |
| 6 | `rollback` | 0 | 0 | cause: 1 tangle, 2 NaN, 3 runaway, 4 stretch |
| 7 | `unlock` | 0 | 0 | tool id |
| 8 | `prop_spawn` | 0 | 0 | prop id |
| 9 | `prop_remove` | 0 | 0 | prop id |
| 10 | `sliver` | piece volume, m³ | 0 | piece id (a small piece became particles) |
| 11 | `prop_impact` | impulse, N·s | relative speed | prop id + 1 (prop against room or prop) |

### 2.5 `VERTEX_ATTR` (0x05, binary)

| Offset | Type | Field |
|---|---|---|
| 4 | u32 | `topo_epoch` |
| 8 | u32 | `n_verts` |
| 12 | u8[4·n_verts] | per vertex: `frost`, `soften`, `sticky`, `damage`, each 0–255 |

### 2.6 `SCENE` (0x06, JSON)

```json
{
  "settings": {"preset": 1, "toughness": 1.0, "gravity_mode": "normal",
               "time_scale": 1.0, "sandbox": false, "debug": false},
  "bodies": [{"id": 0, "kind": "buddy"}],
  "parts": ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"],
  "prop_kinds": [{"id": 0, "name": "ball"}],
  "props": [{"id": 3, "kind": 0, "shape": "sphere", "size": [0.06, 0, 0],
             "round": 0.0, "colour": "#ff7a59"}],
  "unlocked_tools": [0, 1, 2],
  "sticky_surfaces": []
}
```

`shape` is `"sphere"` (`size[0]` radius), `"box"` (half extents, `round` is the
edge radius) or `"capsule"` (`size[0]` radius, `size[1]` half length along the
local Y axis).

### 2.7 `STATUS` (0x07, JSON)

`{"phase": "loading" | "ready" | "error", "progress": 0.4, "detail": "Compiling kernels", "notice": "optional short text for the player"}`

### 2.8 `STATS` (0x08, JSON)

Free-form telemetry for the debug HUD. Keys the client may rely on:
`frame_ms_p50`, `frame_ms_p99`, `hitches`, `rollbacks`, `i_self`, `k_iters`,
`n_pieces`, `contact_pairs`, `gpu_mem_mb`.

## 3. Client to server

`seq` is one counter shared by `INPUT` and `COMMAND`. It starts at 1 for each
connection and rises by 1 per message. The server applies messages in `seq`
order at the start of the next frame and echoes the highest applied value in
`SNAPSHOT.last_input_seq`. The latency probe measures the time from sending
`seq` to drawing the first snapshot whose `last_input_seq ≥ seq`.

### 3.1 `INPUT` (0x81, binary, 60 bytes)

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | header | | |
| 4 | u32 | `seq` | |
| 8 | u32 | `client_ms` | Client clock, milliseconds, wraps. Logged only. |
| 12 | f32[3] | `ray_origin` | Camera position. |
| 24 | f32[3] | `ray_dir` | Unit vector through the cursor. |
| 36 | f32[3] | `cam_forward` | Unit view direction. A drag moves its target in the plane through the picked point with this normal. |
| 48 | f32 | `depth_offset` | Metres. Moves the drag plane along `cam_forward` (mouse wheel). |
| 52 | u16 | `buttons` | Bit 0 primary, bit 1 secondary, bit 2 middle. |
| 54 | u16 | `modifiers` | Bit 0 shift (leave an anchor when a grab is released), bit 1 ctrl, bit 2 alt. |
| 56 | u8 | `tool` | Active tool id from `HELLO.tools`. |
| 57 | u8[3] | reserved | |

The server does all picking: it casts the ray against the bodies and props. The
client draws its cursor and held-tool gizmo locally with no delay.

Meaning of the primary button, by tool:

| Tool | Press | Hold | Release |
|---|---|---|---|
| `grab` | Pick the nearest surface vertex under the ray and attach the grab spring. | The spring target follows the ray in the drag plane. | Release. The buddy keeps its velocity (a throw), capped at the speed cap. With shift held, leave an anchor pin at the last target. |
| `poke` | A short capped impulse at the hit point along the ray. | — | — |
| `pin` | Toggle a pin at the hit vertex. | — | — |
| prop tools (`ball`, `crate`, `bowling_ball`) | Spawn the prop at the ray's first hit in the room, or pick an existing prop. | A held prop follows the ray, kinematic. | Release with the cursor's capped velocity. |
| `bat` | The bat appears at the cursor, kinematic. | Follows the ray at capped speed. | Disappears. |
| `fan`, `vortex` | Place or move the emitter. | Aim it. | Leave it in place. A second click on it removes it. |
| `freeze_ray`, `soften_ray` | Start the ray. | Affects tets near the hit point. | Stop. |
| `sticky` | Toggle stickiness of the room surface under the ray. | — | — |
| `blade` | Start a cut path. | Raise damage along the path through the body. | End the path. |
| `shockwave` | A radial impulse at the hit point. | — | — |

The secondary button always cancels the current action.

### 3.2 `COMMAND` (0x82)

Bytes 4–7 are `seq` (u32). A UTF-8 JSON object follows: `{"cmd": "<name>", ...}`.

| `cmd` | Arguments | Effect |
|---|---|---|
| `set_preset` | `preset` (id) | Switch material live. |
| `set_toughness` | `value` 0.7–1.2 | Scale tear stretch. |
| `set_gravity` | `mode`: `"normal"`, `"flip"`, `"zero"` | Live gravity. |
| `set_time_scale` | `value` 0.1–1.0 | Slow motion. |
| `reset` | — | Buddy back to the start pose, props and pins cleared, settings kept. |
| `heal` | — | Reassemble the buddy. |
| `clear_props` | — | Remove all props. |
| `clear_pins` | — | Remove all pins and anchors. |
| `second_body` | `on` | Add or remove the second buddy (or its replacement). |
| `set_sandbox` | `on` | Unlock every tool. |
| `set_debug` | `on` | Start or stop `STATS`. |
| `resync` | — | Ask for a full `TOPOLOGY`, `VERTEX_ATTR` and `SCENE`. |
| `client_stats` | `frame_ms_p95`, `latency_ms_p50`, `latency_ms_p95` | The client reports its own numbers, once a second. Logged only. |

**Test commands.** Accepted only when the server was started with
`--test-commands` (`HELLO.test_commands` is then `true`). They exist so the
scripted physics tests can set up a scene through the same interface.

| `cmd` | Arguments | Effect |
|---|---|---|
| `test_seed` | `seed` | Seed every random source. |
| `test_place` | `pos`, `vel` (optional) | Put the buddy's core at a position with a velocity. |
| `test_launch` | `vel` | Give the whole buddy a velocity, capped at the speed cap. |
| `test_spawn` | `kind`, `pos`, `vel`, `mass` (optional), `kinematic` (optional) | Spawn a prop exactly. |
| `test_move_prop` | `prop`, `pos`, `vel` | Drive a kinematic prop. |
| `test_pose` | `on` | Pose springs on or off. |
| `test_metrics` | — | The server answers with a `STATUS` whose `detail` is a JSON string of the current test metrics (`i_self`, `depth`, inverted tets, volume ratio, upright, kinetic energy). |

## 4. Command log

The server records every session to `runs/sessions/<stamp>.cmdlog`, one JSON
object per line: the first line holds the seed, the settings and the build. Each
later line holds the frame at which the message was applied and the message
itself (`INPUT` decoded to JSON). Replaying a log with its seed through the same
entry point reproduces the session. The log holds no personal data and no
absolute path.

## 5. Close codes

| Code | Meaning |
|---|---|
| 4001 | Replaced by a newer connection. |
| 4002 | Protocol version mismatch. |
| 4003 | Origin rejected. |
| 4004 | Malformed message. |
