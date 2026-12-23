void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec2 p = u - vec2(.38, .03); float r = length(p), a = atan(p.y, p.x); vec3 c = vec3(.006, .008, .025); float n = fbm(p*2.1 + round_(.25)), m = fbm(p*3.7 + 8. - round_(.2)); c += vec3(.35, .08, .55)*pow(n, 3.)*1.5 + vec3(.04, .28, .6)*pow(m, 3.5)*1.7; c += vec3(.5, .75, 1.)*.5*exp(-r*9.) + vec3(1.)*.5*exp(-r*42.);
  for (int l = 0; l < 6; l++){ float fl = float(l), N = 60. + 24.*fl, id = floor(a/TAU*N), g = abs(fract(a/TAU*N) - .5)/N*TAU*r; float h = h21(vec2(id, fl*7.3)), z = fract(h*7. + turns(2. + mod(fl, 3.))), d = .02 + 1.25*z*z*z + .04*h; float len = .015 + .22*z*z, w = .0007 + .0022*z; float s = smoothstep(w*2., 0., g)*smoothstep(len, 0., abs(r - d - len*.3))*step(.35, h); c += mix(vec3(.55, .75, 1.), vec3(1., .9, .85), h11(h*50.))*s*smoothstep(0., .25, z)*1.5; }
  c *= .85 + .15*smoothstep(-.9, .2, u.x); o = vec4(clamp(c, 0., 1.), 1.);
}
