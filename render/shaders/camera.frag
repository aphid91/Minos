#version 430 core

uniform usampler2D grid_tex;
uniform usampler2D selection_grid_tex;
uniform usampler2D ore_tex;
uniform vec2 camera_center;  // camera look-at in canvas UV space
uniform float zoom;           // 1.0 = default, >1 = zoomed in
uniform vec2 canvas_size;     // grid texture dimensions in pixels
uniform vec2 target_size;     // render target dimensions in pixels
uniform vec4 selection_box;   // (x0, y0, x1, y1) in grid-cell coords; vec4(0) = inactive
uniform int port_count;       // 0..8: number of active port indicators
uniform vec3 ports[8];        // (x, y, type) per port; type: 0=input, 1=output
uniform vec2 pylon_center;   // pylon centroid in cell-space (fractional)
uniform float pylon_radius;  // pylon radius in cell units
uniform int pylon_active;    // 0 = inactive, 1 = show radius overlay
uniform int demand_count;    // 0..32: active demand indicators (research board)
uniform vec3 demands[32];   // (frac_x, frac_y, hue) per demand indicator

// MINO_STRUCT
struct Mino {
    float hue;
    float cargo_hue;  // -1.0 = no cargo, 0.0..1.0 = cargo hue, 1.0 = electron (white)
};

// MINO_STRUCT
layout(std430, binding = 0) readonly buffer MinoBuffer {
    Mino minos[];
};

in vec2 uv;
out vec4 fragColor;

// Ore hue lookup: index = ore_value - 1 (CargoType enum order: RED=0..PURPLE=6)
const float ORE_HUES[7] = float[7](
    0.0,    // RED
    0.083,  // ORANGE
    0.167,  // YELLOW
    0.333,  // GREEN
    0.50,   // SKY_BLUE
    0.667,  // BLUE
    0.833   // PURPLE
);

vec3 hsv2rgb(vec3 c) {
    vec4 K = vec4(1.0, 2.0/3.0, 1.0/3.0, 3.0);
    vec3 p = abs(fract(c.xxx + K.xyz) * 6.0 - K.www);
    return c.z * mix(K.xxx, clamp(p - K.xxx, 0.0, 1.0), c.y);
}

