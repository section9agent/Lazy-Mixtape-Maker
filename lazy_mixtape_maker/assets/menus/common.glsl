#define PI 3.14159265
#define TAU 6.28318531
float h11(float p){ p = fract(p*.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float h21(vec2 p){ vec3 q = fract(vec3(p.xyx)*.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y)*q.z); }
vec2 h22(vec2 p){ vec3 q = fract(vec3(p.xyx)*vec3(.1031, .1030, .0973)); q += dot(q, q.yzx + 33.33); return fract((q.xx + q.yz)*q.zy); }
float vn(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3. - 2.*f);
  return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), f.x), f.y); }
float fbm(vec2 p){ float a = .5, s = 0.; for (int i = 0; i < 5; i++){ s += a*vn(p); p = mat2(1.6, 1.2, -1.2, 1.6)*p + 3.1; a *= .5; } return s; }
mat2 rot(float a){ float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
float box(vec2 p, vec2 b){ vec2 d = abs(p) - b; return length(max(d, 0.)) + min(max(d.x, d.y), 0.); }
float rbox(vec2 p, vec2 b, float r){ return box(p, b - r) - r; }
float px(){ return 1./iResolution.y; }
float fill(float d){ return clamp(.5 - d/px(), 0., 1.); }
float edge(float d, float w){ return fill(abs(d) - w); }
float line(float x, float w){ float a = fwidth(x); return 1. - smoothstep(w, w + a*1.5, abs(x)); }
float fft(float x){ return texture(iChannel0, vec2(x, .25)).x; }
float bass(){ return (fft(.01) + fft(.03) + fft(.05) + fft(.07))*.25; }
// somewhere on a circle that is gone round once in a loop: add it to noise and the noise comes back to where it was
vec2 round_(float r){ return r*vec2(cos(TAU*iTime/LOOP), sin(TAU*iTime/LOOP)); }
float turns(float n){ return fract(iTime/LOOP*n); }
float grain(vec2 f){ return h21(f + floor(iTime*24.)*vec2(17.3, 9.1)) - .5; }
float seg(vec2 p, vec2 a, vec2 b){ vec2 q = p - a, d = b - a; return length(q - d*clamp(dot(q, d)/dot(d, d), 0., 1.)); }
// noise that repeats every n squares, for things that drift past and must come round again
float tn(vec2 p, vec2 n){ vec2 i = floor(p), f = fract(p); f = f*f*(3. - 2.*f); vec2 a = mod(i, n), b = mod(i + 1., n);
  return mix(mix(h21(a), h21(vec2(b.x, a.y)), f.x), mix(h21(vec2(a.x, b.y)), h21(b), f.x), f.y); }
float tfbm(vec2 p, vec2 n){ float a = .5, s = 0.; for (int i = 0; i < 5; i++){ s += a*tn(p, n); p *= 2.; n *= 2.; a *= .5; } return s; }
vec3 hue(float h){ return clamp(abs(mod(h*6. + vec3(0., 4., 2.), 6.) - 3.) - 1., 0., 1.); }
// a letter of 5 x 5 dots: 25 bits, the top left one first; p goes from 0 to 1 (up)
float dots(int n, vec2 p){ if (p.x < 0. || p.y < 0. || p.x >= 1. || p.y >= 1.) return 0.; ivec2 i = ivec2(p.x*5., (1. - p.y)*5.); return float((n >> (24 - i.x - 5*i.y)) & 1); }
