#version 430 core

uniform usampler2D grid_tex;
uniform usampler2D selection_grid_tex;
uniform usampler2D ore_tex;
uniform vec2 camera_center;  // camera look-at in canvas UV space
uniform float zoom;           // 1.0 = default, >1 = zoomed in
uniform vec2 canvas_size;     // grid texture dimensions in pixels
uniform vec2 target_size;     // render target dimensions in pixels
uniform vec4 selection_box;   // (x0, y0, x1, y1) in grid-cell coords; vec4(0) = inactive
uniform usampler2D port_tex;  // per-cell port overlay: 0=none, bits: 1=up 2=right 4=down 8=left
uniform usampler2D pylon_tex; // per-cell power overlay: 0=unpowered, 1=powered
uniform int overlay_count;    // 0..64: active overlay circles
uniform vec4 overlays[64];   // (frac_x, frac_y, hue, radius) per overlay circle
uniform int show_cargo;       // 1 = draw cargo dots, 0 = hide

// MINO_STRUCT
struct Mino {
    float hue;
    float cargo_hue;  // -1.0 = no cargo, 0.0..1.0 = cargo hue, 1.0 = electron (white)
    float entity_id;  // 0.0 = no entity, >0 = entity ID
    float status;     // game: 0=working, 1=idle, 2=blocked; research: unmet demand count
};

// MINO_STRUCT
layout(std430, binding = 0) readonly buffer MinoBuffer {
    Mino minos[];
};

in vec2 uv;
out vec4 fragColor;

// ── Border helpers ───────────────────────────────────────────────
// neighbor_index: 0=N(+Y), 1=E(+X), 2=S(-Y), 3=W(-X)
const ivec2 NEIGHBOR_OFFSETS[8] = ivec2[8](
    ivec2(0, 1),   // 0 = North
    ivec2(1, 0),   // 1 = East
    ivec2(0, -1),  // 2 = South
    ivec2(-1, 0),   // 3 = West
    ivec2(1, 1),   // 4 = North East
    ivec2(1, -1),   // 5 = South East
    ivec2(-1, -1),  // 6 = South West
    ivec2(-1, 1)   // 7 = North West
);

float get_entity_id(uint mino_id) {
    if (mino_id == 0u) return 0.0;
    return minos[mino_id].entity_id;
}

