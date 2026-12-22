'use strict';

const $ = id => document.getElementById(id);
const states = {ready: t('待发起'), active: t('协作中'), paused: t('已暂停'), done: t('已结束'), error: t('异常')};
const senders = {codex: 'Codex', gemini: 'Antigravity', web: t('Gemini App'), user: t('我'), system: t('双向桥')};
const editor = $('editor');
let state, selected, busy = false, connected = false, requestId = 0, toastTimer;
let pairsKey, detailKey, eventsKey;
let reading = false;

function el(tag, css, text) {
  const node = document.createElement(tag);
  if (css) node.className = css;
  if (text != null) node.textContent = text;
  return node;
}

function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const use = document.createElementNS(ns, 'use');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', '#' + name);
  svg.append(use);
  return svg;
}

function notify(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4000);
}

let panelKey = '';
try { panelKey = sessionStorage.getItem('aridge.panel') || ''; } catch {}
async function unlock() {
  const ticket = /^#unlock=([a-f0-9]{64})$/.exec(location.hash);
  if (!ticket) return;
  history.replaceState(null, '', location.pathname);
  const data = await api('unlock', {ticket:ticket[1]});
  panelKey = data.key;
  try { sessionStorage.setItem('aridge.panel', panelKey); } catch {}
}

async function api(path, body) {
  const options = {cache: 'no-store'};
  if (body) {
    options.method = 'POST';
    options.headers = {'Content-Type': 'application/json', 'X-Bridge': '1'};
    options.body = JSON.stringify(body);
  } else {
    options.signal = AbortSignal.timeout(12000);
  }
  options.redirect = 'error';
  options.credentials = 'omit';
  if (panelKey) options.headers = {...options.headers, 'X-Aridge-Key':panelKey};
  const response = await fetch('/api/' + path, options);
  if (response.status === 403) {
    panelKey = '';
    try { sessionStorage.removeItem('aridge.panel'); } catch {}
  }
  const data = await response.json();
  if (!response.ok || data.error) throw new Error(serviceText(data.error) || t('请求失败 · ') + response.status);
  return data;
}

function showService(ok, message) {
  connected = ok;
  $('service').className = ok ? 'service online' : 'service lost';
  $('service').lastElementChild.textContent = ok ? t('本机服务在线') : t('服务离线');
  $('offline').hidden = ok;
  $('offline').textContent = ok ? '' : t('无法获取最新状态，正在重连。') + (state ? t('当前显示上次读取的结果。') : '') + message;
  if (!ok && !state) {
    $('empty-title').textContent = t('尚未连接本机服务');
    $('empty-detail').textContent = t('请检查双向桥后台进程是否已启动。');
    $('summary').textContent = t('等待重新连接');
    for (const host of ['codex', 'gemini', 'web']) {
      $('host-' + host).querySelector('.quota').textContent = t('额度请在客户端查看');
      $('host-' + host).querySelector('.host-status').textContent = t('未知');
    }
  }
  updateControls();
}

function updateControls() {
  $('refresh-btn').disabled = busy;
  $('new-pair').disabled = busy || !connected;
  $('next-step').disabled = busy || !connected;
  $('agent-routing').disabled = busy || !connected || state.pairs.some(p => ['active','paused'].includes(p.state));
  $('stop-all').disabled = busy || !connected || !state.pairs.some(p => ['active','paused','error'].includes(p.state));
  for (const button of $('pair').querySelectorAll('button')) button.disabled = busy || !connected;
  for (const mode of $('pair').querySelectorAll('.mode-switch')) mode.disabled = busy || !connected;
  $('submit').disabled = busy || !connected || editor.dataset.loading === 'true';
  $('close-dialog').disabled = $('cancel').disabled = busy;
}

async function load() {
  if (!panelKey) {
    if (state) { location.reload(); return; }
    showService(false, t('请从安装包运行 Open-Aridge.cmd 解锁此页。'));
    $('empty-title').textContent = t('管理页已锁定');
    $('empty-detail').textContent = t('请从安装包运行 Open-Aridge.cmd 解锁此页。');
    $('service').lastElementChild.textContent = t('管理页已锁定');
    $('summary').textContent = t('等待解锁');
    $('offline').hidden = true;
    return;
  }
  const id = ++requestId;
  reading = true;
  try {
    const data = await api('state');
    if (id !== requestId) return;
    state = data;
    render();
    showService(true);
  } catch (error) {
    if (id === requestId) showService(false, error.message);
  } finally {
    if (id === requestId) reading = false;
  }
}

