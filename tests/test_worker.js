// Synthetic DOM only. No browser, network or real chats.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const code = fs.readFileSync(require.resolve('../chrome/worker.js'),'utf8');
const job={id:'0123456789abcdef',token:'aabbccddeeff',phase:'queued',model:'Neon'};
const item = (innerText='')=>({innerText,getAttribute:()=>null,getClientRects:()=>[1]});
const editor=item();
editor.focus=()=>{doc.activeElement=editor};
editor.contains=x=>x===editor;
const picker=item();
let selected='Other', submitted=0;
picker.getAttribute=()=> '打开模式选择器，当前模式为“'+selected+'”';
picker.click=()=>{};
const neon=item('Neon');
neon.click=()=>{selected='Neon'};
const send=item('发送');
send.click=()=>{submitted++};
const user=Object.assign(item('old'),{matches:s=>s==='user-query'});
const answer=Object.assign(item(''),{matches:s=>s==='model-response',querySelector:()=>null});
const doc={hidden:true,hasFocus:()=>true,querySelectorAll:s=>s.startsWith('user-query')?[user,answer]:
  s.includes('contenteditable')?[editor]:[neon,picker,send],
  execCommand:(_cmd,_,t)=>{editor.innerText=t}};
const location={origin:'https://gemini.google.com',pathname:'/app/'+job.id};
const page=vm.runInNewContext(code.slice(0,code.indexOf('const stable='))+'\npage',
  {location,document:doc,setTimeout:f=>f()});
(async()=>{
  assert.ok((await page({...job,id:'different'})).issue);
  doc.hidden=false;
  assert.ok((await page(job)).issue);
  assert.ok((await page({...job,inactive:true})).issue);
  doc.hasFocus=()=>false;
  assert.equal((await page({...job,inactive:true,model:''})).model,'Other');
  doc.hidden=true;
  editor.innerText='draft';
  assert.ok((await page(job)).issue);
  assert.equal(editor.innerText,'draft');
  editor.innerText='';
  assert.equal((await page({...job,model:''})).model,'Other');
  assert.equal((await page(job)).model,'Neon');
  assert.ok((await page({...job,observed:'Other'},'wrong model')).issue);
  const text='【Aridge · 来自 Codex → Gemini App · '+job.token+'】\nhello';
  assert.ok((await page({...job,observed:'Neon'},text)).submitted);
  const retry={...job,observed:'Neon',resume:true,hold:true};
  send.disabled=true;
  assert.ok((await page(retry,text)).filled);
  assert.equal(editor.innerText,text);
  send.disabled=false;
  editor.innerText=text+' edit';
  assert.ok((await page(retry,text)).issue);
  assert.equal(editor.innerText,text+' edit');
  editor.innerText='';
  assert.ok((await page(retry,text)).issue);
  assert.equal(submitted,1);
  editor.innerText=text.replaceAll(' ','\u00a0');
  assert.ok((await page(retry,text)).submitted);
  user.innerText='你说 '+text.replaceAll('\n',' ');
  user.querySelector=s=>s==='p'?item(text.split('\n')[0]):null;
  answer.innerText='[[DONE 001122334455]]\nold';
  assert.equal((await page(job)).reply,'');
  answer.innerText='[[DONE '+job.token+']]\nnew';
  assert.equal((await page(job)).reply,answer.innerText);
  answer.innerText='example\n[[DONE '+job.token+']]\nwrong';
  assert.equal((await page(job)).reply,'');
  answer.querySelector=s=>s==='message-content .markdown'?item('[[DONE '+job.token+']]\nconfirmed'):null;
  const history={...job,phase:'seen',history:true};
  assert.ok((await page(history)).reply.endsWith('confirmed'));
  answer.querySelector=()=>null;
  user.querySelector=()=>item('A later quotation is not the message header');
  assert.ok(!(await page(history)).ready);
  assert.ok(!(await page(history)).reply);
  assert.ok(!(await page(job)).seen);
  assert.equal(submitted,2);
  console.log('worker background, routing, draft, model, receipt and reply checks passed');
})().catch(err=>{console.error(err);process.exitCode=1});

// The directory must never pick up links pasted inside messages or off-site URLs.
const home=new URL('https://gemini.google.com/app');
const row=(href,innerText,inside=false)=>({href,innerText,closest:()=>inside,querySelector:()=>null});
const sidebar=vm.runInNewContext(code.slice(code.indexOf('function sidebarRows()'),code.indexOf('let listing='))+'\nsidebarRows',
 {URL,location:home,document:{hidden:true,querySelectorAll:()=>[
  row('/app/1234567890abcdef','  中文   标题 '),
  row('/app/234567890abcdef1','引用链接',true),
  row('https://example.org/app/34567890abcdef12','外部'),
  row('/app','新建对话'),row('/share/34567890abcdef12','分享')
 ]}});
