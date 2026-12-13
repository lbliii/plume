// Two local readers. A BroadcastChannel also links tabs on the same HTTP origin.
const log = document.querySelector('#terminal');
if (log) {
  const key = 'plume.gallery.' + location.pathname;
  const live = location.protocol.startsWith('http') && window.BroadcastChannel ? new BroadcastChannel(key) : null;
  const demo = document.createElement('section');
  demo.innerHTML = `<style>
    body {font:16px/1.5 system-ui;color:#172f31;background:#edf5f1;margin:5vw}
    section, #terminal {padding:1.4rem;background:white;border-radius:16px}
    #terminal:empty {display:none} .line {overflow-wrap:anywhere}
    button, input {padding:.7rem;font:inherit;border:1px solid #157a5f;border-radius:8px;max-width:100%;box-sizing:border-box}
    button {color:white;background:#13624f} form {display:flex;gap:8px;flex-wrap:wrap}
    a {color:#126954} [role=log] {max-height:26vh;overflow:auto}
    </style><h2>Build room</h2><p></p>
    <form><input required maxlength="140" aria-label="Update" placeholder="Write an update"><button>Publish</button></form>
    <h3>Reader B</h3><div role="log"></div><input aria-label="Private draft" placeholder="Private draft"></input>`;
  log.before(demo);
  demo.querySelector('p').textContent = live ? 'Open the same run in another tab to follow along. No server storage.' :
    'Two readers in this tab. Publish an update while keeping a private draft.';
  log.before(Object.assign(document.createElement('h3'), {textContent:'Reader A'}));
  function update(text) {
    if (typeof text !== 'string') return;
    for (const panel of [log, demo.querySelector('[role=log]')]) {
      const row = document.createElement('div');
      row.className = 'line';
      row.textContent = text;
      panel.append(row);
      if (panel.children.length > 200) panel.firstElementChild.remove();
      panel.scrollTop = panel.scrollHeight;
    }
  }
  if (live) live.onmessage = event => update(event.data);
  demo.querySelector('form').onsubmit = event => {
    event.preventDefault();
    const input = demo.querySelector('input');
    if (!input.value.trim()) return;
    update(input.value);
    live?.postMessage(input.value);
    input.value = '';
  };
}
