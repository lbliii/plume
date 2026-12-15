// Local adapter. No file bytes or messages are transmitted.
const visibleThread = () => document.querySelector('#th-' + document.querySelector('.st:checked').value);
const message = document.querySelector('#message');
const file = document.querySelector('[type=file]');
const search = document.querySelector('#find');
search.oninput = () => {
  for (const row of document.querySelectorAll('.cv'))
    row.style.display = row.textContent.toLowerCase().includes(search.value.toLowerCase()) ? '' : 'none';
};
document.querySelector('#composer').onsubmit = event => {
  event.preventDefault();
  if (!message.value.trim() && !file.files.length) return;
  const bubble = document.createElement('div');
  bubble.className = 'bub me';
  bubble.textContent = [message.value, file.files[0]?.name].filter(Boolean).join(' · ');
  visibleThread().querySelector('.msgs').append(bubble);
  bubble.scrollIntoView({block:'center'});
  message.value = file.value = '';
  message.placeholder = 'Message';
};
file.onchange = () => message.placeholder = file.files[0]?.name || 'Message';
document.querySelector('[aria-label="Emoji"]').onclick = () => { message.value += '✨'; message.focus(); };
document.querySelector('[aria-label="New message"]').onclick = () => {
  search.focus();
  search.placeholder = 'Choose a recipient';
};
for (const thread of document.querySelectorAll('.th')) {
  const bar = thread.querySelector('header');
  const dialog = document.createElement('dialog');
  dialog.innerHTML = '<p></p><form method="dialog"><button>Close</button></form>';
  thread.append(dialog);
  bar.querySelector('[aria-label=Details]').onclick = () => {
    dialog.querySelector('p').textContent = bar.innerText + ' · Demo only. Messages disappear on reload.';
    dialog.showModal();
  };
  const input = document.createElement('input');
  input.type = 'search';
  input.placeholder = 'Filter conversation';
  input.hidden = true;
  input.oninput = () => {
    for (const row of thread.querySelectorAll('.bub'))
      row.style.display = row.textContent.toLowerCase().includes(input.value.toLowerCase()) ? '' : 'none';
  };
  bar.after(input);
  bar.querySelector('[aria-label="Search in conversation"]').onclick = () => {
    input.hidden = !input.hidden;
    if (!input.hidden) input.focus();
    else { input.value = ''; input.dispatchEvent(new Event('input')); }
  };
}
