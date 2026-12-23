float digit(int n, vec2 p){ int g[10] = int[10](31599, 9362, 29671, 29647, 23497, 31183, 31215, 29257, 31727, 31695); if (p.x < 0. || p.y < 0. || p.x >= 1. || p.y >= 1.) return 0.; ivec2 i = ivec2(p.x*3., (1. - p.y)*5.); return float((g[n] >> (14 - i.x - 3*i.y)) & 1); }
void mainImage(out vec4 o, in vec2 f){
  float N = 270.; vec2 v = floor(f/iResolution.y*N), u = (v + .5)/N - vec2(.5*iResolution.x/iResolution.y, .5); float t = floor(iTime*10.)/10.; vec3 c = vec3(.012, .01, .055);
  // a small starry picture, laid like tiles
  vec2 g = mod(v, 96.); for (int i = 0; i < 26; i++){ float fi = float(i); vec2 s = floor(h22(vec2(fi, 3.)) * 96.); vec2 d = abs(g - s); float big = step(.82, h11(fi*5.)), tw = step(.25, fract(t*.5 + h11(fi))); vec3 k = i % 4 == 0 ? vec3(.65, .75, 1.) : i % 7 == 0 ? vec3(1., .8, .8) : vec3(1.); c = mix(c, k, step(max(d.x, d.y), .5)*(.5 + .5*tw)); c = mix(c, k*.65, big*step(min(d.x, d.y), .5)*step(max(d.x, d.y), 2.5)*tw*.8); }
#if WIDE == 0
  // the globe
  vec2 p = u - vec2(.54, .115); float R = .185, l = length(p); if (l < R){ vec3 n = vec3(p/R, sqrt(max(0., 1. - l*l/(R*R)))); vec3 m = n; m.xy *= rot(.35); m.xz *= rot(TAU*floor(turns(3.)*72.)/72.); vec3 L = normalize(vec3(-.5, .55, .7)); float lnd = vn(m.xy*2.6 + 7.)*.5 + vn(m.yz*2.6 + 3.)*.5 + vn(m.zx*2.6 + 11.)*.5 + .25*vn(m.xy*7. + m.z*5.) - .06*0.; float li = max(dot(n, L), 0.) + (h21(v) - .5)*.10; li = floor(li*6.)/6.; vec3 k = lnd > .92 ? vec3(.18, .72, .25) : vec3(.08, .28, .95); if (abs(m.y) > .86) k = vec3(.95); c = k*(.22 + .95*li) + pow(li, 14.)*.5; }
  c += vec3(.2, .4, 1.)*.35*step(R, l)*step(l, R + 1.5/N);
  // it's new!
  { vec2 q = p - vec2(.215, .215); float a = atan(q.y, q.x) + floor(turns(4.)*32.)/32.*TAU/12.*1., r = length(q), st = .072 + .020*step(.5, fract(a/TAU*12.)); float on = step(.25, fract(iTime*1.2)); vec3 k = mix(vec3(1., .1, .1), vec3(1., .95, .1), on); if (r < st) c = k; vec2 w = (q - vec2(-.066, -.020))/vec2(.0315, .038); int L[4] = int[4](18667121, 33061407, 18405233, 4329476); float i = floor(w.x), x = fract(w.x)*1.12; if (w.y >= 0. && w.y < 1. && i >= 0. && i < 4.){ float h = dots(L[int(i)], vec2(x, w.y)); c = mix(c, vec3(.0, .0, .5), h*step(r, st)); } }
  // how many have been here
  { vec2 q = u - vec2(.355, -.205), s = vec2(.37, .072); if (box(q - s*.5, s*.5 + .010) < 0.) c = vec3(.75); if (box(q - s*.5, s*.5 + .006) < 0.) c = vec3(.42); if (box(q - s*.5, s*.5) < 0.){ c = vec3(.02); vec2 w = q/vec2(s.x/7., s.y); int k = int(floor(w.x)); int num = 42173 + int(floor(turns(1.)*10.)); int d = num; for (int j = 0; j < 6 - k; j++) d /= 10; d = d - d/10*10; vec2 e = (vec2(fract(w.x), w.y) - vec2(.18, .16))/vec2(.64, .68); c += vec3(1., .16, .08)*digit(d, e) + vec3(.13, .02, .01)*step(0., e.x)*step(e.x, 1.)*step(0., e.y)*step(e.y, 1.); c = mix(c, vec3(.3), step(.94, fract(w.x))); } }
#endif
  // men at work
  { float y = u.y + .432; if (abs(y) < .026) c = step(.5, fract((u.x + u.y)*9. + floor(turns(6.)*20.)/20.*1.)) > .5 ? vec3(1., .82, .05) : vec3(.06); }
  // flames along the bottom
  { vec2 q = vec2(u.x*11., (u.y + .5)*13.); float n = tfbm(vec2(q.x + 40., q.y - floor(turns(4.)*16.*10.)/10.), vec2(64., 16.)), h = (u.y + .5)/.058; float k = n*1.7 - h*.75 + .05; if (u.y < -.40 && k > .28 && abs(u.y + .432) > .026) c = k > .82 ? vec3(1., 1., .75) : k > .62 ? vec3(1., .88, .2) : k > .45 ? vec3(1., .5, .05) : vec3(.80, .12, .02); }
  o = vec4(floor(c*15. + .5)/15., 1.);
}
