// Plume browser check. Evaluate once per increasing desktop width on the same page.
async (peaks) => {
  await document.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const issues = [];
  const visible = el => el.checkVisibility({visibilityProperty: true, opacityProperty: true}) &&
    !el.closest('[hidden], [aria-hidden="true"], svg, script, style') &&
    !el.closest('.sr-only, .sr, .visually-hidden');
  const name = el => el.id ? '#' + el.id : el.localName + [...el.classList].map(c => '.' + c).join('');
  const overflow = document.documentElement.scrollWidth - innerWidth;
  if (overflow > 1) issues.push('document overflows by ' + overflow + 'px');

  // Border boxes can grow while viewport-relative padding consumes the whole column.
  function column(el, key) {
    const style = getComputedStyle(el);
    const width = Math.round(el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight));
    const peak = peaks[key];
    if (!peak || width > peak.width) peaks[key] = {width, viewport: innerWidth};
    else if (peak.width - width > Math.max(16, peak.width * 0.1))
      issues.push(name(el) + ' narrowed from ' + peak.width + 'px at ' + peak.viewport + 'px to ' + width + 'px');
  }

  function headline(el) {
    const rows = [];
    let left = 0, right = innerWidth;
    for (let box = el; box; box = box.parentElement) {
      if (['hidden', 'clip'].includes(getComputedStyle(box).overflowX)) {
        const rect = box.getBoundingClientRect();
        left = Math.max(left, rect.left);
        right = Math.min(right, rect.right);
      }
    }
    let clipped = false;
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    for (let node; (node = walker.nextNode());) {
      const parent = node.parentElement;
      if (!visible(parent)) continue;
      const box = parent.getBoundingClientRect();
      if (box.width <= 1 && box.height <= 1) continue;
      // Inline emphasis can change the font metrics within a single line.
      for (const {index, 0: char} of node.data.matchAll(/./gu)) {
        range.setStart(node, index);
        range.setEnd(node, index + char.length);
        const rect = range.getBoundingClientRect();
        if (!rect.width || !rect.height) continue;
        if (rect.left < left - 1 || rect.right > right + 1) clipped = true;
        const y = rect.top + rect.height / 2;
        let row = rows.at(-1);
        if (!row || Math.abs(row.y - y) > 0.4 * Math.max(row.height, rect.height)) {
          row = {y, height: rect.height, text: ''};
          rows.push(row);
        }
        row.text += char;
      }
      // A break within a word is different from ordinary wrapping at a space,
      // hyphen or explicit <br>. Don't treat CJK line breaking as a split.
      for (const match of node.data.matchAll(/[\p{Script=Latin}\p{Script=Greek}\p{Script=Cyrillic}\p{N}][\p{Script=Latin}\p{Script=Greek}\p{Script=Cyrillic}\p{M}\p{N}]*/gu)) {
        range.setStart(node, match.index);
        range.setEnd(node, match.index + match[0].length);
        const rects = [...range.getClientRects()].filter(r => r.width && r.height);
        if (rects.some(r => Math.abs(r.top - rects[0].top) > 1)) {
          issues.push(name(el) + ' splits word "' + match[0] + '"');
          break;
        }
      }
    }
    if (clipped) issues.push(name(el) + ' text is clipped horizontally');
    const lines = rows.map(row => row.text.trim()).filter(Boolean);
    if (!lines.length) return;
    for (const text of lines)
      if (/^\p{P}+$/u.test(text)) issues.push(name(el) + ' stranded punctuation "' + text + '"');
    return lines;
  }

  for (const [i, el] of document.querySelectorAll('h1').entries()) {
    if (!visible(el) || el.getBoundingClientRect().height <= 1) continue;
    const lines = headline(el);
    if (!lines) continue;
    const key = i + ':' + name(el);
    column(el, key);
    const previous = peaks[key + ':lines'];
    if (!previous || lines.length < previous.count)
      peaks[key + ':lines'] = {count: lines.length, viewport: innerWidth};
    else if (lines.length > previous.count)
      issues.push(name(el) + ' grew from ' + previous.count + ' lines at ' + previous.viewport +
        'px to ' + lines.length + ': ' + lines.join(' / '));

    // Check adjacent demo text even if the headline itself still fits.
    for (let item = el; item.parentElement; item = item.parentElement) {
      const group = item.parentElement;
      if (!['grid', 'flex'].includes(getComputedStyle(group).display)) continue;
      const box = item.getBoundingClientRect();
      for (const [j, peer] of [...group.children].entries()) {
        if (item === peer || !(peer instanceof HTMLElement) || !visible(peer) ||
            !peer.innerText.trim() || ['fixed', 'absolute'].includes(getComputedStyle(peer).position)) continue;
        const other = peer.getBoundingClientRect();
        if (other.bottom <= box.top || other.top >= box.bottom) continue;
        column(peer, key + ':' + name(group) + ':' + j);
      }
      break;
    }
  }
  return {peaks, issues};
}
/*
MIT License

Copyright (c) 2026 Plume Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/
