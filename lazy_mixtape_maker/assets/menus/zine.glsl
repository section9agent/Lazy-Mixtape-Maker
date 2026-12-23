// a torn edge along x = 0: how far inside the paper p is
float torn(vec2 p, float s){ return p.x + .012*(vn(vec2(p.y*9., s)) - .5)*2. + .0065*(vn(vec2(p.y*38., s + 4.)) - .5)*2. + .003*(vn(vec2(p.y*130., s + 8.)) - .5)*2.; }
float halft(vec2 u, float v, float n){ vec2 q = fract(u*rot(.6)*n) - .5; return smoothstep(-.10, .10, v*.78 - length(q)); }
void mainImage(out vec4 o, in vec2 f){
  float st = floor(turns(1.)*20.*4.); vec2 u = (f - .5*iResolution.xy)/iResolution.y, jit = (h22(vec2(st, 3.)) - .5)*.0045; vec2 v = u + jit; vec3 pink = vec3(1., .10, .48), blk = vec3(.050, .048, .052);
  // photocopied dirt
  float t = fbm(v*3.) , spk = step(.978, h21(floor(v*340.) + st*0.)), sm = smoothstep(.52, .80, vn(vec2(v.x*2.2 + 5., v.y*1.2))*.7 + .3*vn(v*26.)); vec3 c = vec3(.088, .085, .090) + .055*(t - .4); c = mix(c, vec3(.29), sm*.40); c += spk*.22; float ln = smoothstep(.0022, .0, abs(v.x - (-.62 + .010*vn(vec2(v.y*3., 1.)))))*.30*vn(vec2(v.y*50., 2.)); c += ln;
#if WIDE == 0
  // a strip of newspaper
  { vec2 p = (v - vec2(.62, .02))*rot(.12); float d = min(torn(vec2(p.x + .275, p.y), 1.), torn(vec2(.275 - p.x, p.y), 5.)); vec3 k = vec3(.86, .84, .78)*(.93 + .10*fbm(p*9.)); vec2 g = vec2(p.x*7.6, p.y*46.); float col = fract(g.x); float word = step(.30, vn(vec2(p.x*95. + floor(g.y)*7.1, floor(g.y)*3.3))); k = mix(k, vec3(.17), word*step(.07, col)*step(col, .93 - .25*step(.86, h21(floor(g))))*smoothstep(.24, .30, fract(g.y))*smoothstep(.78, .72, fract(g.y))*.72); c = mix(c, c*.35, .7*smoothstep(-.030, .012, d - .0)); c = mix(c, vec3(.97), smoothstep(.0, .002, d + .007)); c = mix(c, k, smoothstep(.0, .0015, d)); }
  // the singer? a loudspeaker, cut out and printed in dots
  { vec2 p = v - vec2(.565, .055); float R = .272, l = length(p), a = atan(p.y, p.x), kick = 1. + .05*bass(); float cut = l - R - .020 - .012*sin(a*5. + 1.) - .007*sin(a*11.); vec3 k = vec3(.97, .96, .93); float r = l/R/kick; float g = r > 1. ? 0. : r > .88 ? .85 - .4*step(.5, fract(a/TAU*24.))*0. : r > .80 ? .22 : r > .36 ? .92 - .55*pow(abs(cos(a - .9 + r)), 6.) - .32*(r - .36) : .70 - 1.3*smoothstep(.36, .0, length(p/R - vec2(-.10, .14))); float ht = halft(p + jit, g, 74.); k = mix(k, blk, r > 1. ? 0. : ht); k = mix(k, blk, edge(l - R*kick, .0045)); c = mix(c, c*.30, .75*smoothstep(.030, -.004, cut + .0)); c = mix(c, k, fill(cut)); 
    // paint across it
    vec2 q = p - vec2(.02, .0); float br = 9.; for (int i = 0; i < 2; i++){ vec2 e = q*rot(i == 0 ? .72 : -.80); float w = .026 + .008*vn(vec2(e.x*7., float(i))); float dd = abs(e.y + .012*sin(e.x*7.)) - w; dd = max(dd, abs(e.x) - .345 - .03*vn(vec2(e.y*160., float(i)*5.))); dd += .010*smoothstep(.45, .9, vn(vec2(e.x*5., e.y*260.)))*smoothstep(.0, .3, abs(e.x)); br = min(br, dd); } for (int i = 0; i < 4; i++){ float x = -.19 + .115*float(i), y0 = -abs(x)*.98 - .01, L = .07 + .10*h11(float(i)*3.); br = min(br, max(abs(q.x - x) - .0042, max(q.y - y0, y0 - L - q.y))); br = min(br, length(q - vec2(x, y0 - L)) - .0066); } c = mix(c, pink*(.86 + .20*vn(v*31.)), fill(br)); }
  // tape, and a safety pin
  { vec2 p = (v - vec2(.40, .372))*rot(-.55); float d = box(p, vec2(.085, .023)); c = mix(c, mix(c, vec3(.88, .82, .62), .72), fill(d + .003*step(.5, fract(p.y*90.))*step(.082, abs(p.x)))); p = (v - vec2(.795, -.300))*rot(.5); d = min(abs(rbox(p, vec2(.075, .013), .013)) - .0022, length(p - vec2(-.072, 0.)) - .012); d = max(d, -(length(p - vec2(-.072, 0.)) - .0055)); c = mix(c, c*.4, .6*smoothstep(.008, 0., d - .002)); c = mix(c, vec3(.80, .81, .84), fill(d)); c = mix(c, vec3(.88), fill(rbox(p - vec2(.072, 0.), vec2(.013, .017), .006))); }
#endif
  // splashes
  for (int i = 0; i < 16; i++){ float fi = float(i); vec2 h = h22(vec2(fi, 6.)), q = v - (h - .5)*vec2(1.9, 1.1); float r = .002 + .011*pow(h11(fi*5.), 3.); c = mix(c, mod(fi, 3.) < .5 ? pink : vec3(.93), fill(length(q) - r)*.9); }
  c *= 1.05 - .25*dot(u, u); c += .035*(h21(f + st) - .5); o = vec4(clamp(c, 0., 1.), 1.);
}
