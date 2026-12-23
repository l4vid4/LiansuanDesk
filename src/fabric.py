"""Private-address, PSK protected transport. Raw ggml RPC processes never bind a LAN interface."""
import asyncio as a, socket, ssl, secrets, json, os, re, sys, ctypes as c
MAC=sys.platform=='darwin'
if MAC:import apple
else:import winreg
from pairing import credentials
from pathlib import Path
import ipaddress, subprocess, time, contextlib

BIN=Path(__file__).resolve().parents[1]/'llama'
LO='127.0.0.1'
PORT=51681
VERSION='lt1-b13267'
HIDE=0 if MAC else subprocess.CREATE_NO_WINDOW
SYS=Path('/usr/bin') if MAC else Path(os.environ['SystemRoot'])/'System32'
SERVER=BIN/('llama-server' if MAC else 'llama-server.exe')
RPC_SERVER=BIN/('ggml-rpc-server' if MAC else 'ggml-rpc-server.exe')
class Memory(c.Structure):
    _fields_=[('len',c.c_uint32),('load',c.c_uint32)]+[(n,c.c_uint64) for n in ('total','free','p','q','r','s','t')]
def ram():
    if MAC:return apple.memory()
    m=Memory();m.len=c.sizeof(m)
    c.windll.kernel32.GlobalMemoryStatusEx(c.byref(m))
    return m.total>>20,m.free>>20
