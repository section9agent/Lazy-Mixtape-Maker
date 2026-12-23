float level(float lo, float hi){ float s = 0.; for (int i = 0; i < 8; i++) s += fft(mix(lo, hi, (float(i) + .5)/8.)); return s/8.; }
void vu(inout vec3 c, vec2 p, float v, float pk){ float d = rbox(p, vec2(.19, .125), .012); c = mix(c, vec3(.06), fill(d - .012)); vec3 k = mix(vec3(1., .80, .42), vec3(.98, .58, .2), smoothstep(-.1, .16, length(p - vec2(0., -.12)) - .1)); vec2 q = p - vec2(0., -.135); float r = length(q), a = atan(q.x, q.y); 
  k = mix(k, vec3(.08), edge(r - .185, .0014)*step(abs(a), .82)); k = mix(k, vec3(.8, .06, .04), edge(r - .185, .0045)*step(.42, a)*step(a, .82)); for (int i = 0; i < 11; i++){ float t = mix(-.82, .82, float(i)/10.); vec2 e = q*rot(-t); k = mix(k, i > 7 ? vec3(.8, .06, .04) : vec3(.08), fill(box(e - vec2(0., .195), vec2(.0013, mod(float(i), 2.) < .5 ? .011 : .006)))); }
  vec2 e = q*rot(-mix(-.82, .82, clamp(v, 0., 1.))); k = mix(k, k*.6, .5*fill(box(e - vec2(.006, .105), vec2(.002, .1)))); k = mix(k, vec3(.05), fill(box(e - vec2(0., .105), vec2(.0016, .1)))); k = mix(k, pk > .72 ? vec3(1., .2, .1) : vec3(.35, .06, .04), fill(length(p - vec2(.15, -.085)) - .008)); k = mix(k, vec3(.07), fill(max(length(q) - .034, -q.y - .02))); k += .10*smoothstep(.3, -.1, p.y - p.x*.4 - .02)*step(0., p.y); c = mix(c, k, fill(d)); }
void knob(inout vec3 c, vec2 p, float r, float a){ c = mix(c, c*.3, .8*smoothstep(r*1.35, r*.8, length(p + vec2(-.006, .012)))); float d = length(p); vec3 k = vec3(.62)*(.55 + .55*pow(abs(cos(atan(p.y, p.x) - .8)), 3.)); c = mix(c, vec3(.2), fill(d - r)); c = mix(c, k, fill(d - r*.93)); vec2 q = p*rot(a); c = mix(c, vec3(.12), fill(box(q - vec2(0., r*.6), vec2(.003, r*.24)))); }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; float b = fbm(vec2(u.x*2., u.y*420.)); vec3 c = vec3(.50, .505, .52)*(.80 + .34*b)*(.72 + .35*pow(.5 + .5*sin(u.x*2.1 + 1.1), 2.)); c *= 1. - .25*smoothstep(.3, .55, abs(u.y));
  float L = level(.0, .10), R = level(.05, .25), idle = .10 + .05*sin(TAU*turns(5.));
#if WIDE == 0
  vu(c, u - vec2(.42, .27), max(idle, L*1.05), L); vu(c, u - vec2(.42 + .0, -.01), max(idle*.9, R*1.25), R);
  vec2 s = u - vec2(.42, -.275);
#else
  vec2 s = (u - vec2(.60, .395))*vec2(.85, 1.35);
#endif
  float d = rbox(s, vec2(.202, .085), .01); c = mix(c, vec3(.03, .035, .045), fill(d)); vec2 g = (s + vec2(.19, .073))/vec2(.38, .146); if (g.x > 0. && g.x < 1. && g.y > 0. && g.y < 1.){ float n = 16., x = floor(g.x*n), h = pow(fft((x + .5)/n*.55), 1.3)*1.05, y = floor(g.y*13.)/13.; vec2 q = vec2(fract(g.x*n), fract(g.y*13.)); float on = step(y, h)*step(.14, q.x)*step(.24, q.y); vec3 k = y > .78 ? vec3(1., .2, .12) : y > .55 ? vec3(1., .8, .15) : vec3(.2, .95, .75); c += k*(on*.95 + .05*step(.14, q.x)*step(.24, q.y)); }
#if WIDE == 0
  knob(c, u - vec2(.745, .27), .078, .7 + .1*sin(TAU*turns(1.))); knob(c, u - vec2(.745, .045), .045, -.6); knob(c, u - vec2(.745, -.09), .045, .2); for (int i = 0; i < 3; i++){ vec2 p = u - vec2(.695 + .05*float(i), -.275); c = mix(c, vec3(.18), fill(rbox(p, vec2(.018, .032), .004))); c = mix(c, i == 0 ? vec3(.95, .35, .2) : vec3(.72), fill(rbox(p - vec2(0., i == 0 ? .004 : .010), vec2(.014, .02), .003))); }
#endif
  for (int i = 0; i < 4; i++){ vec2 p = abs(u) - vec2(.845, .455); c = mix(c, vec3(.33), fill(length(p) - .013)); c = mix(c, vec3(.12), fill(box(p*rot(.6), vec2(.010, .0017)))); } o = vec4(clamp(c, 0., 1.), 1.);
}