function renderHost(name) {
  const host = state.hosts[name];
  const root = $('host-' + name);
  root.className = host.ok ? 'healthy' : 'attention';
  root.querySelector('.host-status').textContent = host.ok ? t('客户端投递') : t('暂不可用');
  root.querySelector('.quota').textContent = serviceText(host.quota) || t('额度请在客户端查看');
  root.querySelector('.detail').textContent = serviceText(host.detail);
}

function statusTag(status) {
  const tag = el('span', 'tag ' + status, states[status]);
  tag.prepend(el('span', 'dot'));
  return tag;
}

function threadLabel(pair, host, full) {
  const name = pair[host + '_title'] || (host === 'web' ? pair.web_id : t('未命名对话'));
  const id = pair[host + '_id'];
  const node = el('div', 'thread ' + host);
  node.title = name + ' · ' + id;
  const label = el('span', 'thread-name', name);
  const caption = el('div', 'caption');
  caption.append(icon(host), full ? (host === 'web' ? 'Gemini Web' : senders[host]) : '');
  if (full) caption.append(el('span', 'short-id', id.slice(0, 8)));
  node.append(caption, label);
  return node;
}

function pairCard(pair) {
  const button = el('button', 'pair-card');
  button.type = 'button';
  button.setAttribute('aria-pressed', selected === pair.id ? 'true' : 'false');
  const heading = el('div', 'pair-row');
  heading.append(el('strong', '', pair.name), statusTag(pair.warning ? 'error' : pair.state));
  button.append(heading, threadLabel(pair, 'codex'), threadLabel(pair, 'gemini'));
  if (pair.web_id) button.append(threadLabel(pair, 'web'));
  button.addEventListener('click', () => {
    selected = pair.id;
    try { sessionStorage.setItem('aridge.pair',selected); } catch {}
    render();
    updateControls();
    $('pairs').querySelector('[aria-pressed="true"]').focus({preventScroll: true});
  });
  return button;
}

function actionButton(pair, action, title, glyph, css) {
  const button = el('button', css, title);
  button.prepend(icon(glyph));
  button.addEventListener('click', () => {
    if (action === 'start') openStart(pair);
    else if (['pause', 'resume'].includes(action)) submit({action, id: pair.id});
    else confirmAction(action, pair);
  });
  return button;
}

function chatMode(pair) {
  const group = el('div', 'chat-mode');
  const label = el('label', '', t('允许在原对话中发起协作'));
  const input = el('input', 'mode-switch');
  input.type = 'checkbox';
  input.name = 'chat_enabled';
  input.checked = pair ? !!pair.chat_enabled : true;
  label.append(input);
  group.append(label);
  const disclosure = t('仅在本机检查配对后新增的消息，识别明确的协作请求。普通聊天不会转发。');
  if (!pair) {
    group.append(el('small', '', disclosure));
    return group;
  }
  input.setAttribute('role', 'switch');
  input.addEventListener('change', () => {
    const enabled = input.checked;
    input.checked = !enabled;
    submit({action: 'chat_mode', id: pair.id, chat_enabled: enabled});
  });
  const hint = el('small', '', !input.checked ? t('开启后，') + disclosure :
    state.agent_routing ? t('智能体选择本组收件人，无需重复提供对话名。') :
    t('直接告诉助手你想听听对方的看法。已约好讨论时，说「那就开始吧」即可。'));
  group.append(hint);
  group.append(el('strong', '', pair.gemini_model ? t('下次投递使用 ') + pair.gemini_model : t('尚未确认 Gemini 档位，暂停向该端投递')));
  const source = pair.selector ? t('已记录 ') + pair.selector + ' · ' + pair.selected_at : t('暂无界面记录，沿用本对话手动发言档位');
  group.append(el('small', '', source + t('。切换后请在前台停留约一秒。读取组件 ') + serviceText(state.reader_status)));
  return group;
}

