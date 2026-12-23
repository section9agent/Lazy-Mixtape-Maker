float spiky(vec2 p, float n, float r0, float r1, float s){ float a = atan(p.y, p.x)/TAU*n, id = floor(a), k = abs(fract(a) - .5)*2.; float j = .82 + .36*h11(mod(id, n) + s); return length(p) - mix(r1*j, r0, pow(1. - k, 1.) > .0 ? k : k); }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec2 C = vec2(WIDE == 1 ? 0. : .53, .035), p = u - C; float a = atan(p.y, p.x), l = length(p), kick = 1. + .10*bass() + .016*sin(TAU*turns(20.)); vec3 ink = vec3(.055, .045, .085);
  // rays, with dots that get bigger towards the edge
  float ray = step(.5, fract(a/TAU*15. + turns(1.)*2.)); vec3 c = mix(vec3(.13, .60, .94), vec3(.30, .76, 1.), ray); vec2 g = u*rot(.785)*52.; vec2 q = fract(g) - .5; float sz = .16 + .42*smoothstep(.25, 1.35, l); c = mix(c, mix(vec3(.055, .33, .74), vec3(.11, .47, .88), ray), smoothstep(sz + .05, sz - .05, length(q)));
  // lines of speed from the edges
  float n = 90., k = a/TAU*n, id = floor(k), h = h11(id*1.3 + floor(iTime*8.)*0.), far = .72 + .55*h11(id*2.9 + 5.) + .05*sin(TAU*(turns(4.) + h)); float w = (.5 - abs(fract(k) - .5))*TAU/n*l; c = mix(c, ink, smoothstep(.0, .0025, w - (.5*TAU/n*l - (l - far)*.055))*step(far, l)*step(.55, h));
#if WIDE == 0
  // the bang
  vec2 e = p*rot(.05*sin(TAU*turns(2.)))/kick; float d1 = spiky(e, 15., .235, .405, 1.), d2 = spiky(e*rot(.13), 13., .185, .325, 4.), d3 = spiky(e*rot(-.1), 11., .135, .215, 9.); vec2 sh = (p + vec2(-.020, .026))*rot(.05*sin(TAU*turns(2.)))/kick; c = mix(c, ink, fill(spiky(sh, 15., .235, .405, 1.) - .010)); c = mix(c, ink, fill(d1 - .011)); vec3 r = vec3(.94, .13, .15); vec2 z = fract(g*1.15) - .5; r = mix(r, vec3(.70, .04, .12), smoothstep(.30, .22, length(z))*step(.0, d1 + .13 - .3*l)); c = mix(c, r, fill(d1)); c = mix(c, ink, fill(d2 - .007)); vec3 y = mix(vec3(1., .84, .10), vec3(1., .55, .06), smoothstep(.55, .25, length(z))*step(.17, l)*.9); c = mix(c, y, fill(d2)); 
#endif
  // paper that has been read many times
  c *= .97 + .05*vn(u*190.); c = mix(c, vec3(1., .97, .88), .06); c *= 1.03 - .12*dot(u, u); o = vec4(clamp(c, 0., 1.), 1.);
}
