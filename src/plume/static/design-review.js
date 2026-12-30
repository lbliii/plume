() => {
    const results = [];
    const visible = el => {
        if (!el.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
        const box = el.getBoundingClientRect();
        return box.width > 1 && box.height > 1;
    };
    function path(el) {
        const parts = [];
        while (el && el !== document.body) {
            if (el.id) {
                parts.unshift('#' + CSS.escape(el.id));
                break;
            }
            const index = Array.prototype.indexOf.call(el.parentNode.children, el) + 1;
            parts.unshift(el.localName + ':nth-child(' + index + ')');
            el = el.parentElement;
        }
        return parts.join(' > ');
    }
    function report(code, reason, el, peer, properties) {
        const evidence = node => {
            const style = getComputedStyle(node);
            const values = Object.fromEntries(properties.map(p => [p, style[p]]));
            return {selector: path(node), values};
        };
        results.push({code, reason, width: innerWidth, ...evidence(el), related: evidence(peer)});
    }

    // Maintain a heading stack per content region, excluding hidden and visually clipped labels.
    const outlines = new Map();
    for (const el of document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading][aria-level]')) {
        if (!visible(el)) continue;
        const rank = Number(el.getAttribute('aria-level') || el.localName.slice(1));
        if (!(rank > 0)) continue;
        const region = el.closest('main,nav,aside,article,dialog,[role=dialog],[role=main]');
        if (!outlines.has(region)) outlines.set(region, []);
        const stack = outlines.get(region);
        while (stack.length && stack.at(-1).rank >= rank) stack.pop();
        const parent = stack.at(-1);
        const style = getComputedStyle(el);
        const size = parseFloat(style.fontSize);
        const weight = parseFloat(style.fontWeight);
        if (parent && (size > parent.size || (size === parent.size && weight > parent.weight))) {
            report('inverted-hierarchy', 'Subheading is larger or heavier at the same size',
                   el, parent.el, ['fontSize', 'fontWeight', 'color']);
        }
        stack.push({rank, el, size, weight});
    }

    const spacing = ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'rowGap', 'columnGap'];
    const appearance = ['color', 'backgroundColor', 'backgroundImage', 'border', 'borderRadius',
                        'boxShadow', 'opacity', 'fontSize', 'fontWeight', 'textDecoration', 'filter'];
    for (const parent of document.querySelectorAll('body,body *')) {
        if (parent.childElementCount < 2) continue;
        const groups = new Map();
        const variants = new Map();
        const controls = new Map();
        for (const el of parent.children) {
            if ((!el.classList.length && !el.hasAttribute('data-variant')) || !visible(el)) continue;
            const style = getComputedStyle(el);
            const classes = [...el.classList].sort();
            // Recognize standalone BEM modifiers and an explicit base + modifier pair.
            const modifier = classes.find(c => c.includes('--') ||
                classes.some(base => c.startsWith(base + '-')));
            const base = modifier && (classes.find(c => modifier.startsWith(c + '-')) ||
                                      modifier.split('--')[0]);
            const variant = el.dataset.variant || modifier;
            const disabled = el.matches(':disabled,[aria-disabled=true]');
            const state = [disabled, el.matches(':checked,[aria-selected=true],[aria-pressed=true],[aria-current]:not([aria-current=false])')];
            const key = JSON.stringify([el.localName, classes, variant, el.getAttribute('type'), state]);
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push({el, signature: spacing.map(p => style[p]).join(' ')});
            if (el.matches('button,input,select,textarea,[role=button]')) {
                const control = JSON.stringify([el.localName, classes, variant, el.type, state[1],
                                                appearance.map(p => style[p])]);
                const pair = controls.get(control) || {};
                if (!pair[disabled]) pair[disabled] = el;
                controls.set(control, pair);
            }
            const family = classes.filter(c => c !== modifier);
            if (base && !family.includes(base)) family.push(base);
            family.sort();
            const signature = JSON.stringify([el.localName, family, state,
                                              appearance.concat(spacing).map(p => style[p])]);
            const peer = variants.get(signature);
            if (peer && variant !== peer.variant) {
                report('competing-variant', (variant || 'default') + ' and ' +
                       (peer.variant || 'default') + ' share the same measured treatment',
                       el, peer.el, appearance);
            } else variants.set(signature, {el, variant});
        }
        for (const pair of controls.values()) {
            if (pair.true && pair.false) {
                report('missing-state', 'Disabled and enabled peers share the same measured treatment',
                       pair.true, pair.false, appearance);
            }
        }
        for (const peers of groups.values()) {
            if (peers.length < 3) continue;
            const counts = new Map();
            for (const {signature} of peers) counts.set(signature, (counts.get(signature) || 0) + 1);
            const common = peers.find(p => counts.get(p.signature) > peers.length / 2);
            if (!common) continue;
            for (const p of peers) {
                if (p.signature !== common.signature) {
                    report('inconsistent-spacing', 'Spacing differs from the majority of matching siblings',
                           p.el, common.el, spacing);
                }
            }
        }
    }
    return results;
}
