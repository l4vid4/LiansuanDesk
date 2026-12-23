import asyncio as a,json,time,re,os,secrets,contextlib
from collections import deque
from pathlib import Path
import fabric as f,models
from pairing import Vault
from gateway import Gate,upstream

def default_folder():
    base=Path(__file__).resolve().parent
    for parent in [base.parent,base.parent.parent,base.parent.parent.parent]:
        for d in [parent/'models']:
            if d.is_dir():return str(d)
    return ''
def check(port,key):
    with upstream(port,key,'/health',timeout=1.5) as r:return r.status==200
def benchmark(port,key):
    msg={'model':'liansuan','messages':[{'role':'user','content':'请用一段话介绍银河系的结构。'}],'temperature':0,'max_tokens':48,'stream':False}
    t=time.monotonic()
    with upstream(port,key,'/v1/chat/completions',msg,timeout=180) as r:
        obj=json.load(r)
        if r.status!=200:raise ValueError(str(obj)[:220])
    n=obj['usage']['completion_tokens']
    return dict(speed=round(obj.get('timings',{}).get('predicted_per_second') or n/(time.monotonic()-t),2),n=n,
                sec=round(time.monotonic()-t,2),sample=(obj['choices'][0]['message'].get('content') or '').strip())
def describe(devices,info,here,addr='',actual=None):
    place='主机' if here else info['name']+' · '+addr.split(':')[0]
    seq=info['gpus']+([dict(id='CPU',name=info['cpu'],free=info['free'],total=info['ram'])] if info['cpuOn'] else [])
    for slot,item in enumerate(seq):
        name=item['id']
        if here:
            key=buf=name
            if actual and name in actual:item={**item,'free':min(item['free'],actual[name]['free'])}
        else:
            rpc='RPC'+str(sum(not d['local'] for d in devices))
            if actual is not None:
                if rpc not in actual or actual[rpc]['name'].strip()!=addr:raise ValueError('远端设备映射异常，请重新配对')
                item={**item,'free':min(item['free'],actual[rpc]['free'])}
            # llama.cpp numbers CLI devices globally but buffer names restart at each endpoint.
            key=rpc;buf=f'RPC{slot}[{addr}]'
        devices.append(dict(id=key,label=place+' / '+name,free=item['free'],total=item['total'],cpu=name=='CPU',local=here,buffer=buf))

