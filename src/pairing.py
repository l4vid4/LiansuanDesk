"""Per-Windows-user pairing state. Keys never go into the host UI history."""
from pathlib import Path
import ctypes as c, os, json, secrets, sys

class Blob(c.Structure):
    _fields_=[('n',c.c_uint32),('p',c.c_void_p)]
def crypt(data,protect):
    b=c.create_string_buffer(data)
    src=Blob(len(data),c.addressof(b));out=Blob()
    fn=c.windll.crypt32.CryptProtectData if protect else c.windll.crypt32.CryptUnprotectData
    if not fn(c.byref(src),None,None,None,None,1,c.byref(out)):raise c.WinError()
    try:return c.string_at(out.p,out.n)
    finally:c.windll.kernel32.LocalFree(c.c_void_p(out.p))

def credentials(old=''):
    pin=old
    while pin==old:pin=f'{secrets.randbelow(10000):04d}'
    return {'pin':pin,'token':secrets.token_hex(32)}

class Vault:
    def __init__(self,root=None):
        self.keychain=sys.platform=='darwin'
        if self.keychain:
            import apple
            self.data={'history':{},'node':None}
            self.error=''
            try:self.data=apple.load_pairs() or self.data
            except Exception as exc:self.error='无法访问登录钥匙串，请允许联算台读取配对信息。'+str(exc)
            return
        self.path=Path(root or Path(os.environ['LOCALAPPDATA'])/'LiansuanDesk')/'peers.dat'
        self.error=''
        self.data={'history':{},'node':None}
        if self.path.exists():
            try:
                data=json.loads(crypt(self.path.read_bytes(),False))
                if not isinstance(data['history'],dict):raise ValueError()
                self.data=data
            except Exception:
                self.error='无法解密 peers.dat，请使用原 Windows 账户或先备份并移走该文件。'
    def save(self,data):
        if self.error:raise ValueError(self.error)
        if self.keychain:
            import apple
            apple.store_pairs(data)
            self.data=data
            return
        self.path.parent.mkdir(exist_ok=True,parents=True)
        tmp=self.path.with_suffix('.tmp')
        tmp.write_bytes(crypt(json.dumps(data).encode(),True))
        tmp.replace(self.path)
        self.data=data
    def node(self,rotate=False):
        current=self.data.get('node')
        if not current or rotate:
            current=credentials(current['pin'] if current else '')
            self.save(dict(self.data,node=current))
        return current
    def remember(self,peer):
        history=dict(self.data['history'])
        history.pop(peer.ip,None)
        history[peer.ip]=dict(name=peer.info['name'],code=peer.code,token=peer.token)
        self.save(dict(self.data,history=history))
    def forget(self,ip):
        history=dict(self.data['history'])
        history.pop(ip,None)
        self.save(dict(self.data,history=history))
    def history(self):
        return [{'ip':ip,'name':rec['name']} for ip,rec in reversed(list(self.data['history'].items()))]
