vec3 tube(float h){ return .5 + .5*cos(TAU*(h + vec3(0., .33, .62))); }
float arch(vec2 p, float R, float drop){ return p.y > drop ? length(vec2(p.x, (p.y - drop)*1.55)) - R : abs(p.x) - R; }
// how far along the tube, from the bottom up to the middle of the arch (the same on both sides)
float way(vec2 p, float dr){ return p.y > dr ? (dr + .5) + .8*atan((p.y - dr)*1.55, abs(p.x)) : p.y + .5; }
void mainImage(out vec4 o, in vec2 f){
  vec2 u = (f - .5*iResolution.xy)/iResolution.y; vec3 c = mix(vec3(.09, .02, .03), vec3(.26, .05, .05), smoothstep(.95, .1, length(u*vec2(.8, 1.)))); c *= .8 + .2*smoothstep(.45, .5, abs(fract(u.x*24.) - .5)); vec2 p = u;
  float dr = .12, d1 = arch(p, .80, dr), d2 = arch(p, .70, dr), d3 = arch(p, .615, dr); vec3 chrome = mix(vec3(.25, .27, .3), vec3(.95, .96, .98), .5 + .5*sin(p.x*9. + p.y*5.)); 
  float w = abs(d1 + .045), W = .034; if (w < W){ float k = w/W; vec3 t = mix(vec3(1., .46, .06), vec3(1., .10, .24), .5 + .5*sin(TAU*(way(p, dr) - turns(1.)))); c = t*(.45 + .85*sqrt(max(0., 1. - k*k)));
    for (int i = 0; i < 26; i++){ float fi = float(i), h = h11(fi*3.7), sp = 1. + floor(h11(fi)*3.), side = mod(fi, 2.) < .5 ? -1. : 1., a = fract(h + turns(sp)); vec2 b; if (a < .55) b = vec2(side*.755, mix(-.52, dr, a/.55)); else { float an = (a - .55)/.45*PI*.5; b = vec2(side*.755*cos(an), dr + .755/1.55*sin(an)); } b += .012*vec2(sin(a*40. + h*9.), 0.); float r = .0045 + .008*h11(fi*7.); float q = length(p - b); c += vec3(1., .85, .6)*(.9*smoothstep(r, r*.6, q)*.6 + .5*smoothstep(.0025, 0., abs(q - r))); } }
  w = abs(d2 + .035); W = .026; if (w < W){ float k = w/W; vec3 t = tube(way(p, dr)*.55 + turns(1.)); c = t*(.35 + .85*sqrt(max(0., 1. - k*k))); }
  c = mix(c, chrome, max(edge(d1 + .003, .007), max(edge(d2, .012), edge(d3, .006)))); c = mix(c, chrome*.8, edge(d1 + .087, .004)); 
  c += vec3(1., .35, .1)*.35*exp(-abs(d1 + .045)*22.) + vec3(.2, .8, .6)*.12*exp(-abs(d2 + .035)*26.); 
  if (d3 < -.006){ vec3 k = mix(vec3(.10, .015, .03), vec3(.32, .05, .06), smoothstep(.75, .0, length(p*vec2(.9, 1.2)))); vec2 g = p*vec2(1., 1.)*9.; vec2 a = abs(fract(vec2(g.x + g.y, g.x - g.y)) - .5); k *= .84 + .16*smoothstep(.0, .06, min(a.x, a.y)); c = k; c += vec3(1., .5, .2)*.22*exp(d3*16.); }
  float gl = .85 + .15*bass(); o = vec4(clamp(c*gl*1.1, 0., 1.), 1.);
}