class Core:
    def __init__(self,folder='',vault=None):
        self.vault=vault or Vault();self.recoveries=0
        self.hw=f.Hardware();self.ips=f.interfaces()
        self.peers={};self.worker=None;self.proc=None;self.gate=None
        self.stage='idle';self.items=[];self.folder=folder or default_folder()
        self.logs=deque(maxlen=160);self.load=None;self.preview=None;self.metrics=None;self.err=''
        self.buffers={};self.launch=None;self.monitor=None;self.testing=False;self.exiting=False
        self.activePeers=[];self.selected=None;self.started=0
        self.tail=deque(maxlen=9);self.phase=''
        self.rates={};self.rate_key=None
    def log(self,msg):
        self.logs.append(time.strftime('%H:%M:%S')+'  '+msg)
    async def boot(self):
        self.log('联算台 · llama.cpp b13267 · 离线模式')
        if self.vault.error:self.log(self.vault.error)
        self.monitor=a.create_task(self.watch())
        if self.folder:
            try:await self.scan(self.folder)
            except Exception as e:self.log(str(e))
    async def watch(self):
        next_check=0
        last_detect=''
        while not self.exiting:
            try:
                if self.worker and self.worker.proc.poll()!=None:
                    await self.recover()
                if self.stage=='running' and self.proc.poll()!=None:
                    await self.stop();self.err='推理引擎意外退出，检查节点连接、内存和日志。';self.log(self.err)
                if time.time()>=next_check:
                    next_check=time.time()+6
                    peers=list(self.peers.values())
                    res=await a.gather(self.hw.refresh(idle=self.stage=='idle' and not self.worker),a.to_thread(f.interfaces),*(p.probe() for p in peers),return_exceptions=True)
                    if isinstance(res[0],Exception):self.log('资源检测失败 '+str(res[0]))
                    elif self.hw.detect_msg!=last_detect:
                        last_detect=self.hw.detect_msg
                        self.log(last_detect)
                        if self.stage=='idle':self.preview=None
                    if isinstance(res[1],list):self.ips=res[1]
                    if self.stage in ('starting','running') and any(p.fails>=3 for p in self.activePeers):
                        await self.stop();self.err='节点连续掉线，模型已停止。重新配对后再启动。';self.log(self.err)
            except Exception as e:self.log('监测 '+str(e))
            await a.sleep(.7)
    def state(self):
        w=self.worker;g=self.gate
        return dict(hw=self.hw.info(),ready=self.hw.ready,ips=self.ips,stage=self.stage,err=self.err,
            history=self.vault.history(),
            peers=[dict(ip=p.ip,info=p.info,ok=p.ok,error=p.error,ms=p.ms) for p in self.peers.values()],
            worker=dict(ip=w.ip,port=w.public,key=w.key,mode=w.mode,threads=w.threads,busy=w.busy,owner=w.owner,
                        inbound=w.sent,usage=f.usage(w.proc)) if w else None,
            phase=self.phase,traffic=[dict(ip=p.ip,sent=p.sent,received=p.received,usage=p.info.get('usage')) for p in self.activePeers],
            folder=self.folder,models=[dict({k:v for k,v in m.items() if k not in ('weights','sizes','expertBytes')},moe=len(m['weights']),expMB=sum(m['weights'].values())) for m in self.items],
            logs=list(self.logs),preview=self.preview,load=self.load,metrics=self.metrics,testing=self.testing,buffers=self.buffers,
            api=dict(port=g.api,ip=g.ip,token=g.token,model=g.model['name']) if g else None,
            elapsed=int(time.time()-self.started) if self.started else 0)
    def idle(self):
        if self.stage!='idle' or self.worker:raise ValueError('请先停止当前服务')
    async def scan(self,folder):
        self.idle()
        p=Path(folder)
        if p.is_file():items=[await a.to_thread(models.inspect,p)];bad=[]
        else:items,bad=await a.to_thread(models.discover,p)
        self.folder=str(p);self.items=items;self.preview=None
        self.log(f'发现 {len(items)} 个可选模型')
        for line in bad[:8]:self.log(line)
        if not items:raise ValueError('没有找到完整的 GGUF 主模型，请查看运行日志。')
    async def share(self,ip,mode,threads,port=f.PORT):
        self.idle()
        if self.peers:raise ValueError('切换为算力节点前请移除已配对的节点')
        await self.hw.refresh(force=not self.hw.gpu and mode!='cpu')
        w=f.Worker(self.hw,self.log)
        await w.start(ip,mode,threads,port,self.vault.node())
        self.recoveries=0
        self.worker=w;self.err=''
    async def recover(self):
        w=self.worker
        self.log(f'节点引擎退出 0x{w.proc.returncode & 0xffffffff:08X}')
        for line in w.tail:
            if line:self.log(line[:360])
        await w.close()
        if self.worker is not w:return
        if self.recoveries>=1:
            self.worker=None;self.err='节点引擎再次退出，已停止共享，请查看节点日志。';return
        self.recoveries+=1
        mode='cpu' if w.mode=='both' else w.mode
        fresh=f.Worker(self.hw,self.log)
        try:await fresh.start(w.ip,mode,w.threads,w.public,self.vault.node())
        except Exception as e:
            if self.worker is w:self.worker=None;self.err='节点重启失败 '+str(e)
            return
        if self.worker is not w:
            await fresh.close();return
        self.worker=fresh
        self.err=('显卡与 CPU 混合节点异常，已切换为仅 CPU 共享。' if w.mode=='both' else '节点引擎异常，已重启一次。')+'请在主机重新启动模型。'
        self.log(self.err)
    async def rotate(self):
        w=self.worker
        if not w:raise ValueError('请先开启共享')
        if w.busy:raise ValueError('请先在主机停止模型再刷新配对码')
        self.worker=None
        await w.close()
        self.vault.node(True)
        await self.share(w.ip,w.mode,w.threads,w.public)
        self.log('配对码已刷新，旧授权已作废')
    async def unshare(self):
        if self.worker:
            w=self.worker;self.worker=None
            await w.close();self.log('已停止共享，下次开启仍使用原配对码')
    async def connect_saved(self,ip,code,token=''):
        self.idle()
        ip=f.local_ip(ip)
        if ip.startswith('127.') or ip in self.ips:raise ValueError('主机已自动加入，请使用另一台电脑的地址')
        p=f.Peer(ip,code,token=token)
        await p.probe()
        if p.info['uid']==self.hw.uuid or any(v.info['uid']==p.info['uid'] for k,v in self.peers.items() if k!=ip):raise ValueError('重复节点')
        self.vault.remember(p)
        self.peers[ip]=p;self.log('节点已连接 '+p.ip);self.preview=None
    async def add(self,text):
        self.idle()
        lines=[l.strip() for l in text.splitlines() if l.strip()]
        if not lines or len(lines)>16:raise ValueError('每行填写一组节点 IP 和配对码，最多 16 行')
        errors=[]
        for line in lines:
            try:
                words=re.split(r'[\s,，:]+',line)
                if len(words)<2:raise ValueError('请填写 IP 和配对码')
                ip=f.local_ip(words[0])
                await self.connect_saved(ip,''.join(words[1:]))
            except Exception as e:errors.append(str(e))
        if errors:raise ValueError(' · '.join(errors))
    def config(self,cfg):
        index=int(cfg['index'])
        if not 0<=index<len(self.items):raise ValueError('请先选择模型')
        m=self.items[index]
        ctx=int(cfg.get('ctx',4096))
        if not 512<=ctx<=min(m.get('context') or 131072,131072):raise ValueError('上下文需在 512 到模型上限内，最多 131072')
        api=int(cfg.get('api',11434))
        if not 1024<=api<=65535:raise ValueError('API 端口应为 1024 到 65535')
        return m,ctx,api
    def participants(self,cfg):
        scope=cfg.get('scope','all')
        if scope=='solo':return []
        if scope=='memory':
            peers=[p for p in self.peers.values() if p.info.get('cpuOn')]
            if not peers:raise ValueError('此模式需要至少一个共享 CPU 的节点')
            return peers
        if scope not in ('all','auto'):raise ValueError('设备范围无效')
        return list(self.peers.values())
    def plan(self,cfg,actual=None):
        m,ctx,api=self.config(cfg)
        policy=cfg.get('output','legacy')
        if policy not in ('auto','host','legacy'):raise ValueError('输出层策略无效')
        mode=cfg.get('mode','auto');count=cfg.get('count',0);target=cfg.get('target','balance')
        if not m['weights']:mode,count,target='auto',0,'balance'
        dev=[]
        skip=set()
        describe(dev,self.hw.info(),True,actual=actual)
        peers=self.participants(cfg) if actual is None else self.activePeers
        # Don't even open a tunnel when automatic selection can use a single host GPU.
        if (actual is None and policy=='auto' and cfg.get('scope')=='auto' and mode in ('auto','off')
                and target!='remote' and models.fits_host(m,dev,ctx)):
            peers=[]
        for p in peers:
            if not p.ok:raise ValueError('请移除或重新连接离线节点 '+p.ip)
            if p.info.get('busy'):raise ValueError('节点正在为其他主机工作 '+p.ip)
            first=len(dev)
            describe(dev,p.info,False,getattr(p,'addr',p.ip),actual)
            if cfg.get('scope')=='auto' and m['arch'] in ('qwen35','qwen35moe'):
                for slot,g in enumerate(p.info['gpus']):
                    if re.search(r'GTX\s*1650\b',g['name'],re.I):
                        if not p.info['cpuOn']:raise ValueError('此节点的 GTX 1650 在 Qwen 预热时存在兼容问题，请在节点同时开启 CPU 共享。')
                        skip.add(dev[first+slot]['id'])
            for d in dev[first:]:d['label']=d['label'].replace('127.0.0.1',p.ip)
        # Keep global RPC indices, even when skipping the GPU on a mixed node.
        if cfg.get('scope')=='memory':dev=[d for d in dev if d['local'] or d['cpu']]
        if skip:dev=[d for d in dev if d['id'] not in skip]
        if actual is not None:self.mapping={d['buffer']:d['id'] for d in dev}
        signature=(m['path'],m['size'],ctx,mode,count if mode=='manual' else 0,target,cfg.get('scope'),
                   tuple((d['id'],d['label'],d['total']) for d in dev))
        rates=self.rates.get(signature,{})
        prefer_old=(policy=='auto' and peers and rates.get('host',0)>0
                    and rates.get('legacy',0)>rates['host']*1.05)
        result=None
        if policy!='legacy' and not prefer_old:
            result=models.host_output_plan(m,dev,mode,count,target,ctx)
        if result:
            result['route']='host'
            if not peers and self.peers and cfg.get('scope')=='auto':
                result['outputNote']+=' · 主机显存充足，跳过跨机传输'
        else:
            result=models.placement(m,dev,mode,count,target,ctx)
            result['route']='legacy'
            if prefer_old:result['outputNote']='同配置实测原分配更快，沿用原分配。'
            elif policy!='legacy':result['outputNote']='无法在主机显存预算内完成分配，已回退到原分配。'
            else:result['outputNote']='原分配 · 输出层随引擎的最后一组层分配。'
        if peers and rates:
            result['outputNote']+=' · 本次会话测速 '+ ' / '.join(
                f'{label} {rates[k]} t/s' for k,label in [('host','主机输出'),('legacy','原分配')] if k in rates)
        result['localOnly']=not peers
        if actual is not None:self.rate_key=signature
        if skip:result['warning']='已避开 GTX 1650 的 Qwen 预热异常，改用节点 CPU 与内存。'+result['warning']
        return result
    async def start(self,cfg):
        self.idle()
        if not self.hw.ready:raise ValueError('设备检测中，请稍后')
        m,ctx,api=self.config(cfg)
        estimate=self.plan(cfg)
        if '权重大于' in estimate['warning'] and not cfg.get('overcommit'):
            raise ValueError('选择的模型超过可用容量，请确认风险或选择更小的量化模型')
        self.err='';self.metrics=None;self.load=None;self.buffers={}
        self.stage='starting';self.started=time.time();self.activePeers=[] if estimate['localOnly'] else self.participants(cfg)
        self.tail.clear();self.phase='检测设备与节点连接'
        self.launch=a.create_task(self._start(cfg,m,ctx,api))
    async def _start(self,cfg,m,ctx,api):
        try:
            port=f.unused();key=secrets.token_urlsafe(24)
            self.gate=Gate(port,key,api,m,ctx)
            self.log(f'模型 API 监听 {self.gate.ip}:{api} · 所有 IPv4 网卡 · 需要 API Key')
            self.log('正在检查连接与设备顺序')
            await self.hw.refresh()
            # Finalize the participant set before assigning RPC indices.
            if cfg.get('output')=='auto' and cfg.get('scope')=='auto':
                self.activePeers=[] if self.plan(cfg)['localOnly'] else self.participants(cfg)
            await a.gather(*(p.probe() for p in self.activePeers))
            for p in self.activePeers:await p.start()
            rpc=','.join(p.addr for p in self.activePeers)
            actual={d['id']:d for d in await a.to_thread(f.devices,rpc)}
            self.load=self.plan(cfg,actual)
            self.log(self.load['outputNote'])
            if self.load['warning']:self.log(self.load['warning'])
            if '权重大于' in self.load['warning'] and not cfg.get('overcommit'):
                raise ValueError('可用容量已下降，请重新评估资源分配后再启动。')
            for d in self.load['detail']:
                self.log(f"{d['id']} → {d['label']} · 专家 {len(d['layers'])} 层 · 约 {d['approx']} MiB")
            opts=self.load['options']
            self.phase='加载模型文件'
            args=[f.SERVER,'-m',m['path'],'--alias','liansuan','--host',f.LO,'--port',port,
                '--api-key',key,'--offline','--no-agent','--no-ui-mcp-proxy','--jinja','-np','1','-c',ctx,'-b','256','-ub','128',
                '--cache-ram','0','-t',min(16,max(1,self.hw.threads//2)),'-lv','4','--log-colors','off']
            if rpc:args+=['--rpc',rpc]
            if m['arch']=='qwen35moe':args+=['-fa','on']
            if m['arch']=='qwen35' and rpc and all(d['id']=='CPU' or d['label'].endswith('/ CPU') or not d['id'].startswith('RPC') for d in self.load['detail']):args+=['-fa','off']
            args+=opts
            self.log('正在加载 '+m['name']+' · '+(' '.join(opts)))
            proc=self.proc=f.spawn(args)
            loop=a.get_running_loop()
            def output():
                for line in proc.stdout:
                    msg=line.decode('utf8','replace').strip()
                    if msg:loop.call_soon_threadsafe(self.on_line,proc,msg)
            a.create_task(a.to_thread(output))
            for _ in range(4800):
                if proc.poll()!=None:
                    await a.sleep(.2)
                    for line in self.tail:self.log(line)
                    hint='可切换到「仅本机」排除节点因素。' if rpc else '请查看运行日志中的引擎输出。'
                    if rpc and any('Remote RPC server crashed' in line for line in self.tail):
                        hint='节点 RPC 连接异常关闭。请查看节点运行日志，确认共享恢复后选择「主机 + 节点 CPU 与内存」重试。'
                    raise RuntimeError(f'{self.phase}失败（退出码 {proc.returncode}）。'+hint)
                try:
                    if await a.to_thread(check,port,key):break
                except (OSError,TimeoutError):pass
                await a.sleep(.25)
            else:raise RuntimeError('模型加载超时')
            self.phase='服务就绪'
            self.stage='running';self.gate.ready=True;self.log(f'服务就绪 · {self.gate.ip}:{api} · 已启用 API Key 校验')
            if cfg.get('autoBench') and not self.testing:await self.bench()
        except Exception as e:
            self.err=str(e);self.log(self.err);await self._release()
    def on_line(self,proc,msg):
        if proc!=self.proc:return
        if self.stage=='starting' and not re.search(r'api.key|authorization|bearer|prompt =|model buffer size',msg,re.I):
            self.tail.append(msg[:450])
        if 'warming up' in msg:self.phase='模型预热'
        elif 'llama_context:' in msg:self.phase='初始化上下文和缓存'
        match=re.search(r'(\S+)\s+model buffer size\s*=\s*([\d.]+)\s*MiB',msg)
        if match:
            k=self.mapping.get(match[1],match[1])
            if k.startswith('CPU'):k='CPU'
            self.buffers[k]=round(self.buffers.get(k,0)+float(match[2]),2)
            self.phase='分配缓冲区并传输权重' if self.activePeers else '装载模型权重'
            if k=='CPU':return
            budget=next((d['budget'] for d in self.load['detail'] if d['id']==k),0)
            if budget and self.buffers[k]>budget+1:self.log(f'注意：{k} 模型缓冲区超过预留后的预算，可能需要增加专家卸载。')
        if match or re.search('error|failed|cannot|offloaded|out of memory|bad_alloc|assert|exceeded|eval time|allocating|exception|load_model: loading|not supported|unable to|unknown buffer',msg,re.I):
            if 'api-key' not in msg and 'prompt =' not in msg:self.log(msg[:400])
    async def _release(self):
        self.stage='stopping'
        if self.gate:self.gate.close();self.gate=None
        f.kill(self.proc);self.proc=None
        for p in self.activePeers:
            self.log(f'{p.ip} · 已发 {p.sent/1048576:.1f} MiB，已收 {p.received/1048576:.1f} MiB')
            await p.close()
        self.activePeers=[];self.started=0;self.stage='idle'
    async def stop(self):
        if self.launch and not self.launch.done():
            self.launch.cancel();await a.gather(self.launch,return_exceptions=True)
        await self._release()
        self.log('模型已停止，API 端口已关闭')
    async def bench(self):
        if self.stage!='running' or self.testing:raise ValueError('请等待模型就绪')
        self.testing=True;g=self.gate
        async def task():
            try:
                b=await a.to_thread(benchmark,g.port,g.key)
                if self.gate is g:
                    self.metrics=b;self.log(f"实测生成 {b['speed']} token/s")
                    if self.rate_key and b['speed']>0 and b['n']>=8:
                        self.rates.setdefault(self.rate_key,{})[self.load['route']]=b['speed']
            except Exception as e:
                if self.gate is g:self.err='测速失败 '+str(e);self.log(self.err)
            finally:self.testing=False
        a.create_task(task())
    async def close(self):
        self.exiting=True
        if self.monitor:self.monitor.cancel();await a.gather(self.monitor,return_exceptions=True)
        await self.stop();await self.unshare()
    async def execute(self,act,d):
        if act=='detect':
            self.idle()
            try:await self.hw.refresh(force=True)
            except Exception as e:
                self.log('重新检测失败 '+str(e))
                raise
            self.preview=None
            self.log('重新检测 · '+self.hw.detect_msg)
        elif act=='scan':await self.scan(d['folder'])
        elif act=='share':await self.share(d['ip'],d['mode'],d['threads'])
        elif act=='unshare':await self.unshare()
        elif act=='rotate':await self.rotate()
        elif act=='reconnect':
            saved=self.vault.data['history'].get(d['ip'])
            if not saved:raise ValueError('未找到历史记录')
            await self.connect_saved(d['ip'],saved['code'],saved['token'])
        elif act=='forget':
            self.idle();self.peers.pop(d['ip'],None);self.vault.forget(d['ip']);self.preview=None
        elif act=='add':await self.add(d['text'])
        elif act=='remove':
            self.idle();self.peers.pop(d['ip'],None);self.preview=None
        elif act=='start':await self.start(d)
        elif act=='stop':await self.stop()
        elif act=='bench':await self.bench()
        elif act=='plan':
            self.preview=None;self.preview=self.plan(d)
        elif act=='dismiss':self.err=''
        else:raise ValueError('不支持的操作')
