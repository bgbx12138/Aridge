'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const read = file => fs.readFileSync(path.join(__dirname,'../web',file),'utf8');
const code = read('i18n.js');

function openPage(lang, blocked=false, hash='') {
  const buttons = ['zh','en'].map(lang=>({dataset:{lang},setAttribute(_,v){this.pressed=v;}}));
  const guide={href:'/guide'};
  const page = {
    location:{hash,reload(){page.reloaded=true;}},
    localStorage:{
      getItem(){if(blocked) throw Error(); return lang;},
      setItem(k,v){if(blocked) throw Error(); assert.equal(k,'aridge.language');page.saved=v;}
    },
    NodeFilter:{SHOW_TEXT:4},
    document:{
      documentElement:{},
      querySelectorAll(q){return q==='[data-lang]'?buttons:q.startsWith('a[')?[guide]:[];},
      createTreeWalker(){return {nextNode:()=>false};}
    }
  };
  vm.runInNewContext(code+'\nthis.labels=english;this.lang=language;',page);
  return {page,buttons,guide};
}
const zh=openPage();
assert.equal(zh.page.document.documentElement.lang,'zh-CN');
assert.equal(zh.page.t('协作中'),'协作中');
zh.buttons[1].onclick();
assert.equal(zh.page.saved,'en');
assert.equal(zh.page.reloaded,true);
const en=openPage(zh.page.saved);
assert.equal(en.page.document.documentElement.lang,'en');
assert.equal(en.guide.href,'/guide/en');
assert.equal(en.buttons[1].pressed,'true');
assert.equal(en.page.t('管理网页对话'),'Manage web chat');
assert.equal(en.page.serviceText('达到条数上限'),'Delivery limit reached');
assert.equal(en.page.serviceText('Unrecognized response'),'Unrecognized response');
const restricted=openPage(null,true);
restricted.buttons[1].onclick();
assert.equal(openPage(null,true,restricted.page.location.hash).page.lang,'en');
for(const [,label] of read('app.js').matchAll(/\bt\('([^']*[\u4e00-\u9fff][^']*)'\)/g)){
  assert.ok(Object.hasOwn(en.page.labels,label),'Missing translation for '+label);
}
console.log('Dashboard language and translation checks passed.');
