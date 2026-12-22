const icons = {
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/><circle cx="9" cy="7" r="4"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="m7 9 3 3-3 3m6 0h4"/>',
  'chevron-right': '<path d="m9 18 6-6-6-6"/>',
  'arrow-right': '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.34 6M20 4v7h-7"/>',
  list: '<rect x="5" y="4" width="14" height="16" rx="2"/><path d="M9 9h6m-6 4h6m-6 3h4"/>',
  queue: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
  grip: '<path d="M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01" stroke-width="3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16 9"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4 4"/>',
  chart: '<path d="M4 19h16M7 15v-4m5 4V5m5 10V8"/>',
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4M2 13v3m20-3v3M9 13h.01m6 0h.01m-5 4h4"/><circle cx="12" cy="3" r="1"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
};

const icon = (name) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
const $ = (id) => document.getElementById(id);
const safe = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);

const statuses = {
  all: { name: 'All objectives', label: 'Total objectives', icon: 'list', description: 'Across all statuses' },
  queued: { name: 'Queued', icon: 'queue', description: 'Waiting in execution order' },
  pending: { name: 'Pending', icon: 'clock', description: 'In progress or awaiting action' },
  complete: { name: 'Complete', icon: 'check', description: 'Finished objectives' },
};

const params = new URLSearchParams(location.search);
let data = { items: [], agents: [], projects: [] };
let filter = 'all';
let search = '';
let projectId = params.get('project') || '';
let legacyBoard = params.get('session') || '';
let request = 0;
let updating = false;
let liveError = false;
let liveSnapshot = '';
let selectedItem = null;
let returnFocus = null;
let dragging = null;
let editing = false;
let editError = '';
let modelDraft = null;

const integer = new Intl.NumberFormat();
const shortNumber = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });
const tokenText = (tokens) => Number.isFinite(tokens) ? shortNumber.format(tokens) : '—';
const exactTokens = (tokens) => Number.isFinite(tokens) ? integer.format(tokens) : '—';

function timeText(seconds, start, current = Date.now()) {
  if (!Number.isFinite(seconds) && !start) return '—';
  const elapsed = Math.max(0, Math.floor((seconds ?? 0) + (start ? (current - start) / 1000 : 0)));
  const units = [Math.floor(elapsed / 3600), Math.floor(elapsed / 60) % 60, elapsed % 60];
  return units.map((unit) => String(unit).padStart(2, '0')).join(':');
}

function timer(item) {
  const time = timeText(item.seconds, item.startedAt);
  return `<span class="timer" ${item.startedAt ? `data-start="${item.startedAt}" data-seconds="${item.seconds ?? 0}"` : ''}>${time}</span>`;
}

function avatar(agent) {
  const color = agent.parentId ? (agent.name.length % 3) + 1 : 0;
  return `<span class="avatar avatar-${color}" aria-hidden="true">${agent.parentId ? safe(agent.name[0]?.toUpperCase()) : icon('bot')}</span>`;
}

function getAssignees(item) {
  return data.agents.filter((agent) => agent.id === item.ownerId);
}

function statusBadge(item) {
  return `<span class="status status-${item.status}" title="${safe(item.state)}"><i></i>${statuses[item.status].name}</span>`;
}

function renderMetrics() {
  const counts = { all: data.items.length, queued: 0, pending: 0, complete: 0 };
  data.items.forEach((item) => counts[item.status]++);
  $('metrics').innerHTML = Object.entries(statuses).map(([key, status]) => `
    <button class="metric metric-${key}" type="button" data-filter="${key}" aria-pressed="${filter === key}">
      <span class="metric-label">${status.label ?? status.name}</span>
      <span class="metric-icon">${icon(status.icon)}</span>
      <strong>${counts[key]}</strong>
      <span class="metric-description">${status.description}</span>
    </button>`).join('');
}

function renderFilters() {
  $('filters').innerHTML = Object.entries(statuses).map(([key, status]) => `
    <button type="button" class="filter ${filter === key ? 'is-selected' : ''}" aria-pressed="${filter === key}" data-filter="${key}">${status.name}</button>`).join('');
}

