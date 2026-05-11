#version 430

uniform usampler2D tex;
uniform vec2 camera_center;  // camera look-at in canvas UV space
uniform float zoom;           // 1.0 = default, >1 = zoomed in
uniform vec2 canvas_size;     // canvas texture dimensions in pixels
uniform vec2 target_size;     // render target dimensions in pixels

in vec2 uv;
out vec4 fragColor;
#define PI 3.1415926
float hash(vec2 p) {
    return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453);
}

// All components are in the range [0…1], including hue.
vec3 hsv2rgb(vec3 c)
{
    vec4 K = vec4(1.0, 2.0 / 3.0, 1.0 / 3.0, 3.0);
    vec3 p = abs(fract(c.xxx + K.xyz) * 6.0 - K.www);
    return c.z * mix(K.xxx, clamp(p - K.xxx, 0.0, 1.0), c.y);
}
struct Trail {
    ivec2 dir; //2 bits unit vector
};
ivec2 decode_dir(uint dir){//convert from 3 bit representation to ivec2 unit vector
    // 0 -> (0,0), 1-4 -> unit vectors
    if (dir == 0u) return ivec2(0, 0);
    dir -= 1u;
    return ivec2(
        (dir%2)*(1-2*(dir/2)),
        ((dir+1)%2)*(1-2*(dir/2))
    );
}
//SYNC THIS WITH reset() IN Particle_system.py
Trail decode_trail(uint t){
    Trail result;
    result.dir = decode_dir(t);
    return result;
}
Trail get_trail(ivec2 pos,ivec2 canvas_dim){
    pos = (pos+canvas_dim)%canvas_dim;
    return decode_trail(texelFetch(tex,pos,0).x);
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

    // Black borders outside canvas bounds
    if (canvas_uv.x < 0.0 || canvas_uv.x > 1.0 ||
        canvas_uv.y < 0.0 || canvas_uv.y > 1.0) {
        fragColor = vec4(0.20, 0.20, 0.20, 1.0);
        return;
    }
    //int canvas_read = int(texture(tex, canvas_uv).x);
    ivec2 tex_size = textureSize(tex,0).xy;
    Trail t = get_trail(ivec2(canvas_uv*tex_size),tex_size);
    if(t.dir.x!=0||t.dir.y!=0){
    //fragColor =  vec4(hsv2rgb(vec3(atan(t.y,t.x)/(2*PI)+.5,.6,1.)),1);
    float hue = atan(float(t.dir.y),float(t.dir.x))/2./3.1415+.5;
    fragColor = vec4(hsv2rgb(vec3(hue,.6,1)),1.);//vec4(hsv2rgb(vec3(hash(vec2(canvas_read>>1,canvas_read>>10)),.6,1)),1.);//*vec4(canvas_read%2);
    }
    else{fragColor= vec4(0);}
    fragColor.w = 1;
}
