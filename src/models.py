"""Read only metadata and offsets. Never map or deserialize model weights in the UI."""
from pathlib import Path
from collections import defaultdict
import struct,re,math

MB=1<<20
SHARD=re.compile(r'^(.*)-(\d{5})-of-(\d{5})\.gguf$',re.I)
def header(path):
    size=path.stat().st_size
    with path.open('rb') as f:
        def read(n):
            b=f.read(n)
            if len(b)!=n:raise ValueError('文件截断')
            return b
        def num(fmt):return struct.unpack('<'+fmt,read(struct.calcsize('<'+fmt)))[0]
        def skip(n):
            if n>size-f.tell():raise ValueError('文件不完整')
            f.seek(n,1)
        def string(keep=True):
            n=num('Q')
            if not keep or n>16384:skip(n);return ''
            return read(n).decode('utf8','replace')
        fmts='BbHhIif?xxQqd'
        def val(t):
            if t==8:return string()
            if t==9:
                a,n=num('I'),num('Q')
                if a==8:
                    if n>4000000:raise ValueError('字符串数量异常')
                    for _ in range(n):string(False)
                elif a<len(fmts) and a!=9:skip(n*struct.calcsize('<'+fmts[a]))
                else:raise ValueError('未知数组格式')
                return None
            return num(fmts[t])
        if read(4)!=b'GGUF' or num('I') not in (2,3):raise ValueError('需 GGUF v2 或 v3')
        nt,nk=num('Q'),num('Q')
        if nk>150000 or nt>500000:raise ValueError('头部过大')
        meta={}
        for _ in range(nk):
            k=string()
            meta[k]=val(num('I'))
        tensors=[]
        for _ in range(nt):
            name=string()
            ndim=num('I')
            if not 1<=ndim<=4:raise ValueError('张量维度无效')
            skip(8*ndim+4)
            tensors.append((num('Q'),name))
        align=meta.get('general.alignment',32)
        end=size-((f.tell()+align-1)//align)*align
        if not tensors or max(tensors)[0]>=end:raise ValueError('张量数据缺失')
        tensors.sort()
        exp=defaultdict(int);sizes=defaultdict(int)
        for i,(offset,name) in enumerate(tensors):
            length=(tensors[i+1][0] if i+1<len(tensors) else end)-offset
            if name in ('output.weight','token_embd.weight'):meta['_bytes.'+name]=length
            layer=re.match(r'blk\.(\d+)\.',name)
            sizes[int(layer[1]) if layer else 'output' if name.startswith(('output.','output_norm.')) else 'input']+=length
            match=re.match(r'blk\.(\d+)\.ffn_.*_exps(?:\.|$)',name)
            if match:exp[int(match[1])]+=length
        return meta,exp,sizes

def inspect(path):
    path=Path(path).resolve()
    if path.suffix.lower()!='.gguf':raise ValueError('请选择 GGUF 模型')
    files=[path];name=path.stem
    m=SHARD.match(path.name)
    if m:
        name=m[1]
        if not 1<=int(m[3])<=1024:raise ValueError('分片数异常')
        files=[path.with_name(f'{name}-{i:05d}-of-{m[3]}.gguf') for i in range(1,int(m[3])+1)]
    weights=defaultdict(int);sizes=defaultdict(int);embedding=projection=0
    for i,f in enumerate(files):
        if not f.is_file():raise ValueError('缺少分片 '+f.name)
        meta,exp,part=header(f)
        embedding+=meta.get('_bytes.token_embd.weight',0)
        projection+=meta.get('_bytes.output.weight',0)
        for key,n in part.items():sizes[key]+=n
        if not i:top=meta
        if meta.get('split.count',len(files))!=len(files) or meta.get('split.no',i)!=i:raise ValueError('分片与文件名不符')
        for layer,n in exp.items():weights[layer]+=n
    arch=top.get('general.architecture','')
    if arch in ('clip','') or path.name.lower().startswith('mmproj'):raise ValueError('请选择主模型，而非投影文件')
    return dict(path=str(files[0]),name=name,arch=arch,parts=len(files),size=sum(f.stat().st_size for f in files),
        layers=top.get(arch+'.block_count',0),experts=top.get(arch+'.expert_count',0),
        active=top.get(arch+'.expert_used_count',0),context=top.get(arch+'.context_length',0),
        sizes=dict(sizes),expertBytes=dict(weights),tiedBytes=0 if projection else embedding,
        weights={k:math.ceil(v/MB) for k,v in sorted(weights.items())})

def discover(root):
    root=Path(root)
    if not root.is_dir():raise ValueError('目录不存在，请重新选择')
    found=[];errors=[]
    for p in sorted(root.rglob('*.gguf')):
        m=SHARD.match(p.name)
        if (m and m[2]!='00001') or p.name.lower().startswith(('mmproj','imatrix')):continue
        try:found.append(inspect(p))
        except Exception as e:errors.append(p.name+' · '+str(e))
    return sorted(found,key=lambda m:m['size']),errors

def budget(d):
    return max(0, int(d['free'])-(max(1536,int(d['total']*.12)) if d['cpu'] else 768))

def gpu_split(blocks,capacities,pin_last=False):
    # b13267 assigns layer i to the first cumulative fraction greater than i/N.
    # Find contiguous partitions by byte size, including the final projection.
    def pack(scale):
        end=0;parts=[]
        for j,cap in enumerate(capacities):
            start=end;size=0
            stop=len(blocks)-int(pin_last and j<len(capacities)-1)
            while end<stop and size+blocks[end]<=cap*MB*scale:
                size+=blocks[end];end+=1
            parts.append((end-start,size))
        return parts if end==len(blocks) else None
    best=pack(1)
    if best is None:return None
    lo,hi=0.,1.
    for _ in range(16):
        mid=(lo+hi)/2;trial=pack(mid)
        if trial is None:lo=mid
        else:hi=mid;best=trial
    return best

def output_bytes(m):
    # Tied embeddings can be mapped on CPU and duplicated on the output GPU.
    return m.get('sizes',{}).get('output',0)+m.get('tiedBytes',0)

def layer_budget(d,ctx):
    return max(0,budget(d)-max(0,ctx-4096)//16)

def fits_host(m,devices,ctx):
    sizes=m.get('sizes',{})
    if not output_bytes(m) or not m['layers'] or not all(i in sizes for i in range(m['layers'])):return False
    need=sum(sizes[i] for i in range(m['layers']))+output_bytes(m)
    return any(d['local'] and not d['cpu'] and layer_budget(d,ctx)*MB>=need for d in devices)

def layer_plan(m,devices,mode,count,target,ctx,pin_last=False):
    sizes=m.get('sizes',{});keys=sorted(m['weights']);layers=m['layers']
    gpu=[d for d in devices if not d['cpu'] and budget(d)]
    if not gpu or not layers or not all(i in sizes for i in range(layers)):return
    if not pin_last and (not keys or not sizes.get('output')):return
    output=output_bytes(m) if pin_last else sizes['output']
    if pin_last:
        if not output or not gpu[-1]['local'] or output>layer_budget(gpu[-1],ctx)*MB:return
        # In explicit CPU sharing mode keep the remote CPU on early layers.
        if not keys and all(d['local'] for d in gpu):
            remote=[d for d in devices if d['cpu'] and not d['local'] and budget(d)]
            gpu=remote+gpu
    cpu=[d for d in devices if d['cpu'] and (target=='balance' or d['local']==(target=='host'))]
    if keys and target=='remote' and not cpu and mode!='off':raise ValueError('请连接共享 CPU 的节点，或选择主机内存')
    if mode=='manual' and not 1<=int(count)<=len(keys):raise ValueError('请输入 1 至 %d 的专家层数'%len(keys))
    limits=[max(0,budget(d)-max(0,ctx-8192)//32) for d in gpu]
    if pin_last:
        limits=[layer_budget(d,ctx) for d in gpu]
        cpu_total=sum(cap for d,cap in zip(gpu,limits) if d['cpu'])
        gpu_total=sum(limits)-cpu_total
        if cpu_total and gpu_total:
            # Bound the CPU fraction on memory-rich nodes when GPUs can hold the model.
            needed=math.ceil((sum(sizes[i] for i in range(layers))+output)/MB)
            cap=max(gpu_total*3/8,needed-gpu_total+max(sizes[i] for i in range(layers))/MB)
            limits=[min(n,math.ceil(n*cap/cpu_total)) if d['cpu'] else n for d,n in zip(gpu,limits)]
    blocks=[sizes[i] for i in range(layers)]+[output]
    n={'manual':int(count),'off':0,'all':len(keys),'auto':0}[mode]
    for i in keys[:n]:blocks[i]-=m['expertBytes'][i]
    parts=gpu_split(blocks,limits,pin_last)
    while parts is None and mode=='auto' and n<len(keys):
        i=keys[n];blocks[i]-=m['expertBytes'][i];n+=1
        parts=gpu_split(blocks,limits,pin_last)
    if parts is None:
        if mode=='manual' and not pin_last:raise ValueError('指定层数不足，显卡无法容纳其余权重。请增加卸载层数或选自动。')
        return
    available={d['id']:budget(d)*MB for d in cpu}
    if 'CPU' in available:available['CPU']=max(0,available['CPU']-sizes.get('input',0))
    assigned=defaultdict(int);groups=defaultdict(list);warn=[]
    # Local mmap weights can be paged in from the GGUF. RPC buffers cannot.
    for i in keys[:n]:
        need=m['expertBytes'][i]
        choices=[d for d in cpu if available[d['id']]>=need]
        if choices:
            d=max(choices,key=lambda d:available[d['id']])
        elif 'CPU' in available:
            d=next(d for d in cpu if d['local'])
        else:raise ValueError('节点可用内存不足，请允许主机参与卸载或增加节点。')
        k=d['id'];available[k]-=need;assigned[k]+=need;groups[k].append(i)
    if available.get('CPU',0)<0:
        warn.append('部分本机专家权重需要通过 GGUF 文件映射按需读取，可能增加磁盘读取和延迟。')
    if ctx>8192:warn.append('长上下文会增加 KV 缓存占用。')
    if n and not any(not d['local'] and groups.get(d['id']) for d in cpu) and any(not d['local'] for d in cpu):
        warn.append('本次专家均在主机。需要强制使用远端 CPU 时，请选择仅节点内存。')
    assigned['CPU']+=sizes.get('input',0)
    share={};active=[(d,num,sz) for d,(num,sz) in zip(gpu,parts) if num]
    for j,(d,num,sz) in enumerate(active):
        assigned[d['id']]=sz
        # Keep boundaries 1/4 of a layer below an integer to avoid float rounding.
        share[d['id']]=4*num-int(j==0)+int(j==len(active)-1)
    opts=['-sm','layer','--fit','off','-ngl','all']
    use=[d['id'] for d in devices if d['id']!='CPU' and (d['id'] in share or groups.get(d['id']))]
    if pin_last:
        use=list(share)+[k for k in use if k not in share]
    opts+=['--device',','.join(use),'-ts',','.join(str(share.get(k,0)) for k in use)]
    if n and groups.get('CPU')==list(range(n)):opts+=['--n-cpu-moe',str(n)]
    elif n:
        overrides=[]
        for d in devices:
            ls=groups.get(d['id'])
            if ls:overrides.append(r'blk\.('+'|'.join(map(str,ls))+r')\.ffn_.*_exps\..*='+d['buffer'])
        opts+=['--override-tensor',','.join(overrides)]
    detail=[]
    for d in devices:
        k=d['id'];ls=groups.get(k,[])
        detail.append(dict(id=k,label=d['label'],layers=ls,expertMiB=round(sum(m['expertBytes'][i] for i in ls)/MB),
            free=d['free'],approx=round(assigned[k]/MB),budget=budget(d)))
    result=dict(options=opts,detail=detail,count=n,warning=' '.join(warn))
    if pin_last:
        order={d['id']:(j,num) for j,(d,num,sz) in enumerate(active)}
        for row in detail:
            if row['id'] in order:
                j,num=order[row['id']]
                last=j==len(active)-1
                row['blocks']=num-int(last)
                row['output']=last
        result['outputNote']=f"输出层 → {active[-1][0]['label']}（约 {math.ceil(output/MB)} MiB，已计入预计权重）"
    return result

def host_output_plan(m,devices,mode,count,target,ctx):
    local=[d for d in devices if d['local'] and not d['cpu'] and layer_budget(d,ctx)]
    if not local:return
    # Change the CLI order only. Never renumber RPC devices or tensor overrides.
    last=max(local,key=lambda d:layer_budget(d,ctx))
    order=[d for d in devices if not d['local']]+[d for d in local if d is not last]+[last]
    order.extend(d for d in devices if d['local'] and d['cpu'])
    return layer_plan(m,order,mode,count,target,ctx,pin_last=True)

def placement(model,devices,mode='auto',count=0,target='balance',ctx=4096):
    """Devices have RPC buffer names determined by the server's --list-devices output."""
    if mode not in ('auto','off','all','manual') or target not in ('balance','host','remote'):raise ValueError('分配选项无效')
    exact=layer_plan(model,devices,mode,count,target,ctx)
    if exact:return exact
    weights=model['weights']
    cpu=[d for d in devices if d['cpu']]
    gpu=[d for d in devices if not d['cpu'] and budget(d)]
    limits={d['id']:budget(d) for d in devices}
    gpu_mb=sum(limits[d['id']] for d in gpu)
    available=sum(limits.values())
    need=math.ceil(model['size']/MB)
    warn=[]
    if need>available:warn.append('权重大于预留后的可用总量，可能内存不足。')
    if ctx>8192:warn.append('长上下文会增加 KV 缓存占用。')
    pool=[d for d in cpu if target=='balance' or (d['local']==(target=='host'))]
    groups=defaultdict(list);amount=defaultdict(int)
    remaining=max(0,need-gpu_mb)
    # CPU-only pools split full layers, unless manual expert placement is explicitly requested.
    n={'auto':len(weights) if gpu else 0,'manual':int(count),'off':0,'all':len(weights)}[mode]
    if n<0 or n>len(weights):raise ValueError('专家层数量超出模型范围')
    if mode=='manual' and not n:raise ValueError('请输入要卸载的专家层数量')
    if n and not pool and mode!='auto':raise ValueError('请先连接共享 CPU 的算力节点')
    for layer,mb in list(weights.items())[:n]:
        if mode=='auto' and remaining<=0:break
        if not pool:break
        pick=max(pool,key=lambda d:limits[d['id']])
        key=pick['id']
        if limits[key]<mb:
            if mode!='auto':raise ValueError('CPU 可用内存不足，请减少专家层数或增加算力节点')
            break
        groups[key].append(layer);amount[key]+=mb;limits[key]-=mb;remaining-=mb
    # GPU first. If there is no room, allow whole layers on available CPU devices.
    whole=max(1,need-sum(amount.values()))
    overflow=max(0,whole-gpu_mb)
    ratios={d['id']:limits[d['id']] for d in gpu}
    # With no remote GPU selected, split dense models onto the paired CPU
    # even when the entire model happens to fit on the host GPU.
    if not overflow and not weights and gpu and all(d['local'] for d in gpu):
        remote=[d for d in cpu if not d['local'] and limits[d['id']]>0]
        spare=sum(limits[d['id']] for d in remote)
        if spare:
            fraction=min(3/11,spare/(2*whole))
            for d in remote:
                ratios[d['id']]=max(1,math.ceil(gpu_mb*fraction/(1-fraction)*limits[d['id']]/spare))
    if overflow:
        spare=sum(limits[d['id']] for d in cpu)
        for d in cpu:
            key=d['id']
            if limits[key]>0:ratios[key]=max(1,round(limits[key]*min(1,overflow/max(1,spare))))
    if not ratios:ratios['CPU']=1
    use=[d for d in devices if d['id']!='CPU' and (d['id'] in ratios or d['id'] in groups)]
    total=sum(ratios.values())
    parts=max(1,model['layers']+1)
    local_n=min(parts,math.ceil(parts*ratios.get('CPU',0)/total))
    if not use:local_n=parts
    opts=['-sm','layer','--fit','off','-ngl',str(parts-local_n) if local_n else 'all']
    if use and any(ratios.get(d['id'],0) for d in use):
        opts+=['--device',','.join(d['id'] for d in use),'-ts',','.join(str(ratios.get(d['id'],0)) for d in use)]
    elif not use:opts+=['--device','none']
    detail=[];overrides=[]
    for d in devices:
        key=d['id'];ls=groups.get(key,[])
        if ls:
            pat='|'.join(str(i) for i in ls)
            overrides.append(r'blk\.('+pat+r')\.ffn_.*_exps\..*='+d['buffer'])
        detail.append(dict(id=key,label=d['label'],layers=ls,expertMiB=amount[key],free=d['free'],
            approx=round(whole*ratios.get(key,0)/total)+amount[key],budget=budget(d)))
    if overrides:opts+=['--override-tensor',','.join(overrides)]
    if mode=='auto' and weights and remaining>0 and gpu:warn.append('专家卸载后仍有缺口，已尝试把整层分配给 CPU。')
    return dict(options=opts,detail=detail,count=sum(map(len,groups.values())),warning=' '.join(warn))