function renderPair(pair) {
  const header = el('div', 'pair-head');
  const name = el('div', 'pair-row');
  name.append(el('h2', '', pair.name), statusTag(pair.state));
  const controls = el('div', 'controls');
  const idle = ['done', 'ready'].includes(pair.state);
  if (idle) {
    controls.append(actionButton(pair, 'remove', t('解绑'), 'unlink', 'quiet'));
    controls.append(actionButton(pair, 'start', t('从这里发起'), 'play', 'secondary'));
  } else {
    if (pair.state === 'active') controls.append(actionButton(pair, 'pause', t('暂停'), 'pause'));
    if (pair.state === 'paused') controls.append(actionButton(pair, 'resume', t('继续'), 'play', 'primary'));
    controls.append(actionButton(pair, 'stop', t('停止'), 'stop', 'danger'));
  }
  header.append(name, controls);
  const link = el('div', 'link');
  const connector = el('div', 'connector');
  connector.append(icon('switch'));
  link.append(threadLabel(pair, 'codex', true), connector, threadLabel(pair, 'gemini', true));
  const status = el('div', 'transfer');
  const meter = el('progress');
  meter.max = pair.limit;
  meter.value = pair.count;
  meter.setAttribute('aria-label', t('本次已转发条数'));
  const count = el('span', 'count', t('已转发 '));
  count.append(el('b', '', pair.count), ' / ' + pair.limit + t(' 条'));
  const label = pair.stage ? serviceText(pair.stage) + ' · ' : '';
  const detail = el('p', pair.state === 'error' || pair.warning ? 'warning' : '',
    label + (serviceText(pair.warning || pair.detail) || states[pair.state]));
  detail.setAttribute('role', pair.warning || pair.state === 'error' ? 'alert' : 'status');
  status.append(count, meter, detail);
  $('pair').replaceChildren(header, link);
  if (idle) $('pair').append(chatMode(pair));
  else if (pair.chat_enabled && pair.state !== 'error') {
    const hint = el('small', 'stop-help', t('要结束本次协作，可在原对话单独发送 '));
    hint.append(el('code', '', t('@双向桥 停止')), t('。'));
    $('pair').append(hint);
  }
  const extra = el('div','web-peer');
  const caption = pair.web_id ? (pair.web_title ? pair.web_title + ' · …' + pair.web_id.slice(-6) : pair.web_id) + ' · ' + (pair.web_model || t('跟随网页'))
      + (pair.web_actual ? t(' · 上次使用 ') + pair.web_actual : '') : t('未加入当前配对');
  extra.append(icon('web'), el('strong','',t('Gemini 网页端')), el('span','peer-caption',caption));
  if (idle) {
    const button = el('button','secondary',pair.web_id?t('管理网页对话'):t('添加网页对话'));
    button.onclick = () => openWeb(pair);
    extra.append(button);
  }
  $('pair').append(extra);
  if (pair.web_id && idle) $('pair').append(reviewMode(pair, caption));
  else if(pair.requested_by) {
    const who = pair.requested_by==='gemini'?'Antigravity':'Codex';
    $('pair').append(el('small','stop-help',who+' → Gemini Web → '+who+' · '+t('独立复核')));
  }
  $('pair').append(status);
}

function reviewMode(pair, caption) {
  const group = el('div','chat-mode review-mode');
  const label = el('label','',t('允许模型自主邀请网页复核'));
  const toggle = el('input','mode-switch');
  toggle.type = 'checkbox';
  toggle.setAttribute('role','switch');
  toggle.checked = !!pair.auto_review;
  toggle.onchange = () => {
    const enable = toggle.checked;
    toggle.checked = !enable;
    if (!enable) return submit({action:'review_mode',id:pair.id,web_id:pair.web_id,auto_review:false});
    openDialog('review_mode',t('授权独立复核'),t('接收任务的助手可以自行整理并提交摘要。网页看不到本地项目，意见先回到邀请方。'),t('确认开启'),pair);
    $('fields').append(el('strong','',caption));
    const hidden = el('input');
    hidden.type = 'hidden'; hidden.name = 'web_id'; hidden.value = pair.web_id;
    $('fields').append(hidden);
    addLimit(Math.max(4,pair.limit),4);
  };
  label.append(toggle);
  group.append(label,el('small','',t('只发摘要，每轮最多一次。网页意见由邀请方综合后再回复。')));
  if(pair.auto_review && pair.limit<4) group.append(el('small','',t('当前上限不足 4 条，本轮不会自主邀请。')));
  return group;
}

