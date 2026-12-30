// Evaluated only in the disposable Playwright page (or its selected fixture frame).
async ({profile, roles, scope, phase}) => {
  const root = document.documentElement;
  const cs = el => getComputedStyle(el);
  const visible = el => {
    const rect = el.getBoundingClientRect();
    return rect.width > 1 && rect.height > 1 && rect.right > 0 && rect.left < innerWidth &&
      rect.bottom > 0 && el.checkVisibility({opacityProperty:true, visibilityProperty:true});
  };
  const label = el => [el.localName, el.id ? '#' + el.id :
    [...el.classList].slice(0,2).map(c => '.' + c).join('')].join('');
  // Important transitions inside CSS layers can outrank the temporary rule.
  function settle(node) {
    for (const animation of node.getAnimations()) {
      if (animation instanceof CSSTransition) animation.finish();
    }
  }
  const issues = [];
  const flag = (kind, el, detail) => {
    const element = label(el);
    if (!issues.some(i => i.kind === kind && i.element === element && i.detail === detail))
      issues.push({kind, element, detail});
  };
  const controls = 'a[href],button,input,select,textarea,summary,[tabindex],[contenteditable=true]';
  if (phase === 'apply') {
    // Compare computed end states without timing dependent transition frames.
    const instant = new CSSStyleSheet();
    instant.replaceSync('*,*::before,*::after { transition-duration: 0s !important; transition-delay: 0s !important }');
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, instant];
    const large = profile === 'roomy';
    const dark = matchMedia('(prefers-color-scheme: dark)').matches;
    const targets = [...document.querySelectorAll(scope || 'html')];
    if (!targets.length) throw Error('Missing theme scope ' + scope);
    const applied = new Set();
    const values = {
      font: large ? 'Georgia, serif' : 'ui-monospace, monospace',
      accent: large ? (dark ? '#ffd485' : '#713700') : (dark ? '#8beaff' : '#004872'),
      corners: large ? '1.25rem' : '0px',
    };
    // Resolve inherited values before assigning any, so nested scopes never multiply twice.
    const edits = [];
    for (const el of new Set([root, ...targets])) {
      for (const [role, names] of Object.entries(roles)) {
        for (const name of names) {
          const current = cs(el).getPropertyValue(name).trim();
          if (!current) continue;
          const value = role === 'spacing' ? 'calc((' + current + ') * ' + (large ? 1.45 : .65) + ')' : values[role];
          if (role === 'spacing' && !CSS.supports('padding', value))
            throw Error('Expected a spacing length for ' + name);
          edits.push({el, name, value, role});
        }
      }
    }
    const changed = [];
    if (profile !== 'current') {
      // Measure one axis at a time, before changing rem sizing. A custom property
      // being set on :root does not prove any component actually responds to it.
      const nodes = [...document.querySelectorAll('body,body *')].filter(visible);
      const properties = {
        font: ['fontFamily'],
        accent: ['color','backgroundColor','borderTopColor','fill','textDecorationColor','backgroundImage'],
        spacing: ['rowGap','columnGap','padding','margin'],
        corners: ['borderRadius']
      };
      for (const role of Object.keys(roles)) {
        const read = el => {
          const s = cs(el);
          return properties[role].map(k => s[k]).join('|');
        };
        const before = nodes.map(read);
        for (const edit of edits) {
          if (edit.role === role) edit.el.style.setProperty(edit.name, edit.value, 'important');
        }
        settle(document);
        if (nodes.some((el, i) => read(el) !== before[i])) changed.push(role);
      }
      root.style.setProperty('font-size', parseFloat(cs(root).fontSize) * (large ? 1.2 : .95) + 'px', 'important');
    }
    for (const {el, name} of edits) if (cs(el).getPropertyValue(name).trim()) applied.add(name);
    return {applied: [...applied], changed};
  }

  if (phase === 'focus') {
    const paint = el => {
      const s = cs(el);
      return [s.color,s.backgroundColor,s.borderColor,s.boxShadow,s.textDecoration,s.filter,
              s.outlineStyle,s.outlineWidth,s.outlineColor].join('|');
    };
    let checked = 0;
    const items = [...document.querySelectorAll(controls)]
      .filter(el => visible(el) && el.tabIndex >= 0 && !el.matches(':disabled') && !el.closest('[inert]'));
    // Never activate a control. Include rings drawn on a wrapper or pseudo-element.
    const snapshot = el => [paint(el), paint(el.parentElement), ...['::before','::after'].map(p => {
      const s = getComputedStyle(el,p);
      return [s.content,s.opacity,s.outline,s.borderColor,s.boxShadow,s.backgroundColor].join('|');
    })].join('|');
    document.activeElement?.blur();
    for (const el of items) {
      settle(el);
      settle(el.parentElement);
      const before = snapshot(el);
      el.focus({preventScroll:true});
      if (document.activeElement !== el) continue;
      checked++;
      settle(el);
      settle(el.parentElement);
      if (before === snapshot(el)) flag('focus', el, 'No visible keyboard focus change');
      el.blur();
    }
    return {checked, issues};
  }

  // Resolve modern CSS colors (including color-mix) to sRGB. Do not guess the
  // contrast of text on artwork, filters or unresolved translucent backdrops.
  const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently:true});
  const cache = new Map();
  function rgba(value) {
    if (!cache.has(value)) {
      ctx.clearRect(0,0,1,1);
      ctx.fillStyle = value;
      ctx.fillRect(0,0,1,1);
      cache.set(value, [...ctx.getImageData(0,0,1,1).data].map(x => x / 255));
    }
    return cache.get(value);
  }
  function luminance(rgb) {
    const [r,g,b] = rgb.map(v => v <= .04045 ? v / 12.92 : ((v+.055)/1.055)**2.4);
    return .2126*r + .7152*g + .0722*b;
  }
  function contrast(el) {
    const bg = [0,0,0];
    let left = 1;
    for (let node = el; node; node = node.parentElement) {
      const s = cs(node);
      if (s.opacity !== '1' || s.filter !== 'none' || s.mixBlendMode !== 'normal') return null;
      if (!left) continue;
      if (s.backgroundImage !== 'none' || s.backdropFilter !== 'none') return null;
      const c = rgba(s.backgroundColor);
      for (let i=0;i<3;i++) bg[i] += c[i]*c[3]*left;
      left *= 1-c[3];
    }
    if (left) {
      if (window !== window.top || cs(root).colorScheme !== 'normal') return null;
      for (let i=0;i<3;i++) bg[i] += left;
    }
    const fg = rgba(cs(el).color);
    const a = luminance(bg) + .05;
    const b = luminance(bg.map((v,i) => fg[i]*fg[3]+v*(1-fg[3]))) + .05;
    return Math.max(a,b) / Math.min(a,b);
  }
  // A heading can fit its box while the last letter drops to a line of its
  // own. Measure the painted fragments of words, including inline emphasis.
  function checkHeading(el) {
    if (el.closest('[aria-hidden=true]') || cs(el).writingMode !== 'horizontal-tb') return;
    const runs = [];
    let text = '';
    function collect(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        runs.push({node, start:text.length});
        text += node.data;
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      const style = cs(node);
      if (node.matches('br,wbr,[aria-hidden=true]') || style.hyphens === 'auto' ||
          style.display === 'none' || style.visibility !== 'visible' || style.clipPath !== 'none') {
        text += ' ';
        return;
      }
      const boundary = style.display !== 'inline' && style.display !== 'contents';
      if (boundary) text += ' ';
      node.childNodes.forEach(collect);
      if (boundary) text += ' ';
    }
    collect(el);
    const range = document.createRange();
    // Restrict this heuristic to alphabetic scripts with space-delimited words.
    // Soft hyphens, explicit breaks and punctuation terminate a run.
    for (const match of text.matchAll(/[\p{Script=Latin}\p{Script=Greek}\p{Script=Cyrillic}\p{Mark}]{2,}/gu)) {
      const word = match[0], end = match.index + word.length;
      if (text[match.index - 1] === '\u00ad' || text[end] === '\u00ad') continue;
      let first;
      for (const {node, start} of runs) {
        if (start >= end) break;
        if (start + node.length <= match.index) continue;
        range.setStart(node, Math.max(0, match.index - start));
        range.setEnd(node, Math.min(node.length, end - start));
        for (const r of range.getClientRects()) {
          if (!r.width || !r.height) continue;
          first ??= r;
          if (Math.abs(r.top - first.top) > .65 * Math.max(first.height, r.height)) {
            flag('typography', el, 'Heading breaks inside “' + word.slice(0,60) + '”');
            return;
          }
        }
      }
    }
  }

  // Only consider edge-to-edge boxes. With an inset, border or separate
  // content the outer surface may be a deliberate frame.
  function solid(el) {
    const s = cs(el);
    if (s.backgroundImage !== 'none' || s.opacity !== '1' || s.filter !== 'none' ||
        s.mixBlendMode !== 'normal' || s.backdropFilter !== 'none') return null;
    return rgba(s.backgroundColor);
  }
  function cornerInset(value, box) {
    // Distance to a circular corner along the 45 degree diagonal. Ignore
    // elliptical and unresolved radii rather than assuming a circle.
    if (!/^[\d.]+px$/.test(value)) return NaN;
    return Math.min(parseFloat(value), box.width / 2, box.height / 2) * (1 - Math.SQRT1_2);
  }
  function checkSurface(el, s) {
    const parent = el.parentElement;
    if (parent === document.body || parent.childElementCount !== 1 ||
        s.borderRadius === '0px' || el.closest('[aria-hidden=true]')) return;
    const outer = cs(parent);
    if (outer.borderWidth !== '0px' || outer.padding !== '0px' ||
        [...parent.childNodes].some(n => n.nodeType === 3 && n.data.trim())) return;
    const box = el.getBoundingClientRect(), wrapper = parent.getBoundingClientRect();
    if (['left','top','bottom','right'].some(k => Math.abs(box[k] - wrapper[k]) > 1)) return;
    const inner = solid(el), rim = solid(parent);
    if (inner?.[3] !== 1 || rim?.[3] !== 1) return;
    let behind;
    for (let node = parent.parentElement; node; node = node.parentElement) {
      behind = solid(node);
      if (!behind || behind[3]) break;
    }
    if (behind?.[3] === 0 && window === window.top && cs(root).colorScheme === 'normal')
      behind = [1,1,1,1];
    if (behind?.[3] !== 1) return;
    // Require a visible color step on both sides of the stray corner.
    const distinct = color => Math.max(...color.map((c,i) => Math.abs(c - rim[i]))) > .15;
    if (!distinct(inner) || !distinct(behind)) return;
    for (const corner of ['TopLeft', 'TopRight', 'BottomRight', 'BottomLeft']) {
      const key = 'border' + corner + 'Radius';
      // Exclude subpixel rounding and antialiasing at the edge.
      if (cornerInset(s[key], box) - cornerInset(outer[key], wrapper) >= 2) {
        flag('surface', el, label(parent) + ' shows through rounded corners (' +
          outer[key] + ' outside, ' + s[key] + ' inside)');
        return;
      }
    }
  }

  let measured = 0, uncertain = 0;
  const headings = [], paragraphs = [];
  for (const el of document.body.querySelectorAll('*')) {
    if (!visible(el)) continue;
    const s = cs(el);
    if (el.matches('h1,h2,h3,h4,h5,h6,[role=heading]')) {
      headings.push(el);
      checkHeading(el);
    }
    checkSurface(el, s);
    if (el.matches('p') && el.textContent.trim().length >= 30) paragraphs.push(el);
    // A clipped body can hide the overflow from document.scrollWidth.
    if (el.matches(controls + ',h1,h2,h3,label,[role=heading]')) {
      const bounds = el.getBoundingClientRect();
      if (bounds.left < -1 || bounds.right > innerWidth+1) {
        let parent = el.parentElement;
        while (parent && !['auto','scroll'].includes(cs(parent).overflowX)) parent = parent.parentElement;
        if (!parent) flag('clipping', el, 'Partly outside the viewport');
      }
    }
    if (el.matches('h1,h2,h3,label,button,summary,[role=heading]') &&
        ((el.scrollWidth > el.clientWidth+1 && ['hidden','clip'].includes(s.overflowX)) ||
         (el.scrollHeight > el.clientHeight+1 && ['hidden','clip'].includes(s.overflowY))))
      flag('clipping', el, 'Text exceeds its box');
    if (el.closest('[aria-hidden=true],:disabled,[aria-disabled=true]') ||
        ![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const ratio = contrast(el);
    if (ratio === null) { uncertain++; continue; }
    measured++;
    const size = parseFloat(s.fontSize);
    const min = size >= 24 || (size >= 18.6667 && +s.fontWeight >= 700) ? 3 : 4.5;
    if (ratio < min) flag('contrast', el, ratio.toFixed(2) + ':1 below ' + min + ':1');
  }
  const titles = headings.filter(el => el.matches('h1,[role=heading][aria-level="1"]'));
  for (const title of titles) {
    const container = title.closest('main,article') || document.body;
    const body = paragraphs.find(el => container.contains(el));
    if (!body) continue;
    const a = cs(title), b = cs(body);
    if (parseFloat(a.fontSize) < parseFloat(b.fontSize) ||
        (a.fontSize === b.fontSize && +a.fontWeight <= +b.fontWeight))
      flag('hierarchy', title, 'Primary heading lacks emphasis over body text');
  }
  return {issues, measured, uncertain, headings: titles.length, overflow: Math.max(0,root.scrollWidth-innerWidth)};
}
