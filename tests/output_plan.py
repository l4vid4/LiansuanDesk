"""No GPU, network, model or credentials needed. Run with the embedded Python."""
from types import SimpleNamespace
from models import MB
from core import Core

def info(name,free):
    return dict(name=name,cpu='test',cpuOn=True,free=9000,ram=16000,
                gpus=[dict(id='CUDA0',name='test GPU',free=free,total=8192)])

host=info('host',3400)
node=info('node',3600)
c=Core(vault=SimpleNamespace())
c.hw=SimpleNamespace(info=lambda:host)
p=SimpleNamespace(info=node,ip='10.1.2.3',ok=True,addr='127.0.0.1:31337')
c.peers={p.ip:p}
c.activePeers=[p]
sizes={i:128*MB for i in range(32)}
sizes.update(input=540*MB,output=796*MB)
m=dict(path='model.gguf',size=sum(sizes.values()),arch='qwen35',layers=32,sizes=sizes,weights={})
c.items=[m]
def plan(output='auto',scope='auto',**kw):
    return c.plan(dict(index=0,scope=scope,output=output,**kw))
def order(r):
    opts=r['options']
    return opts[opts.index('--device')+1]

assert order(plan('legacy'))=='CUDA0,RPC0'
r=plan()
assert order(r)=='RPC0,CUDA0'
assert sum(d.get('blocks',0) for d in r['detail'])==32
assert all(d['approx']<=d['budget'] for d in r['detail'])
assert next(d for d in r['detail'] if d.get('output'))['id']=='CUDA0'
actual={'CUDA0':host['gpus'][0],'RPC0':dict(name=p.addr,free=3600),'RPC1':dict(name=p.addr,free=9000)}
c.plan(dict(index=0,scope='auto',output='auto'),actual)
c.rates[c.rate_key]={'host':20,'legacy':25}
assert plan()['route']=='legacy' and plan('host')['route']=='host'
c.rates.clear()
node['gpus'][0]['free']=7200
host['gpus'][0]['free']=1450
assert plan('host')['route']=='legacy'
host['gpus'][0]['free']=7200
assert plan()['localOnly'] and order(plan())=='CUDA0'
assert order(plan('host','memory'))=='RPC1,CUDA0'
assert order(plan('host','solo'))=='CUDA0'
sizes['output']=0
m['tiedBytes']=540*MB
assert next(d for d in plan()['detail'] if d.get('output'))['approx']==32*128+540
m.update(weights={0:96,1:96},expertBytes={0:96*MB,1:96*MB})
r=plan('host',mode='manual',count=2,target='remote')
assert r['count']==2 and order(r)=='RPC0,CUDA0,RPC1'
assert 'RPC1[127.0.0.1:31337]' in r['options'][-1]
print('PASS local selection, output budgeting, fallback, saved benchmark, tied weights, MoE and RPC mapping')