def local_ip(s):
    i=ipaddress.IPv4Address(s.strip())
    if not any(i in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8')):
        raise ValueError('只支持内网 IPv4 地址')
    return str(i)
def interfaces():
    found=[]
    try:
        for ip in (apple.addresses() if MAC else socket.gethostbyname_ex(socket.gethostname())[2]):
            with contextlib.suppress(ValueError):
                if local_ip(ip) not in found and not ip.startswith('127.'):found.append(ip)
    except OSError:pass
    return found
def unused():
    with socket.socket() as s:s.bind((LO,0));return s.getsockname()[1]
def environment():
    return {k:v for k,v in os.environ.items() if not k.upper().startswith(('LLAMA_','GGML_','HF_','LIANSUAN_API_KEY'))}
def job_init():
    k=c.WinDLL('kernel32',use_last_error=True)
    k.CreateJobObjectW.restype=c.c_void_p
    j=c.c_void_p(k.CreateJobObjectW(None,None))
    info=c.create_string_buffer(144)
    c.c_uint32.from_buffer(info,16).value=0x2000
    if not j or not k.SetInformationJobObject(j,9,c.byref(info),144):return None
    return j
JOB=None if MAC else job_init()
def spawn(args):
    proc=subprocess.Popen([str(x) for x in args],cwd=BIN,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,creationflags=HIDE,env=environment())
    if JOB:c.windll.kernel32.AssignProcessToJobObject(JOB,c.c_void_p(int(proc._handle)))
    return proc
def kill(proc):
    if proc and proc.poll() is None:
        with contextlib.suppress(OSError,subprocess.TimeoutExpired):
            proc.terminate();proc.wait(3)
def run(args,timeout=10):
    r=subprocess.run([str(x) for x in args],cwd=BIN,capture_output=True,creationflags=HIDE,env=environment(),timeout=timeout)
    out=(r.stdout+r.stderr).decode('utf8','replace')
    if r.returncode:raise RuntimeError('检测失败 '+out[-300:]+f' ({r.returncode})')
    return out
def parse_devices(txt):
    return [dict(id=i,name=name,total=int(t),free=int(f)) for i,name,t,f in
            re.findall(r'^[ \t]*((?:CUDA|RPC|Metal|MTL)\d*):[ \t]+(.+?)[ \t]+\((\d+) MiB,[ \t]*(\d+) MiB free\)',txt,re.M)]
def devices(rpc=''):
    return parse_devices(run([SERVER]+(['--rpc',rpc] if rpc else [])+['--list-devices'],30))
def detect_local():
    txt=run([SERVER,'--list-devices'],30)
    gpu=parse_devices(txt)
    if gpu:return gpu,'已识别 '+', '.join(g['id']+' '+g['name'] for g in gpu)
    if MAC:return [],'推理引擎未列出 Metal 设备。'
    required=['ggml-cuda.dll','cudart64_13.dll','cublas64_13.dll','cublasLt64_13.dll']
    missing=[n for n in required if not (BIN/n).is_file()]
    if missing:hint='运行库缺失 '+', '.join(missing)
    elif 'CUDA_VISIBLE_DEVICES' in os.environ:hint='请检查 CUDA_VISIBLE_DEVICES 是否隐藏了显卡。'
    elif 'insufficient' in txt.lower():hint='驱动可能不满足 CUDA 13 要求，请检查 NVIDIA 驱动版本。'
    elif not (SYS/'nvcuda.dll').exists():hint='未找到 NVIDIA 驱动组件 nvcuda.dll。此版本仅支持 NVIDIA CUDA。'
    else:hint='未找到可用 CUDA 设备。请检查独显状态及驱动，或运行显卡诊断工具。'
    detail=' '.join(line.strip() for line in txt.splitlines() if re.search(r'cuda|failed|error',line,re.I))
    return [],hint+' '+detail[-360:]
class Hardware:
    def __init__(self):
        self.uuid=secrets.token_hex(12)
        self.name=socket.gethostname()
        self.cpu='x64 CPU'
        if MAC:self.cpu=apple.processor()
        else:
            with contextlib.suppress(OSError):
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as reg:
                    self.cpu=winreg.QueryValueEx(reg,'ProcessorNameString')[0].strip()
        self.threads=os.cpu_count() or 1
        self.gpu=[];self.ready=False;self.detect_msg='';self.retry_at=None
        self.scan_lock=a.Lock()
    async def refresh(self,force=False,idle=False):
        async with self.scan_lock:
            retry=idle and self.retry_at is not None and time.monotonic()>=self.retry_at
            if force or not self.ready or retry:
                initial=not self.ready
                self.gpu,self.detect_msg=await a.to_thread(detect_local)
                self.ready=True
                # A notebook GPU may still be waking up on the first probe.
                self.retry_at=time.monotonic()+10 if initial and not self.gpu else None
                return
            if not self.gpu or not (SYS/'nvidia-smi.exe').exists():return
            out=await a.to_thread(run,[SYS/'nvidia-smi.exe','--query-gpu=index,memory.free','--format=csv,noheader,nounits'],5)
            vals={f'CUDA{i.strip()}':int(mem) for i,mem in (line.split(',') for line in out.strip().splitlines())}
            self.gpu=[{**g,'free':min(g['total'],vals.get(g['id'],g['free']))} for g in self.gpu]
    def info(self,mode='both',threads=None):
        t,f=ram()
        gpu=self.gpu if mode!='cpu' else []
        if MAC:gpu,f=apple.partition(gpu,f,mode)
        return dict(uid=self.uuid,name=self.name,cpu=self.cpu,threads=threads or self.threads,
                    gpus=gpu,ram=t,free=f,cpuOn=mode!='gpu',ver=VERSION)
def keygen():return credentials()['pin']
def tls(key,server,token=''):
    code=key.replace('-','').replace(' ','').upper()
    if not re.fullmatch('[0-9]{4}|[A-Z2-7]{20}',code):raise ValueError('请输入节点显示的四位数字配对码')
    secret=code.encode('ascii')
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.maximum_version=ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers('ECDHE-PSK-CHACHA20-POLY1305')
    if server:
        attempts=[]
        def authenticate(identity):
            if identity=='lt2' and token:return token.encode('ascii')
            if identity!='pin':return b''
            now=time.monotonic()
            attempts[:]=[x for x in attempts if now-x<60]
            if len(attempts)>=5:return b''
            attempts.append(now)
            return secret
        ctx.set_psk_server_callback(authenticate)
        ctx.pinAttempts=attempts
    else:
        ctx.check_hostname=False;ctx.verify_mode=ssl.CERT_NONE
        if token:ctx.set_psk_client_callback(lambda hint:('lt2',token.encode('ascii')))
        else:ctx.set_psk_client_callback(lambda hint:('pin' if len(code)==4 else 'lt1',secret))
    return ctx
def usage(proc):
    if proc.poll()!=None:return {}
    if MAC:return apple.usage(proc.pid)
    handle=c.c_void_p(int(proc._handle))
    times=(c.c_uint64*4)()
    if not c.windll.kernel32.GetProcessTimes(handle,*[c.byref(times,i*8) for i in range(4)]):return {}
    # PROCESS_MEMORY_COUNTERS_EX on Windows x64, including WorkingSetSize.
    mem=(c.c_uint64*10)();mem[0]=c.sizeof(mem)
    if not c.windll.psapi.GetProcessMemoryInfo(handle,c.byref(mem),c.sizeof(mem)):return {}
    return dict(seconds=round((times[2]+times[3])/1e7,3),rss=mem[2]>>20)
async def pump(r,w,meter=None,key='sent'):
    while b:=await r.read(256*1024):
        w.write(b);await w.drain()
        if meter:setattr(meter,key,getattr(meter,key)+len(b))
async def pipe(r1,w1,r2,w2,meter=None):
    tasks=[a.create_task(pump(r1,w2,meter)),a.create_task(pump(r2,w1,meter,'received'))]
    try:await a.wait(tasks,return_when=a.FIRST_COMPLETED)
    finally:
        for t in tasks:t.cancel()
        await a.gather(*tasks,return_exceptions=True)
        w2.close()
class Listener:
    def __init__(self):
        self.active=set();self.server=None
        self.sent=self.received=0
    async def entry(self,r,w):
        t=a.current_task()
        self.active.add(t)
        try:
            if len(self.active)<=60:await self.handle(r,w)
        except (OSError,EOFError,ValueError,a.TimeoutError):pass
        finally:
            self.active.discard(t)
            w.close()
    async def close(self):
        if self.server:
            self.server.close()
            for t in list(self.active):t.cancel()
            await a.gather(*list(self.active),return_exceptions=True)
            await self.server.wait_closed()
            self.server=None
class Worker(Listener):
    def __init__(self,hw,log):
        super().__init__()
        self.hw=hw;self.log=log;self.proc=None;self.busy=0;self.owner=''
    async def start(self,ip,mode,threads,port=PORT,auth=None):
        self.ip=local_ip(ip)
        if ip!=LO and ip not in interfaces():raise ValueError('请检查本机内网地址')
        if mode not in ('gpu','cpu','both'):raise ValueError('设备类型错误')
        self.threads=min(max(1,int(threads)),self.hw.threads)
        self.mode=mode
        info=self.hw.info(mode)
        devs=[g['id'] for g in info['gpus']]+(['CPU'] if info['cpuOn'] else [])
        if not devs:raise ValueError('未检测到可用显卡，请改为 CPU 共享')
        self.port=unused()
        self.proc=spawn([RPC_SERVER,'-H',LO,'-p',self.port,'-d',','.join(devs),'-t',self.threads])
        self.tail=[]
        def trace():
            for l in self.proc.stdout:
                self.tail=(self.tail+[l.decode('utf8','replace').strip()])[-10:]
        a.create_task(a.to_thread(trace))
        try:
            for _ in range(150):
                if self.proc.poll() is not None:raise RuntimeError('节点引擎退出 '+' '.join(self.tail)[-320:])
                try:
                    _,w=await a.open_connection(LO,self.port);w.close();break
                except OSError:await a.sleep(.1)
            else:raise RuntimeError('引擎没有就绪')
            self.auth=auth or credentials()
            self.key=self.auth['pin']
            self.context=tls(self.key,True,self.auth['token'])
            self.server=await a.start_server(self.entry,self.ip,port,ssl=self.context,ssl_handshake_timeout=5,ssl_shutdown_timeout=1)
            self.public=self.server.sockets[0].getsockname()[1]
        except BaseException:
            kill(self.proc);raise
        self.log('已共享 '+', '.join(devs)+' · '+ip+':'+str(self.public))
    async def handle(self,r,w):
        cmd=await a.wait_for(r.readexactly(1),4)
        ip=w.get_extra_info('peername')[0]
        if self.proc.poll()!=None:return
        if cmd in (b'S',b'P'):
            info=self.hw.info(self.mode,self.threads)
            if cmd==b'P':
                self.context.pinAttempts.clear()
                info['token']=self.auth['token']
            info['usage']=usage(self.proc)
            info['busy']=self.busy>0 and self.owner!=ip
            w.write(json.dumps(info).encode()+b'\n');await w.drain()
        elif cmd==b'R' and (not self.busy or self.owner==ip):
            self.owner=ip;self.busy+=1
            try:
                rr,ww=await a.open_connection(LO,self.port)
                w.write(b'1');await w.drain()
                await pipe(r,w,rr,ww,self)
            finally:
                self.busy-=1
                if not self.busy:self.owner=''
    async def close(self):
        await super().close()
        kill(self.proc)
class Peer(Listener):
    def __init__(self,ip,key,port=PORT,token=''):
        super().__init__()
        self.code=key.replace('-','').strip().upper();self.token=token
        self.ip=local_ip(ip);self.tls=tls(self.code,False,token);self.port=port
        self.ok=False;self.info={};self.ms=0;self.error='';self.fails=0
    async def connect(self,cmd):
        r,w=await a.wait_for(a.open_connection(self.ip,self.port,ssl=self.tls,ssl_handshake_timeout=4,ssl_shutdown_timeout=1),5)
        w.write(cmd);await w.drain()
        return r,w
    async def probe(self):
        t=time.perf_counter()
        try:
            pairing=len(self.code)==4 and not self.token
            r,w=await self.connect(b'P' if pairing else b'S')
            try:info=json.loads(await a.wait_for(r.readline(),4))
            finally:w.close()
            if info.get('ver')!=VERSION:raise ValueError('请在两端安装相同版本')
            if pairing:
                token=info.pop('token','')
                if not re.fullmatch('[0-9a-f]{64}',token):raise ValueError('节点授权无效，请重新配对')
                self.token=token;self.tls=tls(self.code,False,token)
            if self.info and info['uid']!=self.info['uid']:raise ValueError('节点已更换，请重新配对')
            self.ms=round((time.perf_counter()-t)*1000,1)
            self.info=info;self.ok=True;self.error='';self.fails=0
        except Exception as e:
            self.ok=False;self.fails+=1
            self.error='配对失败，请核对配对码。连续输错请等一分钟再试。' if isinstance(e,(ssl.SSLError,ConnectionResetError)) else ('连接超时，请检查网络和防火墙' if isinstance(e,TimeoutError) else str(e))
            raise ValueError(self.ip+' · '+self.error) from e
    async def start(self):
        self.sent=self.received=0
        self.server=await a.start_server(self.entry,LO,0)
        self.addr=LO+':'+str(self.server.sockets[0].getsockname()[1])
    async def handle(self,r,w):
        rr,ww=await self.connect(b'R')
        try:
            if await a.wait_for(rr.readexactly(1),6)==b'1':await pipe(r,w,rr,ww,self)
        finally:ww.close()
