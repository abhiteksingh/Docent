export const FLOATING = [
  ['sheet', -.42, .2, -420, 8, 30, -8, -.56, .5], ['cv', .43, .17, -480, 8, -30, 7, .57, .5],
  ['deal', -.47, -.36, -1100, 12, 24, 7, -.42, -.5], ['slide', .47, -.36, -1200, 12, -22, -9, .46, -.49],
  ['study', -.6, -.06, -900, 4, 34, 5, -.6, -.12], ['sheet', .61, -.08, -950, 4, -34, -6, .6, -.1],
  ['cv', -.27, .13, -2300, 8, 16, -5, -.2, .53], ['study', .28, .11, -2400, 8, -16, 6, .04, -.53],
  ['slide', -.13, -.48, -2600, 14, 8, 4, -.16, -.54], ['deal', .15, -.49, -2700, 14, -8, -5, .24, -.53],
  ['slide', -.5, .56, -700, -10, 28, 10, -.4, .62], ['deal', .5, .56, -760, -10, -28, -9, .34, .6],
];

const QUESTION = 'Can I carry over unused leave?';
const STOPS = [4.2, 5.5, 6.8, 8.1, 9.4];
const GAP = 1.3;
const END = 10.8;

const part = (value, from, to) => Math.min(1, Math.max(0, (value - from) / (to - from)));
const ease = x => x * x * x * (x * (6 * x - 15) + 10);
const settle = x => 1 - (1 - x) ** 3;
const mix = (a, b, t) => a + (b - a) * t;

const NIGHT = [.035, .15, .135, .075, .29, .25, .36, .56, .44, .96, .70, .45, 1, .86, .66];
const DAY = [.77, .89, .85, .90, .95, .89, .99, .94, .83, 1, .83, .64, 1, .77, .55];
const SKY = [
  [0, NIGHT, 0], [1.1, NIGHT, 0], [2.3, DAY, 1], [3.1, DAY, 1],
  [STOPS[0], [.99, .96, .90, 1, .93, .84, 1, .86, .70, 1, .75, .52, 1, .66, .42], 1],
  [STOPS[1], [.91, .97, .95, .83, .95, .91, .66, .88, .81, .46, .78, .70, .35, .70, .62], 1],
  [STOPS[2], [1, .95, .91, 1, .90, .84, 1, .79, .70, 1, .65, .55, .98, .55, .46], 1],
  [STOPS[3], [.035, .15, .135, .06, .25, .215, .16, .38, .31, .82, .52, .31, .96, .68, .42], 0],
  [STOPS[4], [.80, .90, .98, .86, .93, .99, .95, .94, .92, 1, .87, .72, 1, .80, .60], 1],
  [END - .1, NIGHT, 0],
];
function skyAt(u) {
  let i = 0;
  while (i < SKY.length - 1 && u > SKY[i + 1][0]) i++;
  const from = SKY[i], to = SKY[i + 1];
  if (!to) return [[...from[1]], from[2]];
  const length = to[0] - from[0];
  const t = ease(part(u, from[0] + length * .25, to[0] - length * .2));
  return [from[1].map((value, j) => mix(value, to[1][j], t)), mix(from[2], to[2], t)];
}

const SHADER = `precision highp float;uniform vec2 r,m,s;uniform float t,g,d;uniform vec3 c[5];
float h(vec2 q){return fract(sin(dot(q,vec2(12.9898,78.233)))*43758.5453);}
void main(){vec2 u=gl_FragCoord.xy/r;float as=r.x/r.y;vec2 q=(u-s)*vec2(as,1.);float l=length(q),a=atan(q.x,q.y);
float y=u.y+.035*sin(u.x*3.1+t*.12)+.02*sin(u.x*7.-t*.09)-.1*exp(-q.x*q.x*2.2)*(1.-u.y);
vec3 o=mix(c[4],c[3],smoothstep(-.05,.13,y));o=mix(o,c[2],smoothstep(.08,.32,y));o=mix(o,c[1],smoothstep(.25,.56,y));o=mix(o,c[0],smoothstep(.48,.82,y));
vec3 k=vec3(1.,.74,.46)*exp(-l*l*5.)*mix(.5,.2,d);float w=.5+.5*sin(a*11.+t*.11)*sin(a*5.-t*.07+1.)+.25*sin(a*23.-t*.05);
k+=vec3(1.,.86,.66)*max(w,0.)*exp(-l*2.1)*.28*smoothstep(.02,.4,l);
vec2 z=(u-m)*vec2(as,1.);k+=vec3(.22,.85,.48)*exp(-dot(z,z)*8.)*g*mix(.6,.12,d)*smoothstep(.12,.42,u.y);
o=1.-(1.-o)*(1.-clamp(k,0.,1.));o+=(h(gl_FragCoord.xy+fract(t))-.5)*.014;gl_FragColor=vec4(o,1.);}`;

