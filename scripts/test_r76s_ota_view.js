'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('feeds/luci-app-r76s-updater/files/view/r76s_updater/index.htm','utf8');
const src=html.split('<script type="text/javascript">')[1].split('</script>')[0];
function test(outcome) {
    const target='R76S-V2.0.1',ids={},queue=[],calls=[];
    let reloads=0,now=0;
    const completed={install:{phase:'complete',target},current:{revision:target}};
    const status={latest:{revision:target},current:{revision:'R76S-V2.0.0'},can_install:true,
        checked:true,key_ready:true,update_available:true,install:{phase:'idle'}};
    const replies=[[200,{status}],[200,{ok:true}],[200,{status:{install:{phase:'complete',target:'old'}}}],
        [200,{status:{install:{phase:'flashing',target,busy:true}}}],[0,null]];
    const node=k=>ids[k]||=(html.includes('id="'+k+'"') ? {style:{}} : assert.fail(k));
    class XHR {
        open(method,url){calls.push([method,url.split('?')[0].split('/').pop()]);}
        setRequestHeader(){}
        send(){const [code,data]=replies.shift();this.readyState=4;this.status=code;
            this.responseText=JSON.stringify(data);this.onreadystatechange();}
    }
    const ctx={document:{getElementById:node},window:{location:{reload(){reloads++;}}},confirm:()=>true,
        XMLHttpRequest:XHR,setTimeout(fn){queue.push(fn);},Date:class extends Date{static now(){return now;}}};
    vm.runInNewContext(src,ctx);
    node('r76s-install').onclick();
    queue.shift()();
    assert(!node('r76s-result').textContent.includes('检查通过'));
    queue.shift()();
    assert(node('r76s-result').textContent.includes('等待设备重启'));
    queue.shift()();
    if (outcome==='timeout') now=901000;
    else if(outcome==='login') replies.push([403,null]);
    else if(outcome==='wrong') replies.push([200,{status:{install:{phase:'wrong_version',target,busy:true}}}]);
    else replies.push([200,{status:completed}]);
    queue.shift()();
    assert.equal(queue.length,0);
    assert.equal(reloads,outcome==='login'?1:0);
    assert.equal(node('r76s-result').textContent.includes('检查通过'),outcome==='complete');
    if(outcome==='wrong')assert(node('r76s-result').textContent.includes('不符'));
    if(outcome==='timeout')assert(node('r76s-message').textContent.includes('未确认'));
    assert.deepEqual(calls.filter(x=>x[0]==='POST'),[['POST','install']]);
    assert(calls.filter(x=>x[0]==='GET').every(x=>x[1]==='status'));
}
for(const outcome of ['complete','wrong','login','timeout']) test(outcome);
console.log('R76S reconnect, login, stale target and no install replay OK');
