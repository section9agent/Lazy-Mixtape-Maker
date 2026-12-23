void mainImage(out vec4 o, in vec2 f){
  vec2 v = f/iResolution.xy; float y = v.y; float roll = fract(y + turns(2.)); float band = smoothstep(.09, .0, abs(roll - .5))*(.6 + .4*vn(vec2(iTime*3., 1.)));
  float ln = floor(y*240.), t = floor(iTime*30.); float jit = (h21(vec2(ln, t)) - .5)*.004 + band*(vn(vec2(ln*.4, t)) - .5)*.09; v.x += jit;
  vec3 c = mix(vec3(.02, .04, .55), vec3(.10, .12, .86), smoothstep(1.15, .1, length((v - .5)*vec2(1.3, 1.)))); c += .05*sin(v.x*5. + v.y*3. + TAU*turns(1.));
  float n = h21(vec2(floor(v.x*420.), ln) + t*vec2(3.1, 7.7)); c += (n - .5)*.10; c = mix(c, vec3(n*.9 + .1), band*.38);
  float drop = step(.9965, h21(vec2(ln, t*1.7)))*smoothstep(.55, 0., abs(fract(v.x + h21(vec2(ln, t))) - .5)); c += drop*vec3(.9);
  if (y < .035){ float k = vn(vec2(v.x*9. + t, ln)); c = mix(c, vec3(h21(vec2(floor(v.x*300.), ln + t))), .75*step(.35, k)); v.x += .1; }
  c *= .86 + .14*sin(y*240.*TAU); c *= 1. - .55*pow(length((v - .5)*vec2(1.15, 1.05)), 3.); o = vec4(clamp(c, 0., 1.), 1.);
}
