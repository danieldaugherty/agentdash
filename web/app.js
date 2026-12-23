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
  sliders: '<path d="M5 3v5m0 4v9M12 3v10m0 4v4m7-18v2m0 4v12M2 8h6m1 9h6m1-12h6"/>',
  grip: '<path d="M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01" stroke-width="3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  blocked: '<circle cx="12" cy="12" r="9"/><path d="M12 8v4m0 4h.01"/>',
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
  blocked: { name: 'Blocked', icon: 'blocked', description: 'Waiting on a blocker' },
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
let blockedDraft = null;
let routingProject = null;
let routingRevision = null;
let routingDirty = false;
let routingCatalog = '';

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
  const paused = item.status === 'pending' && item.pause;
  const label = paused ? item.state : statuses[item.status].name;
  const style = paused ? 'paused' : item.status;
  return `<span class="status status-${style}" title="${safe(item.state)}"><i></i>${label}</span>`;
}

function objectiveModelLabel(item, agent) {
  if (item.model) return [item.model, 'Override'];
  if (item.status === 'complete' && item.recordedModel) return [item.recordedModel, 'Previous entry'];
  if (agent?.model && item.status !== 'queued') return [agent.model, 'Latest turn'];
  if (item.subagentPlan?.model) return [item.subagentPlan.model, 'Default route'];
  if (item.recordedModel) return [item.recordedModel, 'Previous entry'];
  return [];
}

function renderMetrics() {
  const counts = { all: data.items.length, queued: 0, pending: 0, blocked: 0, complete: 0 };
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
  const rows = $('objective-rows');
  const focusedPriority = document.activeElement?.dataset.priorityObjective;
  const matches = data.items.filter((item) => (
    (filter === 'all' || item.status === filter)
    && [item.title, item.kind, item.blockedReason || '', item.priorityLabel || '', ...getAssignees(item).map((agent) => agent.name)]
      .some((text) => text.toLowerCase().includes(search))
  ));
  rows.innerHTML = matches.length ? matches.map((item) => {
    const assignees = getAssignees(item);
    const agent = assignees.find((entry) => entry.parentId && entry.status === 'Running') || assignees[0];
    const rank = item.rank == null ? '—' : String(item.rank).padStart(2, '0');
    const [model, modelSource] = objectiveModelLabel(item, agent);
    return `<tr ${item.status === 'queued' ? `data-queued="${safe(item.id)}"` : ''}>
      <td class="rank">${item.status === 'queued'
        ? `<span class="drag-handle" draggable="true" title="Drag to reorder">${icon('grip')}<span>${rank}</span></span>`
        : rank}</td>
      <td class="objective-name">
        <button class="objective-title" type="button" data-objective="${safe(item.id)}">${safe(item.title)}</button>
        ${item.kind ? `<span class="objective-kind">${safe(item.kind)}</span>` : ''}
        ${item.blockedReason ? `<span class="objective-kind objective-blocker">${safe(item.blockedReason)}</span>` : ''}
      </td>
      <td>
        <select class="objective-priority" data-priority="${safe(item.priorityLabel)}" data-priority-objective="${safe(item.id)}" aria-label="Priority for ${safe(item.title)}">
          <option value="">No label</option>
          ${(data.priorityLabels ?? []).map((label) => `<option value="${safe(label)}" ${label === item.priorityLabel ? 'selected' : ''}>${safe(label)}</option>`).join('')}
        </select>
      </td>
      <td>${statusBadge(item)}</td>
      <td class="agent-col">
        ${agent ? `<span class="assigned" title="${safe(agent.name)}">${avatar(agent)}<span class="assigned-name">${safe(agent.name)}</span></span>` : '<span class="muted">Unassigned</span>'}
        ${model ? `<span class="assigned-model" title="${safe(modelSource)} · ${safe(model)}">${safe(model)}</span><span class="model-source">${safe(modelSource)}</span>` : ''}
      </td>
      <td class="runtime-col">${timer(item)}</td>
      <td class="detail-col"><button class="row-detail" type="button" data-objective="${safe(item.id)}" aria-label="View details for ${safe(item.title)}">${icon('chevron-right')}</button></td>
    </tr>`;
  }).join('') : `<tr><td class="empty" colspan="7">${data.items.length ? 'No objectives match this view.'
    : data.projectId ? 'No objectives recorded for this project. Use <code>$agentdash</code> to add roadmap items.'
    : 'Use <code>$agentdash</code> to create a project and track its work.'}</td></tr>`;
  const total = data.items.length;
  $('table-footer').innerHTML = `<span>Showing <strong>${matches.length}</strong> of <strong>${total}</strong> ${total === 1 ? 'objective' : 'objectives'}</span><span class="order-note">${icon('queue')} ${matches.filter((item) => item.status === 'queued').length > 1 ? 'Drag to reorder queue' : 'Queue order'}</span>`;
  if (focusedPriority) {
    const replacement = rows.querySelector(`[data-priority-objective="${CSS.escape(focusedPriority)}"]`);
    (replacement || $('search')).focus({ preventScroll: true });
  }
}

