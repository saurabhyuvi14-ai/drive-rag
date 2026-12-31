const $ = id => document.getElementById(id);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
let documents = [];
let chosen = new Set(); // doc_ids to search; empty means all of them
let folder = null; // the connected Drive folder
let pending = null; // AbortController of the question being answered

// textContent never parses HTML, so text from a document or the model cannot run as code (XSS).
function el(tag, className = '', text = '') {
  const e = document.createElement(tag);
  e.className = className;
  e.textContent = text;
  return e;
}

function pen(mood = '') {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'pen');
  svg.setAttribute('viewBox', '0 0 120 150');
  svg.innerHTML = document.getElementById('pen').innerHTML; // our own drawing, so its mouth can be styled
  if (mood) svg.classList.add(mood);
  return svg;
}

async function request(url, options) {
  let r;
  try {
    r = await fetch(url, options);
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new Error('I cannot reach the server. Is it running?');
  }
  if (r.ok) return r;
  const { detail } = await r.json().catch(() => ({}));
  throw new Error(Array.isArray(detail) ? detail[0].msg : detail || `Server error ${r.status}`);
}

const api = async (url, options) => (await request(url, options)).json();
const post = body => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

function show(view) {
  document.body.dataset.view = view;
  $('driveButton').hidden = view !== 'ask';
  $('back').hidden = !documents.length;
  scrollTo(0, 0);
  if (view === 'ask' && matchMedia('(hover: hover)').matches) $('q').focus({ preventScroll: true });
}

/* ---------- Google Drive ---------- */

const STEPS = {
  waiting: 'Waiting', download: 'Fetching from Drive', read: 'Reading and cutting into pieces', embed: 'Learning what it means',
  save: 'Saving', added: 'Ready', updated: 'Updated', unchanged: 'Ready, no changes', failed: 'Could not read',
};
const ACTIVE = ['download', 'read', 'embed', 'save'];

function message(id, text, isError = false) {
  $(id).textContent = text;
  $(id).className = isError ? 'error' : '';
}

function showFolder(drive) {
  folder = drive.folder;
  $('email').textContent = drive.service_email || 'No key file found. The README explains how to make one.';
  $('copy').hidden = !drive.service_email;
  $('stepShare').className = $('stepLink').className = folder ? 'ok' : '';
  $('driveTitle').textContent = folder ? `Connected to ${folder.name}` : 'Show me your Drive folder';
  $('connect').textContent = folder ? 'Switch folder' : 'Connect';
  $('sync').hidden = !folder;
  if (drive.error) message('linkMessage', drive.error, true);
  else message('linkMessage', folder ? 'To use a different folder, share it with me and paste its link.' : '');
}

function showSync(s) {
  const running = s.status === 'running';
  $('sync').disabled = $('connect').disabled = running;
  $('board').replaceChildren(...s.files.map(f => {
    const active = ACTIVE.indexOf(f.step);
    const row = el('li', active >= 0 ? 'active' : f.step);
    row.style.setProperty('--done', `${(active + 1) * 25}%`);
    row.append(el('b', '', f.file_name), el('span', '', f.detail ? `${STEPS[f.step]}: ${f.detail}` : STEPS[f.step]));
    return row;
  }));
  $('stepRead').className = s.status === 'done' ? 'ok' : '';
  if (running) message('syncMessage', s.total ? `Reading: ${s.done} of ${s.total} done` : 'Looking inside your folder');
  if (s.status === 'failed') message('syncMessage', s.error, true);
  if (s.status === 'done') {
    const { added, updated, removed, failed, unchanged } = s.report;
    const parts = [[added.length, 'new'], [updated.length, 'updated'], [removed.length, 'removed'], [failed.length, 'I could not read']]
      .filter(([n]) => n).map(([n, word]) => `${n} ${word}`);
    message('syncMessage', !s.total ? 'There are no PDF, Google Docs, Word or text files in this folder.'
      : parts.length ? `Done: ${[...parts, ...(unchanged ? [`${unchanged} unchanged`] : [])].join(', ')}.` : 'Everything is up to date.');
  }
}

async function followSync() {
  try {
    let state = await api('/sync-status');
    showSync(state);
    while (state.status === 'running') {
      await new Promise(done => setTimeout(done, 350));
      showSync(state = await api('/sync-status'));
    }
    await loadDocuments();
  } catch (e) {
    message('syncMessage', e.message, true);
    $('sync').disabled = $('connect').disabled = false;
  }
}

async function startSync() {
  $('sync').disabled = true;
  try {
    await api('/sync-drive', { method: 'POST' });
  } catch (e) {
    message('syncMessage', e.message, true);
    $('sync').disabled = false;
    return;
  }
  followSync();
}

