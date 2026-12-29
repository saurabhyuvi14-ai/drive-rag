const $ = id => document.getElementById(id);
let documents = [];
let excluded = new Set(); // doc_ids the user switched off, so files added by a sync start switched on
let pending = null; // AbortController of the question being answered

// textContent never parses HTML, so text from a document or the model cannot run as code (XSS).
function el(tag, className = '', text = '') {
  const e = document.createElement(tag);
  e.className = className;
  e.textContent = text;
  return e;
}

async function api(url, options) {
  let r;
  try {
    r = await fetch(url, options);
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new Error('Cannot reach the server. Check that it is running.');
  }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(Array.isArray(body.detail) ? body.detail[0].msg : body.detail || `Server error ${r.status}`);
  return body;
}

function setStatus(text, isError = false) {
  $('status').textContent = text;
  $('status').className = isError ? 'error' : '';
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/* ---------- Files: which documents may be searched ---------- */

const selected = () => documents.filter(d => !excluded.has(d.doc_id));

function showSelection() {
  const n = selected().length;
  $('files').firstElementChild.textContent = n === documents.length
    ? `Searching all ${plural(n, 'document')}`
    : `Searching ${n} of ${plural(documents.length, 'document')}`;
  $('q').disabled = $('go').disabled = Boolean(pending) || n === 0;
  $('q').placeholder = !documents.length ? 'Sync your Drive to start' : n ? 'Ask about your documents' : 'Select at least one document';
}

function showFiles() {
  const list = $('fileList');
  list.replaceChildren();
  let folder = '';
  for (const d of documents) {
    if (d.folder !== folder) list.append(el('div', 'folder', folder = d.folder));
    const row = list.appendChild(el('div', 'file'));
    const box = row.appendChild(el('input'));
    box.type = 'checkbox';
    box.id = `file-${d.doc_id}`;
    box.checked = !excluded.has(d.doc_id);
    box.onchange = () => {
      excluded[box.checked ? 'delete' : 'add'](d.doc_id);
      showSelection();
    };
    row.appendChild(el('label', '', d.file_name)).htmlFor = box.id;
  }
  $('files').hidden = !documents.length;
  showSelection();
}

function selectAll(on) {
  excluded = new Set(on ? [] : documents.map(d => d.doc_id));
  showFiles();
}

async function loadDocuments() {
  documents = await api('/documents');
  showFiles();
  showEmpty();
}

/* ---------- Sync ---------- */

function reportText({ added, updated, removed, unchanged }) {
  const parts = [[added.length, 'added'], [updated.length, 'updated'], [removed.length, 'removed']]
    .filter(([n]) => n).map(([n, word]) => `${n} ${word}`);
  return parts.length ? `${parts.join(', ')}, ${unchanged} unchanged` : 'Everything was already up to date';
}

function showSync(s) {
  const running = s.status === 'running';
  $('sync').disabled = running;
  $('sync').textContent = running ? 'Syncing...' : 'Sync Drive';
  $('progress').hidden = !running;
  if (s.total) {
    $('progress').max = s.total;
    $('progress').value = s.done;
  } else {
    $('progress').removeAttribute('value'); // moving bar while the total is unknown
  }
  if (running) setStatus(s.current ? `Reading ${s.current} (${s.done + 1} of ${s.total})` : 'Checking Google Drive...');
  if (s.status === 'failed') setStatus(s.error, true);
  if (s.status === 'done') {
    const time = new Date(s.finished_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    setStatus(`Synced at ${time}. ${reportText(s.report)}.`);
  }
  const failed = s.report?.failed ?? [];
  $('problems').hidden = !failed.length;
  $('problems').firstElementChild.textContent = `${plural(failed.length, 'file')} could not be read`;
  $('problems').lastElementChild.replaceChildren(...failed.map(f => el('li', '', `${f.file_name}: ${f.reason}`)));
}

async function followSync() {
  try {
    let state = await api('/sync-status');
    showSync(state);
    while (state.status === 'running') {
      await new Promise(done => setTimeout(done, 700));
      showSync(state = await api('/sync-status'));
    }
    await loadDocuments();
  } catch (e) {
    showSync({ status: 'failed', error: e.message });
  }
}

async function startSync() {
  $('sync').disabled = true;
  try {
    await api('/sync-drive', { method: 'POST' });
  } catch (e) {
    showSync({ status: 'failed', error: e.message });
    return;
  }
  followSync();
}

/* ---------- Conversation ---------- */

function showEmpty() {
  $('log').querySelector('.empty')?.remove();
  const started = $('log').childElementCount > 0;
  $('clear').hidden = !started;
  if (started) return;
  $('log').append(el('p', 'empty', documents.length
    ? 'Ask a question. The answer comes only from your documents, with the source shown below it.'
    : 'No documents yet. Choose Sync Drive to load the files from your shared folder.'));
}

function sourceBox(m) {
  const box = el('div', 'source');
  const name = box.appendChild(el(m.url.startsWith('https://') ? 'a' : 'strong', '', m.file_name));
  if (name.tagName === 'A') {
    name.href = m.url;
    name.target = '_blank';
    name.rel = 'noopener';
  }
  const place = [m.section, m.pages.length && `page ${m.pages.join(', ')}`].filter(Boolean).join(', ');
  if (place) box.append(el('span', 'place', ` ${place}`));
  const details = box.appendChild(el('details'));
  details.append(el('summary', '', 'Show the text used'), el('blockquote', '', m.chunk_text));
  return box;
}

async function ask(query) {
  const request = pending = new AbortController();
  const heading = $('log').appendChild(el('h2', 'question', query));
  const reply = $('log').appendChild(el('div', 'reply'));
  const text = reply.appendChild(el('p', 'waiting', 'Searching your documents...'));
  showEmpty();
  showSelection();
  heading.scrollIntoView({ block: 'start' });
  const files = selected();
  try {
    const j = await api('/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, doc_ids: files.length < documents.length ? files.map(d => d.doc_id) : [] }),
      signal: request.signal,
    });
    text.textContent = j.answer;
    reply.append(...j.matches.map(sourceBox));
    if (j.cached) reply.append(el('p', 'note', 'Saved answer from an earlier identical question'));
  } catch (e) {
    if (e.name === 'AbortError') return;
    text.textContent = e.message;
    text.classList.add('error');
    $('q').value = query; // keep the question, so it can be sent again
  }
  text.classList.remove('waiting');
  pending = null;
  showSelection();
  $('q').focus({ preventScroll: true });
}

/* ---------- Events ---------- */

$('sync').onclick = startSync;
$('all').onclick = () => selectAll(true);
$('none').onclick = () => selectAll(false);
$('clear').onclick = () => {
  pending?.abort();
  pending = null;
  $('log').replaceChildren();
  showEmpty();
  showSelection();
};
$('chatForm').onsubmit = e => {
  e.preventDefault();
  const query = $('q').value.trim();
  if (query.length < 2 || pending) return;
  $('q').value = '';
  ask(query);
};

showSelection();
followSync(); // shows the last result, or joins a sync that is already running
