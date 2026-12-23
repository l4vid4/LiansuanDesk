"""Build on Windows from the pinned native arm64 release archives in build/mac."""
import hashlib,io,plistlib,tarfile,zipfile,re,struct,subprocess
from pathlib import Path,PurePosixPath
from PIL import Image
from package import package
MAC=Path(__file__).resolve().parent
ROOT=MAC.parent
CACHE=ROOT/'build/mac'
SRC=ROOT/'src'
BUNDLE='联算台.app/Contents/'
NAME='联算台-macOS-arm64'
APP=ROOT/(NAME+'.app.zip')
PKG=ROOT/(NAME+'.pkg')
files={}
def put(name,data,mode=0o644):
    assert name not in files and '..' not in PurePosixPath(name).parts
    if isinstance(data,str):data=data.encode()
    files[name]=(data,mode)

def read(p):return p.read_text('utf8').replace('\r\n','\n').rstrip()+'\n'
def archive(name,expected):
    p=CACHE/name
    assert hashlib.sha256(p.read_bytes()).hexdigest()==expected
    return tarfile.open(p)

def app():
    meta=dict(CFBundleIdentifier='cn.liansuan.desk',CFBundleDisplayName='联算台',CFBundleName='联算台',
        CFBundlePackageType='APPL',CFBundleExecutable='Liansuan',CFBundleIconFile='app.icns',
        CFBundleVersion='1',CFBundleShortVersionString='1.0.0',CFBundleInfoDictionaryVersion='6.0',
        CFBundleDevelopmentRegion='zh_CN',LSMinimumSystemVersion='13.3',LSArchitecturePriority=['arm64'],
        NSHighResolutionCapable=True,NSLocalNetworkUsageDescription='发现并连接已配对的局域网算力节点，为模型推理共享资源。')
    put('Info.plist',plistlib.dumps(meta))
    put('MacOS/Liansuan',read(MAC/'Liansuan'),0o755)
    ico=Image.open(SRC/'app.ico').convert('RGBA')
    out=io.BytesIO()
    ico.resize((1024,1024),Image.Resampling.LANCZOS).save(out,'ICNS')
    put('Resources/app.icns',out.getvalue())
    put('Resources/Mac安装说明.txt',read(MAC/'Mac安装说明.txt'))
    for path in [MAC/'apple.py',MAC/'macdesk.py',*(SRC/n for n in ['core.py','models.py','pairing.py','fabric.py','gateway.py'])]:
        s=read(path)
        compile(s,path.name,'exec')
        put('Resources/app/'+path.name,s)
    html=read(SRC/'index.html').replace('<script src="qrc:///qtwebchannel/qwebchannel.js"></script>','').replace(" qrc:","")
    html=html.replace('加密保存在此 Windows 账户下','保存在当前用户的登录钥匙串中').replace('显卡 + CPU 与内存','Metal + CPU（统一内存）').replace('只共享显卡','只共享 Metal').replace('共享内存供整层','CPU 和 Metal 共用统一内存，可用容量已分开计算。共享内存供整层')
    html=html.replace('复制 PowerShell','复制 curl 命令')
    js=read(SRC/'desk.js').replace('未检测到 CUDA 显卡','未检测到 Metal 设备')
    snippet=next(line for line in js.splitlines() if 'Invoke-RestMethod' in line)
    js=js.replace(snippet,""" const payload={model:'liansuan',stream:false,messages:[{role:'user',content:'Hello'}]};
 $('code').textContent="curl -sS '"+base+(kind=='oll'?'/api/chat':'/v1/chat/completions')+"' -H 'Authorization: Bearer '" + '"$LIANSUAN_API_KEY"' + " -H 'Content-Type: application/json' --data '"+JSON.stringify(payload)+"'";""")
    js=js.replace('new QWebChannel(qt.webChannelTransport,ch=>{\n desk=ch.objects.desk;\n desk.event.connect(raw=>{',
        "desk={request:(action,body)=>window.webkit.messageHandlers.desk.postMessage(JSON.stringify([action,JSON.parse(body)]))};\nwindow.receiveDesk=raw=>{")
    end=" });\n call('sync')\n});\n"
    assert js.endswith(end) and 'QWebChannel' not in js and 'qrc:' not in html
    js=js[:-len(end)]+"};\ncall('sync');\n"
    subprocess.run(['node','--check','-'],input=js.encode(),check=True)
    put('Resources/app/index.html',html)
    put('Resources/app/desk.js',js)
    put('Resources/app/style.css',read(SRC/'style.css')+'\nbody,input,select,textarea,button{font-family:-apple-system,"PingFang SC",sans-serif}\n')

