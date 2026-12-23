vec3 bricks(vec2 u, vec2 lamp, vec3 lc, out vec3 n){ vec2 g = u*vec2(9., 21.); float row = floor(g.y); g.x += .5*mod(row, 2.); vec2 id = floor(g), q = fract(g); vec2 e = min(q, 1. - q)/vec2(9., 21.); float m = min(e.x, e.y) - .0014 - .0016*vn(u*60.); float b = smoothstep(.0, .0045, m); float h = h21(id); vec3 c = mix(vec3(.25, .105, .085), vec3(.37, .165, .125), h); c = mix(c, vec3(.17, .085, .085), step(.86, h21(id + 7.))); c *= .72 + .46*fbm(u*17. + id); c = mix(vec3(.115, .098, .105)*(.75 + .4*vn(u*90.)), c, b); float s = fbm(u*26. + id*3.); vec2 sl = vec2(q.x < .5 ? 1. : -1., q.y < .5 ? 1. : -1.)*vec2(step(e.x, e.y), step(e.y, e.x))*(1. - smoothstep(.0, .0060, m))*-1.; n = normalize(vec3(sl*.75 + (vec2(vn(u*70.), vn(u*70. + 9.)) - .5)*.75, 1.)); return c; }
float tube(vec2 p){ // a cocktail glass, a record and a pair of notes, all bent from one kind of tube
  float d = 9.; return d; }
float record(vec2 p){ float l = length(p); return min(min(abs(l - .150), abs(l - .058)), l < .150 ? min(abs(l - .104) + step(.55, abs(sin(atan(p.y, p.x)*1. + .7)))*9., 9.) : 9.); }
float palm2(vec2 p){ float d = 9.; vec2 q = p; q.x -= .055*pow(clamp((p.y + .20)/.30, 0., 1.), 2.); d = max(abs(abs(q.x) - .011*(1.25 - clamp((p.y + .2)/.3, 0., 1.)*.7)), max(-.20 - p.y, p.y - .095)); vec2 H = vec2(.055, .105); for (int i = 0; i < 6; i++){ float a = float(i) - 2.5, x = (p.x - H.x)*sign(a), t = clamp(x/(.155 - .018*abs(a)), 0., 1.), y = H.y + (.085 - .036*(abs(a) - .5))*sin(t*2.5) - .125*t*t*(.45 + .42*(abs(a) - .5)); d = min(d, max(abs(p.y - y)/sqrt(1. + 1.1*t), max(-x, x - .155 + .018*abs(a)))); } return d; }
void glow(inout vec3 c, float d, vec3 k, float on, vec3 wall){ c += wall*k*on*(1.55*exp(-d*9.) + .75*exp(-d*3.2)); c = mix(c, c*.5, smoothstep(.0085, .0045, d)*.6); vec3 core = mix(k*.55 + .05, mix(k, vec3(1.), .78)*1.15, on); c = mix(c, core, smoothstep(.0052, .0026, d)); c += k*on*(.55*exp(-d*85.) + .16*exp(-d*24.)); }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 n; vec3 w = bricks(u, vec2(.5, .1), vec3(1.), n), c = w*(.17 + .10*smoothstep(-.5, .6, u.y)); float T = TAU*turns(1.);
  float buzz = .93 + .07*sin(iTime*120.), bad = step(.10, fract(turns(1.)*1. + .0)) + step(fract(turns(1.)), .10)*step(.42, h11(floor(iTime*17.))); vec3 pink = vec3(1., .16, .50), cy = vec3(.10, .78, 1.), or = vec3(1., .47, .12), gr = vec3(.22, 1., .55);
#if WIDE == 0
  vec2 p = u - vec2(.525, .065); vec2 q = p - vec2(.050, -.035); float d = record(q); d = max(d, 0.); { vec2 z = p - vec2(-.105, -.01); if (palm2(z) < .03 && z.x < .20) d = max(d, .0); } float light = 1.; vec3 wl = w*(.75 + .5*max(dot(n, normalize(vec3(-(u - vec2(.55, .05)), .28))), 0.));
  glow(c, abs(length(p - vec2(.0, .0)) - .262), cy, buzz, wl); { float a = atan(p.y, p.x); } glow(c, record(p - vec2(.052, .018)), pink, buzz*min(bad, 1.), wl); glow(c, palm2((p - vec2(-.135, -.020))*.92)/.92, gr, buzz, wl); 
  { vec2 z = p - vec2(0., -.365); float s = seg(z, vec2(-.20, 0.), vec2(.205, 0.)), run = floor(turns(12.)*4.); s = min(s, min(seg(z, vec2(.205, 0.), vec2(.160, .036)), seg(z, vec2(.205, 0.), vec2(.160, -.036)))); glow(c, s, or, buzz*(.35 + .65*step(.25, fract(turns(12.)))), wl); }
  // the brackets and the cable
  float cb = abs(u.x - .525 - .004*sin(u.y*40.)) - .0022; c = mix(c, c*.25, fill(max(cb, .335 - u.y))); 
#endif
  c += w*pink*.55*exp(-length((u - vec2(-.45, .37))*vec2(.55, 1.6))*2.6); c += w*cy*.22*exp(-length((u - vec2(-.45, -.10))*vec2(.6, 1.))*2.2);
  c *= 1.10 - .38*dot(u, u); c = c/(1. + .12*c); c += .012*grain(f); o = vec4(clamp(c, 0., 1.), 1.);
}
