'use strict';
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
class Element {
    constructor(){this.dataset={base:'/admin'};this.children=[];this.value='';this.style={};this.isConnected=true;}
    append(...items){this.children.push(...items);}
    replaceChildren(...items){this.children=items;}
    setAttribute(k,v){this[k]=v;}
    get labels(){return [this.textContent,...this.children.flatMap(x=>x.labels)].filter(Boolean);}
}
const ids={},doc={getElementById:k=>ids[k]||=new Element(),createElement:()=>new Element(),
    createElementNS:()=>new Element(),createDocumentFragment:()=>new Element()};
const src=fs.readFileSync('feeds/luci-app-r76s-status/files/htdocs/luci-static/resources/r76s/home.js','utf8');
const sample=(at,rx)=>({at,wan:{dev:'eth1',up:true},wan6:{},lan:{},cores:[{id:'cpu0',total:at*100,idle:at*25}],
    ports:{eth1:{physical:true,carrier:'1',rx,tx:10}},services:{},thermal:{},hostname:'<invalid>'});
let next, current=sample(1,100);
const context={document:doc,matchMedia:()=>({addEventListener(){}}),AbortController,
    setTimeout(fn,ms){if(ms===3000)next=fn;},clearTimeout(){},
    fetch:async()=>({ok:!!current,json:async()=>current})};
vm.runInNewContext(src,context);
setImmediate(async()=>{
    const values=()=>ids.r76grid.labels.join(' ');
    assert(values().includes('↓ —'));
    assert.equal(ids.r76title.textContent,'<invalid>');
    current=sample(4,3172);current.ota_update='R76S-V2.0.10';await next();
    assert(values().includes('R76S-V2.0.10'));
    assert(values().includes('1.0 KiB/s')&&values().includes('75.0%'));
    current=sample(7,1);await next();assert(!values().includes("R76S-V2.0.10"));assert(values().includes('↓ —'));
    current=null;await next();assert(ids.r76state.textContent.includes('已过期'));
    current=sample(10,8192);await next();assert(values().includes('↓ —'));
    ids.r76search.value='终端';ids.r76search.oninput();
    assert.equal(ids.r76links.children[0].children[0].href,'/admin/r76s_clients');
    ids.r76search.value='Docker';ids.r76search.oninput();
    assert.equal(ids.r76links.children[0].children[0].href,'/admin/services/r76s_docker');
    ids.r76search.value='定时';ids.r76search.oninput();assert.equal(ids.r76links.children.length,1);
    ids.r76search.value='管理员密码';ids.r76search.oninput();
    assert.equal(ids.r76links.children[0].children[0].href,'/admin/system/admin/password');
    ids.r76setup.dataset.state='initial';
    vm.runInNewContext(src,{...context,localStorage:{getItem:k=>k==='r76.lang'?'en':null}});
    assert(ids.r76setupTitle.textContent.includes('initial administrator password'));
    console.log('R76S sampling, counter reset, stale state and navigation OK');
});
