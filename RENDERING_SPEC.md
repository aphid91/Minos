# Minos -- Rendering Implementation Spec
#IMPORTANT: THIS IMPLEMENTATION HAS BEEN COMPLETED. THIS DOCUMENT EXISTS ONLY AS A RECORD OF OUR GOALS AND THE PROCESS WE USED
## Goal

Add GPU rendering to the Minos engine. The grid is rendered as a single fullscreen quad through a fragment shader that samples the grid texture, looks up each mino's data in an SSBO, and outputs a color. Empty cells render black. Mino cells render as `hsv2rgb(vec3(hue, 0.8, 1.0))`.

Pan, zoom, and aspect-correction are handled by adapting the example `Camera` class and its fragment shader (provided in `/examples/`).

## Reference Files (in `/examples/`)

- `camera.py` -- working camera class with pan/zoom/aspect, framebuffer management, hot-reload. **Use as-is where possible.**
- `camera.frag` -- working fragment shader for pan/zoom/aspect sampling of a 2D texture. The math is correct; adapt sampling, not the math.

Both are bug-free. Adapt them, don't rewrite them.

## Architectural Constraints

- `engine/` stays free of graphics dependencies. Nothing in `engine/` may import moderngl, glfw, or anything graphics-related.
- A new `render/` subpackage is created alongside `engine/`.
- The `Manager` owns the renderer. The `Manager` may hold `self.ctx` (the moderngl context) for convenience.
- `MAX_MINOS` is defined in `engine/mino.py` as a module-level constant. The renderer imports it from there. (Engine doesn't depend on render; render depends on engine. No inversion.)

## Changes to Existing Code

### `engine/mino.py`

1. Add module-level constant `MAX_MINOS = 10000` (pick a sensible default; this sizes the SSBO).
2. `IdProvider.next()` (or however IDs are issued) raises `RuntimeError` if the next ID would exceed `MAX_MINOS`. Error message should mention `MAX_MINOS` by name so the cause is obvious.
3. `Mino.__init__` assigns `self.hue: float` as a uniformly random value in `[0, 1)`. Use `random.random()`; no need for seeding logic.

### `engine/board.py`

The board owns a CPU-side mirror of the GPU mino-data array. This is the array that gets uploaded to the SSBO on dirty.

1. Add `self._mino_data: np.ndarray` of shape `(MAX_MINOS,)` and dtype matching the SSBO struct layout. For the current single-`float` struct, dtype is `np.float32`. **Allocate once in `__init__`; never reallocate.** This is the array that gets uploaded to the SSBO on dirty.
2. Add `self._mino_data_dirty: bool`, initially `True` (forces first upload).
3. Add `self._grid_dirty: bool`, initially `True`.
4. In `add()`: after successful placement, write `mino.hue` to `self._mino_data[mino.id]` and set both dirty flags `True`. (ID directly indexes the array — this is the whole point of the "IDs are SSBO indices" design.)
5. In `remove()`: set `self._grid_dirty = True`. The mino-data slot can be left untouched (no one reads it when the grid no longer references that ID). Do *not* zero it; that's just wasted work.

Note: index 0 of `_mino_data` is unused (since ID 0 means empty). That's fine; one wasted float.

## New Code

### File layout

```
/
    render/
        __init__.py
        renderer.py         GridRenderer class (top-level orchestrator)
        camera.py           Adapted from examples/camera.py
        gl_utils.py         (provided in examples/gl_utils.py. No change necessary)
        shaders/
            fullscreen_quad.vert    (provided in examples/fullscreen_quad.vert No change necessary)
            camera.frag             (adapted from examples/camera.frag; reads usampler2D grid + SSBO)
```

### `render/renderer.py` -- `GridRenderer`

Owns the GPU-side resources that mirror the board state. Constructed by the `Manager`.

**Constructor signature**: `GridRenderer(ctx: moderngl.Context, board: MinoBoard, viewport_size: tuple[int, int])`

**Resources it owns:**

- **Grid texture**: `ctx.texture(size=(board.width, board.height), components=1, dtype='u4')`. This is a `uint32` texture; in GLSL it's a `usampler2D`. Filter must be `(NEAREST, NEAREST)`. Holds the `_grid` array contents.
- **Mino SSBO**: `ctx.buffer(reserve=MAX_MINOS * 4)` for the single-float case. Will grow when the struct grows. **Use the `#MINO_STRUCT` / `//MINO_STRUCT` sentinels** at every site that assumes the struct size (buffer allocation, dtype declaration, upload code, GLSL struct definition).
- **Camera**: adapted `Camera` instance. The camera's framebuffer (`render_target`) is the final viewport image that ImGui displays. The camera's fragment shader is responsible for both pan/zoom/aspect *and* the grid-cell lookup -- single pass, no intermediate framebuffer.

**Render pipeline (per frame):**

1. If `board._grid_dirty`: upload `board._grid` to the grid texture via `texture.write(board._grid.tobytes())`. Clear flag.
2. If `board._mino_data_dirty`: upload `board._mino_data` to the SSBO via `ssbo.write(board._mino_data.tobytes())`. Clear flag.
3. Bind grid texture (as `usampler2D` uniform) and SSBO (binding point e.g. 0). Render via the camera, which produces the final viewport image with pan/zoom/aspect applied and the per-cell color computed in one fragment shader pass.

**Hot-reload**: provide a `reload()` method that recreates the shader program. Match the pattern in the example `Camera.reload()`.

**Resize**: provide a `resize(new_dimensions)` method that propagates to the camera.

### `render/camera.py`

Adapt from `examples/camera.py`. Most of the class stays:

- Constructor, pan/zoom/aspect state, `update()` input handling, `resize()`, `reload()` shader-loading pattern, framebuffer ownership -- all unchanged.

Two changes:

1. The grid texture must be bound as a `usampler2D` (integer texture), and an SSBO must be bound to the program. Modify `render_texture()` (or rename it appropriately, e.g. `render_grid(grid_texture, mino_ssbo)`) to take both the grid texture and the SSBO, bind them, set uniforms, and render. The pan/zoom uniforms (`camera_center`, `zoom`, `canvas_size`, `target_size`) are set exactly as in the example.
2. Shader paths point to `render/shaders/` instead of wherever the example loads from. The fragment shader filename is still `camera.frag`.

Everything else stays. Pan/zoom/aspect logic is bug-free; don't touch it.

### `render/shaders/camera.frag`

Adapt from `examples/camera.frag`. **Keep** the pan/zoom/aspect math and all UV transformation logic. **Change** the sampling: instead of `texture(sampler2D, uv)` on an RGBA texture, do `texelFetch(usampler2D, cell, 0)` on the integer grid texture, then look up the mino in the SSBO and convert to a color.

The example computes a UV into the source texture after applying camera transforms. In the adapted version, that UV is converted to an integer cell coordinate via `ivec2(uv * vec2(textureSize(grid_tex, 0)))`, which is fed into `texelFetch`. The cell may be outside the grid (camera panned past the edge); in that case, output black.

```glsl
#version 430 core

uniform usampler2D grid_tex;
uniform vec2 camera_center;
uniform float zoom;
uniform vec2 canvas_size;
uniform vec2 target_size;

// MINO_STRUCT
struct Mino {
    float hue;
};

// MINO_STRUCT
layout(std430, binding = 0) readonly buffer MinoBuffer {
    Mino minos[];
};

in vec2 v_uv;
out vec4 fragColor;

vec3 hsv2rgb(vec3 c) {
    vec4 K = vec4(1.0, 2.0/3.0, 1.0/3.0, 3.0);
    vec3 p = abs(fract(c.xxx + K.xyz) * 6.0 - K.www);
    return c.z * mix(K.xxx, clamp(p - K.xxx, 0.0, 1.0), c.y);
}

void main() {
    // [pan/zoom/aspect math from examples/camera.frag, producing a uv in [0,1]
    // that addresses the grid texture. Preserve the example's logic verbatim.]
    vec2 uv = /* ... transform v_uv via camera_center, zoom, canvas_size, target_size ... */;

    ivec2 size = textureSize(grid_tex, 0);
    ivec2 cell = ivec2(floor(uv * vec2(size)));

    if (any(lessThan(cell, ivec2(0))) || any(greaterThanEqual(cell, size))) {
        fragColor = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    }

    uint id = texelFetch(grid_tex, cell, 0).r;
    if (id == 0u) {
        fragColor = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    }

    // MINO_STRUCT
    float hue = minos[id].hue;
    fragColor = vec4(hsv2rgb(vec3(hue, 0.8, 1.0)), 1.0);
}
```

Note the `// MINO_STRUCT` sentinel at every site that bakes in struct knowledge (struct definition, buffer binding, field access). Grep `MINO_STRUCT` to find everything when extending.

### `render/shaders/fullscreen_quad.vert`

Standard fullscreen quad vertex shader. Outputs `v_uv` in `[0, 1]`. Copy from examples if available, otherwise:

```glsl
#version 430 core

in vec2 in_position;
out vec2 v_uv;

void main() {
    v_uv = in_position * 0.5 + 0.5;
    gl_Position = vec4(in_position, 0.0, 1.0);
}
```

### `render/gl_utils.py`

`read_shader(path)` and `tryset(program, name, value)` as used in the example camera. Small. Either copy from examples or recreate.

## Manager Integration

In `Manager.__init__`:

1. Store `self.ctx` (the moderngl context, created during init alongside the glfw window).
2. Construct the renderer: `self.renderer = GridRenderer(self.ctx, self.board, viewport_size)`.

In the main loop (wherever the manager drives a frame):

1. `self.renderer.camera.update(window, dt, viewport_focused, viewport_size)` -- handles WASD/EQ input.
2. `self.renderer.render()` -- runs the pipeline described above.
3. UI code (`ui.py`) reads `self.renderer.camera.render_target` (the final framebuffer texture) and displays it via ImGui (e.g. as an image in a dockable panel).

The exact ImGui display mechanism is whatever's already in `ui.py`; the renderer just needs to expose its output texture.

## Verification Plan

When the spec is implemented, the following should be observable:

1. Launch the app. A viewport panel shows a black grid.
2. Add a few minos via existing test code or a placement mechanism. They appear as solid-color blocks, one color per mino (random hue, fixed at construction).
3. WASD pans, E/Q zooms. Aspect ratios are correct for non-square viewports and non-square grids.
4. Removing a mino blanks its cells to black.
5. Adding more minos than `MAX_MINOS` raises `RuntimeError`.

## Anti-Goals (Don't Do These)

- Don't reallocate `board._mino_data` on every dirty cycle. Allocate once at `MAX_MINOS` size in `Board.__init__`. Modify in place.
- Don't recompute the entire grid from scratch each frame on CPU. The whole point of the dirty flag is to skip uploads when nothing changed.
- Don't add per-mino draw calls or instanced rendering. Grid-first, single fullscreen-quad draw call, work proportional to pixels rendered, not mino count.
- Don't add an ID-to-slot indirection table. IDs *are* slots. That's the design.
- Don't rewrite the camera's pan/zoom math. It's correct.
- Don't put graphics imports in `engine/`.

## When the Struct Grows

To add fields to `Mino` (e.g. saturation, brightness, species):

1. Grep `MINO_STRUCT` across the codebase.
2. Update the GLSL `struct Mino { ... }` definition.
3. Update the SSBO buffer size (`reserve=MAX_MINOS * <new_size_in_bytes>`).
4. Update the CPU-side `_mino_data` dtype (e.g. structured numpy dtype, or one array per field).
5. Update `Board.add()` to write all fields.
6. Mind std430 alignment rules when adding fields -- vec3 aligns to 16 bytes, etc. Easiest workaround: pad to vec4 or use scalars/vec2/vec4 only.

The `MINO_STRUCT` markers exist so this is a grep-and-update operation, not an archaeological expedition.