void main() {
    // Map fragment UV to centered NDC [-1, 1]
    vec2 ndc = (uv - 0.5) * 2.0;

    // Aspect ratio correction: "contain" the canvas in the render target
    // so that a circle in the canvas always appears circular on screen
    float target_aspect = target_size.x / target_size.y;
    float canvas_aspect = canvas_size.x / canvas_size.y;
    float ratio = target_aspect / canvas_aspect;

    if (ratio > 1.0) {
        // Render target is wider than canvas: stretch x range (pillarbox)
        ndc.x *= ratio;
    } else {
        // Render target is taller than canvas: stretch y range (letterbox)
        ndc.y /= ratio;
    }

    // Apply zoom and pan
    vec2 canvas_uv = ndc / (2.0 * zoom) + camera_center;

    // Outside canvas bounds -> black
    if (canvas_uv.x < 0.0 || canvas_uv.x > 1.0 ||
        canvas_uv.y < 0.0 || canvas_uv.y > 1.0) {
        fragColor = vec4(0.2, 0.2, 0.2, 1.0);
        return;
    }

    ivec2 size = textureSize(grid_tex, 0);
    ivec2 cell = ivec2(floor(canvas_uv * vec2(size)));

    if (any(lessThan(cell, ivec2(0))) || any(greaterThanEqual(cell, size))) {
        fragColor = vec4(0.0, 0.0, 0.0, 1.0);
        return;
    }

    uint board_id = texelFetch(grid_tex, cell, 0).r;
    uint sel_id   = texelFetch(selection_grid_tex, cell, 0).r;

    // Fractional position within the cell (0..1)
    vec2 cell_f = canvas_uv * vec2(size);
    vec2 cell_frac = fract(cell_f);

    if (sel_id != 0u) {
        // MINO_STRUCT
        float hue = minos[sel_id].hue;
        vec3 base = hsv2rgb(vec3(hue, 0.8, 1.0));
        vec3 tint = (board_id != 0u) ? vec3(1.0, 0.0, 0.0) : vec3(1.0, 1.0, 1.0);
        fragColor = vec4(mix(base, tint, 0.6), 1.0);
    } else if (board_id != 0u) {
        // MINO_STRUCT
        float hue = minos[board_id].hue;
        float cargo_hue = minos[board_id].cargo_hue;
        vec3 base;
        if (hue >= 0.999) {
            base = vec3(0.85);  // White-line mino: light gray
        } else {
            base = hsv2rgb(vec3(hue, 0.8, 1.0));
        }

        // Cargo indicator: centered colored dot (inner 40% of cell)
        if (cargo_hue >= 0.0) {
            vec2 d = abs(cell_frac - 0.5);
            if (d.x < 0.2 && d.y < 0.2) {
                vec3 cargo_color;
                if (cargo_hue >= 0.999) {
                    cargo_color = vec3(1.0);  // electron = white
                } else {
                    cargo_color = hsv2rgb(vec3(cargo_hue, 0.9, 1.0));
                }
                fragColor = vec4(cargo_color, 1.0);
            } else {
                fragColor = vec4(base, 1.0);
            }
        } else {
            fragColor = vec4(base, 1.0);
        }
    } else {
        // Empty cell: check for ore
        uint ore_val = texelFetch(ore_tex, cell, 0).r;
        if (ore_val > 0u && ore_val <= 7u) {
            float ore_hue = ORE_HUES[ore_val - 1u];
            vec3 ore_color = hsv2rgb(vec3(ore_hue, 0.4, 0.25));
            fragColor = vec4(ore_color, 1.0);
        } else {
            fragColor = vec4(0.05, 0.0, 0.0, 1.0);
        }
    }

    // ── Selection box frame overlay ────────────────────────────────
    if (selection_box != vec4(0.0)) {
        // Fragment position in cell-space (fractional)
        vec2 cell_f = canvas_uv * vec2(size);

        // Box boundaries
        float bx0 = selection_box.x;
        float by0 = selection_box.y;
        float bx1 = selection_box.z;
        float by1 = selection_box.w;

        // Convert 1 screen pixel to cell-space units
        // pixel -> NDC: 2/target_size, NDC -> canvas: 1/(2*zoom), canvas -> cell: size
        vec2 cell_per_px = vec2(size) / (target_size * zoom);
        // Apply same aspect correction as the main transform
        if (ratio > 1.0) {
            cell_per_px.x *= ratio;
        } else {
            cell_per_px.y /= ratio;
        }
        vec2 hw = cell_per_px * 1.0;  // half-width of 1px line in cell units

        bool on_left   = cell_f.x >= bx0 - hw.x && cell_f.x <= bx0 + hw.x
                       && cell_f.y >= by0 && cell_f.y <= by1;
        bool on_right  = cell_f.x >= bx1 - hw.x && cell_f.x <= bx1 + hw.x
                       && cell_f.y >= by0 && cell_f.y <= by1;
        bool on_top    = cell_f.y >= by0 - hw.y && cell_f.y <= by0 + hw.y
                       && cell_f.x >= bx0 && cell_f.x <= bx1;
        bool on_bottom = cell_f.y >= by1 - hw.y && cell_f.y <= by1 + hw.y
                       && cell_f.x >= bx0 && cell_f.x <= bx1;

        if (on_left || on_right || on_top || on_bottom) {
            fragColor = vec4(1.0, 1.0, 1.0, 1.0);
        }
    }

    // ── Port overlay ──────────────────────────────────────────────
    for (int i = 0; i < port_count; i++) {
        if (cell.x == int(ports[i].x) && cell.y == int(ports[i].y)) {
            vec3 port_color;
            if (ports[i].z < 0.5) {
                port_color = vec3(0.0, 0.8, 0.9);   // input: cyan/teal
            } else {
                port_color = vec3(1.0, 0.6, 0.0);   // output: orange/amber
            }
            // Diamond shape in cell center (visually distinct from cargo dot)
            vec2 d = abs(cell_frac - 0.5);
            if (d.x + d.y < 0.35) {
                fragColor = vec4(port_color, 1.0);
            }
            break;
        }
    }

    // ── Pylon radius overlay ─────────────────────────────────────
    if (pylon_active != 0) {
        vec2 frag_cell = canvas_uv * vec2(size);
        float dist = distance(frag_cell, pylon_center);
        if (dist <= pylon_radius) {
            float alpha = 0.15;
            // Soft fade at the edge
            float edge = pylon_radius - dist;
            if (edge < 0.5) {
                alpha *= edge / 0.5;
            }
            vec3 tint = vec3(0.2, 0.6, 1.0);  // blue tint for power
            fragColor.rgb = mix(fragColor.rgb, tint, alpha);
        }
    }

    // ── Demand indicators (research board) ─────────────────────
    // Each demand is a small colored circle at a sub-cell position.
    // Color = demanded species hue. Position pre-computed on CPU.
    for (int i = 0; i < demand_count; i++) {
        vec2 demand_pos = demands[i].xy;   // fractional cell-space position
        float demand_hue = demands[i].z;
        vec2 frag_cell = canvas_uv * vec2(size);
        float dist = distance(frag_cell, demand_pos);
        if (dist < 0.12) {
            vec3 demand_color = hsv2rgb(vec3(demand_hue, 0.9, 1.0));
            fragColor = vec4(demand_color, 1.0);
        }
    }
}
