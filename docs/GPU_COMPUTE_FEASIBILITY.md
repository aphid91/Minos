# GPU Compute Shader Feasibility Assessment

This document assesses the feasibility of moving per-tick and per-frame O(N) work from Python to GLSL compute shaders. It is a report, not an implementation plan -- read this to decide whether to pursue GPU compute and which operations to target.

See `docs/TICK_ANATOMY.md` for the detailed breakdown of what runs each tick/frame.

---

## 1. Current GPU Architecture

### What the GPU does today

The GPU's role is **read-only rendering**. All data flows CPU-to-GPU:

| Resource | Type | Size | Upload Pattern |
|---|---|---|---|
| Grid texture | `usampler2D` (uint32) | W*H*4 bytes | On entity add/remove |
| Selection grid | `usampler2D` (uint32) | W*H*4 bytes | On selection change |
| Ore texture | `usampler2D` (uint8) | W*H bytes | On ore paint (rare) |
| Port texture | `usampler2D` (uint8) | W*H bytes | **Every frame** |
| Pylon texture | `usampler2D` (uint8) | W*H bytes | **Every frame** |
| Mino SSBO | `std430` (3 floats/mino) | 144KB fixed | On any cargo change |

The fragment shader (`render/shaders/camera.frag`) is `#version 430 core`, which means **OpenGL 4.3 is already active** and compute shaders are available without any context creation changes.

However, `main.py` calls `moderngl.create_context()` with no explicit version hints. On Windows with modern GPUs this defaults to 4.6, but it would be prudent to add explicit `glfw.window_hint()` calls if compute shaders are adopted.

### What compute shaders would change

Data flow becomes **bidirectional**: compute shaders would both read entity state and write results (textures, SSBO fields) that the fragment shader and/or CPU subsequently consume.

moderngl's compute shader API:
```python
shader = ctx.compute_shader(glsl_source)
buffer.bind_to_storage_buffer(binding)
shader.run(group_x=N, group_y=1, group_z=1)
```

---

## 2. Candidate Operations

Ranked by feasibility (highest first). Each candidate shows current CPU cost, GPU approach, data requirements, and blockers.

### A. Port Grid Recomputation -- HIGH feasibility

**Current cost**: O(N * F) per frame, unconditional. This is the single largest per-frame cost outside the tick at high entity counts. `_recompute_port_grid()` in `manager.py:1112` zeros the entire port grid, iterates all entities, computes footprints, and writes port adjacency masks.

**GPU approach**: A compute shader dispatched with one thread per entity. Each thread reads entity position/orientation/type/extras from an Entity SSBO, computes output port world coordinates, and writes to the port texture via `imageStore()`.

**Data needed on GPU**: Entity SSBO (see Section 3).

**Read-back**: None. Port texture stays on GPU for the fragment shader.

**Blockers**:
- Requires the Entity SSBO prerequisite (Section 3)
- Must handle race conditions: multiple entities might write to the same port grid cell (though in practice this doesn't happen since entities don't overlap)
- The port grid zero must happen before the compute dispatch (could be a separate compute pass or `glClear`)

**Savings**: Eliminates O(N * F) Python iteration per frame. At 3000 entities, this removes ~12,000+ Python loop iterations with dict/set operations per frame.

### B. Pylon Power Cell Computation -- HIGH feasibility

**Current cost**: O(N) scan + O(P * K^2) BFS per tick. `_compute_powered_cells()` in `tick.py:454`.

**GPU approach**: Two-pass compute shader:
1. **Seed pass**: One thread per entity. If entity is a pylon, write its footprint cells as "powered" in a work texture. Non-pylons are no-ops (wasted threads but avoids a CPU-side filter).
2. **Expand passes**: Run K iterations of a flood-fill compute shader. Each iteration, each cell checks if any orthogonal neighbor is powered; if so, mark self as powered. Synchronize between iterations via `glMemoryBarrier`.

K is small (typically 3-9), so this is 3-9 compute dispatches.

**Data needed on GPU**: Entity SSBO (positions, types, productivity). A scratch "powered" texture (uint8, W*H).

**Read-back**: **Yes**, if the CPU still does power gating in tick(). The powered texture would need to be read back via `buffer.read()`. Alternatively, move power gating itself to GPU (but that requires all entity state on GPU).

**Blockers**:
- Read-back latency: `glReadPixels` or `buffer.read()` forces a GPU pipeline stall. This could negate compute savings if the tick needs the result synchronously.
- Alternative: keep power gating on CPU but cache the powered set across frames (only recompute when pylons change). This is a pure Python optimization that might be more effective.

