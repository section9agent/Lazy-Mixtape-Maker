float wave(float x){ float s = 0.; for (int i = -3; i <= 3; i++) s += texture(iChannel0, vec2(clamp((x + .89)/1.78 + float(i)*.0022, 0., 1.), .75)).x; return s/7. - .5; }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 g = vec3(.28, 1., .52), c = vec3(.004, .020, .014) + vec3(.004, .055, .032)*smoothstep(1.1, .0, length(u*vec2(.8, 1.)));
  vec2 a = abs(fract(u/.1 + .5) - .5)*.1; float l = max(1. - smoothstep(.0006, .0016, a.x), 1. - smoothstep(.0006, .0016, a.y)); vec2 b = abs(fract(u/.02 + .5) - .5)*.02; float tk = (1. - smoothstep(.0006, .0016, b.x))*step(abs(u.y), .008) + (1. - smoothstep(.0006, .0016, b.y))*step(abs(u.x), .008); c += g*(l*.10 + tk*.16);
  // two notes drawn against each other
  float X = WIDE == 1 ? 0. : .50, T = TAU*turns(1.), k = floor(turns(1.)*4.), m = smoothstep(.0, .12, fract(turns(1.)*4.)); vec2 p = (u - vec2(X, .055))/.300; float d = 9., glow = 0.; vec2 last = vec2(0.); float wob = .07*bass(); vec2 n0 = k == 0. ? vec2(3., 4.) : k == 1. ? vec2(3., 2.) : k == 2. ? vec2(5., 4.) : vec2(5., 6.), n1 = k == 0. ? vec2(5., 6.) : k == 1. ? vec2(3., 4.) : k == 2. ? vec2(3., 2.) : vec2(5., 4.);
  for (int i = 0; i <= 200; i++){ float t = float(i)/200.*TAU; vec2 A = vec2(sin(n0.x*t + T*3.), sin(n0.y*t)), B = vec2(sin(n1.x*t + T*3.), sin(n1.y*t)); vec2 q = mix(B, A, m)*(.93 + wob*sin(t*11. + T*30.)); if (i > 0){ float e = seg(p, last, q); d = min(d, e); glow += exp(-e*13.)*.015; } last = q; } 
  c += (g*(.95*exp(-d*d*9000.) + .55*exp(-d*38.) + glow*.55) + vec3(.8, 1., .9)*.75*exp(-d*d*26000.))*(WIDE == 1 ? .28 : 1.);
  // the music itself, along the bottom
  float idle = .014*sin(u.x*30. + T*8.)*sin(u.x*4. + T*2.), y = u.y + .405 - wave(u.x)*.12 - idle, e = abs(y)/sqrt(1. + pow((wave(u.x + .006) - wave(u.x - .006))*.12/.012, 2.)); c += g*(.75*exp(-e*e*90000.) + .35*exp(-e*70.));
  c *= .90 + .10*sin(f.y*PI/max(1., iResolution.y/540.)); float v = length(max(abs(u*vec2(1., 1.)) - vec2(.80, .42), 0.)); c *= 1. - .8*smoothstep(.0, .14, v); c += vec3(.03, .05, .045)*smoothstep(.25, .0, abs(u.x*.5 + u.y - .42))*.35; c += .012*grain(f); o = vec4(clamp(c, 0., 1.), 1.);
}
