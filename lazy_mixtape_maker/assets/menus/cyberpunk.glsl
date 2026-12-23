vec3 neon(float h){ return h < .34 ? vec3(1., .1, .55) : h < .67 ? vec3(.05, .9, 1.) : h < .85 ? vec3(1., .85, .1) : vec3(.6, .25, 1.); }
vec3 city(vec2 u){ vec3 c = mix(vec3(.32, .05, .3), vec3(.02, .03, .09), smoothstep(-.12, .5, u.y)); c += vec3(.0, .25, .35)*exp(-abs(u.y + .1)*5.)*.7; c += vec3(.7, .1, .4)*.35*exp(-length((u - vec2(.5, -.1))*vec2(1., 1.6))*3.);
  for (int i = 0; i < 4; i++){ float fi = float(i), sc = 9. - fi*1.9, x = u.x*sc + fi*13.7, id = floor(x), fx = fract(x); float h = -.13 + (.16 + .4*h11(id*1.7 + fi*31.))*(1. - .12*fi) - .02*fi, w = .5 - .04 - .08*h11(id + fi*9.);
    float b = step(abs(fx - .5), w)*step(u.y, h); if (b > .5){ vec3 k = mix(vec3(.10, .07, .19), vec3(.012, .014, .04), fi/3.); vec2 g = vec2((fx - .5)*(9. + 2.*fi), u.y*(64. - 11.*fi)); vec2 gi = floor(g), gf = fract(g) - .5; float r = h21(gi + id*3.1 + fi*17.);
      float on = step(.72 - .03*fi, r)*smoothstep(.34, .26, abs(gf.x))*smoothstep(.36, .26, abs(gf.y)); on *= .55 + .45*step(.08, fract(h21(gi) + turns(3.))); k += mix(vec3(1., .75, .4), neon(h11(r*77.)), step(.9, r))*on*(.22 + .2*fi);
      float sg = h11(id*5.3 + fi*3.); if (sg > .55 && fi > .5){ vec2 q = vec2(fx - .5 - (h11(id) - .5)*.4, u.y - h + .1 + .12*h11(id*2.)); float d = box(q*vec2(1./sc, 1.)*1., vec2(.35/sc*.35, .07)); vec3 n = neon(h11(id*9.1 + fi)); float fl = .8 + .2*step(.06, fract(turns(7.) + sg*5.)); float bars = step(.3, fract((q.y)*34.)); k += n*fl*(fill(d)*(.25 + .75*bars) + .55*exp(-max(d, 0.)*45.)); }
      k += vec3(.3, .05, .3)*exp(-(u.y + .13)*7.)*.16*(3. - fi); c = k; } }
  return c; }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; float hz = -.13; vec3 c;
  if (u.y > hz) c = city(u); else { float d = hz - u.y; vec2 r = vec2(u.x, hz + d*1.15); float n = vn(vec2(u.x*9./(d + .15), 1./(d + .05)*2.) + round_(.6)); r.x += (n - .5)*.05*(.3 + d*3.); r.y += (vn(vec2(u.x*50., u.y*220.)) - .5)*.09; c = city(r)*vec3(.62, .66, .8)*(1. - d*.9); c += city(r + vec2(0., .05))*.16; float lane = exp(-pow((u.x - .1)/(d*2.2 + .02) , 2.)*3.); 
    for (int k = 0; k < 3; k++){ float a = fract(turns(2.) + float(k)/3.), z = a*a; vec2 q = vec2(.08 + z*(.95 + .2*float(k)), hz - .012 - z*.30); vec2 v = (u - q)/vec2(.05 + z*.2, .008 + z*.012); c += vec3(1., .95, .8)*exp(-dot(v, v)*3.)*.9*smoothstep(0., .1, a); } }
  for (int i = 0; i < 3; i++){ float fi = float(i), sc = 26. + 20.*fi; vec2 q = u*vec2(sc, 2.2 + fi) + vec2(u.y*2.5, turns(1.)*(26. + 9.*fi)); vec2 id = floor(q); q.y += h11(id.x + fi*7.)*7.; id = floor(q); float r = h21(id + fi*3.); vec2 g = fract(q) - .5; c += vec3(.55, .75, .95)*step(.72, r)*smoothstep(.06, .0, abs(g.x))*smoothstep(.5, .1, abs(g.y))*(.17 - .03*fi); }
  c *= 1. - .35*dot(u, u); c = mix(c, c*c*(3. - 2.*c), .4); o = vec4(clamp(c*1.12, 0., 1.), 1.);
}