assert.equal(JSON.stringify(sidebar().rows),JSON.stringify([{id:'1234567890abcdef',title:'中文 标题'}]));
home.pathname='/app/1234567890abcdef';
assert.equal(sidebar().rows.length,0);

// Execute the actual poll path, without registering a real worker.
(async()=>{
  const tickCode=code.slice(0,code.indexOf('chrome.alarms.onAlarm'))+
    '\n({tick, setListing:x=>{listing=x}})';
  const manifest={version:'0.7.0.1'};
  let count=0, poll, response;
  const chrome={runtime:{getManifest:()=>manifest,reload(){count++}},
    action:{setBadgeText(){},setTitle(){}}};
  const worker=vm.runInNewContext(tickCode,{chrome,AbortSignal,fetch:async(url,opts)=>{
    poll=JSON.parse(opts.body);
    return {ok:true,json:async()=>response};
  }});
  for(const target of [undefined,null,'0.7','0.7.0.1','0.6.99','1.02','1.2.3.4.5','99999','x']){
    response={jobs:[],reload:target};
    await worker.tick();
    assert.equal(count,0);
  }
  response={jobs:[],reload:'0.7.1'};
  worker.setListing(true);
  await worker.tick();
  assert.equal(poll.reloadReady,false);
  worker.setListing(false);
  manifest.update_url='store';
  await worker.tick();
  assert.equal(poll.reloadReady,false);
  delete manifest.update_url;
  response.jobs=[{id:'bad'}];
  await worker.tick();
  assert.equal(count,0);
  response.jobs=[];
  await worker.tick();
  assert.equal(poll.reloadReady,true);
  assert.equal(count,1);
  await worker.tick();
  assert.equal(count,1);
  console.log('worker reload guards and single attempt passed');
})().catch(err=>{console.error(err);process.exitCode=1});

// Only a previously acknowledged prompt can be read in a second, inactive tab.
(async()=>{
  for(const scenario of ['ok','takeover','pinned','redirect','wrong model','no grant']){
    const tab={id:74,url:'https://gemini.google.com/app/'+job.id,active:false,status:'complete'};
    const calls=[],removed=[];
    let activate,reads=0,now=0;
    const chrome={tabs:{
      create:async cfg=>{assert.equal(cfg.active,false);assert.equal(cfg.url,tab.url);return tab;},
      get:async id=>{assert.equal(id,tab.id);return tab;},
      remove:async id=>removed.push(id),
      onActivated:{addListener:f=>{activate=f},removeListener:()=>{}}
    },scripting:{executeScript:async({target,args})=>{
      assert.equal(target.tabId,tab.id);
      assert.equal(args.length,1);
      assert.equal(args[0].phase,'seen');
      assert.equal(args[0].history,true);
      reads++;
      if(scenario==='takeover')activate({tabId:tab.id});
      if(scenario==='pinned')tab.pinned=true;
      if(scenario==='redirect')tab.url='https://gemini.google.com/app';
      return [{result:{seen:true,model:scenario==='wrong model'?'Other':'Neon',
        reply:'[[DONE '+job.token+']]\n'+(reads===1?'draft':'complete')}}];
    }}};
    const inspect=vm.runInNewContext(code.slice(0,code.indexOf('chrome.alarms.onAlarm'))+'\ninspectHistory',
      {chrome,Date:{now:()=>now},clearTimeout,setTimeout:(fn,ms)=>{
        if(ms===6000)return setTimeout(fn,ms);
        now+=ms;fn();
      }});
    const report=async data=>{calls.push(data);return {ok:scenario!=='no grant',model:'Neon'};};
    await inspect({...job,inspect:true},report);
    assert.equal(calls.length,0);
    await inspect({...job,phase:'seen',inspect:true},report);
    assert.ok(calls.every(c=>['inspect','reply','inspect_wait'].includes(c.op)));
    assert.equal(calls.filter(c=>c.op==='reply').length,scenario==='ok'?1:0);
    if(scenario==='ok'){
      assert.equal(reads,3);
      assert.ok(calls[1].reply.endsWith('complete'));
    }
    assert.deepEqual(removed,['ok','wrong model'].includes(scenario)?[tab.id]:[]);
  }
  console.log('read-only background recovery, stability, takeover and cleanup checks passed');
})().catch(err=>{console.error(err);process.exitCode=1});
