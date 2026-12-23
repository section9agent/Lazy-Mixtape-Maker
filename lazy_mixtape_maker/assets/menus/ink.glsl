void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 c = vec3(.045, .047, .065); vec2 q = u + .35*vec2(fbm(u*1.3 + round_(.35)) - .5, fbm(u*1.3 + 7. - round_(.35)) - .5); vec3 K[4]; K[0] = vec3(.36, .12, .44); K[1] = vec3(.08, .22, .5); K[2] = vec3(.55, .16, .25); K[3] = vec3(.05, .32, .38);
  for (int i = 0; i < 4; i++){ float fi = float(i); vec2 p = vec2(.45 + .42*cos(TAU*(turns(1.) + fi*.27)), .30*sin(TAU*(turns(1.)*(mod(fi, 2.) < .5 ? 1. : -1.) + fi*.31))) + vec2(.12*fi - .2, 0.); float d = length(q - p); c += K[i]*.62*exp(-d*d*7.5); }
  c *= .92 + .08*smoothstep(-.9, .3, u.x); c += .012*(h21(f) - .5); o = vec4(clamp(c, 0., 1.), 1.);
}