async function connect(link) {
  $('connect').disabled = true;
  message('linkMessage', 'Knocking on the door of your folder');
  try {
    showFolder(await api('/drive', post({ link })));
    $('link').value = '';
    clearChat(); // earlier answers came from another folder
    followSync();
  } catch (e) {
    message('linkMessage', e.message, true);
    $('connect').disabled = false;
  }
}

/* ---------- Documents: pick up a paper to ask only that one ---------- */

const isFocused = () => chosen.size > 0;
const chosenNames = () => documents.filter(d => chosen.has(d.doc_id)).map(d => d.file_name);

async function loadDocuments() {
  documents = await api('/documents');
  chosen = new Set([...chosen].filter(id => documents.some(d => d.doc_id === id)));
  $('start').hidden = $('back').hidden = !documents.length;
  showDriveButton();
  showPapers();
}

function showDriveButton() {
  $('driveButton').textContent = `${folder ? folder.name : 'Google Drive'}: ${plural(documents.length, 'document')}`;
}

function showPapers() {
  $('papers').replaceChildren(...documents.map((d, i) => {
    const paper = el('button', 'paper');
    paper.style.setProperty('--tilt', `${[-2.5, 1.5, -1, 2.5][i % 4]}deg`);
    paper.setAttribute('aria-pressed', chosen.has(d.doc_id));
    paper.title = d.file_name;
    const top = el('span');
    top.append(el('b', '', d.file_name), el('i'), el('i'), el('i'));
    paper.append(top, el('small', '', d.folder || new Date(d.modified).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })));
    paper.onclick = () => {
      chosen[chosen.has(d.doc_id) ? 'delete' : 'add'](d.doc_id);
      if (chosen.size === documents.length && documents.length > 1) chosen.clear();
      showChoice();
    };
    return paper;
  }));
  showChoice();
}

function showChoice() {
  const names = chosenNames();
  [...$('papers').children].forEach((p, i) => p.setAttribute('aria-pressed', chosen.has(documents[i].doc_id)));
  $('desk').classList.toggle('focused', isFocused());
  $('deskText').textContent = names.length === 1 ? `Answering only from ${names[0]}`
    : names.length ? `Answering only from these ${names.length} documents`
    : `Answering from ${documents.length === 1 ? 'your document' : `all ${documents.length} documents`}. Tap one to ask only that.`;
  if (names.length) {
    const all = $('deskText').appendChild(el('button', 'link', 'Use all'));
    all.onclick = useAll;
  }
  $('q').placeholder = names.length === 1 ? `Ask ${names[0]}` : 'What do you want to know?';
  $('q').disabled = $('go').disabled = Boolean(pending) || !documents.length;
}

function useAll() {
  chosen.clear();
  showChoice();
}

/* ---------- Questions and answers ---------- */

const TRAIL = [
  ['search', 'Search your documents'], ['check', 'Keep only what fits'],
  ['write', 'Write an answer with a quote'], ['proof', 'Check that the quote is real'],
];

function trail(done, finished = false) {
  const list = el('ol', 'trail');
  TRAIL.forEach(([step, label], i) => {
    if (finished && i >= done.length) return; // steps that were not needed
    const stopped = finished === 'refused' && i === done.length - 1;
    const item = list.appendChild(el('li', i < done.length ? (stopped ? 'no' : 'ok') : i === done.length ? 'now' : 'todo', label));
    if (done[i]) item.append(el('span', '', `: ${done[i]}`));
  });
  return list;
}

/* Mark the quote in the passage. If the model changed a comma or a space, mark the closest sentence instead. */
function passage(text, quote) {
  const box = el('blockquote');
  let start = text.toLowerCase().indexOf(quote.toLowerCase());
  let end = start + quote.length;
  if (start < 0) {
    const words = new Set(quote.toLowerCase().match(/[\p{L}\p{N}]+/gu));
    let best = 0;
    for (const m of text.matchAll(/[^\n.!?]+(?:[.!?](?!\s)[^\n.!?]*)*[.!?]?/g)) {
      const score = (m[0].toLowerCase().match(/[\p{L}\p{N}]+/gu) || []).filter(w => words.has(w)).length;
      if (score > best) {
        best = score;
        start = m.index + m[0].length - m[0].trimStart().length;
        end = m.index + m[0].length;
      }
    }
  }
  if (start < 0) box.textContent = text;
  else box.append(text.slice(0, start), el('mark', '', text.slice(start, end)), text.slice(end));
  return box;
}

function proof(m, quote) {
  const box = el('div', 'proof');
  const title = box.appendChild(el('h3'));
  const name = title.appendChild(el(m.url.startsWith('https://') ? 'a' : 'span', '', m.file_name));
  if (name.tagName === 'A') Object.assign(name, { href: m.url, target: '_blank', rel: 'noopener' });
  const place = [m.section, m.pages.length && `page ${m.pages.join(', ')}`].filter(Boolean).join(', ');
  if (place) box.append(el('p', 'place', place));
  box.append(passage(m.chunk_text, quote));
  return box;
}