**Savings**: Eliminates the O(N) pylon scan and O(P * K^2) BFS in Python. The GPU BFS would be massively parallel but the data volume is small.

### C. Transport Intent Computation -- MEDIUM feasibility

**Current cost**: O(T * F * 4) per tick for `_find_pull_sources()` in `tick.py:133`. Each fired transport entity scans its footprint's 4-connected neighbors via grid lookups.

**GPU approach**: One compute thread per transport entity. Each thread:
1. Reads its own footprint cells from entity data
2. For each footprint cell, reads the 4 orthogonal neighbors from the grid texture
3. For each neighbor with a mino, looks up the mino's entity via the SSBO
4. Checks if that entity's output port points back at our footprint
5. If valid pull source found, writes a `(puller_id, source_id)` pair to an intent output buffer via `atomicAdd` on a counter

**Data needed on GPU**: Entity SSBO, grid texture (already exists), mino-to-entity mapping.

**Read-back**: **Yes**. The intent buffer must come back to CPU for conflict resolution.

**Blockers**:
- **Atomic append**: Multiple threads appending to a shared intent buffer requires careful atomic operations
- **Read-back stall**: Intent list must be read back synchronously before conflict resolution
- **Footprint representation**: Variable-size footprints (1-12 cells) are awkward in compute. Options: fixed-size array with count, or compute from entity position/orientation/shape
- **Machine restrictions**: `is_cargo_blocked()` and `is_transport_half_speed()` depend on entity tier and species overlap -- complex logic to replicate in GLSL

**Savings**: Removes the hottest per-entity loop from Python. But read-back cost may negate it.

### D. Cargo Visual Sync -- MEDIUM feasibility

**Current cost**: O(cargo_moves * minos_per_entity) per tick for `_sync_cargo_visual()` in `tick.py:196`. Each call writes to `_mino_data` and sets `_mino_data_dirty`, triggering a full 144KB SSBO upload.

**GPU approach**: Instead of CPU-side `_mino_data` writes + full buffer upload, a compute shader reads entity cargo state from the Entity SSBO and writes `cargo_hue` directly into the Mino SSBO on GPU. Eliminates the CPU round-trip entirely.

**Data needed on GPU**: Entity SSBO with cargo field, entity-to-mino mapping.

**Read-back**: None. Mino SSBO stays on GPU.

**Blockers**:
- Requires entity cargo state to be maintained on GPU (either uploaded each tick or updated by GPU compute)
- The mino-to-entity mapping and entity-to-minos mapping both need GPU representation
- Must handle the case where entities are added/removed (SSBO invalidation)

**Savings**: Eliminates per-cargo-movement Python writes and the full 144KB SSBO re-upload per frame.

### E. Conflict Resolution -- LOW feasibility

**Current cost**: O(I) amortized. `_resolve_conflicts()` in `tick.py:497`. Groups intents by source_id, sorts bidders, picks winner.

**GPU approach**: Would require:
1. Radix sort of intents by source_id
2. Segmented reduction to count bidders per source
3. Modular arithmetic for winner selection
4. Compaction to output only winning intents

This is a well-studied GPU primitive (sort + segmented scan) but the implementation is complex and the data volumes are small (hundreds to low thousands of intents, not millions).

**Blockers**:
- Implementation complexity far exceeds savings at current scale
- Requires intent buffer to already be on GPU (depends on C)
- Python's `defaultdict + sort` is simple and fast for these sizes

**Recommendation**: Keep on CPU.

### F. Assembler/Lab State Machines -- LOW feasibility

**Current cost**: O(A * minos * D) per tick for adjacency lookups, plus dict operations on `remaining_cost`.

**GPU approach**: Would require:
- Flattened adjacency graph on GPU (CSR format: offset + count arrays + edge array)
- Fixed-size cost arrays (8 cargo types) instead of Python dicts
- Complex branching per assembler (check remaining cost, compare cargo types, decrement counters)

**Blockers**:
- `remaining_cost` is a `dict[int, int]` that varies per recipe. GPU would need fixed-size arrays for all 8 cargo types, with unused slots at 0.
- `dict(cost_template)` reset (dict copy) has no GPU equivalent -- would need memcpy of fixed-size array
- Adjacency graph is `dict[int, set[int]]` -- requires flattening to CSR and re-uploading on entity add/remove
- Lab activation scans adjacent entities and checks `is_recipe_legal()` which involves species overlap computation
- Assembler completion produces output (recipe IDs) that the CPU needs

