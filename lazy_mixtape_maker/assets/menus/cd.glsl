vec3 rainbow(float x){ x = fract(x); vec3 c = clamp(1.5 - abs(4.*x - vec3(3., 2., 1.)), 0., 1.); return c*c*(3. - 2.*c); }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; float T = TAU*turns(1.); vec3 c = mix(vec3(.012, .014, .024), vec3(.055, .062, .095), smoothstep(-.6, .7, u.y + u.x*.4)); vec2 C = vec2(WIDE == 1 ? 0. : .595, -.005), p = u - C; float R = .420, l = length(p), a = atan(p.y, p.x); 
  // a light on the table, thrown by the disc
  for (int i = 0; i < 2; i++){ float s = i == 0 ? 1. : -1., w = 2.62 + .20*sin(T + float(i)*2.) + (i == 0 ? .0 : .95); float da = atan(sin(a - w), cos(a - w)); c += rainbow(l*1.55 - .55 + .05*s)*exp(-da*da*26.)*smoothstep(R*.98, R*1.06, l)*exp(-(l - R)*2.4)*.34; }
  c = mix(c, c*.25, .8*smoothstep(R + .05, R - .01, length(p + vec2(-.012, .022))));
  if (l < R + .004){ vec3 k = mix(vec3(.30, .31, .345), vec3(.58, .59, .63), .5 + .5*sin(a*2. + .8)); float r = l/R; 
    for (int i = 0; i < 4; i++){ float fi = float(i), w = fi*PI*.5 + .55 + .34*sin(T + fi*1.3), da = atan(sin(a - w), cos(a - w)); float wd = mix(.10, .27, r); float fan = exp(-da*da/(wd*wd)); k = mix(k, rainbow(r*1.25 - .16 + da*1.15 + .10*sin(T + fi))*1.25 + .12, fan*.88); float h = exp(-da*da/(.0022 + .0020*r)); k += vec3(1.)*h*.62; }
    k += .020*sin(l*2600.)*step(.42, r); k *= .90 + .10*smoothstep(1., .96, r); float in_ = l - R*.375; k = mix(k, vec3(.50, .515, .56)*(.62 + .50*pow(abs(cos(a + .5 - .3*sin(T))), 5.)), fill(in_)); k = mix(k, vec3(.88), edge(in_, .0010)*.7); k = mix(k, vec3(.18, .19, .22), edge(l - R*.300, .0036)); k = mix(k, mix(vec3(.055, .062, .090), vec3(.20, .21, .25), .5 + .5*sin(a*2. + 2.)), fill(l - R*.27)*.72); k = mix(k, vec3(.9), edge(l - R*.27, .0009)*.55); k = mix(k, vec3(.75), edge(l - R*.985, .0010)*.6); k = mix(k, vec3(.022, .025, .040), fill(l - R*.125)); k = mix(k, vec3(.92), edge(l - R*.125, .0011)*.7);
    // small print that goes round with it
    float an = a + TAU*turns(6.), tx = step(.35, vn(vec2(fract(an/TAU)*210., 3.)))*step(abs(l - R*.335), .0042)*step(fract(an/TAU*1.), .34); k = mix(k, vec3(.16, .17, .20), tx*.75); c = mix(c, k, fill(l - R)); }
  // the glint
  { float w = .55 + .34*sin(T); vec2 e = p - R*.80*vec2(cos(w), sin(w)); float g = exp(-abs(e.x)*70.)*exp(-abs(e.y)*9.) + exp(-abs(e.y)*70.)*exp(-abs(e.x)*6.); c += vec3(.92, .96, 1.)*(g*.62 + .50*exp(-length(e)*26.)); }
  c *= 1.04 - .20*dot(u, u); c += .010*grain(f); o = vec4(clamp(c, 0., 1.), 1.);
}
