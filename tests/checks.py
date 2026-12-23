"""Check authorization and planner edge cases without a LAN or any loaded model."""
import http.client as hc
import fabric as f
from models import placement,MB
from gateway import API_KEY,Gate
m=dict(name='demo',size=7200*MB,arch='demo',weights={i:200 for i in range(2,27)},layers=32)
devs=[dict(id=k,label=k,buffer=buf,total=total,free=free,cpu=cpu,local=local)
      for k,buf,total,free,cpu,local in [('CPU','CPU',16000,6000,True,True),('CUDA0','CUDA0',8192,7168,False,True),('RPC0','RPC0[127.0.0.1:50800]',16000,9000,True,False)]]
assert placement(m,devs)['count']==4
assert placement(m,devs,'manual',2,'remote')['detail'][-1]['layers']==[2,3]
assert placement(m,devs,'off')['count']==0
assert placement(m,devs,'all')['count']==25
assert placement(m,devs[:1])['options'][-1]=='none'
try:placement(m,devs[:2],'manual',2,'remote')
except ValueError:pass
else:raise AssertionError('missing remote CPU')
for addr in ('0.0.0.0','255.255.255.255','1.1.1.1','::1','example.com'):
    try:f.local_ip(addr)
    except ValueError:pass
    else:raise AssertionError(addr)
port=f.unused()
g=Gate(f.unused(),'test',port,m,2048)
auth={'Authorization':'Bearer '+API_KEY}
def status(host,headers,path='/api/tags',method='GET'):
    h=hc.HTTPConnection(host,port,timeout=3);h.request(method,path,headers=headers)
    r=h.getresponse();data=r.read();h.close()
    assert API_KEY.encode() not in data
    return r.status
try:
    assert len(g.servers)==1 and g.servers[0].socket.getsockname()==('0.0.0.0',port)
    assert status(f.LO,{})==401
    assert status(f.LO,auth)==503
    g.ready=True
    assert status(f.LO,{**auth,'Host':'remote.local'})==403
    assert status(f.LO,{**auth,'Origin':'https://example.com'})==403
    for host in [f.LO,*f.interfaces()]:
        for headers in ({},{'Authorization':'Bearer wrong'},{'Api_Key':'wrong'},{**auth,'X-API-Key':API_KEY}):
            assert status(host,headers)==401
        assert status(host,{},'/health')==401
        assert status(host,{},'/v1/models')==401
        for route in ('/api/chat','/api/generate','/v1/chat/completions'):
            assert status(host,{},route,'POST')==401
        assert status(host,auth)==200
        assert status(host,{'X-API-Key':API_KEY},'/health')==200
        assert status(host,{'api_key':API_KEY},'/api/version')==200
        assert status(host,auth,'/api/chat','POST')==200
        print('PASS API on',host)
finally:g.close()
print('PASS placement, bind scope, origin guard and Bearer authentication')