**Recommendation**: Keep on CPU. The complexity-to-benefit ratio is very unfavorable.

---

## 3. Entity SSBO Design (Prerequisite for A-D)

Any GPU compute work requires entity state on the GPU. Proposed layout:

```glsl
// std430 layout, 64 bytes per entity
struct EntityGPU {
    // Position & orientation (from minos[0].transform)
    float pos_x;           // 4 bytes
    float pos_y;           // 4 bytes
    uint  orientation;     // 4 bytes (0-3)
    uint  entity_type;     // 4 bytes (EntityType enum, 0-6, 0xFFFF = none)

    // Cargo state
    int   cargo;           // 4 bytes (CargoType value, -1 = none)
    uint  flags;           // 4 bytes (bit 0: defunct, bit 1: has_output, bit 2: has_second_output)
    uint  activation_count;// 4 bytes
    float speed;           // 4 bytes

    // Output port offsets (local coordinates, rotated at dispatch time)
    float out0_x;          // 4 bytes  (first output offset)
    float out0_y;          // 4 bytes
    float out1_x;          // 4 bytes  (second output, splitter only)
    float out1_y;          // 4 bytes

    // Input port offset (local coordinates)
    float in0_x;           // 4 bytes
    float in0_y;           // 4 bytes
    float productivity;    // 4 bytes
    uint  pad;             // 4 bytes (alignment)
};
// Total: 64 bytes per entity, naturally aligned
```

**Upload strategy**: Dirty-flag pattern matching existing resources. `entity_data_dirty = True` when any entity is added/removed/modified. Full buffer upload (like mino SSBO).

**Size**: At MAX_ENTITIES = 12000, this is 768KB -- small for GPU memory.

**Key limitation**: This struct represents single-mino entities well but not multi-mino entities (bridges have 2 minos). Options:
- Store only `minos[0]` position (works for port computation since extras offsets are relative to minos[0])
- Add a second position for bridges (wastes space for non-bridges)
- Separate "entity footprint" buffer with variable-length cell lists (complex)

For the port grid and power gating use cases, storing `minos[0]` is sufficient since output offsets are defined relative to `minos[0]`.

---

## 4. Hybrid Architecture

The recommended approach keeps Python in control of the simulation while offloading data-parallel work to GPU compute.

```
                CPU (Python)                          GPU (GLSL Compute)
                ============                          ==================

  Entity state changes (add/remove/cargo)
           │
           ▼
  Upload Entity SSBO ─────────────────────────> Entity SSBO (read-only)
                                                        │
                                                        ▼
                                                Port Grid Compute
                                                (1 thread/entity)
                                                        │
                                                        ▼
                                                Port Texture (imageStore)
                                                        │
                                                ────────┼────────
                                                        │
  tick() runs on CPU:                                   │
    - entity sort                                       │
    - power gating (or GPU, see B)                      │
    - intent computation                                │
    - conflict resolution                               │
    - intent application                                │
    - assembler/lab state                               │
           │                                            │
           ▼                                            │
  Cargo changes ──────────────────────────────> Cargo Sync Compute
           │                                    (update mino SSBO cargo_hue)
           │                                            │
           ▼                                            ▼
  renderer.render() ──────────────────────────> Fragment Shader
    (grid/selection/ore textures)                (reads all resources)
```

### What moves to GPU (Phase 1)

1. Port grid recomputation (eliminates O(N*F) per frame)
2. Cargo visual sync (eliminates full SSBO re-upload)

### What stays on CPU

1. Entity sort (O(N log N) -- could be optimized in pure Python)
2. Power gating (could move to GPU in Phase 2, but CPU caching may be simpler)
3. Intent computation (heterogeneous entity behaviors)
4. Conflict resolution (sorting/grouping)
5. Assembler/lab state machines (dict-based, complex)
6. Research/production output handling

---

## 5. Implementation Roadmap

If pursuing GPU compute, the recommended phasing:

### Phase 0: Profile First

Enable the built-in profiling (`PROFILING_ENABLED` in `tick.py`, `FRAME_PROFILING_ENABLED` in `manager.py`) and measure actual bottlenecks with 2000-5000 entities. The profiling will reveal whether port grid recomputation, entity sorting, or intent computation dominates. This should drive prioritization.