function eventRow(event) {
  const source = Object.hasOwn(senders, event.source) ? event.source : 'system';
  const row = el('li', source);
  const mark = el('div', 'avatar');
  mark.append(icon(source));
  const bubble = el('div', 'entry');
  const heading = el('div', 'event-head');
  heading.append(el('strong', '', senders[source]), el('span', 'event-status', serviceText(event.status)), el('time', '', event.time));
  bubble.append(heading, el('p', '', source === 'system' ? serviceText(event.text) : event.text));
  row.append(mark, bubble);
  return row;
}

function render() {
  renderHost('codex');
  renderHost('gemini');
  const web = $('host-web');
  const linked = state.pairs.filter(p => p.web_id).length;
  web.className = state.web_online ? 'healthy' : '';
  web.querySelector('.host-status').textContent = state.web_online ? t('扩展在线') : t('扩展离线');
  web.querySelector('.quota').textContent = linked ? t('已绑定组数 · ') + linked : t('可选第三端');
  web.querySelector('.detail').textContent = state.web_online ?
    t('Chrome 扩展 ') + (state.web_version || '') + ' · ' + t('登录状态请在网页确认') : t('双向协作不需要网页扩展');
  const update = {
    manual: t('请在 chrome://extensions 重新加载一次 Aridge'),
    waiting: t('等待协作和列表查询结束后自动重载'),
    reloading: t('正在重载扩展，等待新版连接'),
    failed: t('重载未确认，请在 chrome://extensions 手动重新加载'),
    files: t('无法核对扩展安装文件，请重新运行安装程序')
  }[state.web_update];
  if (update) {
    web.querySelector('.detail').textContent = update;
    web.className = ['waiting','reloading'].includes(state.web_update) ? '' : 'warning';
  }
  const running = state.pairs.filter(p => p.state === 'active').length;
  $('summary').textContent = running ? running + t(' 组协作中') : t('当前无运行中的协作');
  document.querySelector('.crossing').classList.toggle('live', running > 0);
  $('agent-routing').checked = !!state.agent_routing;
  $('version').textContent = state.version;
  $('total').textContent = state.pairs.length;
  $('workspace').hidden = !state.pairs.length;
  $('empty').hidden = true;
  $('welcome').hidden = !!state.pairs.length;
  if (!state.pairs.length) {
    selected = pairsKey = detailKey = eventsKey = null;
    $('pairs').replaceChildren();
    $('pair').replaceChildren();
    $('events').replaceChildren();
    return;
  }
  if (!selected) { try { selected=sessionStorage.getItem('aridge.pair'); } catch {} }
  const pair = state.pairs.find(p => p.id === selected) || state.pairs[0];
  selected = pair.id;
  const list = JSON.stringify([selected, state.pairs.map(p => [p.id,p.name,p.codex_title,p.gemini_title,p.web_id,p.web_title,p.state,!!p.warning])]);
  if (list !== pairsKey) {
    pairsKey = list;
    $('pairs').replaceChildren(...state.pairs.map(pairCard));
  }
  const key = JSON.stringify([pair, state.reader_status, state.web_online, state.web_version, state.agent_routing]);
  if (key !== detailKey) {
    detailKey = key;
    renderPair(pair);
  }
  const events = state.events.filter(item => item.pair_id === pair.id);
  const log = JSON.stringify(events);
  if (log !== eventsKey) {
    eventsKey = log;
    $('timeline-info').hidden = !events.length;
    if (events.length) $('events').replaceChildren(...events.map(eventRow));
    else $('events').replaceChildren(el('li', 'no-events', t('尚无通信记录。开启协作后，你可以在这里查看任务与回复。')));
  }
}