function agentRow(agent, item) {
  const running = agent.status === 'Running';
  const active = (agent.activeObjectiveIds || []).map((id) => data.items.find((entry) => entry.id === id)).filter(Boolean);
  const last = data.items.find((entry) => entry.id === agent.objectiveId);
  const tasks = item ? [item] : running ? active : last ? [last] : [];
  return `<article class="agent-row">
    ${avatar(agent)}
    <div class="agent-info">
      <span class="agent-identity"><strong>${safe(agent.name)}</strong>${agent.parentId ? '<span class="agent-role">Subagent</span>' : ''}</span>
      <span class="model">${safe(agent.model || 'Model unavailable')}</span>
      ${tasks.map((task) => running && !item
        ? `<button type="button" class="agent-task agent-task-link" data-objective="${safe(task.id)}" title="${safe(task.title)}">${task.pause ? 'Pause requested · ' : agent.supporting ? 'Supporting · ' : ''}${safe(task.title)}</button>`
        : `<span class="agent-task" title="${safe(task.title)}">${safe(task.title)}</span>`).join('')}
      ${running && !tasks.length ? '<span class="agent-task">No active objective linked</span>' : ''}
    </div>
    <div class="agent-state">
      <span class="agent-status ${running ? 'is-running' : ''}"><i></i>${safe(agent.status)}</span>
      ${timer(agent)}
    </div>
  </article>`;
}

