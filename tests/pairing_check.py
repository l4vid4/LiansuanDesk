"""Only loopback and isolated temporary data. No credentials in output."""
import asyncio as a,tempfile
from pathlib import Path
import core,fabric as f
from pairing import Vault

async def test(root):
    c=core.Core(vault=Vault(root))
    c.vault.save({'node':{'pin':'0039','token':f.secrets.token_hex(32)},'history':{}})
    try:
        await c.share(f.LO,'cpu',2,0)
        w=c.worker
        p=f.Peer(f.LO,w.key,w.public)
        assert len(w.key)==4 and w.key.isdigit()
        await p.probe()
        c.vault.remember(p)
        saved=Vault(root).data['history'][p.ip]
        assert saved['code']=='0039' and saved['token']==p.token
        assert p.token.encode() not in c.vault.path.read_bytes()
        await c.unshare()
        await c.share(f.LO,'cpu',2,0)
        assert c.worker.key==saved['code']
        q=f.Peer(f.LO,saved['code'],c.worker.public,token=saved['token'])
        await q.probe()
        await c.rotate()
        assert c.worker.key!=saved['code']
        try:await q.probe()
        except ValueError:pass
        else:raise AssertionError('old authorization accepted')
        v=f.Peer(f.LO,c.worker.key,c.worker.public);await v.probe()
        f.kill(c.worker.proc)
        await c.recover()
        await v.probe()
        assert c.worker.mode=='cpu'
        await c.unshare()
        await c.execute('forget',dict(ip=p.ip))
        assert not Vault(root).history()
        print('PASS PIN, DPAPI, restart, saved token, rotation, recovery and forget')
    finally:await c.close()
with tempfile.TemporaryDirectory() as root:a.run(test(root))
