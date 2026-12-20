(function () {
'use strict';
const el=id=>document.getElementById('r76'+id);
const root=el('clients'), group=el('group'), presence=el('presence'), filter=el('filter');
const form=el('form'), dialog=el('edit');
const icons={device:'◈',phone:'📱',computer:'💻',tv:'📺',iot:'💡',nas:'🗄'};
const states={online:'在线',offline:'离线',unknown:'待确认'};
let rows=[], timer, generation=0, busy=false, assigned=new Map();
function node(tag,label){
    const n=document.createElement(tag);
    if(label!=null)n.textContent=label;
    return n;
}
function option(value,label){
    const n=node('option',label);
    n.value=value;
    return n;
}
function date(epoch){
    return epoch?new Date(epoch*1000).toLocaleString('zh-CN',{hour12:false}):'—';
}
function bytes(n,rate=false){
    if(!Number.isFinite(n)||n<0)return '—';
    const units=['B','KiB','MiB','GiB','TiB','PiB'];
    let index=0;
    while(n>=1024&&index<units.length-1){index++;n/=1024;}
    return n.toFixed(index?1:0)+' '+units[index]+(rate?'/s':'');
}
function edit(row){
    for(const field of ['mac','alias','group','icon']) form.elements[field].value=row[field];
    el('heading').textContent='编辑终端 · '+row.mac;
    el('error').textContent='';
    dialog.showModal();
}
async function changeLease(row,op,ip){
    const label=op==='reserve'?'固定':'解除固定';
    if(busy||!confirm('确认给 '+row.mac+' '+label+' IPv4 地址 '+ip+'？将重新加载 dnsmasq，租约在客户端续租时更新。'))return;
    busy=true;
    const message=el('leaseResult');
    message.textContent='正在更新租约…';
    try{
        const body=new FormData();
        for(const [key,value] of Object.entries({op,mac:row.mac,ip,token:form.elements.token.value}))body.set(key,value);
        const result=await request(root.dataset.base+'/lease',{method:'POST',body});
        if(result.saved!==true)throw new Error();
        message.textContent='已'+label+' '+ip+'。终端下次续租时生效。';
    }catch(e){
        message.textContent=e.message==='409'?'租约、服务或配置已变化，请检查地址冲突和未提交的 DHCP 设置。':
            e.message==='503'?'服务重新加载失败，已恢复原配置。':'无法确认变更结果，请检查 DHCP 配置和 dnsmasq 服务。';
    }finally{busy=false;await refresh();}
}
function listReservations(data){
    const items=Array.isArray(data)?data:[];
    assigned=new Map(items.map(item=>[item.mac,item.ip]));
    const list=el('reservations');
    list.replaceChildren();
    if(!items.length)list.append(node('p',data?'暂无本页固定的地址':'无法读取 DHCP 配置'));
    for(const item of items){
        const line=node('div'),button=node('button','解除固定');
        line.className='lease';button.className='cbi-button cbi-button-action';button.type='button';
        button.onclick=()=>changeLease(item,'release',item.ip);
        line.append(node('span',item.mac+' · '+item.ip),button);
        list.append(line);
    }
}
function card(row){
    const box=node('article'), header=node('header'), dl=node('dl');
    const title=(icons[row.icon]||icons.device)+' '+(row.alias||row.host||row.mac);
    const badge=node('span',states[row.status]);
    badge.className=row.status;
    header.append(node('h3',title),badge);
    const field=(key,value)=>dl.append(node('dt',key),node('dd',value||'—'));
    field('分组',row.group||'未分组');
    if(row.alias&&row.host)field('主机名',row.host);
    field('厂商',row.vendor);
    field('MAC',row.mac);
    for(const addr of ['ipv4','ipv6'])field(addr.toUpperCase(),Array.isArray(row[addr])?row[addr].join('\n'):'');
    field('接入接口',row.interface);
    field('首次确认',date(row.first));
    field('最近确认',date(row.last));
    if(row.status==='online'){
        const s=row.duration;
        field('在线时长',Math.floor(s/3600)+' 小时 '+Math.floor(s%3600/60)+' 分 '+s%60+' 秒');
    }
    const usage=row.traffic||{};
    field('平均速率','↑ '+bytes(usage.up_rate,true)+'   ↓ '+bytes(usage.down_rate,true));
    field('今日流量',bytes(usage.day));
    field('本月流量',bytes(usage.month));
    field('累计流量',bytes(usage.total));
    const button=node('button','编辑名称、分组和图标');
    button.className='cbi-button cbi-button-action';
    button.type='button';button.onclick=()=>edit(row);
    if(assigned.has(row.mac))field('固定 IPv4',assigned.get(row.mac));
    box.append(header,dl,button);
    if(row.lease&&!assigned.has(row.mac)){
        const reserve=node('button','固定当前地址 '+row.lease);
        reserve.type='button';reserve.className='cbi-button cbi-button-action reserve';
        reserve.onclick=()=>changeLease(row,'reserve',row.lease);
        box.append(reserve);
    }
    return box;
}
function render(){
    const term=filter.value.trim().toLowerCase();
    const result=rows.filter(r=>(!presence.value||presence.value===r.status)&&
        (!group.value||group.value==='g:'+r.group)&&
        [r.alias,r.host,r.mac,r.vendor,r.ipv4,r.ipv6,r.interface,r.group,assigned.get(r.mac)].join(' ').toLowerCase().includes(term));
    el('list').replaceChildren(...result.map(card));
    if(!result.length)el('list').append(node('p',rows.length?'没有匹配的终端':'暂无设备记录'));
}
function update(data){
    listReservations(data.reservations);
    rows=Array.isArray(data.clients)?data.clients:[];
    el('account').textContent=[
        data.accounting?'速率取相邻采样间的平均值，流量为上下行合计。':'流量采集不可用，请检查 nlbwmon 服务。',
        data.synced?'':'等待路由器校时，暂停按日、月统计。',
        data.storage===false?'统计文件不可写，新增记录仅保存在内存中。':''
    ].filter(Boolean).join(' ');
    const groups=[...new Set(rows.map(r=>r.group).filter(Boolean))].sort();
    const current=group.value;
    group.replaceChildren(option('','全部分组'),option('g:','未分组'),...groups.map(g=>option('g:'+g,g)));
    if(current==='g:'||groups.some(g=>'g:'+g===current))group.value=current;
    el('options').replaceChildren(...groups.map(g=>option(g,g)));
    el('summary').textContent=Object.keys(states).map(k=>states[k]+' '+rows.filter(r=>r.status===k).length).join(' · ');
    render();
}
async function request(url,init){
    const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),8000);
    try{
        const res=await fetch(url,{...init,cache:'no-store',signal:controller.signal});
        if(!res.ok)throw new Error(res.status);
        return await res.json();
    }finally{clearTimeout(timeout);}
}
async function refresh(){
    clearTimeout(timer);
    const id=++generation;
    try{
        const data=await request(root.dataset.base+'/data');
        if(generation===id)update(data);
    }catch(e){
        if(generation===id){
            rows=[];listReservations(null);el('list').replaceChildren();el('account').textContent='';
            el('summary').textContent='采样已过期或无法读取，请检查 LAN 和登录状态';
        }
    }finally{
        if(generation===id&&root.isConnected)timer=setTimeout(refresh,15000);
    }
}
form.onsubmit=async e=>{
    e.preventDefault();
    if(form.dataset.busy)return;
    form.dataset.busy='1';
    try{
        const result=await request(form.action,{method:'POST',body:new FormData(form)});
        if(result.saved!==true)throw new Error();
        dialog.close();await refresh();
    }catch(e){
        el('error').textContent='保存失败，请检查名称、设备记录和登录状态。';
    }finally{delete form.dataset.busy;}
};
el('cancel').onclick=()=>dialog.close();
filter.oninput=group.onchange=presence.onchange=render;
refresh();
})();
