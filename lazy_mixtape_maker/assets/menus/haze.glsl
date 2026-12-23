void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; float T = TAU*turns(1.); vec2 r = round_(.45); vec2 p = u*.85 + 3.; vec2 w = vec2(vn(p*1.3 + r) + .35*vn(p*2.9 - r), vn(p*1.3 + 5.2 - r.yx) + .35*vn(p*2.9 + 2.2 + r))/1.35; vec2 z = p + 1.6*(w - .5); float a = .7*vn(z*1.5 + r*.8 + 2.) + .3*vn(z*3.3 - r), b = .75*vn(z*1.9 - r + 9.) + .25*vn(z*4.1 + r), s = .7*vn(vec2(z.x*.9 - z.y*.7, z.y*2.7 + z.x*1.6) + r*.6) + .3*vn(vec2(z.x*1.9 - z.y*1.4, z.y*5.7 + z.x*3.2) - r*.6);
  vec3 c = mix(vec3(.115, .070, .300), vec3(.66, .22, .56), smoothstep(.20, .78, a)); c = mix(c, vec3(1., .46, .56), smoothstep(.42, .86, b)*.80); c = mix(c, vec3(.24, .34, .78), smoothstep(.45, .80, w.y)*.72); c = mix(c, vec3(1., .78, .66), smoothstep(.55, .92, s)*.62);
  // light that got into the camera
  vec2 L = vec2(.96 + .05*sin(T), .42 + .08*cos(T)); float l = length((u - L)*vec2(1., .70)); c += vec3(1., .42, .20)*.80*exp(-l*3.0) + vec3(1., .82, .46)*.75*exp(-l*7.); float lk = exp(-pow((u.x - .985 - .06*sin(T*2.) + .10*u.y)*5.5, 2.)); c += vec3(1., .32, .16)*lk*.45;
  // lamps, far out of focus
  for (int i = 0; i < 16; i++){ float fi = float(i); vec2 h = h22(vec2(fi, 2.)), e = u - vec2(.02 + .88*h.x + .05*sin(T + fi*2.), (h.y - .5)*.96 + .05*cos(T + fi)); float R = .030 + .080*h11(fi*3.), d = length(e); vec3 k = mix(vec3(1., .55, .80), vec3(1., .86, .62), h11(fi*7.)); if (mod(fi, 3.) < .5) k = vec3(.55, .72, 1.); c += k*(.135*smoothstep(R, R - .012, d) + .060*smoothstep(.012, .0, abs(d - R + .008)))*(.6 + .4*sin(T*(1. + mod(fi, 3.)) + fi*1.7)); }
  c = 1. - exp(-c*1.55); c = mix(c, c*c*(3. - 2.*c), .40); c *= 1.10 - .42*dot(u, u); c += .045*(h21(f*.5 + floor(iTime*24.)*vec2(17.3, 9.1)) - .5); o = vec4(clamp(c, 0., 1.), 1.);
}