### Phase 1: Entity SSBO + Port Grid Compute

- Design and implement Entity SSBO upload in `renderer.py`
- Add `_entity_data` array and `_entity_data_dirty` flag to `EntityBoard`
- Write `port_compute.comp` shader: one thread per entity, compute port world coords, imageStore to port texture
- Replace `_recompute_port_grid()` call in `manager.py` with compute dispatch
- Remove `_port_dirty` flag usage (port texture now lives entirely on GPU)

This is the biggest bang-for-buck: it removes the only O(N) per-frame Python cost.

### Phase 2: Pylon Power Compute

- Write `power_compute.comp` shader: iterative flood-fill from pylon footprints
- Decide on CPU read-back vs moving power gating to GPU
- If read-back: accept the pipeline stall, measure impact
- If not: cache powered set on CPU, only recompute when pylons are added/removed/modified

### Phase 3: Cargo Sync Compute

- Write `cargo_sync.comp` shader: reads entity cargo from Entity SSBO, writes cargo_hue to Mino SSBO
- Remove `_sync_cargo_visual()` calls from `tick.py`
- Remove `_mino_data_dirty` flag for cargo changes (SSBO now maintained by GPU)
- Keep `_mino_data_dirty` for hue/entity_id changes on entity add/remove

### Phase 4: Transport Intent Compute (stretch goal)

- Write `transport_intent.comp` shader with atomic append
- Implement intent buffer read-back
- Keep conflict resolution on CPU
- Measure total throughput vs pure-Python path

---

## 6. Risks and Unknowns

### moderngl compute shader maturity

moderngl's compute shader support is functional but less battle-tested than its fragment/vertex paths. Edge cases around `imageStore`, memory barriers, and buffer read-back on Windows may require debugging.

### Read-back latency

Any operation whose result the CPU needs (power gating, intents) requires `glMemoryBarrier` + `buffer.read()`, which forces a GPU pipeline stall. This can negate compute savings if the stall exceeds the Python execution time it replaces. Profiling on actual hardware is essential.

### Multi-mino entities

Bridges have 2 minos with separate positions. The Entity SSBO design stores only `minos[0]` position, which works for port/output offset computation (extras are relative to minos[0]) but not for full footprint queries (power gating, overlay computation). Supporting full footprints requires either:
- A separate "footprint cells" buffer with per-entity offset/count arrays
- Pre-computing footprints on CPU and uploading as a grid texture (like the existing port grid)

### Entity churn

If entities are added/removed frequently (placement, deletion, stamping), the Entity SSBO must be re-uploaded frequently. The dirty-flag pattern handles this, but frequent full-buffer uploads (768KB) could become a bottleneck. Partial updates via `buffer.write(data, offset=...)` would mitigate this.

### Python optimization alternatives

Before investing in GPU compute, consider pure Python optimizations that may achieve similar results with less complexity:

1. **Cache port grid**: Only recompute when entities change (add/remove/move), not every frame. Add a dirty flag.
2. **Cache powered cells**: Only recompute when pylons change. Store as a persistent set.
3. **Replace entity sort with insertion-order dict**: If entities are always added in ID order, `_entities` could be an `OrderedDict` or sorted list, eliminating per-tick sort.
4. **Partial SSBO upload**: Instead of writing all 144KB on any cargo change, write only the modified mino's 12 bytes via `mino_ssbo.write(data, offset=mino_id * 12)`.

These four changes together could reduce per-frame/per-tick overhead significantly without GPU compute complexity.

---

## 7. Bottom Line

**Full tick migration to GPU is impractical.** Assembler state uses Python dicts, conflict resolution requires variable-length grouping, and entity behaviors are deeply heterogeneous. The data marshaling and read-back costs would likely exceed the Python execution costs at current scale (thousands of entities, not millions).

**Partial GPU acceleration is feasible** and would target the two biggest per-frame costs:
1. Port grid recomputation (O(N*F) per frame, unconditional)
2. Full mino SSBO re-upload on cargo changes (144KB per frame)

**However, pure Python optimizations may be more cost-effective:**
- Caching port grid (only rebuild on entity change) would eliminate the same O(N*F) cost with a one-line dirty flag
- Partial SSBO writes would reduce 144KB uploads to 12-byte writes

**Recommendation**: Start with profiling (Phase 0) and Python-side caching optimizations. If those prove insufficient at the target entity count, proceed with GPU compute Phase 1 (Entity SSBO + port grid compute shader).