function createSky(canvas) {
  const gl = canvas.getContext('webgl', { antialias: false, alpha: false });
  if (!gl) return null;
  const program = gl.createProgram();
  for (const [kind, source] of [[gl.VERTEX_SHADER, 'attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}'], [gl.FRAGMENT_SHADER, SHADER]]) {
    const shader = gl.createShader(kind);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const corner = gl.getAttribLocation(program, 'a');
  gl.enableVertexAttribArray(corner);
  gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
  const at = Object.fromEntries(['r', 'm', 's', 't', 'g', 'd', 'c'].map(name => [name, gl.getUniformLocation(program, name)]));
  return {
    draw({ width, height, glowAt, sunAt, time, glow, light, colours }) {
      const w = Math.round(width / 2), h = Math.round(height / 2);
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; gl.viewport(0, 0, w, h); }
      gl.uniform2f(at.r, w, h);
      gl.uniform2f(at.m, ...glowAt);
      gl.uniform2f(at.s, ...sunAt);
      gl.uniform1f(at.t, time);
      gl.uniform1f(at.g, glow);
      gl.uniform1f(at.d, light);
      gl.uniform3fv(at.c, new Float32Array(colours));
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    },
    free: () => gl.getExtension('WEBGL_lose_context')?.loseContext(),
  };
}