def runtimes():
    with archive('py.tar.gz','d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8') as t:
        for m in t:
            if not m.isreg():continue
            if m.name=='python/bin/python3.13':
                data=t.extractfile(m).read()
                assert b'set_psk_server_callback' in data
                put('MacOS/python3.13',data,0o755)
            elif m.name.startswith('python/lib/python3.13/'):
                rel=m.name.split('/',3)[3]
                if rel.startswith(('site-packages/','test/','tkinter/','idlelib/','ensurepip/','turtledemo/','lib-dynload/_tkinter','config-')):continue
                put('Resources/'+m.name,t.extractfile(m).read(),0o755 if rel.endswith('.so') else 0o644)
    wheels=sorted((CACHE/'wheels').glob('pyobjc*13.1-cp313-cp313-*_universal2.whl'))
    assert len(wheels)==4
    for p in wheels:
        with zipfile.ZipFile(p) as z:
            for fn in z.namelist():
                if not fn.endswith('/'):put('Resources/packages/'+fn,z.read(fn),0o755 if fn.endswith('.so') else 0o644)
    with archive('engine.tar.gz','8823f4d9c70b8e69e51c86d361a7050bfa9a2b04d5ea2565f43e1757c8833a47') as t:
        # Materialize install names directly. No symlinks need to survive ZIP extraction.
        for m in t:
            name=PurePosixPath(m.name).name
            if name in ('llama-server','ggml-rpc-server','libllama-server-impl.dylib','LICENSE') or name.endswith('.1.dylib') and m.issym():
                put('Resources/llama/'+name,t.extractfile(m).read(),0o644 if name=='LICENSE' else 0o755)
    for n,(data,mode) in files.items():
        if n.startswith('Resources/llama/') and mode==0o755:
            assert data[:8]==bytes.fromhex('cffaedfe0c000001')
            for dep in re.findall(rb'@rpath/([a-zA-Z0-9.-]+\.dylib)\0',data):
                assert 'Resources/llama/'+dep.decode() in files,dep
            assert b'@loader_path' in data
    for n in ['MacOS/python3.13','Resources/llama/ggml-rpc-server','Resources/llama/llama-server','Resources/llama/libggml-metal.1.dylib']:
        assert files[n][1]==0o755

def build():
    app()
    runtimes()
    with zipfile.ZipFile(APP,'w') as z:
        dirs=set()
        for path,(data,mode) in sorted(files.items()):
            path=BUNDLE+path
            for d in reversed(PurePosixPath(path).parents):
                if str(d)=='.' or d in dirs:continue
                dirs.add(d)
                info=zipfile.ZipInfo(str(d)+'/')
                info.create_system=3
                info.external_attr=(0o40755<<16)|16
                z.writestr(info,b'')
            info=zipfile.ZipInfo(path)
            info.create_system=3
            info.external_attr=(0o100000|mode)<<16
            z.writestr(info,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
    with zipfile.ZipFile(APP) as z:assert z.testzip() is None
    PKG.write_bytes(package(read(MAC/'postinstall').encode(),APP.read_bytes(),sum(len(v[0]) for v in files.values())//1024))
    (ROOT/'Mac-SHA256.txt').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in [APP,PKG]),'utf8')
    print('Mac:',len(files),'files, ZIP',APP.stat().st_size,'PKG',PKG.stat().st_size)
if __name__=='__main__':build()