function renderObjectives() {
  const matches = data.items.filter((item) => (
    (filter === 'all' || item.status === filter)
    && [item.title, item.kind, ...getAssignees(item).map((agent) => agent.name)]
      .some((text) => text.toLowerCase().includes(search))
  ));
  $('objective-rows').innerHTML = matches.length ? matches.map((item) => {
    const assignees = getAssignees(item);
    const agent = assignees.find((entry) => entry.parentId && entry.status === 'Running') || assignees[0];
    const rank = item.rank === 0 ? '<span class="rank-current" aria-label="Current" title="Currently in progress">Now</span>'
      : item.rank == null ? '—' : String(item.rank).padStart(2, '0');
    return `<tr ${item.status === 'queued' ? `data-queued="${safe(item.id)}"` : ''}>
      <td class="rank">${item.status === 'queued'
        ? `<span class="drag-handle" draggable="true" title="Drag to reorder">${icon('grip')}<span>${rank}</span></span>`
        : rank}</td>
      <td class="objective-name">
        <button class="objective-title" type="button" data-objective="${safe(item.id)}">${safe(item.title)}</button>
        ${item.kind ? `<span class="objective-kind">${safe(item.kind)}</span>` : ''}
      </td>
      <td>${statusBadge(item)}</td>
      <td class="agent-col">${agent ? `<span class="assigned" title="${safe(agent.name)}">${avatar(agent)}<span class="assigned-name">${safe(agent.name)}</span></span>${item.model || agent.model ? `<span class="assigned-model" title="${item.model ? 'Assigned model' : 'Agent model'} · ${safe(item.model || agent.model)}">${safe(item.model || agent.model)}</span>` : ''}` : '<span class="muted">—</span>'}</td>
      <td class="tokens-col token" title="${exactTokens(item.tokens)}">${tokenText(item.tokens)}</td>
      <td class="detail-col"><button class="row-detail" type="button" data-objective="${safe(item.id)}" aria-label="View details for ${safe(item.title)}">${icon('chevron-right')}</button></td>
    </tr>`;
  }).join('') : `<tr><td class="empty" colspan="6">${data.items.length ? 'No objectives match this view.'
    : data.projectId ? 'No objectives recorded for this project. Use <code>$agentdash</code> to add roadmap items.'
    : 'Use <code>$agentdash</code> to create a project and track its work.'}</td></tr>`;
  const total = data.items.length;
  $('table-footer').innerHTML = `<span>Showing <strong>${matches.length}</strong> of <strong>${total}</strong> ${total === 1 ? 'objective' : 'objectives'}</span><span class="order-note">${icon('queue')} ${matches.filter((item) => item.status === 'queued').length > 1 ? 'Drag to reorder queue' : 'Queue order'}</span>`;
}

function agentRow(agent, item) {
  const title = item?.title || data.items.find((entry) => entry.id === agent.objectiveId)?.title;
  return `<article class="agent-row">
    ${avatar(agent)}
    <div class="agent-info">
      <strong>${safe(agent.name)}</strong>
      <span class="model">${safe(agent.model || 'Model unavailable')}</span>
      ${title ? `<span class="agent-task" title="${safe(title)}">${safe(title)}</span>` : ''}
    </div>
    <div class="agent-state">
      <span class="agent-status ${agent.status === 'Running' ? 'is-running' : ''}"><i></i>${safe(agent.status)}</span>
      ${timer(agent)}
    </div>
  </article>`;
}

function renderAgents() {
  const running = data.agents.filter((agent) => agent.status === 'Running').length;
  $('running-count').textContent = `${running} running`;
  $('nav-count').textContent = data.agents.length || '';
  const ordered = [...data.agents].sort((a, b) => (
    Number(Boolean(a.parentId)) - Number(Boolean(b.parentId))
    || Number(b.status === 'Running') - Number(a.status === 'Running')
  ));
  $('agent-list').innerHTML = ordered.slice(0, 3).map((agent) => agentRow(agent)).join('') || '<p class="empty">No agents in this project yet.</p>';
  $('agent-directory').innerHTML = ordered.length ? ordered.map((agent) => {
    const items = data.items.filter((entry) => getAssignees(entry).includes(agent));
    return `<div class="directory-entry">
      ${agentRow(agent)}
      ${items.length ? `<div class="agent-objectives">${items.map((item) => `<button type="button" class="assignment-link" data-objective="${safe(item.id)}">${safe(item.title)} ${icon('arrow-right')}</button>`).join('')}</div>` : ''}
      <div class="directory-tokens"><span>Latest turn tokens</span><strong>${exactTokens(agent.tokens)}</strong></div>
    </div>`;
  }).join('') : '<p class="empty">No agents in this project yet.</p>';
}

