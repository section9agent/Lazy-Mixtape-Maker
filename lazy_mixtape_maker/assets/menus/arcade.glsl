// little pictures of dots, 12 x 9, drawn from rows of bits (the leftmost dot is the highest bit)
float dots(vec2 g, int kind){ if (g.x < 0. || g.x > 11. || g.y < 0. || g.y > 8.) return 0.; int r[9];
  if (kind == 0) r = int[9](0xFFF, 0x801, 0xBFD, 0x8F1, 0xAF5, 0x8F1, 0xFFF, 0xDFB, 0xFFF); else if (kind == 1) r = int[9](0x07E, 0x07E, 0x042, 0x042, 0x042, 0x042, 0x1CE, 0x3DE, 0x18C);
  else if (kind == 2) r = int[9](0x000, 0x39C, 0x7FE, 0x7FE, 0x7FE, 0x3FC, 0x1F8, 0x0F0, 0x060); else r = int[9](0x0F0, 0x3FC, 0x7FE, 0x79E, 0x79E, 0x7FE, 0x3FC, 0x0F0, 0x000);
  return float((r[8 - int(g.y)] >> (11 - int(g.x))) & 1); }
void mainImage(out vec4 o, in vec2 f){
  vec2 v = f/iResolution.xy*2. - 1.; v *= 1. + .035*dot(v.yx, v.yx); vec2 u = v*vec2(.5*iResolution.x/iResolution.y, .5); float n = 200.; vec2 g = floor(u*n); vec3 c = vec3(.014, .008, .05) + vec3(.09, .0, .17)*smoothstep(.15, -.5, floor(u.y*25.)/25.);
  for (int i = 0; i < 3; i++){ float fi = float(i), s = 1. + fi; vec2 q = vec2(g.x + floor(turns(s)*400.), g.y); q.x = mod(q.x + 200., 400.); float r = h21(vec2(q.x, q.y + 300.) + fi*51.); if (r > .9975) c += (r > .9988 ? vec3(.5, .8, 1.) : vec3(1., .8, .6))*(.35 + .3*fi); }
  vec2 m = g - vec2(112., 52.); float mr = length(m); if (mr < 26.){ c = mix(vec3(1., .3, .62), vec3(1., .82, .35), step(0., m.y + mod(m.x, 2.)*3.)); if (mod(m.y + 40., 6.) < 1. && m.y < 4.) c *= .35; }
  for (int k = 0; k < 9; k++){ float fk = float(k); vec2 b = vec2(mod(fk*42. - floor(turns(1.)*378.) + 40., 378.) - 200., -4. + floor(9.*sin(TAU*(turns(4.) + fk/9.*2.))) ); vec2 q = g - b; int kind = int(mod(fk, 4.)); if (g.x > 22. && dots(q, kind) > .5) c = kind == 0 ? vec3(.35, .95, 1.) : kind == 1 ? vec3(1., .85, .25) : kind == 2 ? vec3(1., .3, .5) : vec3(.55, 1., .4); }
  float col = floor((g.x + 200.)/9.), cx = mod(g.x + 200., 9.); float h = floor(5. + 6.*h11(col*3.3) + 34.*pow(fft(fract(col*.071)*.6), 1.3) + 5.*sin(TAU*(turns(8.) + h11(col*7.1)))); float y = g.y + 92.; if (cx < 7. && y >= 0. && y < h*1. && mod(y, 4.) < 3.){ float t = floor(y/4.)*4./44.; c = t > .62 ? vec3(1., .25, .45) : t > .34 ? vec3(1., .8, .25) : vec3(.25, .9, .85); c *= .8; } if (g.y == -94.) c = vec3(.9, .35, 1.);
  vec2 z = fract(u*n) - .5; c *= .82 + .3*smoothstep(.62, .2, length(z)); c *= .9 + .1*sin(f.y*PI/max(1.5, iResolution.y/540.)); c *= smoothstep(1.03, .97, max(abs(v.x), abs(v.y))); o = vec4(clamp(c*1.15, 0., 1.), 1.);
}
