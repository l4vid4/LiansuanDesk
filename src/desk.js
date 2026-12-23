'use strict';
const $=id=>document.getElementById(id);
const icons={
 grid:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
 computer:"M3 4h18v13H3z M8 21h8 M12 17v4",share:"M3 15h6v6H3z M15 15h6v6h-6z M9 3h6v6H9z M6 15v-3h12v3 M12 9v3",
 log:"M5 3h14v18H5z M8 8h8 M8 12h8 M8 16h5",box:"M12 2 2.8 7.1v10L12 22l9.2-5V7z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5",
 api:"M8 6 2 12l6 6 M16 6l6 6-6 6 M14 3l-4 18",help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M9 9a3 3 0 1 1 4 2.8q-1 .5-1 2.2 M12 17v.2",
 shield:"M12 2 3 6v5q0 7 9 11 9-4 9-11V6Z M8 12l3 3 5-6",
 plus:"M5 12h14 M12 5v14",arrow:"M4 12h16m-6-6 6 6-6 6",play:"M6 3l14 9-14 9z",
 folder:"M2 5h7l2 3h11v12H2z M2 10h20",refresh:"M3 11a9 9 0 0 1 16-5l2 3m0-6v6h-6M21 13a9 9 0 0 1-16 5l-2-3m0 6v-6h6",
 cpu:"M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3M2 15h3M19 9h3M19 15h3",
 gpu:"M2 5h20v13H2z M6 18v3h10v-3 M13 11.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0 M16 10h3m-3 3h3",
 mem:"M2 5h20v12H2z M6 9v4 M10 9v4 M14 9v4 M18 9v4 M6 17v3 M10 17v3 M14 17v3 M18 17v3"
};
const icon=n=>'<svg viewBox="0 0 24 24"><path d="'+icons[n]+'"/></svg>';
document.querySelectorAll('[data-i]').forEach(i=>i.innerHTML=icon(i.dataset.i));
const esc=x=>String(x??'').replace(/[<>"'&]/g,c=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[c]));
const gb=x=>(x/1024).toFixed(1);
const total=(xs,k)=>xs.reduce((v,x)=>v+x[k],0);
let desk,s,page='overview',worker=false,timer=null,modelKey='',ipsKey=null,selectedMode='oll',planError='',locked=false,waiting=false;
const call=(action,p={})=>desk.request(action,JSON.stringify(p));
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,4200)}
function copy(text){call('copy',{text});toast('已复制到剪贴板')}
function go(id){
 if(!s)return;
 if(id!='logs'&&id!='worker'&&s.worker)return toast('切换前请先停止共享');
 if(id=='worker'&&(s.stage!='idle'||s.peers.length))return toast('切换前请先停止模型并移除已配对节点');
 if(id!='logs')worker=id=='worker';
 page=id;
 document.querySelectorAll('section').forEach(el=>el.hidden=el.id!=id);
 document.querySelectorAll('nav button').forEach(el=>{el.hidden=el.dataset.go!='logs'&&(worker!=(el.dataset.go=='worker'));el.classList.toggle('sel',el.dataset.go==id);if(el.dataset.go==id)$('pagetitle').textContent=el.textContent});
 $('hostrole').classList.toggle('sel',!worker);$('nodeRole').classList.toggle('sel',worker);$('crumb').textContent=worker?'算力节点':'调度主机';
 $('scroll').scrollTop=0;render();if(id=='deploy')preview();
}
document.querySelectorAll('nav button').forEach(el=>el.onclick=()=>go(el.dataset.go));
function openNodes(){$('pairs').value='';$('pairError').hidden=true;$('nodesDlg').showModal();$('pairs').focus()}
function add(){$('addbtn').disabled=true;$('addbtn').textContent='正在连接…';call('add',{text:$('pairs').value})}
function cfg(){return {index:$('models').selectedIndex,scope:$('scope').value,output:$('output').value,mode:$('mode').value,target:$('target').value,count:+$('count').value,ctx:+$('ctx').value,api:+$('port').value,autoBench:$('autoBench').checked}}
function useQwenPreset(){
 $('scope').value='solo';$('mode').value='manual';$('count').value=24;$('target').value='host';$('ctx').value=8192;
 render();preview();toast('已选择仅本机、24 个专家层、8192 上下文。点击启动模型即可验证。')
}
function perf(u){return u&&u.rss!=null?'进程工作集 '+u.rss+' MiB · 累计 CPU 时间 '+Number(u.seconds).toFixed(2)+' 秒':'节点未上报进程指标，请更新节点端'}
function preview(){if(!s||s.stage!='idle'||cfg().index<0)return;call('plan',cfg())}
function start(){if(locked)return;let c=cfg();if(s.preview?.warning?.includes('权重大于')){if(!confirm('权重超过预留后的可用容量，可能导致内存不足或系统明显变慢。仍要尝试吗？'))return;c.overcommit=true}waiting=true;$('start').disabled=true;call('start',c)}
function confirmStop(){if(confirm('确认停止模型并关闭 API？'))call('stop')}
function share(){if(!$('bind').value)return toast('请选择内网地址');$('share').disabled=true;call('share',{ip:$('bind').value,mode:$('sharemode').value,threads:+$('threads').value})}
function stat(name,ico,value,unit,desc,ratio,color=''){
 return '<div class="stat"><div class="metrichead">'+name+'<i>'+icon(ico)+'</i></div><div class="value">'+value+'<small>'+unit+'</small></div><p>'+esc(desc)+'</p>'+(ratio==null?'':'<div class="meter '+color+'"><div style="width:'+Math.max(0,Math.min(100,ratio*100))+'%"></div></div>')+'</div>'
}
function overview(){
 let rows=[{info:s.hw,ip:s.ips[0]||'127.0.0.1',ok:true,local:true},...s.peers],all=rows.filter(p=>p.ok&&!p.info.busy).map(p=>p.info),gpu=all.flatMap(x=>x.gpus),cpu=all.filter(x=>x.cpuOn),vf=total(gpu,'free'),vt=total(gpu,'total'),rf=total(cpu,'free'),rt=total(cpu,'ram');
 $('metrics').innerHTML=stat('在线设备','share',all.length,'台','主机 1 台 · 可用节点 '+(all.length-1)+' 台',null)+stat('可用显存','gpu',gb(vf),'GiB',gpu.length+' 张显卡 · 共 '+gb(vt)+' GiB',vf/(vt||1))+stat('可用内存','mem',gb(rf),'GiB','已纳入 '+gb(rt)+' GiB 物理内存',rf/(rt||1),'blue')+stat('CPU 线程','cpu',total(cpu,'threads'),'线程','可用 CPU · '+cpu.length+' 台',null);
 $('ncount').textContent=rows.length;$('summary').textContent=s.metrics?'最近实测 '+s.metrics.speed+' token/s':'生成速度需加载模型后实测';
 $('nodes').innerHTML='<div class="row labels"><span>设备 / 地址</span><span>计算设备</span><span>可用显存</span><span>可用内存</span><span>状态</span><span></span></div>'+rows.map(p=>{
 let h=p.info,g=h.gpus,who=esc(h.name);
 return '<div class="row"><div><b>'+who+'</b><small>'+esc(p.ip)+'</small></div><div><b>'+esc(g.map(x=>x.name.replace('NVIDIA GeForce ','')).join('、')||'CPU')+'</b><small>'+esc(h.cpuOn?h.cpu.replace(' with Radeon Graphics','')+' · '+h.threads+' 线程':'仅显卡')+'</small></div><div>'+(p.ok&&g.length?gb(total(g,'free'))+' GiB':'—')+'</div><div>'+(p.ok&&h.cpuOn?gb(h.free)+' GiB':'—')+'</div><div><span class="badge '+(p.ok?'good':'wait')+'">'+(p.local?'主机':!p.ok?'离线':h.busy?'占用':'在线')+'</span>'+(p.local?'':'<small>'+esc(p.ok?p.ms+' ms':p.error)+'</small>')+'</div><div>'+(p.local?'':'<button class="text" data-ip="'+esc(p.ip)+'" '+(locked?'disabled':'')+'>移除</button>')+'</div></div>'
 }).join('');
 $('nodes').querySelectorAll('[data-ip]').forEach(b=>b.onclick=()=>call('remove',{ip:b.dataset.ip}));
 let history=s.history||[];
 $('joinhelp').hidden=!!s.peers.length||!!history.length;
 $('history').hidden=!history.length;
 $('history').innerHTML='<b>历史节点</b><small>断开保留记录，忘记将清除本机保存的配对信息。</small>'+history.map((h,i)=>{
  const online=s.peers.some(p=>p.ip===h.ip&&p.ok);
  return '<div class="kv"><div><b>'+esc(h.name)+'</b><small>'+esc(h.ip)+'</small></div><div class="line"><button class="on" data-again="'+i+'" '+(locked||online?'disabled':'')+'>'+(online?'已连接':'一键重连')+'</button><button data-new="'+i+'" '+(locked?'disabled':'')+'>重新配对</button><button class="text" data-forget="'+i+'" '+(locked?'disabled':'')+'>忘记</button></div></div>'
 }).join('');
 $('history').querySelectorAll('[data-again]').forEach(b=>b.onclick=()=>{b.disabled=true;call('reconnect',{ip:history[b.dataset.again].ip})});
 $('history').querySelectorAll('[data-new]').forEach(b=>b.onclick=()=>{openNodes();$('pairs').value=history[b.dataset.new].ip+' '});
 $('history').querySelectorAll('[data-forget]').forEach(b=>b.onclick=()=>{let ip=history[b.dataset.forget].ip;if(confirm('断开 '+ip+' 并删除本机保存的配对信息？'))call('forget',{ip})});
 $('modeltip').textContent=locked?(s.api?.model||'正在准备服务'):'本地模型 · '+s.models.length+' 个';
 $('modelhint').textContent=locked?'查看实际权重分布、调用地址与生成速度。':'选择 GGUF 模型，设置 MoE 专家卸载与 API 端口。';
 $('next').innerHTML=(locked?'查看服务':'配置模型')+'<i>'+icon('arrow')+'</i>';
}
function alloc(p,live){
 if(!p)return '';
 const note=p.outputNote?'<p>'+esc(p.outputNote)+'</p>':'';
 const label=d=>esc(d.label)+(d.blocks!=null?'<small> · '+d.blocks+' 层'+(d.output?' + 输出层':'')+'</small>':'');
 return note+'<div class="alloc muted"><span>设备</span><span>专家层数</span><span>预计权重</span><span>'+(live?'实际权重':'可用容量')+'</span></div>'+p.detail.map(d=>'<div class="alloc"><span>'+label(d)+'</span><span title="层编号 '+d.layers.join(', ')+'">'+(d.layers.length||'—')+'</span><span>'+d.approx+' MiB</span><strong>'+(live?(s.buffers[d.id]!=null?s.buffers[d.id].toFixed(1)+' MiB':'—'):gb(d.free)+' GiB')+'</strong></div>').join('')+(p.warning?'<p class="warn">'+esc(p.warning)+'</p>':'')
}
function deploy(){
 const m=s.models[$('models').selectedIndex],moe=!!m?.moe;
 $('qwenPreset').hidden=!(m?.arch=='qwen35moe'&&m?.moe==40&&m?.name.includes('35B')&&m?.name.includes('IQ3_S'));
 $('scopeNote').textContent={auto:'Qwen3.5 系列遇到远端 GTX 1650 时改用节点 CPU。',all:'强制使用远端显卡，GTX 1650 可能出现预热失败。',memory:'跳过节点显卡，保留远端 CPU 和内存。',solo:'无需移除已配对的节点，仅使用主机资源。'}[$('scope').value];
 $('outputNote').textContent={auto:'按显存和本次测速选择。设备自动时，主机能装下就不跨机。',host:'优先在主机输出，按层大小重新分配。显存不足时回退。',legacy:'按原设备顺序分配，方便对比测速。'}[$('output').value];
 $('target').querySelector('[value="remote"]').disabled=$('scope').value=='solo';
 $('path').textContent=s.folder||'未选择目录，请选择 GGUF 模型所在目录或单个文件。';
 $('modelinfo').textContent=m?[gb(m.size/1048576)+' GiB',m.arch,m.layers+' 层',moe?'MoE · '+m.experts+' 专家 / 激活 '+m.active+' · '+m.moe+' 个专家层':'未识别到独立专家张量',m.parts+' 个文件'].join('   /   '):'尚未选择模型';
 $('start').disabled=!m||locked||!s.ready||waiting||!!planError;
 $('mode').disabled=!moe||locked;
 $('countLabel').hidden=!moe||$('mode').value!='manual';
 $('targetLabel').hidden=!moe||$('mode').value=='off';
 $('moehint').textContent=moe?'优先卸载靠前的专家层。显存足够时，自动模式可能不使用节点内存。启动时按引擎复测的容量重新分配。':'此模型按整层分配。容量预估会预留部分空间，长上下文仍可能需要更多内存。';
 $('plan').innerHTML=!m?'':planError?'<p class="warn">'+esc(planError)+'</p>':alloc(locked?s.load:s.preview,false);
}
function workerPage(){
 const h=s.hw,w=s.worker;
 $('localHW').innerHTML='<b>'+esc(h.name)+'</b><p>'+esc(h.cpu)+' · '+h.threads+' 线程 · 可用内存 '+gb(h.free)+' GiB</p><p>'+esc(h.gpus.map(g=>g.name+' · 可用显存 '+gb(g.free)+' GiB').join(' / ')||'未检测到 CUDA 显卡，可以共享 CPU 与内存。')+'</p>';
 $('worksetup').hidden=!!w;$('pairing').hidden=!w;
 $('share').disabled=!s.ready||!s.ips.length||waiting;
 if(!w)return;
 let code=esc(w.key);
 $('pairing').innerHTML='<div class="head"><h2>共享已开启</h2><span class="badge good">'+(w.busy?'主机已连接':'等待任务')+'</span></div><p>监听 '+esc(w.ip)+':'+w.port+' · '+({gpu:'仅显卡',cpu:'CPU 与内存',both:'显卡 + CPU 与内存'}[w.mode])+(w.mode=='gpu'?'':' · '+w.threads+' 线程')+'</p><div class="pair">'+code+'</div><div class="line"><button class="primary" id="copyPair">复制 IP 和配对码</button><button id="rotate" '+(w.busy?'disabled':'')+'>刷新配对码</button><button class="danger" id="unshare">停止共享</button></div><p>'+(w.busy?'当前主机 '+esc(w.owner)+' 正在使用资源。':'将配对信息粘贴到主机的「添加节点」。')+' 重启后配对码保持不变，刷新后所有主机需要重新配对。仅在隔离的可信网络使用。</p>';
 $('rotate').onclick=()=>{if(confirm('刷新后，所有已保存的连接都需重新配对。继续吗？'))call('rotate')};
 $('copyPair').onclick=()=>copy(w.ip+' '+code);$('unshare').onclick=()=>{if(!w.busy||confirm('停止共享将中断主机推理，继续吗？'))call('unshare')};
 $('pairing').insertAdjacentHTML('beforeend','<div class="telemetry">本次共享接收 '+(w.inbound/1048576).toFixed(1)+' MiB · '+esc(perf(w.usage))+'</div><p>统计整个 RPC 进程。工作集含运行库和缓存，CPU 时间会随多线程计算累加。</p>');
}
function sample(kind){
 selectedMode=kind;
 $('ollbtn').classList.toggle('on',kind=='oll');$('oaibtn').classList.toggle('on',kind!='oll');
 const base='http://127.0.0.1:'+(s.api?.port||$('port').value);
 $('code').textContent="$body = @{ model = 'liansuan'; stream = $false; messages = @(@{ role = 'user'; content = 'Hello' }) } | ConvertTo-Json -Depth 5\nInvoke-RestMethod -Method Post -Uri '"+base+(kind=='oll'?'/api/chat':'/v1/chat/completions')+"' -Headers @{Authorization=('Bearer '+$env:LIANSUAN_API_KEY)} -ContentType 'application/json' -Body $body";
}
function service(){
 const g=s.api,b=s.metrics,ready=s.stage=='running';
 $('bench').disabled=!ready||s.testing;$('bench').textContent=s.testing?'正在测速…':'推理测速';$('stop').disabled=!locked||s.stage=='stopping';
 $('servetip').textContent=g?g.model+' · 监听 '+g.ip+':'+g.port+' · '+(ready?'已运行 ':s.phase+' · ')+s.elapsed+' 秒':'启动模型后，本页会显示连接地址和实际分配。';
 $('live').innerHTML=locked?'<div class="card"><div class="head"><h2>权重分布</h2><b>'+(b?b.speed+' token/s · '+b.n+' tokens':ready?'服务已就绪':'加载中…')+'</b></div>'+alloc(s.load,true)+'<p>'+(ready?'实际量取自引擎的模型缓冲区，不含 KV 缓存。测速结果仅代表当前模型与配置。':esc(s.logs.at(-1)))+'</p></div>':'<div class="card"><div class="head"><h2>尚未启动模型</h2><button onclick="go(\'deploy\')">前往模型部署</button></div></div>';
 if(locked&&s.traffic?.length){
   $('live').firstElementChild.insertAdjacentHTML('beforeend',s.traffic.map(t=>'<div class="telemetry">'+esc(t.ip)+' · 已发 '+(t.sent/1048576).toFixed(1)+' MiB · 已收 '+(t.received/1048576).toFixed(1)+' MiB<br>'+esc(perf(t.usage))+'</div>').join('')+'<p>传输量按本次连接统计。缓冲区分配后还需传输权重，模型就绪后再发起请求，观察节点 CPU 时间的变化。</p>')
 }
 let base='http://127.0.0.1:'+(g?.port||$('port').value);
 let urls=[['Ollama 地址',base],['OpenAI 地址',base+'/v1']];
 if(g){
  for(const ip of s.ips)urls.push(['内网地址','http://'+ip+':'+g.port]);
  urls.push(['API Key 密钥',g.token]);
 }
 $('urls').innerHTML=urls.map(([name,v],i)=>'<div class="kv"><div><b>'+name+'</b><code>'+esc(name.includes('密钥')?'••••••••••••••••':v)+'</code></div><button data-url="'+i+'" class="text">复制</button></div>').join('');
 $('urls').querySelectorAll('button').forEach(btn=>btn.onclick=()=>copy(urls[btn.dataset.url][1]));sample(selectedMode)
}
function render(){
 if(!s)return;
 locked=s.stage!='idle';
 $('detect').disabled=locked||!!s.worker;
 $('myname').textContent=s.hw.name;$('myip').textContent=s.ips[0]||'未检测到内网地址';
 $('status').textContent=s.worker?'共享中':!s.ready?'检测设备':({idle:worker?'未共享':'模型未启动',running:'服务运行中',starting:'加载模型中',stopping:'正在停止'}[s.stage]);
 $('status').className='badge '+(s.worker||s.stage=='running'?'good':locked?'wait':'');
 $('error').hidden=!s.err;
 if(s.err)$('error').innerHTML=esc(s.err)+'<button class="text" onclick="call(\'dismiss\')">关闭</button>';
 document.querySelectorAll('[data-idle]').forEach(el=>el.disabled=locked);
 const key=JSON.stringify(s.models.map(m=>m.path));
 if(key!==modelKey){
  modelKey=key;$('mode').value='auto';$('target').value='balance';$('count').value=2;
  $('models').innerHTML=s.models.map(m=>'<option>'+esc(m.name)+'</option>').join('');
  if(s.models.length&&page=='deploy')preview()
 }
 const ik=s.ips.join(',');
 if(ipsKey!==ik){
  ipsKey=ik;
  $('bind').innerHTML=s.ips.map(i=>'<option>'+esc(i)+'</option>').join('')||'<option value="">未检测到内网地址</option>';
  $('threads').value=Math.max(1,Math.floor(s.hw.threads/2));$('threads').max=s.hw.threads;
 }
 if(page=='overview')overview();
 if(page=='deploy')deploy();
 if(page=='worker')workerPage();
 if(page=='service')service();
 if(page=='logs'){let box=$('logtext'),end=box.scrollHeight-box.scrollTop-box.clientHeight<40;let t=s.logs.join('\n');if(box.textContent!=t){box.textContent=t;if(end)box.scrollTop=box.scrollHeight}}
}
$('deploy').querySelectorAll('input,select').forEach(el=>el.onchange=()=>{
 if(el.id=='scope'&&el.value=='solo'&&$('target').value=='remote')$('target').value='host';
 if(el.id=='scope'&&el.value!='solo'&&$('target').value=='host')$('target').value='balance';
 if(el.id=='models'){$('mode').value='auto';$('target').value='balance';$('count').value=2}
 render();preview()
});
new QWebChannel(qt.webChannelTransport,ch=>{
 desk=ch.objects.desk;
 desk.event.connect(raw=>{
  let msg=JSON.parse(raw),a=msg.action,first=!s;s=msg.state;
  if(['start','share'].includes(a))waiting=false;
  if(a=='reconnect'&&!msg.error)toast('已重新连接节点');
  if(a=='detect'&&!msg.error)toast(s.hw.gpus.length?'已检测到 '+s.hw.gpus.length+' 个显卡设备':'引擎未列出显卡，请查看检测日志');
  if(a=='rotate'&&!msg.error)toast('已生成新的配对码');
  if(a=='plan')planError=msg.error;
  if(a=='add'){
   $('addbtn').disabled=false;$('addbtn').textContent='连接节点';
   $('pairError').hidden=!msg.error;$('pairError').textContent=msg.error;
   if(!msg.error){$('nodesDlg').close();$('pairs').value='';toast('节点已加入集群')}
  }else if(msg.error&&a!='plan')toast(msg.error);
  if(first){go('overview');return}
 if(a=='start'&&!msg.error){go('service');return}
 if(a=='start'&&msg.error)preview();
 if(a=='scan'&&!msg.error){planError='';toast('已读取 '+s.models.length+' 个主模型');if(page=='deploy')preview()}
  render();
 });
 call('sync')
});