function renderUsage() {
  const measured = data.items.filter((item) => Number.isFinite(item.tokens));
  const ranked = measured.filter((item) => item.tokens > 0).sort((a, b) => b.tokens - a.tokens);
  const total = measured.reduce((sum, item) => sum + item.tokens, 0);
  const shown = ranked.slice(0, ranked.length === 4 ? 4 : 3);
  if (ranked.length > 4) {
    shown.push({ title: 'Other objectives', tokens: ranked.slice(3).reduce((sum, item) => sum + item.tokens, 0) });
  }
  $('usage').innerHTML = `<div class="usage-body">
    <div class="usage-total"><strong title="${exactTokens(measured.length ? total : null)}">${tokenText(measured.length ? total : null)}</strong><span>tokens</span></div>
    ${total ? `<div class="usage-bar" aria-hidden="true">${shown.map((item, index) => `<span class="swatch-${index}" style="flex:${item.tokens}"></span>`).join('')}</div>
      <ul class="usage-legend">${shown.map((item, index) => `<li><i class="swatch-${index}"></i><span title="${safe(item.title)}">${safe(item.title)}</span><strong title="${exactTokens(item.tokens)}">${tokenText(item.tokens)}</strong></li>`).join('')}</ul>`
      : '<p class="usage-empty">No token usage reported yet.</p>'}
  </div>`;
}

function renderDetails(item) {
  const assignees = getAssignees(item);
  const queue = data.items.filter((entry) => entry.status === 'queued');
  const index = queue.indexOf(item);
  const models = new Set([...data.agents.map((agent) => agent.model), ...data.items.map((entry) => entry.model)]);
  const focused = $('detail-content').contains(document.activeElement) ? document.activeElement : null;
  const selection = focused?.id === 'objective-model' ? [focused.selectionStart, focused.selectionEnd] : null;
  $('detail-content').innerHTML = `
    <div class="detail-body">
      ${statusBadge(item)}
      <h3>${safe(item.title)}</h3>
      ${item.kind ? `<p>${safe(item.kind)}</p>` : ''}
      <dl>
        <div><dt>Execution order</dt><dd>${item.rank === 0 ? 'Now' : item.rank ?? '—'}</dd></div>
        <div><dt>Current state</dt><dd>${safe(item.state)}</dd></div>
        <div><dt>Work time</dt><dd>${timer(item)}</dd></div>
        <div><dt>Tokens used</dt><dd>${exactTokens(item.tokens)}</dd></div>
      </dl>
      <form class="model-form" id="model-form">
        <label for="objective-model">Assigned model</label>
        <div class="model-input">
          <input id="objective-model" value="${safe(modelDraft?.value ?? item.model)}" maxlength="120" list="models" placeholder="Any model">
          <button class="detail-action" id="save-model" type="submit">Save model</button>
        </div>
        <datalist id="models">${[...models].filter(Boolean).sort().map((model) => `<option value="${safe(model)}"></option>`).join('')}</datalist>
      </form>
      ${item.status === 'complete' ? '<div class="objective-actions"><button class="detail-action" id="reopen-objective" type="button">Reopen objective</button></div>' : ''}
      ${index >= 0 && queue.length > 1 ? `<div class="objective-actions">
        <button class="detail-action" id="move-earlier" type="button" data-move="-1" ${index === 0 ? 'disabled' : ''}>Move earlier</button>
        <button class="detail-action" id="move-later" type="button" data-move="1" ${index === queue.length - 1 ? 'disabled' : ''}>Move later</button>
      </div>` : ''}
      <h4>Assigned agents</h4>
      <div class="detail-agents">${assignees.map((agent) => agentRow(agent, item)).join('') || '<p>No agent assignment recorded.</p>'}</div>
    </div>`;
  if (focused) {
    const replacement = $(focused.id);
    (replacement && !replacement.disabled ? replacement : $('close-details')).focus({ preventScroll: true });
    if (selection) replacement.setSelectionRange(...selection);
  }
}

function render() {
  const focused = document.activeElement;
  const focusKey = focused?.dataset.filter || focused?.dataset.objective;
  const focusGroup = focusKey ? focused.closest('#metrics, #filters, #objective-rows, #agent-directory') : null;
  renderMetrics();
  renderFilters();
  renderObjectives();
  renderAgents();
  renderUsage();
  if (selectedItem) {
    const item = data.items.find((entry) => entry.id === selectedItem);
    if (item) renderDetails(item);
    else $('details').close();
  }
  const projects = data.projects;
  $('project-control').hidden = !projects.length;
  const markup = projects.map((project) => {
    const duplicate = projects.some((entry) => entry.id !== project.id && entry.name.toLowerCase() === project.name.toLowerCase());
    const name = duplicate ? `${project.name} · ${project.id}` : project.name;
    return `<option value="${safe(project.id)}">${safe(name)}</option>`;
  }).join('');
  if ($('project').innerHTML !== markup) $('project').innerHTML = markup;
  if (data.projectId) $('project').value = data.projectId;
  if (focusGroup && !focused.isConnected) {
    const replacement = [...focusGroup.querySelectorAll('button')].find((button) => (
      (button.dataset.filter || button.dataset.objective) === focusKey
      && button.className === focused.className
    ));
    replacement?.focus({ preventScroll: true });
  }
}

