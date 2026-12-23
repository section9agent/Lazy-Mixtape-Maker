float soft(vec2 p){ return .62*vn(p) + .38*vn(mat2(1.6, 1.2, -1.2, 1.6)*p + 3.1); }
float hgt(vec2 p){ vec2 q = vec2(soft(p*.9 + round_(.45)), soft(p*.9 + 5.2 - round_(.4))); return soft(p*.75 + 2.1*q); }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec2 p = u*1.55 + vec2(1.3, .4); float e = .006, h = hgt(p); vec3 n = normalize(vec3(h - hgt(p + vec2(e, 0.)), h - hgt(p + vec2(0., e)), e*.42)); vec3 L = normalize(vec3(.5, .7, .6)); float d = max(dot(n, L), 0.), s = pow(max(dot(reflect(-L, n), vec3(0., 0., 1.)), 0.), 22.); float env = .5 + .5*sin(n.y*5.5 + n.x*3.5 + .6);
  vec3 c = mix(vec3(.005, .02, .12), vec3(.02, .22, .62), d); c = mix(c, vec3(.35, .72, 1.), env*env*.42); c += vec3(.85, .95, 1.)*s*.75; c *= .5 + .65*smoothstep(-.9, .7, u.x);
  vec2 q = u - vec2(.52, .0); float r = length(q), a = atan(q.y, q.x)/TAU; vec3 cy = vec3(.55, .9, 1.); c += cy*.30*edge(r - .33, .0025); c += cy*.22*edge(r - .30, .010)*step(.5, fract(a*36. + turns(2.))); c += cy*.30*edge(r - .385, .006)*step(.28, fract(a*3. - turns(1.))); c += cy*.2*edge(r - .42, .0015); c += cy*.25*edge(r - .235, .004)*step(.4, fract(a*5. + turns(3.))); c += cy*.12*fill(r - .2)*(.3 + .7*smoothstep(0., .2, r)); c += cy*.4*edge(r - .2, .002);
  float sw = fract(-a + turns(2.)); c += cy*.22*pow(sw, 9.)*fill(r - .2); c += cy*.18*edge(q.y, .001)*step(abs(q.x), .46); c += cy*.18*edge(q.x, .001)*step(abs(q.y), .46);
  vec2 F = vec2(.9*cos(TAU*turns(1.))*.75 + .1, .27 + .03*sin(TAU*turns(1.))); vec2 v = u - F; c += vec3(.7, .9, 1.)*(.35*exp(-abs(v.y)*85.)*exp(-abs(v.x)*2.4) + .55*exp(-length(v)*22.) + .16*exp(-length(v)*5.)); for (int i = 1; i < 5; i++){ vec2 g = u + F*(.35*float(i) - .1); c += vec3(.3, .6, 1.)*.06*smoothstep(.05 + .02*float(i), .04 + .02*float(i), length(g)); }
  c *= 1. - .3*dot(u, u); o = vec4(clamp(c, 0., 1.), 1.);
}
