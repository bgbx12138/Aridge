'use strict';
// No provider API, cookies, clipboard, debugger, window activation or remote code.
if (typeof importScripts === 'function') importScripts('access.js');
const origin = 'https://gemini.google.com';
const urlFor = id => origin + '/app/' + id;
const endpoint = 'http://127.0.0.1:18746/api/web';
async function post(data) {
  const r = await fetch(endpoint, {method:'POST', redirect:'error', credentials:'omit',
    headers:{'Content-Type':'application/json','X-ThreadDuet':'1','X-Aridge-Key':globalThis.aridgeWebKey || ''},body:JSON.stringify(data),
    signal:AbortSignal.timeout(6000)});
  if (!r.ok) throw Error('bridge '+r.status);
  return r.json();
}

// Runs in an isolated content-script world on the exact requested conversation.
async function page(job, text) {
  const here = () => location.origin === 'https://gemini.google.com' && location.pathname === '/app/'+job.id;
  if (!here()) return {issue:'会话链接已改变'};
  // A background tab may report visible under accessibility or debugging tools.
  const background = () => document.hidden || (job.inactive && !document.hasFocus());
  const delay = ms => new Promise(r => setTimeout(r,ms));
  const qa = s => [...document.querySelectorAll(s)];
  const label = b => (b.getAttribute('aria-label') || b.innerText || '').trim();
  const btn = re => qa('button').find(b => re.test(label(b)) && b.getClientRects().length);
  const picker = () => btn(/打开模式选择器|当前模式为|Open mode picker|current mode|选择模型|current model/i);
  const mode = () => {
    const b=picker();
    if (!b) return '';
    const name=label(b);
    return (name.match(/[“"]([^”"]+)[”"]/)?.[1] || name.match(/current (?:model|mode)(?: is|:)?\s+(.+)/i)?.[1] || b.innerText || '').trim().slice(0,70);
  };
  const editor = () => qa('[role="textbox"][contenteditable="true"],rich-textarea [contenteditable="true"]').find(e=>e.getClientRects().length);
  const running = () => !!btn(/停止回答|停止生成|Stop response|Stop generating/i);
  const nodes=qa('user-query,model-response');
  // Match the original numbered query and its own response only.
  const found=nodes.findIndex(n=>{
    if(!n.matches('user-query'))return false;
    // The outer accessibility text may prefix the speaker and flatten newlines.
    // Use only the first displayed content paragraph, never a quoted later line.
    const first=(n.querySelector?.('p')?.innerText || n.innerText).trimStart().split(/\r?\n/,1)[0].trimEnd();
    return first.startsWith('【Aridge · 来自 ') && first.endsWith('· '+job.token+'】');
  });
  if (found>=0) {
    const answer=nodes[found+1];
    if(!answer?.matches('model-response'))return {seen:true,model:mode()};
    // A live answer wrapper may include a status label before the actual markdown.
    const content=answer.querySelector('message-content .markdown') ||
      answer.querySelector('.markdown, .model-response-text, message-content');
    const body=(content?.innerText || answer.innerText || '').trim();
    const valid=body.split(/\r?\n/,1)[0].trim()==='[[DONE '+job.token+']]' && body.includes('\n');
    return {seen:true,model:mode(),reply:!running()&&valid ? body : '',
      issue:!running() && body && !valid ? '网页已显示答复，等待匹配本轮回复编号' : ''};
  }
  if (job.history) return {issue:'只读页尚未找到本轮提问'};
  if (job.phase!=='queued' && !text) return {issue:'等待网页收件记录，不会重发'};
  if (!background()) return {issue:'请把 Gemini 测试或绑定页放到后台'};
  if (!nodes.some(n=>n.matches('user-query')) || !editor() || !mode()) return {issue:'等待已登录的原对话、输入框和模型加载'};
  if (running()) return {issue:'网页正在回答，等待结束'};
  if (job.resume && mode()!==job.observed) return {issue:'请恢复原网页模型后继续'};
  if (editor().innerText.trim() && !job.resume) return {issue:'网页有其他草稿，未覆盖'};
  if (job.hold && !editor().innerText.trim()) return {issue:'原草稿已离开输入框，只核对回执'};
  const same = () => !job.model || mode().toLowerCase()===job.model.toLowerCase();
  if (!same() && !text && !job.triedModel && !job.resume) {
    picker().click();
    await delay(450);
    if (!here() || !background()) return {issue:'请保持目标页在后台'};
    const options=qa('[role="menuitemradio"],[role="option"],[role="menuitem"],[role="radio"],button')
      .filter(b=>b.getClientRects().length && (b.innerText||'').trim().split('\n')[0].trim().toLowerCase()===job.model.toLowerCase() && b!==picker());
    if (options.length===1) {options[0].click();await delay(450);}
    else if (picker()?.getAttribute('aria-expanded')==='true') picker().click();
  }
  if (!same()) return {issue:'无法确认指定网页模型，请在该页选择后重试',model:mode()};
  if (!text) return {ready:true,model:mode()};
  if (!here() || !background() || mode()!==job.observed) return {issue:'发送前页面或模型改变'};
  const box=editor();
  // Chromium rich-text editors represent spaces as NBSP and blank paragraphs
  // as repeated layout breaks. Never accept a prefix or drop non-space text.
  const normalize=s=>s.replace(/\r/g,'').replace(/\u00a0/g,' ').replace(/\n+/g,'\n').trim();
  const expected=normalize(text);
  const exact=()=>normalize(box.innerText)===expected;
  if (!box.innerText.trim()) {
    box.focus({preventScroll:true});
    if(!box.contains(document.activeElement) || box.innerText.trim()) return {issue:'输入框已占用'};
    document.execCommand('insertText',false,text);
  } else if (!job.resume || !exact()) {
    return {issue:'网页草稿与本轮正文不一致，保留原样',filled:true};
  }
  // Never clear a draft on takeover. Re-check receipts after every async gap.
  const wait=issue=>({issue,filled:true});
  let send;
  for (const ms of [300,450,800,1200]) {
    await delay(ms);
    if (!here()) return wait('会话链接已改变');
    if (qa('user-query,model-response').some(n=>n.matches('user-query') && n.innerText.includes('· '+job.token+'】')))
      return wait('发现本轮网页记录，正在核对回执');
    if (!background()) return wait('请把 Gemini 测试或绑定页放到后台');
    if (mode()!==job.observed) return wait('请恢复原网页模型后继续');
    if (editor()!==box) return wait('网页输入框已刷新，等待核对原稿');
    if (running()) return wait('网页正在回答，等待结束');
    send=btn(/^(发送|发送提示|发送消息|发送提示词|Send|Send message|Send prompt|Submit|Submit prompt)$/i);
    if (exact() && send && !send.disabled && send.getAttribute('aria-disabled')!=='true') break;
  }
  if (!exact()) return wait('网页草稿与本轮正文不一致，保留原样');
  if (!send) return wait('未找到网页发送按钮，等待页面就绪');
  if (send.disabled || send.getAttribute('aria-disabled')==='true') return wait('网页发送按钮暂不可用，等待页面就绪');
  send.click();
  return {submitted:true,model:job.observed};
}

const stable=new Map(), triedModels=new Set();
// Read a saved conversation when Gemini has stalled rendering in a hidden tab.
// The server owns the backoff. Never click, reload or close the original tab.
const inspecting=new Set();
async function timedRead(call) {
  // A frozen renderer must not hold the polling loop for unrelated pairs.
  let timer;
  try {
    return await Promise.race([call,new Promise((_,fail)=>{
      timer=setTimeout(()=>fail(Error('tab read timeout')),6000);
    })]);
  } finally {clearTimeout(timer);}
}
async function inspectHistory(job,report) {
  if(job.phase!=='seen'||!job.inspect||inspecting.has(job.token)) return;
  inspecting.add(job.token);
  let tab, touched=false;
  const activated=info=>{if(info.tabId===tab?.id)touched=true;};
  chrome.tabs.onActivated.addListener(activated);
  const url=urlFor(job.id);
  try {
    const grant=await report({op:'inspect'});
    if(!grant.ok||!grant.model)return;
    tab=await chrome.tabs.create({active:false,url});
    const until=Date.now()+18000;
    let last='',issue='后台只读页尚未核实完整回复，稍后继续核对';
    while(Date.now()<until) {
      await new Promise(resolve=>setTimeout(resolve,1200));
      const current=await chrome.tabs.get(tab.id);
      if(current.active||current.pinned||touched){touched=true;break;}
      if(current.status!=='complete')continue;
      if(current.url!==url){issue='后台只读页地址变化，请检查登录状态';break;}
      const result=await timedRead(chrome.scripting.executeScript({target:{tabId:tab.id},func:page,
        args:[{id:job.id,token:job.token,phase:'seen',history:true}]}));
      const state=result[0]?.result;
      if(touched)break;
      if(state?.reply && state.model && state.model!==grant.model)
        issue='只读页显示的模型与原投递不一致，未转发';
      if(!state?.seen||!state.reply||state.model!==grant.model){last='';continue;}
      if(last===state.reply){
        await report({op:'reply',model:state.model,reply:last,history:true});
        return;
      }
      last=state.reply;
    }
    await report({op:'inspect_wait',issue:touched?'已保留用户接管的标签，请只保留一个原对话标签':issue});
  } finally {
    if(tab&&!touched){
      const current=await chrome.tabs.get(tab.id).catch(()=>null);
      if(current&&!current.active&&!current.pinned&&!touched&&current.url===url)
        await chrome.tabs.remove(tab.id).catch(()=>{});
    }
    chrome.tabs.onActivated.removeListener(activated);
    inspecting.delete(job.token);
  }
}

async function handle(job) {
  if (!/^[0-9a-f]{12,40}$/.test(job.id)||!/^[a-f0-9]{12}$/.test(job.token)) return;
  const report = fields=>post({id:job.id, token:job.token,...fields});
  if(inspecting.has(job.token))return;
  const tabs=(await chrome.tabs.query({url:urlFor(job.id)+'*'})).filter(t=>new URL(t.url).pathname==='/app/'+job.id);
  // A missing answer tab gets one read-only reopen. No second claim or click.
  if(!tabs.length && ['submitted','seen'].includes(job.phase) && job.readback===false){
    const {ok}=await report({op:'readback'});
    if(ok)await chrome.tabs.create({active:false,url:urlFor(job.id)});
    return;
  }
  if (!tabs.length && job.phase==='queued' && !job.opened) {
    const {ok}=await report({op:'open'});
    if(ok) await chrome.tabs.create({active:false,url:urlFor(job.id)});
    return;
  }
  if (tabs.length!==1) return report({op:'progress',issue:tabs.length?'目标对话重复打开，请只留一个标签':'未找到指定网页，请检查登录账号和原链接是否有效'});
  const tab=tabs[0];
  if(job.phase==='seen'&&job.inspect&&!stable.has(job.token)){
    void inspectHistory(job,report).catch(()=>report({op:'inspect_wait',issue:'后台核对暂不可用，保留原回执'}).catch(()=>{}));
    return;
  }
  if (tab.status!=='complete') return report({op:'progress',issue:'等待网页加载完成'});
  const run=async (text=null)=> {
    const current=await chrome.tabs.get(tab.id);
    const win=await chrome.windows.get(current.windowId);
    const inactive=!current.active || win.state==='minimized' || !win.focused;
    return (await chrome.scripting.executeScript({
      target:{tabId:tab.id},func:page,args:[{...job,inactive},text]}))[0]?.result;
  };
  job.triedModel=triedModels.has(job.token);
  const state=job.phase==='seen' ? await timedRead(run()) : await run();
  if (state?.issue?.startsWith('无法确认指定网页模型')) triedModels.add(job.token);
  if (!state) return report({op:'progress',issue:'网页脚本未返回检查结果'});
  if (!state.reply) stable.delete(job.token);
  if (state.reply) {
    if(stable.get(job.token)===state.reply) {
      await report({op:'reply',reply:state.reply,model:state.model});
      stable.delete(job.token);
      return;
    }
    stable.set(job.token,state.reply);
  }
  if (!state.ready) return report({op:'progress',issue:state.issue,seen:!!state.seen,model:state.model});
  if(job.phase!=='queued')return;
  const claim=await report({op:'claim',model:state.model});
  if (!claim.text) return;
  job.observed=state.model;
  const sent=await run(claim.text);
  if(sent?.seen) return report({op:'progress',seen:true});
  if (sent?.submitted) return report({op:'submitted'});
  if (sent?.issue && claim.attempt) {
    return report({op:'defer',attempt:claim.attempt,clicked:false,filled:!!sent.filled,issue:sent.issue});
  }
  // Missing script result or thrown click: no evidence that retrying is safe.
  return report({op:'progress',issue:'网页发送结果未知，只核对原回执'});
}
// Read only sidebar labels and conversation URLs on our own temporary home tab.
function sidebarRows() {
  if(location.origin!=='https://gemini.google.com' || !/^\/app\/?$/.test(location.pathname)) return {rows:[]};
  const rows=[];
  let anchor;
  for(const a of document.querySelectorAll('a[href]')){
    if(a.closest('user-query,model-response,message-content,rich-textarea'))continue;
    const u=new URL(a.href,location.href);
    const match=u.origin===location.origin && /^\/app\/([a-f0-9]{12,40})\/?$/.exec(u.pathname);
    if(!match)continue;
    const label=a.querySelector('.conversation-title, [data-test-id="conversation-title"]');
    const title=(label?.textContent || a.innerText || a.getAttribute('aria-label') || a.textContent || '')
      .replace(/\s+/g,' ').trim();
    if(!title || title.length>300)continue;
    anchor=a;
    rows.push({id:match[1],title});
  }
  // Only scroll this temporary, inactive sidebar. Never open a chat or click a title.
  let more=false;
  if (document.hidden && anchor) {
    for(let el=anchor.parentElement;el && el!==document.body;el=el.parentElement){
      if(el.scrollHeight>el.clientHeight+4 && /auto|scroll/.test(getComputedStyle(el).overflowY)){
        more=el.scrollHeight-el.clientHeight-el.scrollTop>5;
        if(more)el.scrollTop+=Math.max(1,Math.floor(el.clientHeight*.85));
        break;
      }
    }
  }
  return {rows,more};
}

let listing=false;
async function collectCatalog(token){
  if(listing || !/^[a-f0-9]{24}$/.test(token))return;
  listing=true;
  let tab, touched=false, issue='', partial=true;
  const found=new Map();
  const onActivate=info=>{if(info.tabId===tab?.id)touched=true;};
  chrome.tabs.onActivated.addListener(onActivate);
  try {
    tab=await chrome.tabs.create({active:false,url:origin+'/app'});
    const until=Date.now()+18000;
    let quiet=0, bytes=0;
    while(Date.now()<until){
      await new Promise(r=>setTimeout(r,500));
      const current=await chrome.tabs.get(tab.id);
      if(current.active || touched){touched=true;issue='临时目录页已被选中，请重试'; break;}
      if(current.status!=='complete')continue;
      if(!current.url || !/^https:\/\/gemini\.google\.com\/app\/?(?:[?#].*)?$/.test(current.url)){
        issue='请确认 Chrome 已登录 Gemini，且 Google 账号验证已完成';break;
      }
      const data=(await chrome.scripting.executeScript({target:{tabId:tab.id},func:sidebarRows}))[0]?.result;
      if(!data)continue;
      const before=found.size;
      for(const row of data.rows){
        if(found.has(row.id))continue;
        bytes+=new TextEncoder().encode(JSON.stringify(row)).length+1;
        if(bytes>60000 || found.size>=400)break;
        found.set(row.id,row);
      }
      if(bytes>60000 || found.size>=400)break;
      quiet=found.size && found.size===before && !data.more ? quiet+1 : 0;
      if(quiet>=3){partial=false;break;}
    }
  }catch{
    issue='无法读取 Gemini 侧栏，请检查扩展权限和网页登录';
  }finally{
    if(tab && !touched){
      const current=await chrome.tabs.get(tab.id).catch(()=>null);
      if(current && !current.active && !touched && /^https:\/\/gemini\.google\.com\/app\/?(?:[?#].*)?$/.test(current.url||''))
        await chrome.tabs.remove(tab.id).catch(()=>{});
    }
    chrome.tabs.onActivated.removeListener(onActivate);
    try {
      await post({op:'catalog',token,rows:[...found.values()],partial,issue});
    }finally{listing=false;}
  }
}

// Chrome compares numeric components, padding missing ones with zero.
function newerVersion(target,current) {
  const parse=value=>{
    if(typeof value!=='string'||!/^(0|[1-9]\d{0,4})(\.(0|[1-9]\d{0,4})){0,3}$/.test(value))return null;
    const parts=value.split('.').map(Number);
    if(!parts.some(Boolean)||parts.some(x=>x>65535))return null;
    while(parts.length<4)parts.push(0);
    return parts;
  };
  const a=parse(target), b=parse(current);
  if(!a||!b)return false;
  const i=a.findIndex((x,k)=>x!==b[k]);
  return i>=0 && a[i]>b[i];
}

let working=false, reloadIssued=false;
async function tick() {
  if(working)return;
  working=true;
  try {
    const {version,update_url}=chrome.runtime.getManifest();
    const reloadReady=!listing && !inspecting.size && !update_url && typeof chrome.runtime.reload==='function';
    const {jobs,catalog,reload}=await post({op:'poll',version,reloadReady});
    if(reloadReady && !reloadIssued && !listing && !catalog && jobs.length===0 && newerVersion(reload,version)){
      reloadIssued=true;
      chrome.runtime.reload();
      return;
    }
    if(catalog)void collectCatalog(catalog).catch(()=>{});
    for(const id of stable.keys()) if(!jobs.some(j=>j.token===id))stable.delete(id);
    for(const id of triedModels) if(!jobs.some(j=>j.token===id))triedModels.delete(id);
    await Promise.allSettled(jobs.map(job=>handle(job).catch(()=>post({op:'progress',token:job.token,
      id:job.id,issue:'后台标签尚不可用，请检查扩展权限或目标页是否被休眠'}))));
    await chrome.action.setBadgeText({text:jobs.length?String(jobs.length):''});
    await chrome.action.setTitle({title:'Aridge · 已连接本机桥'});
  } catch {
    await chrome.action.setBadgeText({text:'…'});
    await chrome.action.setTitle({title:'Aridge · 等待本机桥'});
  } finally {working=false;}
}
chrome.alarms.onAlarm.addListener(tick);
chrome.runtime.onInstalled.addListener(tick);
chrome.runtime.onStartup.addListener(tick);
chrome.action.onClicked.addListener(tick);
chrome.alarms.create('threadduet',{periodInMinutes:1});
setInterval(tick,2500);
tick();