function openDialog(action, title, description, submitText, pair, loading = false) {
  editor.dataset.action = action;
  editor.dataset.pair = pair?.id || '';
  editor.dataset.loading = String(loading);
  $('dialog-title').textContent = title;
  $('dialog-desc').textContent = description;
  $('submit').className = ['stop','stop_all','remove'].includes(action) ? 'destructive' : 'primary';
  $('submit').textContent = submitText;
  $('form-error').hidden = true;
  $('fields').replaceChildren();
  updateControls();
  editor.showModal();
}

function field(label, name, input) {
  const container = el('div', 'field');
  const caption = el('label', '', label);
  caption.htmlFor = input.id = name;
  input.name = name;
  input.required = true;
  container.append(caption, input);
  $('fields').append(container);
  return container;
}

function addLimit(value, min=2) {
  const limit = el('input');
  limit.type = 'number';
  limit.min = String(min);
  limit.max = '40';
  limit.value = value;
  const group = field(t('转发上限'), 'limit', limit);
  group.classList.add('limit');
  group.append(el('small','',min===4 ? t('4–40 条，包含网页往返与最终回复。') : t('2–40 条，包含首条任务，双方合计。可提前结束。')));
}

function addChoices(name, label, choices) {
  const select = el('select');
  const container = field(label + t(' 对话'), name + '_id', select);
  const hint = el('small', 'id-hint');
  container.append(hint);
  const search = el('input', 'search');
  search.type = 'search';
  search.setAttribute('aria-label', t('搜索') + label + t('对话'));
  search.placeholder = t('搜索标题或 ID');
  const updateHint = () => { hint.textContent = select.value ? 'ID  ' + select.value : ''; };
  const paired = new Set(state.pairs.map(pair => pair[name + '_id']));
  select.addEventListener('change', updateHint);
  function filter() {
    const query = search.value.trim().toLowerCase();
    const hits = choices.filter(c => (c.title + ' ' + c.id).toLowerCase().includes(query));
    let placeholder = hits.length ? t('选择对话') : t('没有匹配的对话');
    if (!choices.length) placeholder = t('未找到可配对的对话');
    select.replaceChildren(new Option(placeholder, ''));
    for (const item of hits) {
      const prefix = paired.has(item.id) ? t('已配对 · ') : '';
      const option = new Option(prefix + (item.title || t('未命名对话')) + ' · ' + item.id.slice(0, 8), item.id);
      option.disabled = paired.has(item.id);
      select.add(option);
    }
    updateHint();
  }
  if (choices.length > 8) {
    const box = el('div', 'filter');
    box.append(icon('search'), search);
    container.prepend(box);
    search.addEventListener('input', filter);
  }
  filter();
}

let optionRequest = 0;
async function openPair() {
  const request = ++optionRequest;
  openDialog('pair', t('新建配对'), t('配对不会发送消息。先选择两个桌面端，建立配对后可添加 Gemini 网页对话。'), t('建立配对'), null, true);
  $('fields').append(el('p', 'waiting', t('正在获取对话列表…')));
  try {
    const options = await api('options');
    if (!editor.open || request !== optionRequest) return;
    $('fields').replaceChildren();
    const name = el('input');
    name.maxLength = 60;
    name.placeholder = t('为这组协作取个名称');
    field(t('配对名称'), 'name', name);
    addChoices('codex', 'Codex', options.codex);
    addChoices('gemini', 'Antigravity', options.gemini);
    addLimit(10);
    $('fields').append(chatMode());
    name.focus();
    if (!options.codex.length || !options.gemini.length) {
      formError(t('两端都需要有可选对话。在客户端创建后，请重新打开此窗口。'));
      return;
    }
    editor.dataset.loading = 'false';
    updateControls();
  } catch (error) {
    if (!editor.open || request !== optionRequest) return;
    $('fields').replaceChildren();
    formError(t('无法获取对话列表。') + error.message);
  }
}

