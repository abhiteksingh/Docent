export function startCursorDot(dot) {
  if (!matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)').matches) return () => {};
  const copies = [...dot.children].reverse();
  const events = new AbortController(), listen = { signal: events.signal, passive: true };
  let past = [], x, y, atX, atY, speedX = 0, speedY = 0, last = 0, frame = 0, fresh = true;

  const before = (time) => {
    let i = past.length - 1;
    while (i > 0 && past[i - 1][0] >= time) i--;
    const [t2, x2, y2] = past[i], [t1, x1, y1] = past[Math.max(0, i - 1)];
    const part = t2 > t1 ? Math.max(0, Math.min(1, (time - t1) / (t2 - t1))) : 1;
    return [x1 + (x2 - x1) * part, y1 + (y2 - y1) * part];
  };

  const swing = Math.sqrt(110);
  const step = (now) => {
    const time = Math.max(0, Math.min(now - last, 50)) / 1000, fade = Math.exp(-10 * time);
    const cos = Math.cos(swing * time), sin = Math.sin(swing * time) / swing, offX = atX - x, offY = atY - y;
    last = now;
    atX = x + fade * (offX * cos + (speedX + 10 * offX) * sin);
    atY = y + fade * (offY * cos + (speedY + 10 * offY) * sin);
    speedX = fade * (speedX * cos - (10 * speedX + 210 * offX) * sin);
    speedY = fade * (speedY * cos - (10 * speedY + 210 * offY) * sin);
    past.push([now, atX, atY]);
    while (past.length > 2 && past[1][0] < now - 200) past.shift();
    copies.forEach((copy, i) => {
      const [left, top] = before(now - i * 20);
      copy.style.transform = `translate3d(${left}px,${top}px,0) scale(${1 - i * .075})`;
    });
    const moving = Math.abs(x - atX) + Math.abs(y - atY) > .05 || Math.abs(speedX) + Math.abs(speedY) > 1 || Math.hypot(past[0][1] - atX, past[0][2] - atY) > .1;
    frame = moving ? requestAnimationFrame(step) : 0;
  };

  addEventListener('pointermove', (event) => {
    if (event.pointerType !== 'mouse') return;
    const over = selector => Boolean(event.target.closest?.(selector)), clickable = over('a, button, .popup');
    x = event.clientX + (clickable ? 0 : 16);
    y = event.clientY + (clickable ? 0 : 22);
    if (fresh) { atX = x; atY = y; speedX = speedY = 0; past = []; fresh = false; }
    dot.classList.toggle('on', !clickable);
    dot.classList.toggle('page', over('.pg, .hp, .cd'));
    if (!frame) { last = performance.now(); frame = requestAnimationFrame(step); }
  }, listen);
  document.documentElement.addEventListener('pointerleave', () => { dot.classList.remove('on'); fresh = true; }, listen);
  return () => { events.abort(); cancelAnimationFrame(frame); };
}
