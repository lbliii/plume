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
  function resolve(element, names, vars) {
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
      for (const name of names) {
        const winner = css.getPropertyValue(prefix + name).trim()
        if (!winner) continue
        linked.push(Number(winner))
        const token = tokens[winner]
        for (const ref of vars(token.rule.style.getPropertyValue(name))) names.add(ref)
      }
    } finally {
      for (const [style, key] of mirrors) style.removeProperty(key)
    }
    return linked
  }
  const applied = new Set()
  let selected
  return {
    catalog: tokens.map(({ rule, ...data }) => ({ ...data, active: active.get(rule) })),
    preferred(scope) {
      const node = document.querySelector(scope)
      return node ? resolve(node, new Set(tokens.map((t) => t.name)), () => []) : []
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
      const matches = [],
        names = new Set()
      const vars = (text) => Array.from(text.matchAll(/var\(\s*(--[\w-]+)/g), (m) => m[1])
      function record(style, selector, inherited) {
        // CSSOM expands shorthands to empty longhands when their values contain var().
        const keys = new Set(style)
        for (const match of style.cssText.matchAll(/(?:^|;)\s*([\w-]+)\s*:/g)) keys.add(match[1])
        for (const key of keys) {
          if (key.startsWith('--')) continue
          if (inherited && !/^(font|color|line-height|letter-spacing|text-align)/.test(key)) continue
          const value = style.getPropertyValue(key)
          const refs = vars(value)
          refs.forEach((k) => names.add(k))
          if (refs.length || (!inherited && props.includes(key)))
            matches.push({ key, value, selector, inherited })
        }
      }
      for (let node = element; node; node = node.parentElement) {
        record(node.style, 'inline', node !== element)
        for (const rule of rules) {
          let active = true
          for (let parent = rule.parentRule; parent; parent = parent.parentRule) {
            if (parent instanceof CSSMediaRule && !matchMedia(parent.conditionText).matches)
              active = false
            if (parent instanceof CSSSupportsRule && !CSS.supports(parent.conditionText)) active = false
          }
          if (!active) continue
          try {
            if (node.matches(rule.selectorText)) record(rule.style, rule.selectorText, node !== element)
          } catch {
            /* Pseudo-elements and nested selectors can be unmatchable. */
          }
        }
      }
      const linked = resolve(element, names, vars)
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