function renderAgents() {
  const running = data.agents.filter((agent) => agent.status === 'Running');
  const other = data.agents.filter((agent) => agent.status !== 'Running');
  $('running-count').textContent = `${running.length} running`;
  $('nav-count').textContent = data.agents.length || '';
  $('agent-list').innerHTML = (running.length ? running : other.slice(0, 3)).map((agent) => agentRow(agent)).join('')
    || '<p class="empty">No agents in this project yet.</p>';
  const directoryEntry = (agent, includeAssignments) => {
    const items = includeAssignments ? data.items.filter((entry) => entry.ownerId === agent.id) : [];
    return `<div class="directory-entry">
      ${agentRow(agent)}
      ${items.length ? `<div class="agent-objectives">${items.map((item) => `<button type="button" class="assignment-link" data-objective="${safe(item.id)}">${safe(item.title)} ${icon('arrow-right')}</button>`).join('')}</div>` : ''}
      <div class="directory-tokens"><span>Latest turn tokens</span><strong>${exactTokens(agent.tokens)}</strong></div>
    </div>`;
  };
  $('agent-directory').innerHTML = `
    <section aria-labelledby="working-agents-heading">
      <h3 class="agent-group-heading" id="working-agents-heading">Working now <span>${running.length}</span></h3>
      ${running.map((agent) => directoryEntry(agent, false)).join('') || '<p class="empty">No agents working right now.</p>'}
    </section>
    ${other.length ? `<section aria-labelledby="other-agents-heading">
      <h3 class="agent-group-heading" id="other-agents-heading">Other agents</h3>
      ${other.map((agent) => directoryEntry(agent, true)).join('')}
    </section>` : ''}`;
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
  const focused = $('detail-content').contains(document.activeElement) ? document.activeElement : null;
  const selection = ['objective-model-custom', 'blocked-reason'].includes(focused?.id)
    ? [focused.selectionStart, focused.selectionEnd] : null;
  const plan = item.subagentPlan;
  const model = modelDraft?.value ?? item.model;
  $('detail-content').innerHTML = `
    <div class="detail-body">
      ${statusBadge(item)}
      <h3>${safe(item.title)}</h3>
      ${item.kind ? `<p>${safe(item.kind)}</p>` : ''}
      ${item.status !== 'complete' && blockedDraft !== null ? `
      <form id="blocked-form" class="blocker-form">
        <label for="blocked-reason">Blocked reason</label>
        <textarea id="blocked-reason" rows="3" required></textarea>
        <div class="objective-actions">
          <button class="detail-action" id="save-blocker" type="submit">${item.blockedReason ? 'Save reason' : 'Mark blocked'}</button>
          <button class="detail-action" id="cancel-blocker" type="button">Cancel</button>
        </div>
      </form>` : item.blockedReason ? `
      <div class="blocker-summary">
        <h4>Blocked reason</h4>
        <p>${safe(item.blockedReason)}</p>
      </div>` : ''}
      <dl>
        <div><dt>Execution order</dt><dd>${item.rank ?? '—'}</dd></div>
        <div><dt>Current state</dt><dd>${safe(item.state)}</dd></div>
        <div><dt>Work time</dt><dd>${timer(item)}</dd></div>
        <div><dt>Tokens used</dt><dd>${exactTokens(item.tokens)}</dd></div>
      </dl>
      <form class="model-form" id="model-form">
        <div class="model-input">
          ${modelControl('objective-model', 'Assigned model', model, 'Use routing', modelDraft?.custom)}
          <div class="model-choice">
            <label for="objective-reasoning">Reasoning level</label>
            <select id="objective-reasoning">${reasoningOptions(modelDraft?.reasoning ?? item.reasoning, 'Use routing', model || data.routing?.default.model)}</select>
          </div>
        </div>
        <button class="detail-action model-save" id="save-model" type="submit">Save settings</button>
      </form>
      ${item.recordedModel ? `<p class="subagent-plan">Previous model entry <strong>${safe(item.recordedModel)}</strong></p>` : ''}
      ${plan && (plan.model || plan.reasoning || plan.hasRules) ? `<p class="subagent-plan">Subagent settings preview
        <strong>${safe(plan.model || 'Agent default')}${plan.reasoning ? ` · ${safe(plan.reasoning)} reasoning` : ''}</strong>
        ${plan.hasRules ? '<span class="subagent-guidance">The agent checks routing rules before delegating.</span>' : ''}
      </p>` : ''}
      ${item.status === 'complete' ? '<div class="objective-actions"><button class="detail-action" id="reopen-objective" type="button">Reopen objective</button></div>' : ''}
      ${item.status !== 'complete' ? `<div class="objective-actions">
        <button class="detail-action" id="pause-objective" type="button" ${item.pause === 'project' ? 'disabled' : ''}>${item.pause ? 'Resume objective' : 'Pause objective'}</button>
        ${blockedDraft === null ? `<button class="detail-action" id="edit-blocker" type="button">${item.blockedReason ? 'Edit reason' : 'Mark blocked'}</button>` : ''}
        ${item.status === 'blocked' ? '<button class="detail-action" id="unblock-objective" type="button">Unblock objective</button>' : ''}
        ${index >= 0 && queue.length > 1 ? `
        <button class="detail-action" id="move-earlier" type="button" data-move="-1" ${index === 0 ? 'disabled' : ''}>Move earlier</button>
        <button class="detail-action" id="move-later" type="button" data-move="1" ${index === queue.length - 1 ? 'disabled' : ''}>Move later</button>
        ` : ''}
      </div>` : ''}
      <h4>Assigned agents</h4>
      <div class="detail-agents">${assignees.map((agent) => agentRow(agent, item)).join('') || '<p>No agent assignment recorded.</p>'}</div>
    </div>`;
  if ($('blocked-reason')) $('blocked-reason').value = blockedDraft;
  if (focused) {
    const replacement = $(focused.id);
    (replacement && !replacement.disabled ? replacement : $('close-details')).focus({ preventScroll: true });
    if (selection) replacement?.setSelectionRange(...selection);
  }
}