function openWeb(pair) {
  openDialog('web_config',t('Gemini 网页端'),t('仅在明确邀请网页参与时转发。请在 Chrome 保持登录，目标标签放在后台。'),t('保存'),pair);
  const link = el('input');
  link.placeholder = 'https://gemini.google.com/app/…';
  if (pair.web_id) link.value = 'https://gemini.google.com/app/'+pair.web_id;
  const search = el('input');
  search.type='search';
  search.placeholder=t('输入标题筛选，或直接按名称配对');
  const group=field(t('选择 Gemini 网页对话'),'web_title',search);
  search.required=false;
  const list=el('select');
  list.setAttribute('aria-label',t('网页对话列表'));
  const status=el('small','catalog-status','');
  status.setAttribute('role','status');
  const refresh=el('button','quiet',t('刷新列表'));
  refresh.type='button';
  group.append(list,status,refresh);
  field(t('对话链接或 ID（也可直接粘贴）'),'web',link);
  link.required=false;
  let rows=[];
  function filter() {
    const q=search.value.trim().toLowerCase();
    const matches=rows.filter(r=>r.title.toLowerCase().includes(q) || r.id.includes(q));
    list.replaceChildren(new Option(matches.length?t('选择一条对话 · ')+matches.length+t(' 项'):t('没有匹配的对话'),''));
    for(const r of matches)list.add(new Option(r.title+' · …'+r.id.slice(-8),r.id));
    list.disabled=!matches.length;
  }
  search.oninput=()=>{link.value='';filter();};
  list.onchange=()=>{
    const row=rows.find(r=>r.id===list.value);
    search.value=row?.title || '';
    link.value=row?.id || '';
  };
  link.oninput=()=>{search.value='';filter();};
  refresh.onclick=async()=>{
    refresh.disabled=true;
    status.textContent=t('正在读取 Gemini 侧栏…');
    try {
      const data=await api('action',{action:'web_catalog'});
      if(!group.isConnected)return;
      rows=data.rows;
      filter();
      status.textContent=t('已读取 ')+rows.length+(isEnglish?(rows.length===1?' chat':' chats'):' 条')+(data.partial?t('，仅显示部分结果'):t(' · 仅限侧栏已加载的对话'));
    } catch(error) {
      rows=[];filter();status.textContent=error.message;
    } finally {refresh.disabled=false;}
  };
  refresh.click();
  const model = el('input');
  model.value = pair.web_model || '';
  model.placeholder = t('留空跟随网页，或填写网页显示名');
  field(t('网页模型（可选）'),'model',model);
  model.required = false;
  if (pair.web_id) {
    const remove = el('button','quiet',t('仅移除 Gemini App'));
    remove.type = 'button';
    remove.onclick = () => submit({action:'web_config',id:pair.id,web:'off'});
    $('fields').append(remove);
  }
  search.focus();
}

function openStart(pair) {
  openDialog('start', t('从这里发起协作'), t('将任务交给「') + pair.name + t('」。双方可以互相委托任务，并自行决定何时结束。'), t('发起协作'), pair);
  const task = el('textarea');
  task.placeholder = t('描述目标、分工和停止条件…');
  task.rows = 5;
  field(t('协作任务'), 'task', task);
  const first = el('select');
  first.add(new Option('Codex', 'codex'));
  first.add(new Option('Antigravity', 'gemini'));
  if (pair.web_id) {
    first.add(new Option(t('Gemini App → Codex'), 'web'));
    first.add(new Option(t('三方 · Antigravity → Gemini App → Codex'), 'team'));
    first.onchange = () => {
      $('limit').min = first.value === 'team' ? '3' : '2';
      $('limit').parentElement.querySelector('small').textContent = first.value==='team' ? t('3–40 条，包含三方投递。') : t('2–40 条，包含首条任务，双方合计。可提前结束。');
      if (first.value === 'team' && Number($('limit').value)<3) $('limit').value = '3';
    };
  }
  field(t('由谁先开始'), 'first', first);
  addLimit(pair.limit);
  task.focus();
}