uint get_neighbor_mino_id(ivec2 cell, int neighbor_index,usampler2D ntex) {
    ivec2 nc = cell + NEIGHBOR_OFFSETS[neighbor_index];
    ivec2 sz = textureSize(grid_tex, 0);
    if (nc.x < 0 || nc.x >= sz.x || nc.y < 0 || nc.y >= sz.y)
        return 0u;
    return texelFetch(ntex, nc, 0).r;
}
// ─ Border overlay ──────────────────────────────────────────────//BORDER WEIGHT LOOK HERE
    vec3 border_overlay(ivec2 cell, uint mino_id,vec2 uv, usampler2D ntex){
        float entity_id = get_entity_id(mino_id);
        uint nmid = get_neighbor_mino_id(cell,0,ntex);//neighbor ids
        uint emid = get_neighbor_mino_id(cell,1,ntex);
        uint smid = get_neighbor_mino_id(cell,2,ntex);
        uint wmid = get_neighbor_mino_id(cell,3,ntex);


        uint nemid = get_neighbor_mino_id(cell,4,ntex);
        uint semid = get_neighbor_mino_id(cell,5,ntex);
        uint swmid = get_neighbor_mino_id(cell,6,ntex);
        uint nwmid = get_neighbor_mino_id(cell,7,ntex);

        float neid = get_entity_id(nmid); //neighbor entity ids
        float eeid = get_entity_id(emid);
        float seid = get_entity_id(smid);
        float weid = get_entity_id(wmid);


        float neeid = get_entity_id(nemid); 
        float seeid = get_entity_id(semid);
        float sweid = get_entity_id(swmid);
        float nweid = get_entity_id(nwmid);
        float dt_entity = 999;
        float dt_mino = 999;
        float dt_cell = 999;

        float ndt_cell = 1-uv.y;
        float edt_cell = 1-uv.x;
        float sdt_cell = uv.y;
        float wdt_cell = uv.x;

        float nedt_corner = max(abs(uv.x-1),abs(uv.y-1));//length(uv-vec2(1));
        float sedt_corner = max(abs(uv.x-1),abs(uv.y));//length(uv-vec2(1,0));
        float swdt_corner = max(abs(uv.x),abs(uv.y));//length(uv-vec2(0,0));
        float nwdt_corner = max(abs(uv.x),abs(uv.y-1));//length(uv-vec2(0,1));

        if(nmid != mino_id){
            dt_mino = min(dt_mino,ndt_cell);
        }
        if(neid != entity_id){
            dt_entity = min(dt_entity,ndt_cell);
        }
        if(emid != mino_id){
            dt_mino = min(dt_mino,edt_cell);
        }
        if(eeid != entity_id){
            dt_entity = min(dt_entity,edt_cell);
        }
        if(smid != mino_id){
            dt_mino = min(dt_mino,sdt_cell);
        }
        if(seid != entity_id){
            dt_entity = min(dt_entity,sdt_cell);
        }
        if(wmid != mino_id){
            dt_mino = min(dt_mino,wdt_cell);
        }
        if(weid != entity_id){
            dt_entity = min(dt_entity,wdt_cell);
        }

        //CORNERS
        if(nemid != mino_id){
            dt_mino = min(dt_mino,nedt_corner);
        }
        if(neeid != entity_id){
            dt_entity = min(dt_entity,nedt_corner);
        }
        if(semid != mino_id){
            dt_mino = min(dt_mino,sedt_corner);
        }
        if(seeid != entity_id){
            dt_entity = min(dt_entity,sedt_corner);
        }
        if(swmid != mino_id){
            dt_mino = min(dt_mino,swdt_corner);
        }
        if(sweid != entity_id){
            dt_entity = min(dt_entity,swdt_corner);
        }
        if(nwmid != mino_id){
            dt_mino = min(dt_mino,nwdt_corner);
        }
        if(nweid != entity_id){
            dt_entity = min(dt_entity,nwdt_corner);
        } 
        


        dt_cell = min(min(ndt_cell,edt_cell),min(sdt_cell,wdt_cell));       
        return vec3(dt_cell,dt_mino,dt_entity).xyz;
    }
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
float sdSegment( in vec2 p, in vec2 a, in vec2 b )
{
    vec2 pa = p-a, ba = b-a;
    float h = clamp( dot(pa,ba)/dot(ba,ba), 0.0, 1.0 );
    return length( pa - ba*h );
}
vec4 map_port_overlay(vec2 p, uint port_val){
    float d = 1000;
    for(int i =0;i<4;i++){
        uint mask = 1<<i;
        bool fromdir = (port_val&mask)>0u;
        if(fromdir){
            vec2 dir = vec2((i%2)*(2-i),((i+1)%2)*(1-i));
            vec2 dirprime = dir.yx*vec2(-1,1);
            d = min(d, sdSegment(p,vec2(0),dir*1.5+dirprime)-.1);
            d = min(d,sdSegment(p,vec2(0),dir*1.5-dirprime)-.1);
        }
    }
    vec3 col = d>-.051?vec3(0):vec3(1);
    //float d = sdSegment(p,vec2(0),vec2(0,1))-.1;
    return vec4(col,1-clamp(d*1000,0,1));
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
    
    #define BASE_BRIGHTNESS (0.5+(status==0?.5:0))
    if (sel_id != 0u) {    
        // MINO_STRUCT
        float hue = minos[sel_id].hue;
        float status = minos[sel_id].status;
        vec3 base = hsv2rgb(vec3(hue, 0.8, BASE_BRIGHTNESS));
        vec3 tint = (board_id != 0u) ? vec3(1.0, 0.0, 0.0) : vec3(1.0, 1.0, 1.0);
        fragColor = vec4(mix(base, tint, 0.6), 1.0);
        vec3 borders = border_overlay(cell,sel_id,cell_frac,selection_grid_tex);
        float border_dist = min(borders.x+.1,min(borders.y+.05,borders.z));
        fragColor *= min(border_dist*7,1);
        //fragColor -= vec4(min(vec3(1),borders.xyz*2),0);
    } else if (board_id != 0u) {
        // MINO_STRUCT
        float hue = minos[board_id].hue;
        float status = minos[board_id].status;
        float cargo_hue = minos[board_id].cargo_hue;
        vec3 base;
        if (hue >= 0.999) {
            base = vec3(0.85);  // White-line mino: light gray
        } else {
            base = hsv2rgb(vec3(hue, 0.9, BASE_BRIGHTNESS));
        }
        fragColor=vec4(base,1.);
        //Distance to borders .xyz is cell | Mino | Entity
        vec3 borders = border_overlay(cell,board_id,cell_frac,grid_tex);
        // Cargo indicator: centered colored dot (inner 40% of cell)
        if (show_cargo != 0 && cargo_hue >= 0.0) {
            vec3 cargo_color = cargo_hue >= 0.999? vec3(1) : hsv2rgb(vec3(cargo_hue, 0.8, 1.0));
            float dts = borders.z;
            if(dts<.35){
                cargo_color = hsv2rgb(vec3(cargo_hue, 0.6, .10));
            }
            if(dts>.3){
                fragColor = vec4(cargo_color,1);
            }
        }
        float border_dist = min(borders.x+.1,min(borders.y+.05,borders.z));
        fragColor *= min(border_dist*7,1);
        //fragColor -= vec4(min(vec3(1),borders.xyz*2),0);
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

    // ── Port overlay ──────────────────────────────────────────────//OUTPUT PORT DIAMOND LOOK HERE
    uint port_val = texelFetch(port_tex, cell, 0).r;
    if (port_val != 0u) {
        //vec4(1.0, 0.6, 0.0);   // output: orange/amber
        // Diamond shape in cell center (visually distinct from cargo dot)
        vec2 uv = (cell_frac - 0.5);
        vec4 port_color = map_port_overlay(uv,port_val);
        fragColor =mix(fragColor,vec4(port_color.xyz, 1.0),port_color.w);
    }

    // ── Pylon power overlay (cell-based) ─────────────────────────
    uint pylon_val = texelFetch(pylon_tex, cell, 0).r;
    if (pylon_val != 0u) {
        // Softer alpha on edge cells (any orthogonal neighbor unpowered)
        bool is_edge = false;
        ivec2 dirs[4] = ivec2[4](ivec2(1,0), ivec2(-1,0), ivec2(0,1), ivec2(0,-1));
        for (int i = 0; i < 4; i++) {
            ivec2 nc = cell + dirs[i];
            if (nc.x < 0 || nc.x >= size.x || nc.y < 0 || nc.y >= size.y
                || texelFetch(pylon_tex, nc, 0).r == 0u) {
                is_edge = true;
                break;
            }
        }
        float alpha = is_edge ? 0.08 : 0.15;
        vec3 tint = vec3(0.2, 0.6, 1.0);  // blue tint for power
        fragColor.rgb = mix(fragColor.rgb, tint, alpha);
    }
    //TODO: MAKE THIS A  TEXTURE, OR AN ENTITY STRUCT COMPONENT. THERE MIGHT BE HUNDREDS OF OVERLAY CIRCLES
    // ── Overlay circles ────────────────────────────────────────
    // Each overlay is a colored circle at a fractional cell-space position.
    // Radius is per-circle (variable size). Position pre-computed on CPU.
    for (int i = 0; i < overlay_count; i++) {
        vec2 circle_pos = overlays[i].xy;
        float circle_hue = overlays[i].z;
        float circle_radius = overlays[i].w;
        vec2 frag_cell = canvas_uv * vec2(size);
        float dist = distance(frag_cell, circle_pos);
        if (dist < circle_radius) {
            vec3 circle_color = hsv2rgb(vec3(circle_hue, 0.9, 1.0));
            float edge = smoothstep(circle_radius - 0.03, circle_radius, dist);
            fragColor = vec4(mix(circle_color, circle_color * 0.5, edge), 1.0);
        }
    }
}