function showNotice(message) {
  $('notice').textContent = message || '';
  $('notice').hidden = !message;
}

function showDetailNotice(message) {
  $('detail-notice').textContent = message || '';
  $('detail-notice').hidden = !message;
}

function renderRefresh() {
  const button = $('refresh');
  button.setAttribute('aria-busy', String(updating));
  button.classList.toggle('refreshing', updating);
  $('refresh-state').textContent = liveError ? 'Waiting to retry' : 'Auto-refresh on';
}

async function refresh() {
  if (updating || editing || dragging) return;
  const requestId = ++request;
  updating = true;
  renderRefresh();
  try {
    const query = new URLSearchParams();
    if (projectId) query.set('project', projectId);
    else if (legacyBoard) query.set('session', legacyBoard);
    const response = await fetch(`/api/live?${query}`, { signal: AbortSignal.timeout(10000) });
    const result = await response.json();
    if (requestId !== request || dragging) return;
    if (!response.ok) throw new Error(result.message);
    const serialized = JSON.stringify(result);
    projectId = result.projectId || '';
    legacyBoard = '';
    liveError = false;
    showNotice(editError || result.message);
    if (serialized !== liveSnapshot) {
      data = result;
      liveSnapshot = serialized;
      render();
    }
  } catch (error) {
    if (requestId !== request) return;
    liveError = true;
    showNotice(editError || error.message || 'Live data is temporarily unavailable.');
  } finally {
    if (requestId === request) {
      updating = false;
      renderRefresh();
    }
  }
}

async function updateObjective(action, id, fields = {}) {
  if (editing) return;
  const inDetails = $('details').open;
  editing = true;
  editError = '';
  request++;
  updating = false;
  renderRefresh();
  $('project').disabled = true;
  $('details').setAttribute('aria-busy', 'true');
  if ($('objective-model')) $('objective-model').readOnly = true;
  showDetailNotice('');
  showNotice('');
  $('action-status').textContent = '';
  try {
    const response = await fetch('/api/objectives', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, project: projectId, id, ...fields }),
      signal: AbortSignal.timeout(10000),
    });
    const result = await response.json();
    if (!response.ok) {
      if (action === 'model' && response.status === 409) modelDraft = null;
      throw new Error(result.message);
    }
    if (action === 'model') modelDraft = null;
    $('action-status').textContent = {
      model: 'Assigned model saved.', reorder: 'Queue order saved.', reopen: 'Objective returned to the queue.',
    }[action];
  } catch (error) {
    if (inDetails && $('details').open) showDetailNotice(error.message);
    else {
      editError = error.message;
      showNotice(editError);
    }
  } finally {
    editing = false;
    $('project').disabled = false;
    $('details').removeAttribute('aria-busy');
    if ($('objective-model')) $('objective-model').readOnly = false;
    liveSnapshot = '';
    refresh();
  }
}

function switchProject(id) {
  projectId = id;
  legacyBoard = '';
  request++;
  updating = false;
  liveError = false;
  editError = '';
  liveSnapshot = '';
  filter = 'all';
  search = '';
  $('search').value = '';
  showNotice('');
  data = { items: [], agents: [], projects: data.projects, projectId };
  render();
  refresh();
}