function say(text, mood, className = 'answer') {
  const row = el('div', 'say');
  row.append(pen(mood), el('p', className, text));
  return row;
}

function showAnswer(reply, a, done, names, query) {
  const refused = !a.matches.length;
  reply.classList.remove('thinking');
  reply.classList.add('new');
  if (refused) {
    reply.replaceChildren(say(names.length ? `I couldn't find that in ${names.join(' or ')}.` : a.answer, 'sad'));
    if (names.length && names.length < documents.length) {
      const again = reply.appendChild(el('button', 'link', 'Look in all documents'));
      again.onclick = () => {
        useAll();
        ask(query);
      };
    }
  } else {
    reply.replaceChildren(el('p', 'answer', a.answer), ...a.matches.slice(0, 2).map(m => proof(m, a.quote)));
  }
  if (a.cached) reply.append(el('p', 'note', 'I remembered this from the last time you asked.'));
  if (done.length) {
    const how = reply.appendChild(el('details'));
    how.append(el('summary', '', refused ? 'Where I looked' : 'How I found it'), trail(done, refused ? 'refused' : 'answered'));
  }
}

async function ask(query) {
  if (pending) return;
  const current = pending = new AbortController();
  document.body.classList.add('talking');
  const names = chosenNames();
  const heading = $('log').appendChild(el('h2', 'question', query));
  const reply = $('log').appendChild(el('div', 'reply thinking'));
  const box = reply.appendChild(el('div', 'say'));
  const done = [];
  box.append(pen(), trail(done));
  showChoice();
  heading.scrollIntoView({ block: 'start' });
  try {
    const r = await request('/ask/stream', { ...post({ query, doc_ids: [...chosen] }), signal: current.signal });
    const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
    let text = '', answer = null;
    for (;;) {
      const { value, done: ended } = await reader.read();
      if (ended) break;
      const lines = (text += value).split('\n');
      text = lines.pop(); // the last line may not be complete yet
      for (const event of lines.map(line => JSON.parse(line))) {
        if (event.error) throw new Error(event.error);
        if (event.result) answer = event.result;
        else {
          done.push(event.detail);
          box.lastChild.replaceWith(trail(done));
        }
      }
    }
    if (!answer) throw new Error('The answer stopped halfway. Please ask again.');
    showAnswer(reply, answer, done, names, query);
    heading.scrollIntoView({ block: 'start' });
  } catch (e) {
    if (current.signal.aborted) return;
    reply.classList.remove('thinking');
    reply.replaceChildren(say(e.message === 'network error' ? 'The connection was lost. Please ask again.' : e.message, 'sad', 'error'));
    $('q').value = query; // keep the question, so it can be sent again
  }
  pending = null;
  showChoice();
  if (matchMedia('(hover: hover)').matches) $('q').focus({ preventScroll: true });
}

function clearChat() {
  pending?.abort();
  pending = null;
  $('log').replaceChildren();
  document.body.classList.remove('talking');
  showChoice();
}

/* ---------- Events ---------- */

$('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText($('email').textContent);
    $('copy').textContent = 'Copied';
  } catch {
    getSelection().selectAllChildren($('email')); // the browser said no, so select it for the user
    $('copy').textContent = 'Press Cmd or Ctrl + C';
  }
  setTimeout(() => { $('copy').textContent = 'Copy'; }, 2000);
};
$('linkForm').onsubmit = e => {
  e.preventDefault();
  if ($('link').value.trim()) connect($('link').value.trim());
};
$('sync').onclick = startSync;
$('start').onclick = $('back').onclick = () => show('ask');
$('driveButton').onclick = () => show('drive');
$('home').onclick = () => {
  clearChat();
  if (documents.length) show('ask');
};
$('askForm').onsubmit = e => {
  e.preventDefault();
  const query = $('q').value.trim();
  if (query.length < 2 || pending) return;
  $('q').value = '';
  ask(query);
};

(async () => {
  for (const svg of document.querySelectorAll('svg.pen')) {
    const drawn = pen();
    drawn.setAttribute('class', svg.getAttribute('class'));
    svg.replaceWith(drawn);
  }
  const drive = api('/drive').then(showFolder, e => message('linkMessage', e.message, true)); // Google can be slow
  await loadDocuments().catch(() => {}); // followSync reports the same problem
  show(documents.length ? 'ask' : 'drive');
  followSync(); // shows the last result, or joins a sync that is still running
  await drive;
  showDriveButton();
})();
