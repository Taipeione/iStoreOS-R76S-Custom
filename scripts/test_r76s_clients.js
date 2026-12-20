'use strict';
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
class Element {
    constructor(){this.dataset={base:'/clients'};this.children=[];this.value='';this.isConnected=true;}
    append(...items){this.children.push(...items);}
    replaceChildren(...items){this.children=items;this.value='';}
    get labels(){return [this.textContent,...this.children.flatMap(c=>c.labels)].filter(Boolean).join(' ');}
    showModal(){this.open=true;}
    close(){this.open=false;}
    set innerHTML(v){throw new Error('unsafe content');}
}
const ids={},doc={getElementById:k=>ids[k]||=new Element(),createElement:()=>new Element()};
const form=doc.getElementById('r76form');
form.action='/clients/save';
form.elements=Object.fromEntries(['mac','icon','group','alias','token'].map(k=>[k,new Element()]));
const src=fs.readFileSync('feeds/luci-app-r76s-status/files/htdocs/luci-static/resources/r76s/clients.js','utf8');
const client={alias:'<printer>',mac:'00:11:22:33:44:55',status:'online',duration:132,icon:'computer',
    traffic:{up_rate:2048,down_rate:0,day:1024,month:8000,total:1048576},group:'书房',ipv4:['192.168.100.5'],ipv6:['fd00::123'],interface:'eth0'};
let next, ok=true, submitted, urlPosted, confirmed=false, reservations=[];
form.elements.token.value='test-token';
const context={document:doc,AbortController,confirm:()=>confirmed,FormData:class{constructor(f){this.form=f;}set(k,v){this[k]=v;}},
    setTimeout(fn,ms){if(ms===15000)next=fn;},clearTimeout(){},
    fetch:async(url,init)=>{
        if(init.method==='POST'){submitted=init;urlPosted=url;return {ok,json:async()=>({saved:true})};}
        return {ok,json:async()=>({reservations,accounting:true,synced:true,storage:true,clients:[client,{mac:'other',status:'unknown',group:''}]})};
    }};
vm.runInNewContext(src,context);
setImmediate(async()=>{
    const list=ids.r76list;
    assert(list.labels.includes('<printer>')&&list.labels.includes('fd00::123'));
    assert(list.labels.includes('↑ 2.0 KiB/s')&&list.labels.includes('↓ 0 B/s'));
    assert(list.labels.includes('累计流量 1.0 MiB'));
    assert(ids.r76summary.textContent.includes('在线 1 · 离线 0 · 待确认 1'));
    ids.r76group.value='g:书房';ids.r76group.onchange();assert.equal(list.children.length,1);
    ids.r76filter.value='other';ids.r76filter.oninput();assert(list.labels.includes('没有匹配'));
    ids.r76filter.value='FD00';ids.r76filter.oninput();assert(list.labels.includes('eth0'));
    list.children[0].children.at(-1).onclick();
    assert(ids.r76edit.open&&form.elements.mac.value===client.mac);
    ok=false;await form.onsubmit({preventDefault(){}});
    assert(ids.r76edit.open&&ids.r76error.textContent.includes('保存失败'));
    ok=true;await form.onsubmit({preventDefault(){}});
    assert(!ids.r76edit.open&&submitted.body.form===form);
    client.lease=client.ipv4[0];await next();
    const button=list.children[0].children.at(-1);
    assert(button.labels.includes('固定当前地址'));
    await button.onclick();assert.equal(urlPosted,'/clients/save');
    confirmed=true;reservations=[{mac:client.mac,ip:client.lease}];
    await button.onclick();assert.equal(urlPosted,'/clients/lease');
    assert.equal(submitted.body.token,'test-token');assert.equal(submitted.body.ip,client.lease);
    assert.equal(submitted.body.op,'reserve');assert(list.labels.includes('固定 IPv4'));
    assert(!list.labels.includes('固定当前地址'));
    reservations=[];await ids.r76reservations.children[0].children[1].onclick();
    assert.equal(submitted.body.op,'release');assert.equal(submitted.body.mac,client.mac);
    ok=false;await next();assert(!list.children.length&&ids.r76summary.textContent.includes('过期'));
    console.log('R76S client filtering, safe rendering and POST form OK');
});