function confirmAction(action, pair) {
  const name = t('「') + pair?.name + t('」');
  const copy = {
    stop: [t('停止协作'), t('停止') + (isEnglish?' ':'') + name + t('的后续转发。已经交给客户端的任务可能继续执行。'), t('确认停止')],
    stop_all: [t('停止全部协作'), t('所有配对将停止转发。已经交给客户端的任务可能继续执行。'), t('全部停止')],
    remove: [t('解除配对'), t('解除') + name + t('并删除双向桥中这组配对的通信记录。两个客户端中的原对话都会保留。'), t('确认解绑')]
  };
  openDialog(action, ...copy[action], pair);
  $('cancel').focus();
}

function formError(message) {
  $('form-error').textContent = message;
  $('form-error').hidden = false;
}

async function submit(data) {
  if (busy || !connected) return;
  busy = true;
  requestId++;
  const action = data.action;
  updateControls();
  try {
    const receipt=await api('action', data);
    if(receipt.status==='choose'){
      formError(t('未修改绑定。请从列表确认对话或补全名称。'));
      return;
    }
    editor.close();
    await load();
    if (action === 'pair') {
      const created = state.pairs.find(p => p.codex_id === data.codex_id && p.gemini_id === data.gemini_id);
      if (created) { selected = created.id; render(); }
    }
    notify({agent_routing:data.enabled?t('已开启智能体指定收件人'):t('已恢复兼容模式'),review_mode:data.auto_review?t('已允许按需邀请网页复核'):t('已关闭自主复核'), pair:t('配对已建立'), chat_mode:data.chat_enabled ? t('已允许从原对话发起') : t('已关闭从原对话发起'),
      web_config:t('已更新 Gemini App 设置'), start:t('已提交协作任务'), pause:t('已暂停'), resume:t('已继续'), stop:t('已停止转发'),
      stop_all:t('已停止全部转发'), remove:t('已解除配对')}[action]);
  } catch (error) {
    const message = error instanceof TypeError ? t('请求中断，请先核对最新状态再操作。') : error.message;
    if (editor.open) formError(message);
    else notify(message);
    await load();
  } finally {
    busy = false;
    updateControls();
  }
}

$('guide').querySelector('.tips').before($('welcome').querySelector('.steps').cloneNode(true));
$('open-guide').addEventListener('click', () => $('guide').showModal());
$('close-guide').addEventListener('click', () => $('guide').close());
$('next-step').addEventListener('click', openPair);
$('new-pair').addEventListener('click', openPair);
$('refresh-btn').addEventListener('click', async () => {
  $('refresh-btn').classList.add('spinning');
  await load();
  $('refresh-btn').classList.remove('spinning');
});
$('agent-routing').addEventListener('change', event => {
  const enabled = event.target.checked;
  event.target.checked = !enabled;
  submit({action:'agent_routing',enabled});
});
$('stop-all').addEventListener('click', () => confirmAction('stop_all'));
for (const id of ['close-dialog','cancel']) $(id).addEventListener('click', () => editor.close());
editor.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
editor.addEventListener('close', () => { optionRequest++; });
$('form').addEventListener('submit', event => {
  event.preventDefault();
  if ($('submit').disabled) return;
  const data = Object.fromEntries(new FormData(event.target));
  if (data.limit) data.limit = Number(data.limit);
  for (const key of ['name','task']) {
    if (key in data) {
      data[key] = data[key].trim();
      if (!data[key]) { $(key).focus(); formError(t('请填写') + (key === 'name' ? t('配对名称') : t('协作任务')) + t('。')); return; }
    }
  }
  data.action = editor.dataset.action;
  if(data.action==='web_config'){
    if(data.web.trim()){
      if(data.web.trim()==='off'){formError(t('移除绑定请点击下方的移除按钮。'));return;}
      if(data.web_title && /^[a-f0-9]{12,40}$/.test(data.web))data.web_label=data.web_title;
      delete data.web_title;
    } else if(data.web_title.trim())delete data.web;
    else {formError(t('请指定网页对话。'));return;}
  }
  if (data.action === 'review_mode') data.auto_review = true;
  if (data.action === 'pair') data.chat_enabled = data.chat_enabled === 'on';
  if (editor.dataset.pair) data.id = editor.dataset.pair;
  submit(data);
});
unlock().then(load).catch(error => showService(false,error.message));
setInterval(() => { if (!busy && !reading) load(); }, 3000);
