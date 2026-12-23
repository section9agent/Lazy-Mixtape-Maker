void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; float hz = -.1; vec3 c;
  float s = clamp((u.y - hz)/.6, 0., 1.);
  c = mix(vec3(1., .28, .52), vec3(.36, .07, .5), smoothstep(0., .32, s)); c = mix(c, vec3(.045, .02, .15), smoothstep(.2, .95, s));
  vec2 g = u*42.; vec2 id = floor(g), q = fract(g) - .5; float r = h21(id);
  if (r > .86) c += vec3(1., .85, 1.)*smoothstep(.09, .0, length(q - (h22(id) - .5)*.7))*(.35 + .65*abs(sin(TAU*(turns(floor(3. + r*9.)) + r*7.))))*smoothstep(.1, .6, s);
  vec2 p = u - vec2(.44, .13); float d = length(p), R = .285;
  c += vec3(1., .25, .55)*.55*exp(-5.*max(d - R, 0.)) + vec3(1., .6, .3)*.18*exp(-14.*abs(d - R));
  float k = clamp((.07 - p.y)/.36, 0., 1.), st = fract(p.y*19. + turns(6.)), gap = smoothstep(0., .02, k)*k*.62;
  float sun = fill(d - R)*smoothstep(gap - .03, gap + .03, st + step(k, .001));
  c = mix(c, mix(vec3(1., .12, .5), vec3(1., .86, .32), smoothstep(-.24, .26, p.y)), sun);
  for (int i = 0; i < 2; i++){ float fi = float(i), x = u.x*(1.7 + fi) + fi*7.3 + .4; float m = hz + (.05 + .1*smoothstep(.1, 1.2, abs(u.x - .35)))*(1.2 - .45*fi)*(.35 + 1.1*vn(vec2(x*2.2, fi)) + .4*vn(vec2(x*7., fi)));
    float a = u.y - m; c = mix(c, mix(vec3(.09, .03, .22), vec3(.05, .015, .13), fi), fill(a)); c += mix(vec3(.2, .7, 1.), vec3(1., .2, .8), fi)*exp(-abs(a)*240.)*.8; }
  if (u.y < hz){ float z = .13/(hz - u.y + .0008); vec2 w = vec2((u.x - .12)*z*7., z*3.4 + turns(1.)*14.); float fade = exp(-z*.13);
    vec2 a = abs(fract(w + .5) - .5), e = fwidth(vec2((u.x - .12)*z*7., z*3.4)); float l = max(1. - smoothstep(.02, .02 + e.x*1.4, a.x), 1. - smoothstep(.025, .025 + e.y*1.4, a.y)*step(e.y, .9)); 
    c = mix(vec3(.05, .012, .14), vec3(.3, .04, .32), exp(-(hz - u.y)*9.)); c += vec3(1., .3, .55)*.5*exp(-abs(u.x - .44)*7.)*exp(-(hz - u.y)*5.);
    c += mix(vec3(1., .15, .75), vec3(.15, .85, 1.), smoothstep(0., .42, hz - u.y))*(l*1.1 + .22*exp(-min(a.x, a.y)*9.))*fade; }
  c += vec3(1., .45, .75)*.5*exp(-abs(u.y - hz)*55.);
  c *= 1. - .25*dot(u, u); c *= .97 + .03*sin(f.y*PI/ max(2., iResolution.y/360.));
  o = vec4(pow(clamp(c, 0., 1.), vec3(.96)), 1.);
}
