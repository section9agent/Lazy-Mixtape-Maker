void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 c = vec3(.955, .945, .925); vec2 q = u + .35*vec2(fbm(u*1.3 + round_(.35)) - .5, fbm(u*1.3 + 7. - round_(.35)) - .5); vec3 K[4]; K[0] = vec3(.99, .72, .62); K[1] = vec3(.68, .82, .95); K[2] = vec3(1., .86, .58); K[3] = vec3(.86, .74, .93);
  for (int i = 0; i < 4; i++){ float fi = float(i); vec2 p = vec2(.55 + .36*cos(TAU*(turns(1.) + fi*.27)), .30*sin(TAU*(turns(1.)*(mod(fi, 2.) < .5 ? 1. : -1.) + fi*.31))) + vec2(.10*fi - .1, 0.); float d = length(q - p); c = mix(c, K[i], .78*exp(-d*d*9.)); }
  c += .010*(vn(f*.6) - .5) + .012*(h21(f) - .5); o = vec4(clamp(c, 0., 1.), 1.);
}