function render() {
  const focused = document.activeElement;
  const focusKey = focused?.dataset.filter || focused?.dataset.objective;
  const focusGroup = focusKey ? focused.closest('#metrics, #filters, #objective-rows, #agent-directory, #agent-list') : null;
  renderMetrics();
  renderFilters();
  renderObjectives();
  renderAgents();
  renderUsage();
  $('pause-work').hidden = !data.projectId || typeof data.projectPaused !== 'boolean';
  $('pause-work').textContent = data.projectPaused ? 'Resume project work' : 'Pause project work';
  $('work-pause-notice').hidden = !data.projectPaused;
  $('work-pause-notice').textContent = data.items.some((item) => item.pauseRequested)
    ? 'Pause requested for this project. Running agents can finish their current step and save a checkpoint.'
    : 'Work in this project is paused.';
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
  syncRouting();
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

function modelControl(id, label, value, placeholder, custom = false) {
  const models = data.routingOptions?.models ?? [];
  const useCustom = custom || Boolean(value && !models.some((model) => model.id === value));
  return `<div class="model-choice">
    <label for="${id}">${safe(label)}</label>
    <select id="${id}" data-model-picker>
      <option value="">${safe(placeholder)}</option>
      ${models.map((model) => `<option value="${safe(model.id)}"${!useCustom && model.id === value ? ' selected' : ''}>${safe(model.name)}</option>`).join('')}
      <option data-custom-option value="custom"${useCustom ? ' selected' : ''}>Custom model…</option>
    </select>
    <input id="${id}-custom" aria-label="${safe(label)} custom name" maxlength="120"
      placeholder="Enter a model ID" value="${useCustom ? safe(value) : ''}" ${useCustom ? 'required' : 'hidden'}>
  </div>`;
}

function selectedModel(id) {
  const picker = $(id);
  const custom = picker.selectedOptions[0]?.hasAttribute('data-custom-option') ?? false;
  return { value: custom ? $(`${id}-custom`).value : picker.value, custom };
}

function reasoningOptions(value, placeholder, model, inherited = '') {
  const supported = data.routingOptions.models.find((entry) => entry.id === model)?.reasoning;
  const levels = supported ?? data.routingOptions.reasoning;
  const fallback = inherited && !levels.includes(inherited) ? 'Use model default' : placeholder;
  return `<option value="">${fallback}</option>${levels.map((effort) => (
    `<option value="${safe(effort)}" ${value === effort ? 'selected' : ''}>${safe(effort[0].toUpperCase() + effort.slice(1))}</option>`
  )).join('')}`;
}

function drawRouting(settings) {
  $('routing-default-model-field').innerHTML = modelControl(
    'routing-default-model', 'Model', settings.default.model, 'Use agent default', settings.default.customModel,
  );
  $('routing-default-reasoning').innerHTML = reasoningOptions(settings.default.reasoning, 'Use agent default', settings.default.model);
  $('routing-rules').innerHTML = settings.rules.map((rule, index) => `
    <article class="routing-rule" data-rule="${index}">
      <header class="routing-section-head">
        <h3>Rule ${index + 1}</h3>
        <div class="routing-rule-actions">
          <button class="detail-action" type="button" data-routing-action="earlier" aria-label="Move rule ${index + 1} earlier" ${index === 0 ? 'disabled' : ''}>Move earlier</button>
          <button class="detail-action" type="button" data-routing-action="later" aria-label="Move rule ${index + 1} later" ${index === settings.rules.length - 1 ? 'disabled' : ''}>Move later</button>
          <button class="detail-action" type="button" data-routing-action="remove-rule" aria-label="Remove rule ${index + 1}">Remove rule</button>
        </div>
      </header>
      <label class="routing-condition">Condition
        <textarea data-role="condition" aria-label="Rule ${index + 1} condition" rows="2" maxlength="2000" required
          placeholder="For example, the objective involves a cross-module refactor.">${safe(rule.condition)}</textarea>
      </label>
      <div class="routing-fields">
        ${modelControl(`routing-rule-model-${index}`, `Rule ${index + 1} model`, rule.model, 'Use project default', rule.customModel)}
        <label>Reasoning level<select data-role="reasoning" aria-label="Rule ${index + 1} reasoning level">${reasoningOptions(rule.reasoning, 'Use project default', rule.model || settings.default.model, $('routing-default-reasoning').value)}</select></label>
      </div>
    </article>`).join('');
  $('routing-form').querySelector('[data-routing-action="add-rule"]').disabled = settings.rules.length >= 20;
}

function syncRouting(force = false) {
  const settings = data.routing;
  $('routing-form').hidden = !settings;
  $('routing-empty').hidden = !!settings;
  if (!settings) return;
  const projectChanged = routingProject !== data.projectId;
  const catalog = JSON.stringify(data.routingOptions.models);
  if (projectChanged || force || (!routingDirty && (routingRevision !== settings.revision || catalog !== routingCatalog))) {
    routingProject = data.projectId;
    routingRevision = settings.revision;
    routingCatalog = catalog;
    routingDirty = false;
    if (projectChanged) showRoutingFeedback('');
    drawRouting(settings);
  }
}

function routingDraft() {
  const defaults = selectedModel('routing-default-model');
  return {
    revision: routingRevision,
    default: {
      model: defaults.value,
      customModel: defaults.custom,
      reasoning: $('routing-default-reasoning').value,
    },
    rules: [...$('routing-rules').querySelectorAll('[data-rule]')].map((element) => {
      const model = selectedModel(`routing-rule-model-${element.dataset.rule}`);
      return {
        model: model.value,
        customModel: model.custom,
        reasoning: element.querySelector('[data-role="reasoning"]').value,
        condition: element.querySelector('[data-role="condition"]').value,
      };
    }),
  };
}

function updateReasoningMenus() {
  const defaults = $('routing-default-reasoning');
  const defaultModel = selectedModel('routing-default-model').value;
  defaults.innerHTML = reasoningOptions(defaults.value, 'Use agent default', defaultModel);
  $('routing-rules').querySelectorAll('[data-rule]').forEach((rule) => {
    const select = rule.querySelector('[data-role="reasoning"]');
    const model = selectedModel(`routing-rule-model-${rule.dataset.rule}`).value || defaultModel;
    select.innerHTML = reasoningOptions(select.value, 'Use project default', model, defaults.value);
  });
}

function showRoutingFeedback(message, error = false) {
  $('routing-feedback').textContent = message;
  $('routing-feedback').classList.toggle('is-error', error);
}

function editRoutingDraft(button) {
  const action = button.dataset.routingAction;
  if (action === 'reload') {
    syncRouting(true);
    showRoutingFeedback('');
    refresh();
    return;
  }
  const settings = routingDraft();
  const index = Number(button.closest('[data-rule]')?.dataset.rule);
  const rule = settings.rules[index];
  if (action === 'add-rule') settings.rules.push({ model: '', reasoning: '', condition: '' });
  if (action === 'remove-rule') settings.rules.splice(index, 1);
  if (action === 'earlier' || action === 'later') {
    const sibling = index + (action === 'earlier' ? -1 : 1);
    settings.rules.splice(index, 1);
    settings.rules.splice(sibling, 0, rule);
  }
  routingDirty = true;
  showRoutingFeedback('');
  drawRouting(settings);
  if (action === 'add-rule') $('routing-rules').lastElementChild.querySelector('[data-role="condition"]').focus();
}

async function saveRouting(event) {
  event.preventDefault();
  if (!data.routing || editing) return;
  const draft = routingDraft();
  const fields = $('routing-form').querySelector('fieldset');
  request++;
  updating = false;
  editing = true;
  renderRefresh();
  fields.disabled = true;
  $('project').disabled = true;
  $('pause-work').disabled = true;
  showRoutingFeedback('Saving…');
  try {
    const response = await fetch('/api/routing', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...draft, project: data.projectId }),
      signal: AbortSignal.timeout(10000),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message);
    data.routing = result.routing;
    syncRouting(true);
    showRoutingFeedback('Settings saved.');
  } catch (error) {
    showRoutingFeedback(error.message, true);
  } finally {
    fields.disabled = false;
    $('project').disabled = false;
    $('pause-work').disabled = false;
    editing = false;
    liveSnapshot = '';
    refresh();
  }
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
  $('pause-work').disabled = true;
  $('details').setAttribute('aria-busy', 'true');
  if ($('objective-model')) $('objective-model').disabled = true;
  if ($('objective-reasoning')) $('objective-reasoning').disabled = true;
  if ($('objective-model-custom')) $('objective-model-custom').readOnly = true;
  if ($('blocked-reason')) $('blocked-reason').readOnly = true;
  if ($('save-blocker')) $('save-blocker').disabled = true;
  showDetailNotice('');
  showNotice('');
  $('action-status').textContent = '';
  try {
    const response = await fetch(id === null ? '/api/work' : '/api/objectives', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, project: projectId, id, ...fields }),
      signal: AbortSignal.timeout(10000),
    });
    const result = await response.json();
    if (!response.ok) {
      if (action === 'settings' && response.status === 409) modelDraft = null;
      throw new Error(result.message);
    }
    if (action === 'settings') modelDraft = null;
    if (action === 'block' || action === 'unblock') blockedDraft = null;
    $('action-status').textContent = {
      settings: 'Objective settings saved.', reorder: 'Queue order saved.', reopen: 'Objective returned to the queue.',
      block: 'Blocked reason saved.', unblock: 'Objective returned to the queue.',
      'priority-label': 'Priority label saved.',
      pause: id === null ? 'Project pause requested.' : 'Objective pause requested.',
      resume: id === null ? 'Project work resumed.' : 'Objective resumed.',
    }[action];
    return true;
  } catch (error) {
    if (inDetails && $('details').open) showDetailNotice(error.message);
    else {
      editError = error.message;
      showNotice(editError);
    }
    return false;
  } finally {
    editing = false;
    $('project').disabled = false;
    $('pause-work').disabled = false;
    $('details').removeAttribute('aria-busy');
    if ($('objective-model')) $('objective-model').disabled = false;
    if ($('objective-reasoning')) $('objective-reasoning').disabled = false;
    if ($('objective-model-custom')) $('objective-model-custom').readOnly = false;
    if ($('blocked-reason')) $('blocked-reason').readOnly = false;
    if ($('save-blocker')) $('save-blocker').disabled = false;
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
  const requested = location.hash.slice(1);
  const view = requested === 'agents' || requested === 'routing' ? requested : 'overview';
  document.querySelectorAll('[data-view]').forEach((link) => {
    if (link.dataset.view === view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  ['overview', 'agents', 'routing'].forEach((id) => { $(id).hidden = id !== view; });
  $('crumb').textContent = { overview: 'Overview', agents: 'Agents', routing: 'Routing' }[view];
  $('page-title').textContent = { overview: 'Agent dashboard', agents: 'Agents', routing: 'Subagent routing' }[view];
  $('page-description').textContent = {
    overview: 'Monitor objectives, execution order, and agent activity.',
    agents: 'See what each agent is working on and which model it uses.',
    routing: 'Set subagent defaults and write conditions for routing rules.',
  }[view];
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
    blockedDraft = null;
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

$('objective-rows').addEventListener('change', async (event) => {
  const control = event.target.closest('select[data-priority-objective]');
  if (!control) return;
  const item = data.items.find((entry) => entry.id === control.dataset.priorityObjective);
  if (!item) return;
  const saved = await updateObjective('priority-label', item.id, {
    priorityLabel: control.value,
    previousPriorityLabel: item.priorityLabel,
  });
  if (!saved && control.isConnected) control.value = item.priorityLabel ?? '';
});

$('detail-content').addEventListener('input', (event) => {
  const target = event.target.id;
  if (target === 'blocked-reason') {
    blockedDraft = event.target.value;
    event.target.setCustomValidity('');
    return;
  }
  if (!['objective-model', 'objective-model-custom', 'objective-reasoning'].includes(target)) return;
  const item = data.items.find((entry) => entry.id === selectedItem);
  if (!item) return;
  const model = selectedModel('objective-model');
  const reasoning = $('objective-reasoning');
  if (target !== 'objective-reasoning') {
    reasoning.innerHTML = reasoningOptions(reasoning.value, 'Use routing', model.value || data.routing?.default.model);
  }
  modelDraft = {
    ...model,
    reasoning: reasoning.value,
    previousModel: modelDraft ? modelDraft.previousModel : item.model,
    previousReasoning: modelDraft ? modelDraft.previousReasoning : item.reasoning,
  };
});
$('detail-content').addEventListener('submit', (event) => {
  if (event.target.id === 'blocked-form') {
    event.preventDefault();
    const field = $('blocked-reason');
    if (!field.value.trim()) {
      field.setCustomValidity('Enter a blocked reason.');
      field.reportValidity();
      return;
    }
    updateObjective('block', selectedItem, { reason: field.value.trim() });
    return;
  }
  if (event.target.id !== 'model-form') return;
  event.preventDefault();
  if (!modelDraft) return;
  updateObjective('settings', selectedItem, {
    model: modelDraft.value,
    previousModel: modelDraft.previousModel,
    reasoning: modelDraft.reasoning,
    previousReasoning: modelDraft.previousReasoning,
  });
});
$('detail-content').addEventListener('click', (event) => {
  if (event.target.id === 'edit-blocker' || event.target.id === 'cancel-blocker') {
    const item = data.items.find((entry) => entry.id === selectedItem);
    if (!item || editing) return;
    blockedDraft = event.target.id === 'edit-blocker' ? item.blockedReason || '' : null;
    renderDetails(item);
    (blockedDraft === null ? $('edit-blocker') : $('blocked-reason'))?.focus();
  }
  if (event.target.id === 'unblock-objective') updateObjective('unblock', selectedItem);
  if (event.target.id === 'reopen-objective') updateObjective('reopen', selectedItem);
  if (event.target.id === 'pause-objective') {
    const item = data.items.find((entry) => entry.id === selectedItem);
    if (item) updateObjective(item.pause ? 'resume' : 'pause', item.id);
  }
  const direction = Number(event.target.dataset.move);
  if (!direction) return;
  const queue = data.items.filter((item) => item.status === 'queued');
  const target = queue[queue.findIndex((item) => item.id === selectedItem) + direction];
  if (target) updateObjective('reorder', selectedItem, { target: target.id, position: direction < 0 ? 'before' : 'after' });
});

$('routing-form').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-routing-action]');
  if (button) editRoutingDraft(button);
});
$('routing-form').addEventListener('input', (event) => {
  routingDirty = true;
  showRoutingFeedback('');
  if (event.target.matches('.model-choice input')) updateReasoningMenus();
});
$('routing-form').addEventListener('submit', saveRouting);

document.addEventListener('change', (event) => {
  const picker = event.target;
  if (!picker.matches('[data-model-picker]')) return;
  const field = $(`${picker.id}-custom`);
  const { custom } = selectedModel(picker.id);
  field.hidden = !custom;
  field.required = custom;
  if ($('routing-form').contains(picker)) updateReasoningMenus();
  if (custom) field.focus();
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
$('pause-work').addEventListener('click', () => updateObjective(data.projectPaused ? 'resume' : 'pause', null));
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
    const replacement = [...document.querySelectorAll('button[data-objective]')].find(
      (button) => button.dataset.objective === selectedItem && button.getClientRects().length,
    );
    (replacement || $('refresh')).focus();
  }
  selectedItem = null;
  returnFocus = null;
  modelDraft = null;
  blockedDraft = null;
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
