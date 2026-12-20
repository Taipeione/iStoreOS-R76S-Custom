(function () {
'use strict';
const el = id => document.getElementById('r76'+id);
const root = el(''), base = root.dataset.base.replace(/\/$/, '');
const read = (key, fallback) => {try{return localStorage.getItem('r76.'+key)||fallback;}catch(e){return fallback;}};
const save = (k,v) => {try{localStorage.setItem('r76.'+k,v);}catch(e){}};
const en = read('lang','zh')==='en', t=(zh,english)=>en?english:zh;
function node(tag,label,cls) {
    const n=document.createElement(tag);
    if(label!=null) n.textContent=String(label);
    if(cls) n.className=cls;
    return n;
}
const setup=el('setup');
if (setup && en) {
    el('setupTitle').textContent=setup.dataset.state==='initial' ?
        'The initial administrator password is still in use' : 'Check your administrator password';
    el('setupBody').textContent='Set a unique root password before connecting to the Internet. Sign in again after changing it.';
    el('setupLink').textContent='Set administrator password';
}
const links=[
 ['首页','Overview','r76s_home'],['网络管理','Network','network/network'],
 ['终端管理','Clients','r76s_clients'],['网络服务','Services','services/r76s_control'],
 ['智能分流','Routing','services/passwall'],['DNS 管理','DNS','services/r76s_ip_policy'],
 ['网络加速','Offloading','network/firewall'],['安全中心','Security','status/r76s_router_security'],
 ['应用商店','Packages','system/package-manager'],['Docker 管理','Docker','services/r76s_docker'],
 ['存储管理','Storage','system/mounts'],['系统管理','System','system/system'],
 ['管理员密码','Administrator password','system/admin/password'],['固件升级','Firmware','system/r76s_updater/firmware'],['备份恢复','Backups','system/flash'],
 ['日志中心','Logs','status/logs/syslog'],['关于设备','Device','status/r76s'],
 ['定时重启','Restart schedules','system/r76s_scheduled_reboot'],['DNS 诊断','DNS diagnostics','status/r76s_dns_diagnostics'],
 ['PassWall2','PassWall2','services/passwall2']];
const fav=new Set(read('favorites','').split(',').filter(Boolean));
function menu(){
    const term=el('search').value.trim().toLowerCase();
    el('links').replaceChildren();
    for(const item of links.slice().sort((a,b)=>Number(fav.has(b[2]))-Number(fav.has(a[2])))){
        if(!item.join(' ').toLowerCase().includes(term)) continue;
        const path=item[2], row=node('div',null,'bar'), a=node('a',item[en?1:0]), star=node('button',fav.has(path)?'★':'☆');
        a.href=base+'/'+path;
        star.type='button';star.setAttribute('aria-label',t('收藏 ','Favorite ')+a.textContent);
        star.setAttribute('aria-pressed',String(fav.has(path)));
        star.onclick=()=>{if(fav.has(path))fav.delete(path);else fav.add(path);save('favorites',[...fav].join(','));menu();};
        row.append(a,star);el('links').append(row);
    }
}
el('lang').textContent=en?'中文':'EN';
el('lang').onclick=()=>{save('lang',en?'zh':'en');location.reload();};
el('search').placeholder=t('搜索管理功能','Search settings');el('search').oninput=menu;menu();
const media=matchMedia('(prefers-color-scheme: dark)');
for(const [value,label] of [['auto',t('跟随系统','System')],['dark',t('深色','Dark')],['light',t('浅色','Light')]]){
    const op=node('option',label);op.value=value;el('theme').append(op);
}
el('theme').value=read('theme','auto');
function theme(){const v=el('theme').value;root.dataset.theme=v==='auto'?(media.matches?'dark':'light'):v;save('theme',v);}
media.addEventListener('change',theme);el('theme').onchange=theme;theme();
el('menu').setAttribute('aria-label',t('切换导航','Toggle navigation'));
el('menu').onclick=()=>el('layout').classList.toggle('shut');
if(matchMedia('(max-width:760px)').matches)el('layout').classList.add('shut');
const absent='—', fmt=n=>Number.isFinite(n)?n.toFixed(1):absent;
function units(n){
    if(!Number.isFinite(n)||n<0)return absent;
    let i=0;while(n>=1024 && i<4){n/=1024;i++;}
    return fmt(n)+' '+['B','KiB','MiB','GiB','TiB'][i];
}
const rate=n=>n==null?absent:units(n)+'/s';
const duration=s=>Number.isFinite(s)?Math.floor(s/86400)+'d '+new Date(s%86400*1000).toISOString().slice(11,19):absent;
const addr=a=>(Array.isArray(a)?a:[]).map(v=>v.address||v).join(' · ')||absent;
let last=null,history=[];
function render(d) {
    el('title').textContent=d.hostname||d.model||absent;
    el('meta').textContent=[d.model,d.soc,d.release,d.kernel&&'Linux '+d.kernel].filter(Boolean).join('  /  ');
    const section=(title,wide=false)=>{const s=node('section',null,wide?'wide':'');s.append(node('h2',title));fragment.append(s);return s;};
    const row=(box,key,value)=>{const r=node('div',null,'row');r.append(node('small',key),node('b',value==null||value===''?absent:value));box.append(r);};
    const meter=(box,n)=>{if(Number.isFinite(n)){const p=node('progress');p.max=100;p.value=n;box.append(p);}};
    const fragment=document.createDocumentFragment();
    const dt=last?d.at-last.at:0;
    const speed=(name,key)=>{
        const now=d.ports[name],old=last&&last.ports[name];
        if(!old||!now||dt<=0||dt>15||!Number.isFinite(now[key])||!(now[key]>=old[key]))return null;
        return (now[key]-old[key])/dt;
    };
    const wan=d.wan.dev;
    if(!last||last.wan.dev!==wan||dt<=0||dt>15)history=[];
    const rx=speed(wan,'rx'),tx=speed(wan,'tx');
    if(rx!=null && tx!=null){history.push([rx,tx]);if(history.length>60)history.shift();}else history=[];
    const net=section(t('实时流量','Live traffic')+' · '+(wan||absent),true), top=node('div',null,'bar');
    for(const [v,color] of [['↓ '+rate(rx),'down'],['↑ '+rate(tx),'up']]){const n=node('b',v,'stat');n.style.color='var(--'+color+')';top.append(n);}
    net.append(top);
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 600 120');svg.setAttribute('preserveAspectRatio','none');
    const max=Math.max(1,...history.flat());
    for(let k=0;k<2;k++){
        const line=document.createElementNS(svg.namespaceURI,'polyline');
        line.setAttribute('fill','none');line.setAttribute('stroke',k?'var(--up)':'var(--down)');
        line.setAttribute('stroke-width','2.5');line.setAttribute('vector-effect','non-scaling-stroke');
        line.setAttribute('points',history.map((v,i)=>(600-(history.length-1-i)*10)+','+(117-v[k]/max*112)).join(' '));svg.append(line);
    }
    net.append(svg,node('small',history.length<2?t('等待连续采样','Waiting for samples'):t('最近采样次数 ','Recent samples ')+history.length));
    const status=section(t('宽带与局域网','Connectivity'));
    row(status,'WAN · '+(d.wan.proto||absent),d.wan.up==null?absent:d.wan.up?t('已连接','Online'):t('未连接','Offline'));
    row(status,'WAN IPv4',addr(d.wan.v4));row(status,'WAN IPv6',addr(d.wan6.v6)||absent);
    row(status,'LAN',addr(d.lan.v4));row(status,'DNS',addr(d.wan.dns));row(status,t('连接时长','Connected'),duration(d.wan.seconds));
    row(status,t('近期在线终端','Recently online'),d.online_clients);
    const sys=section(t('系统资源','System resources'));
    row(sys,t('运行时间','Uptime'),duration(d.uptime));row(sys,t('平均负载','Load'),d.load);
    for(const [label,m] of [[t('内存','Memory'),d.memory],[t('存储','Storage'),d.storage]]){
        const used=m&&(m.used??(m.total-m.available));
        row(sys,label,units(used)+' / '+units(m&&m.total));if(m)meter(sys,100*used/m.total);
    }
    const cpu=section(t('处理器','Processor'));
    for(const c of Object.values(d.cores)){
        const old=last&&Object.values(last.cores).find(x=>x.id===c.id);
        const pct=old&&dt>0&&dt<15&&c.total>old.total&&c.idle>=old.idle?100*(1-(c.idle-old.idle)/(c.total-old.total)):NaN;
        row(cpu,c.id,(c.khz?Math.round(c.khz/1000)+' MHz':'')+'  '+(Number.isFinite(pct)?fmt(pct)+'%':absent));meter(cpu,pct);
    }
    for(const [key,v] of Object.entries(d.thermal))row(cpu,key,fmt(v)+' °C');
    const ports=section(t('物理端口与服务','Ports and services'));
    for(const [name,p] of Object.entries(d.ports)){
        if(!p.physical)continue;
        row(ports,name,p.carrier==='0'?t('断开','Down'):p.speed>0?p.speed+' Mbps':absent);
        row(ports,'↓ / ↑',rate(speed(name,'rx'))+' / '+rate(speed(name,'tx')));
    }
    for(const [name,on] of Object.entries(d.services))row(ports,name,on?t('运行中','Running'):t('已停止','Stopped'));
    if (d.ota_update) row(ports,t('可用固件更新','Firmware update available'),d.ota_update);
    row(ports,t('OTA 验签公钥','OTA public key'),d.ota_ready?t('已配置','Installed'):t('未配置','Unavailable'));
    el('grid').replaceChildren(fragment);last=d;
}
async function poll(){
    if(!root.isConnected)return;
    if(!document.hidden){
        const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),6000);
        try{
            const r=await fetch(base+'/r76s_home/sample',{cache:'no-store',signal:abort.signal});
            if(!r.ok)throw new Error();
            render(await r.json());
            el('state').textContent=t('实时数据 · ','Live · ')+new Date().toLocaleTimeString();
        }catch(e){el('state').textContent=t('采样中断 · 数据已过期','Disconnected · stale data');last=null;}
        finally{clearTimeout(timer);}
    }
    setTimeout(poll,3000);
}
el('state').textContent=t('正在读取路由器状态','Reading router status');poll();
})();