function setView() {
  const showAgents = location.hash === '#agents';
  document.querySelectorAll('[data-view]').forEach((link) => {
    if ((link.dataset.view === 'agents') === showAgents) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  $('overview').hidden = showAgents;
  $('agents').hidden = !showAgents;
  $('crumb').textContent = showAgents ? 'Agents' : 'Overview';
  $('page-title').textContent = showAgents ? 'Agents' : 'Agent dashboard';
  $('page-description').textContent = showAgents
    ? 'See what each agent is working on and which model it uses.'
    : 'Monitor objectives, execution order, and agent activity.';
}

document.querySelectorAll('[data-icon]').forEach((element) => {
  element.innerHTML = icon(element.dataset.icon);
});

document.addEventListener('click', (event) => {
  const filterButton = event.target.closest('button[data-filter]');
  if (filterButton) {
    filter = filterButton.dataset.filter;
    document.querySelectorAll('button[data-filter]').forEach((button) => {
      const active = button.dataset.filter === filter;
      button.setAttribute('aria-pressed', String(active));
      if (button.classList.contains('filter')) button.classList.toggle('is-selected', active);
    });
    renderObjectives();
  }
  const objectiveButton = event.target.closest('button[data-objective]');
  if (objectiveButton) {
    const item = data.items.find((entry) => entry.id === objectiveButton.dataset.objective);
    if (!item) return;
    selectedItem = item.id;
    returnFocus = objectiveButton;
    modelDraft = null;
    showDetailNotice('');
    renderDetails(item);
    $('details').showModal();
  }
});

function clearDragTarget() {
  $('objective-rows').querySelector('.drop-before, .drop-after')?.classList.remove('drop-before', 'drop-after');
}

function dropTarget(event) {
  const row = event.target.closest('tr[data-queued]');
  if (!dragging || !row || row.dataset.queued === dragging) return null;
  const bounds = row.getBoundingClientRect();
  return { row, position: event.clientY < bounds.top + bounds.height / 2 ? 'before' : 'after' };
}

$('objective-rows').addEventListener('dragstart', (event) => {
  const handle = event.target.closest('.drag-handle');
  if (!handle || editing) {
    if (handle) event.preventDefault();
    return;
  }
  const row = handle.closest('tr');
  dragging = row.dataset.queued;
  row.classList.add('dragging');
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', dragging);
  event.dataTransfer.setDragImage(row, 18, 18);
});
$('objective-rows').addEventListener('dragover', (event) => {
  clearDragTarget();
  const target = dropTarget(event);
  if (!target) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'move';
  target.row.classList.add(`drop-${target.position}`);
});
function endDrag() {
  dragging = null;
  clearDragTarget();
  $('objective-rows').querySelector('.dragging')?.classList.remove('dragging');
}
$('objective-rows').addEventListener('dragend', endDrag);
$('objective-rows').addEventListener('drop', (event) => {
  const target = dropTarget(event);
  const id = dragging;
  endDrag();
  if (!target) return;
  event.preventDefault();
  updateObjective('reorder', id, { target: target.row.dataset.queued, position: target.position });
});

$('detail-content').addEventListener('input', (event) => {
  if (event.target.id !== 'objective-model') return;
  const item = data.items.find((entry) => entry.id === selectedItem);
  if (item) modelDraft = { previousModel: modelDraft ? modelDraft.previousModel : item.model, value: event.target.value };
});
$('detail-content').addEventListener('submit', (event) => {
  if (event.target.id !== 'model-form') return;
  event.preventDefault();
  if (!modelDraft) return;
  updateObjective('model', selectedItem, { model: modelDraft.value, previousModel: modelDraft.previousModel });
});
$('detail-content').addEventListener('click', (event) => {
  if (event.target.id === 'reopen-objective') updateObjective('reopen', selectedItem);
  const direction = Number(event.target.dataset.move);
  if (!direction) return;
  const queue = data.items.filter((item) => item.status === 'queued');
  const target = queue[queue.findIndex((item) => item.id === selectedItem) + direction];
  if (target) updateObjective('reorder', selectedItem, { target: target.id, position: direction < 0 ? 'before' : 'after' });
});

$('project').addEventListener('change', () => {
  const id = $('project').value;
  const url = new URL(location.href);
  url.searchParams.delete('session');
  url.searchParams.delete('source');
  url.searchParams.set('project', id);
  history.replaceState(null, '', url);
  switchProject(id);
});
$('refresh').addEventListener('click', refresh);
$('search').addEventListener('input', () => {
  search = $('search').value.trim().toLowerCase();
  renderObjectives();
});
$('close-details').addEventListener('click', () => $('details').close());
$('details').addEventListener('click', (event) => {
  if (event.target === $('details')) $('details').close();
});
$('details').addEventListener('close', () => {
  if (returnFocus?.isConnected) returnFocus.focus();
  else if (selectedItem) {
    const replacement = [...document.querySelectorAll('button[data-objective]')].find((button) => button.dataset.objective === selectedItem);
    (replacement || $('refresh')).focus();
  }
  selectedItem = null;
  returnFocus = null;
  modelDraft = null;
});
window.addEventListener('hashchange', setView);

setView();
refresh();
setInterval(() => {
  document.querySelectorAll('.timer[data-start]').forEach((element) => {
    element.textContent = timeText(Number(element.dataset.seconds), Number(element.dataset.start));
  });
}, 1000);
setInterval(() => {
  if (!document.hidden) refresh();
}, 5000);
