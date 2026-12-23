void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 K[5]; K[0] = vec3(.96, .87, .70); K[1] = vec3(.95, .66, .22); K[2] = vec3(.88, .38, .14); K[3] = vec3(.62, .18, .12); K[4] = vec3(.24, .10, .08); vec3 c = K[4]*1.05; vec2 A = vec2(.575, -.10 + .02*sin(TAU*turns(1.))); vec2 q = u - A; float d = q.y > 0. ? length(q) : abs(q.x); float R = .47, w = .062; float k = (R - d)/w;
  if (k > 0. && k < 5.){ int i = int(floor(k)); c = K[i == 4 ? 0 : i + 0]; if (i == 0) c = K[3]; if (i == 1) c = K[2]; if (i == 2) c = K[1]; if (i == 3) c = K[0]; if (i == 4) c = K[4]; } float e = min(abs(fract(k + .5) - .5)*w, 1.); 
  if (k >= 4.){ float s = length(q - vec2(0., .02)) - .155; float ray = .5 + .5*sin(atan(q.y - .02, q.x)*16. + TAU*turns(1.)); c = mix(c, K[2], fill(length(q - vec2(0., .02)) - .20 + .018*(1. - ray))*.9*step(-.6, q.y)); c = mix(c, K[1], fill(s)); c = mix(c, K[0], fill(length(q - vec2(0., .02)) - .11)); }
  vec2 z = u + vec2(1.02, -.62); float D = length(z), kk = (.36 + .01*sin(TAU*turns(1.)) - D)/.045; if (kk > 0. && kk < 4.){ int i = int(floor(kk)); c = i == 0 ? K[3] : i == 1 ? K[2] : i == 2 ? K[1] : K[0]; } else if (kk >= 4.) c = K[4];
  float g = fbm(u*vec2(130., 130.)); c *= .94 + .10*g; c = mix(c, c*vec3(1.02, .97, .9), .7); c *= 1. - .22*dot(u, u); o = vec4(clamp(c, 0., 1.), 1.);
}