const show = (element, opacity) => {
  element.style.opacity = opacity.toFixed(3);
  element.style.visibility = opacity < .01 ? 'hidden' : 'visible';
};
const place = (element, x, y, z, rx, ry, rz, scale = 1) => {
  element.style.transform = `translate3d(${x.toFixed(1)}px,${y.toFixed(1)}px,${z.toFixed(1)}px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg) rotateZ(${rz.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
};
const rgb = colour => `rgb(${colour.map(value => Math.round(value * 255)).join()})`;

export function startScene(root) {
  const one = selector => root.querySelector(selector), all = selector => [...root.querySelectorAll(selector)];
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const film = one('.film'), stage = one('.stage'), space = one('.space'), bar = one('nav');
  const pages = all('.pg').reverse();
  const fogs = pages.map(page => page.querySelector('.fog'));
  const paper = one('.hp'), hit = one('.hit'), hitLine = one('.hit .sw'), ray = one('.ray'), scanner = one('.scan'), glowLayer = one('.hp .glow'), shadeLayer = one('.hp .shade');
  const opening = one('.opening'), ending = one('.ending'), haze = one('.haze'), box = one('.askq'), typed = one('.askq span'), got = one('.got');
  const dots = one('.dots'), buttons = all('.dots button'), thumb = one('.pos');
  const chapters = all('.ch').map(section => ({
    section, text: section.querySelector('.t'), object: section.querySelector('.o'),
    parts: [...section.querySelectorAll('.mv')], lines: [...section.querySelectorAll('.sw, .r')],
  }));
  const figure = one('.fig'), cards = all('.deck .cd'), words = all('.words span');

  const canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true');
  let sky = createSky(canvas);
  if (sky) stage.prepend(canvas);
  canvas.addEventListener('webglcontextlost', () => { sky = null; canvas.remove(); skyKey = ''; });

  const events = new AbortController(), listen = { signal: events.signal, passive: true };
  const born = performance.now();
  let hitTop = 0, hitHeight = 0, skyKey = '', current;
  let mouseX = 0, mouseY = 0, leanX = 0, leanY = 0;

  const measure = () => {
    hitTop = hit.offsetTop;
    hitHeight = hit.offsetHeight;
    ray.style.top = `${hitTop}px`;
    ray.style.height = `${hitHeight}px`;
  };

  const act = [
    null,
    d => { figure.textContent = `+${(14.8 * settle(part(d, -.5, -.1))).toFixed(1)}%`; },
    d => {
      const fan = ease(part(d, -.6, -.2)), turn = ease(part(d, .04, .26)) * 180;
      place(cards[0], 0, 18 * fan, -60, 0, 0, -6 * fan);
      place(cards[1], 0, 10 * fan, -30, 0, 0, 4 * fan);
      place(cards[2], 0, 0, 1, 0, turn - 180, 0);
      place(cards[3], 0, 0, 1, 0, turn, 0);
    },
    d => words.forEach((word, i) => { word.style.opacity = mix(.14, 1, part(d, -.5 + i * .035, -.38 + i * .035)).toFixed(2); }),
    null,
  ];

  const draw = (u, now, jump, far = 0) => {
    const w = stage.clientWidth, h = stage.clientHeight, phone = w < 761, calm = still.matches;
    const at = jump ? mix(u, STOPS[jump.to], far) : u, gone = jump ? ease(part(far, .15, .7)) : 0;
    const age = calm ? 9 : (now - born) / 1000, rise = settle(part(age, .1, 1.6));
    const back = ease(part(u, STOPS[4] + .55, END - .15)), gather = ease(part(at, STOPS[4] + .55, END - .15));
    const away = ease(part(u, .1, .55)), flat = ease(part(u, .85, 1.75)), scan = part(u, 1.7, 2.15);
    const answer = ease(part(u, 2.15, 2.55)), leave = ease(part(u, 3, 3.75));

    const apart = ease(part(at, .85, 1.75)) * (1 - gather), size = Math.min(1, Math.max(.5, w / 1280));
    FLOATING.forEach(([, x0, y0, z0, rx, ry, rz, x1, y1], i) => {
      const wait = i / FLOATING.length * .4, come = calm ? 1 : settle(part((age - .1) / 1.7, wait, wait + .6));
      const bob = calm ? 0 : Math.sin(now / 2600 + i * 1.7), drift = apart * Math.sin(at * .6 + i * 2.1);
      const z = z0 - 650 * apart, depth = (1500 - z) / 1500, grow = mix(.1, 1, come);
      const x = mix(phone ? x0 * 1.15 : x0, x1, apart) * w * grow + drift * w * .02;
      const y = mix(y0, y1, apart) * h * grow + bob * 9 - drift * h * .035;
      place(pages[i], x * depth + leanX * 70, y * depth + leanY * 46, z, rx - leanY * 4, ry + leanX * 6 + bob * 1.2 + drift * 7, rz + drift * 2.5, size * mix(.6, 1, come));
      show(pages[i], part(come, 0, .3));
      fogs[i].style.opacity = mix(Math.min(.86, .3 - z0 / 3600), phone ? .86 : .74, apart).toFixed(3);
    });

    const far0 = phone ? Math.min(.74, w * .92 / 520) : Math.min(1.12, w * .5 / 620);
    const near = phone ? Math.min(w * .88 / 520, h * .56 / 780) : Math.min(1, h * .8 / 780);
    const returning = back > 0, open = returning ? 0 : flat, aside = returning ? 0 : answer, up = returning ? back : rise;
    const lift = Math.max(returning ? 0 : leave, gone), scale = mix(far0, near, open);
    const x = (phone ? 0 : w * .215 * aside) + leanX * 18;
    const y = mix(h * mix(1.05, phone ? .58 : .53, up), phone ? mix(h * .2, h * .42, answer) : (h - 780 * near) / 2 + 34, open)
      + (calm ? 0 : Math.sin(now / 2400) * 4) - lift * h * 1.15;
    place(paper, x, y, lift * 260, mix(mix(58, 34, up), 0, open) - leanY * 4 - lift * 28, (phone ? 0 : -11 * aside) + leanX * 7, (phone ? 0 : 1.5 * aside) + lift * 5, scale);
    show(paper, (returning ? Math.min(1, back * 2) : 1) * (1 - part(lift, .75, 1)));
    const glow = returning ? back : Math.max(.55 * rise * (1 - flat), ease(part(scan, .3, 1))) * (1 - leave) * (1 - gone);
    shadeLayer.style.opacity = ((returning ? 1 : 1 - ease(part(u, .7, 1.9))) * .95).toFixed(3);
    glowLayer.style.opacity = glow.toFixed(3);
    haze.style.opacity = (gather > 0 ? gather : 1 - ease(part(at, .5, 1.5))).toFixed(3);
    hitLine.style.setProperty('--sw', `${ease(returning ? part(back, .6, 1) : part(scan, .3, .7)) * 100}%`);
    ray.style.transform = `scaleX(${(aside * (1 - part(leave, 0, .3))).toFixed(3)})`;
    scanner.style.opacity = Math.min(part(scan, 0, .08), 1 - part(scan, .9, 1));
    scanner.style.transform = `translateY(${scan * 800}px)`;

    show(opening, (1 - away) * (1 - gone));
    opening.style.transform = `translateY(${(-80 * away).toFixed(1)}px)`;
    const asked = ease(part(u, .38, .55)), sent = ease(part(u, 1.45, 1.65));
    show(box, Math.min(asked, 1 - sent) * (1 - gone));
    box.style.transform = `translate(-50%,${((1 - asked) * 40 + sent * 30).toFixed(1)}px)`;
    const text = QUESTION.slice(0, Math.round(part(u, .4, .95) * QUESTION.length));
    if (typed.textContent !== text) typed.textContent = text;
    const answered = ease(part(u, 2.95, 3.3));
    show(got, answer * (1 - answered) * (1 - gone));
    got.style.transform = phone ? `translateY(${((1 - answer) * 30 - answered * 50).toFixed(1)}px)` : `translateY(calc(-50% + ${((1 - answer) * 50 - answered * 80).toFixed(1)}px))`;
    const last = ease(part(u, END - .65, END - .2)) * (1 - gone);
    show(ending, last);
    ending.style.transform = `translateY(${((1 - last) * 60).toFixed(1)}px)`;

    chapters.forEach(({ section, text: words1, object, parts, lines }, i) => {
      let d = u - STOPS[i];
      if (jump) d = i === jump.to ? (far - 1) * GAP : Math.abs(d) < .95 ? d + far * GAP : 9;
      const visible = Math.abs(d) < .95;
      section.style.visibility = visible ? 'visible' : 'hidden';
      if (!visible) { show(words1, 0); parts.forEach(element => show(element, 0)); return; }
      const enter = ease(part(d, -.62, -.24)), exit = ease(part(d, .34, .62));
      show(words1, enter * (1 - exit));
      words1.style.transform = phone ? `translateY(${((1 - enter) * 40 - exit * 50).toFixed(1)}px)` : `translateY(calc(-50% + ${((1 - enter) * 70 - exit * 90).toFixed(1)}px))`;
      object.style.transform = `translateY(${phone ? -42 : -50}%)`;
      parts.forEach((element, j) => {
        const wait = j * .07, come = 1 - settle(part(d, -.9 + wait, -.24 + wait)), going = part(d, .32 + wait * .6, .9), go = going * going * (3 - 2 * going);
        const bob = calm ? 0 : Math.sin(now / 2700 + i + j) * 3;
        place(element, come * w * .16 * (j % 2 ? -1 : 1) + leanX * 14, come * h * .34 - go * h * .95 + bob, come * -1500 + go * 240,
          come * 26 - go * 24 - leanY * 3, mix(element.dataset.flat || phone ? 0 : -7, -46, come) + leanX * 6, Number(element.dataset.turn || 0) + come * 9 + go * 4);
        show(element, Math.min(part(1 - come, .12, .6), 1 - part(going, .7, 1)));
      });
      const marked = `${ease(part(d, -.34, -.08)) * 100}%`;
      lines.forEach(line => line.style.setProperty('--sw', marked));
      act[i]?.(d);
    });

    let [colours, light] = skyAt(u);
    if (jump) {
      const [next, nextLight] = skyAt(STOPS[jump.to]), t = ease(far);
      colours = colours.map((value, i) => mix(value, next[i], t));
      light = mix(light, nextLight, t);
    }
    stage.classList.toggle('lit', light > .5);
    const key = colours.map(value => Math.round(value * 60)).join();
    if (key !== skyKey) {
      skyKey = key;
      const bands = [0, 3, 6, 9, 12].map(i => rgb(colours.slice(i, i + 3)));
      bar.style.setProperty('--top', bands[0]);
      bands.slice(1, 4).forEach((colour, i) => space.style.setProperty(`--f${i + 1}`, colour));
      if (!sky) stage.style.background = `linear-gradient(${bands.join()})`;
    }
    const side = ease(part(at, 3.2, 3.9)) * (1 - gather);
    sky?.draw({
      width: w, height: h, colours, glow, light, time: calm ? 0 : now / 1000 % 1000,
      glowAt: [.5 + x / w, 1 - (y + (hitTop + hitHeight / 2) * scale * mix(.82, 1, open)) / h],
      sunAt: [mix(.5, phone ? .5 : .74, side), mix(.17, .26, Math.max(side, light))],
    });

    const listed = Math.min(ease(part(at, 3.2, 3.7)), 1 - ease(part(at, END - .75, END - .35)));
    show(dots, listed);
    dots.style.transform = `translate(-50%,${((1 - listed) * 30).toFixed(1)}px)`;
    const nearest = jump ? jump.to : STOPS.reduce((best, stop, i) => Math.abs(stop - u) < Math.abs(STOPS[best] - u) ? i : best, 0);
    if (nearest !== current) {
      current = nearest;
      buttons.forEach((button, i) => i === current ? button.setAttribute('aria-current', 'true') : button.removeAttribute('aria-current'));
    }
  };

  const pictures = [0, 2.7, ...STOPS, END + .3];
  const scrolled = () => {
    const u = Math.max(0, -film.getBoundingClientRect().top) / stage.clientHeight;
    return still.matches ? pictures.reduce((best, stop) => Math.abs(stop - u) < Math.abs(best - u) ? stop : best) : Math.min(u, END + .3);
  };
  let u = scrolled(), middle = u, inView = true, frame = 0, last = 0, jump = null;

  const tick = (now) => {
    frame = 0;
    if (!inView) return;
    const passed = Math.min(100, now - last), quick = 1 - Math.exp(-passed / 85), slow = 1 - Math.exp(-passed / 420);
    last = now;
    leanX += (mouseX - leanX) * slow;
    leanY += (mouseY - leanY) * slow;
    if (jump) {
      const p = jump.done = Math.min(1, jump.done + Math.min(passed, 34) / 1700);
      if (p < 1) draw(jump.from, now, jump, ease(p) * .55 + p * p * (3 - 2 * p) * .45);
      else { u = middle = STOPS[jump.to]; jump = null; draw(u, now); }
    } else {
      const target = scrolled();
      middle += (target - middle) * quick;
      u += (middle - u) * quick;
      if (Math.abs(target - u) < .0003 || still.matches) u = middle = target;
      draw(u, now);
    }
    if (!still.matches) go();
  };
  const go = () => { frame ||= requestAnimationFrame(tick); };

  buttons.forEach((button, to) => button.addEventListener('click', () => {
    if (jump) return;
    if (Math.abs(u - STOPS[to]) >= .95 && !still.matches) jump = { to, from: u, done: 0 };
    scrollTo(0, film.getBoundingClientRect().top + scrollY + STOPS[to] * stage.clientHeight);
    go();
  }, listen));
  addEventListener('pointermove', (event) => {
    if (event.pointerType !== 'mouse' || still.matches) return;
    mouseX = event.clientX / innerWidth - .5;
    mouseY = event.clientY / innerHeight - .5;
  }, listen);

  const moveThumb = () => {
    const room = document.documentElement.scrollHeight - innerHeight;
    thumb.style.transform = `translateY(${(room > 0 ? scrollY / room : 0) * (innerHeight - 84)}px)`;
  };
  addEventListener('scroll', () => { moveThumb(); go(); }, listen);
  addEventListener('resize', () => { measure(); moveThumb(); go(); }, listen);
  const watch = new IntersectionObserver(([entry]) => { inView = entry.isIntersecting; if (inView) go(); });
  watch.observe(film);
  document.fonts?.ready.then(measure);
  measure();
  moveThumb();
  go();

  return () => {
    events.abort();
    watch.disconnect();
    cancelAnimationFrame(frame);
    canvas.remove();
    sky?.free();
  };
}
