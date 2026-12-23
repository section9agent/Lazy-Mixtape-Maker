float flute(vec2 p, float r){ return length(p) - r + .012*cos(atan(p.y, p.x)*18.); }
vec2 map(vec3 p){ vec2 m = vec2(p.y, 0.);
  vec3 q = p; q.z = mod(q.z + 2., 4.) - 2.; q.x = abs(q.x - 2.1) - 3.3; float c = max(flute(q.xz, .3 - .02*p.y), abs(p.y - 1.9) - 1.75);
  c = min(c, max(max(abs(q.x), abs(q.z)) - .42, abs(p.y - .09) - .09)); c = min(c, max(max(abs(q.x), abs(q.z)) - .42, abs(p.y - 3.75) - .1)); if (c < m.x) m = vec2(c, 1.);
  c = max(abs(q.x) - .5, abs(p.y - 4.05) - .2); if (c < m.x) m = vec2(c, 1.);
  vec3 s = p - vec3(2.75, 1.5 + .12*sin(TAU*turns(2.)), 5.2); c = length(s) - .62; if (c < m.x) m = vec2(c, 2.);
  s.yz *= rot(TAU*turns(1.)); s.xy *= rot(.5 + .3*sin(TAU*turns(1.))); c = length(vec2(length(s.xy) - 1.02, s.z)) - .055; if (c < m.x) m = vec2(c, 3.); return m; }
vec3 sky(vec3 d){ float y = clamp(d.y*1.7 + .12, 0., 1.); vec3 c = mix(vec3(1., .60, .78), vec3(.42, .80, .96), smoothstep(0., .45, y)); c = mix(c, vec3(.50, .36, .92), smoothstep(.35, 1., y));
  vec2 s = vec2(d.x/d.z - .40, d.y/d.z - .17); float r = length(s); c = mix(c, mix(vec3(1., .45, .68), vec3(1., .9, .62), smoothstep(-.2, .2, s.y)), smoothstep(.232, .226, r)*step(.35, fract(s.y*17. + .1)+step(-.02, s.y)));
  c += vec3(1., .7, .85)*.25*exp(-6.*max(r - .22, 0.)); float n = fbm(vec2(d.x/d.z*2.2, d.y/d.z*7.) + round_(.35)); return mix(c, vec3(1., .95, .97), .55*smoothstep(.52, .85, n)*smoothstep(.02, .2, d.y)); }
vec3 floor_(vec3 p){ vec2 g = p.xz; vec2 a = abs(fract(g*.5) - .5)*2.; float w = clamp(.02*length(p)*.3, 0., .5); float k = smoothstep(.5 - w, .5 + w, a.x), l = smoothstep(.5 - w, .5 + w, a.y); return mix(vec3(.93, .36, .68), vec3(.93, .95, 1.), k*(1. - l) + l*(1. - k)); }
float march(vec3 o, vec3 d, out float id){ float t = .02; id = -1.; for (int i = 0; i < 90; i++){ vec2 m = map(o + d*t); if (m.x < .0015*t + .0006){ id = m.y; break; } t += m.x*.85; if (t > 42.) break; } return t; }
vec3 normal(vec3 p){ vec2 e = vec2(.002, 0.); return normalize(vec3(map(p + e.xyy).x - map(p - e.xyy).x, map(p + e.yxy).x - map(p - e.yxy).x, map(p + e.yyx).x - map(p - e.yyx).x)); }
vec3 shade(vec3 o, vec3 d, vec3 p, float id, float t){ vec3 n = id < .5 ? vec3(0, 1, 0) : normal(p), L = normalize(vec3(-.5, .75, -.45)); float l = max(dot(n, L), 0.); vec3 c;
  if (id < .5) c = floor_(p); else if (id < 1.5) c = mix(vec3(.72, .62, .9), vec3(1., .96, .97), .35 + .65*l); else if (id < 2.5){ vec3 r = reflect(d, n); c = r.y > 0. ? sky(r)*1.05 : mix(floor_(p + r*(p.y/-r.y))*.9, vec3(.98, .7, .85), .3); c += pow(max(dot(r, L), 0.), 40.); } else c = mix(vec3(.1, .75, .8), vec3(.75, 1., .98), l) + .5*pow(max(dot(reflect(d, n), L), 0.), 20.);
  return mix(c, sky(normalize(vec3(d.x, .02, d.z))), 1. - exp(-t*.045)); }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 e = vec3(.55 + .16*sin(TAU*turns(1.)), 1.3, -1.6), d = normalize(vec3(u.x + .0, u.y + .02, 1.25)); float id, t = march(e, d, id); vec3 c;
  if (id < 0.) c = sky(d); else { vec3 p = e + d*t; c = shade(e, d, p, id, t); if (id < .5){ vec3 r = reflect(d, vec3(0, 1, 0)); float i2, t2 = march(p + vec3(0, .01, 0), r, i2); vec3 k = i2 < 0. ? sky(r) : shade(p, r, p + r*t2, i2, t2); c = mix(c, k, .3 + .4*pow(1. - max(-d.y, 0.), 4.)); } }
  c = mix(vec3(dot(c, vec3(.3, .6, .1))), c, 1.18); c += .015*grain(f); o = vec4(clamp(c, 0., 1.), 1.);
}
