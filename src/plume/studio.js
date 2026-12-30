// This closure lives in the disposable app frame. No access to Studio or its server.
;() => {
  const rules = [],
    tokens = [],
    visited = new Set()
  const scan = (list, conditions = []) => {
    for (const rule of list) {
      if (rule.styleSheet) visit(rule.styleSheet, conditions)
      if (rule.selectorText && rule.style) {
        rules.push(rule)
        for (const name of rule.style) {
          if (!name.startsWith('--')) continue
          tokens.push({
            rule,
            name,
            value: rule.style.getPropertyValue(name),
            priority: rule.style.getPropertyPriority(name),
            conditions,
            selector: rule.selectorText,
            path: rule.parentStyleSheet?.href || '',
          })
        }
      }
      if (rule.cssRules?.length) {
        scan(rule.cssRules, rule.conditionText ? [...conditions, rule.conditionText] : conditions)
      }
    }
  }
  function visit(sheet, conditions) {
    if (!sheet || visited.has(sheet) || sheet.disabled) return
    visited.add(sheet)
    try {
      scan(sheet.cssRules, conditions)
    } catch (error) {
      if (error.name !== 'SecurityError') throw error
    }
  }
  for (const sheet of [...document.styleSheets, ...document.adoptedStyleSheets]) visit(sheet, [])
  const active = new Map()
  for (const { rule } of tokens) {
    if (active.has(rule)) continue
    let visible = false
    try {
      visible = !!document.querySelector(rule.selectorText)
    } catch {}
    for (let parent = rule.parentRule; parent; parent = parent.parentRule) {
      if (parent instanceof CSSMediaRule && !matchMedia(parent.conditionText).matches) visible = false
      if (parent instanceof CSSSupportsRule && !CSS.supports(parent.conditionText)) visible = false
    }
    active.set(rule, visible)
  }
  function preferred(element) {
    const css = getComputedStyle(element)
    // Ask the browser to resolve duplicate token names in the same cascade.
    // Companion properties mirror the real rule priorities without changing the design.
    const prefix = '--plume-' + crypto.randomUUID()
    const linked = []
    const mirrors = []
    try {
      for (const [index, { rule, name, priority }] of tokens.entries()) {
        const key = prefix + name
        rule.style.setProperty(key, String(index), priority)
        mirrors.push([rule.style, key])
      }
      for (const name of new Set(tokens.map(t => t.name))) {
        const winner = css.getPropertyValue(prefix + name).trim()
        if (!winner) continue
        linked.push(Number(winner))
      }
    } finally {
      for (const [style, key] of mirrors) style.removeProperty(key)
    }
    return linked
  }
  // Let Chromium cascade temporary labels alongside each declaration. The depth
  // travels with the label, so inherited aliases resolve at their definition.
  function trace(element) {
    const prefix = '--plume-' + crypto.randomUUID()
    const depth = prefix + '-depth'
    const nodes = [], rows = [], cleanup = []
    const inherited = /^(font|color|line-height|letter-spacing|text-align|text-transform|word-spacing)/
    const visible = /^(background|border|padding|margin|gap|row-gap|column-gap|box-shadow|outline|transition|fill|stroke)/
    function mark(style, key, value, priority = '') {
      style.setProperty(key, value, priority)
      cleanup.push(() => style.removeProperty(key))
    }
    function record(style, rule, index) {
      const keys = new Set(style)
      // Pending substitutions in shorthands can leave CSSOM longhands empty.
      for (const match of style.cssText.matchAll(/(?:^|;)\s*([\w-]+)\s*:/g)) keys.add(match[1])
      for (const key of keys) {
        if (key.startsWith('--') || (index && !inherited.test(key))) continue
        const value = style.getPropertyValue(key)
        if (!value || !(inherited.test(key) || visible.test(key) || value.includes('var('))) continue
        const priority = style.getPropertyPriority(key)
        const id = rows.length
        rows.push({ key, value, priority, selector: rule?.selectorText || 'inline',
          path: rule?.parentStyleSheet?.href || '', linked: [] })
        mark(style, prefix + '-' + key, id + ' var(' + depth + ')', priority)
      }
    }
    try {
      for (let el = element; el; el = el.parentElement) {
        const index = nodes.push(el) - 1
        const inline = el.getAttribute('style')
        cleanup.push(() => inline === null ? el.removeAttribute('style') : el.setAttribute('style', inline))
        record(el.style, null, index)
        mark(el.style, depth, String(index))
        for (const key of Array.from(el.style)) {
          if (key.startsWith('--') && !key.startsWith(prefix))
            mark(el.style, prefix + key, 'inline', el.style.getPropertyPriority(key))
        }
      }
      for (const rule of rules) {
        // A rule matching multiple ancestors only needs one label.
        let index
        try { index = nodes.findIndex(el => el.matches(rule.selectorText)) } catch { continue }
        if (index < 0) continue
        record(rule.style, rule, index)
      }
      for (const [id, { rule, name, priority }] of tokens.entries())
        mark(rule.style, prefix + name, id + ' var(' + depth + ')', priority)
      const styles = nodes.map(el => getComputedStyle(el))
      function winner(index, key) {
        return styles[index].getPropertyValue(prefix + key).trim().split(/\s+/)
      }
      function follow(index, value, seen) {
        for (const [, name] of value.matchAll(/var\(\s*(--[\w-]+)/g)) {
          const [id, owner] = winner(index, name)
          if (!owner || seen.has(+id)) continue
          seen.add(+id)
          follow(+owner, tokens[id].rule.style.getPropertyValue(name), seen)
        }
      }
      const matches = []
      for (const [i, row] of rows.entries()) {
        const [id, owner] = winner(0, '-' + row.key)
        if (id !== String(i) || !owner || (+owner && !inherited.test(row.key))) continue
        const seen = new Set()
        follow(+owner, row.value, seen)
        row.linked = [...seen]
        row.inherited = +owner > 0
        matches.push(row)
      }
      // Present text and surface controls ahead of global animation defaults.
      const rank = row => /^(animation|transition|scroll-)/.test(row.key) ? 1 : 0
      return matches.sort((a, b) => rank(a) - rank(b))
    } finally {
      for (const undo of cleanup.reverse()) undo()
    }
  }
  const applied = new Set()
  let selected
  return {
    catalog: tokens.map(({ rule, ...data }) => ({ ...data, active: active.get(rule) })),
    preferred(scope) {
      const node = document.querySelector(scope)
      return node ? preferred(node) : []
    },
    edit(changes) {
      for (const index of new Set([...applied, ...Object.keys(changes)])) {
        const { rule, name, value, priority } = tokens[index]
        if (index in changes) applied.add(index)
        else applied.delete(index)
        rule.style.setProperty(name, changes[index] ?? value, priority)
      }
    },
    inspect(point) {
      if (point) selected = document.elementFromPoint(...point)
      const element = selected
      if (!element?.isConnected) return null
      const rect = element.getBoundingClientRect()
      const css = getComputedStyle(element)
      const props = [
        'color',
        'background-color',
        'font-family',
        'font-size',
        'font-weight',
        'line-height',
        'padding',
        'gap',
        'border-radius',
        'transition-duration',
      ]
      const matches = trace(element)
      const linked = [...new Set(matches.flatMap(row => row.linked))]
      return {
        label:
          element.localName +
          (element.id
            ? '#' + element.id
            : Array.from(element.classList)
                .slice(0, 2)
                .map((c) => '.' + c)
                .join('')),
        rect: [rect.x, rect.y, rect.width, rect.height],
        values: props.map((p) => [p, css.getPropertyValue(p)]),
        linked,
        matches: matches.slice(0, 80),
      }
    },
  }
}
