"""Windows x64. Run python prepare.py windows, then python build.py [--setup]."""
from pathlib import Path
import shutil,sys,zipfile,subprocess,os,hashlib
here=Path(__file__).resolve().parent
deps=here/'build/deps'
engine=here/'llama'
if (here/'build/inputs.json').is_file():
    import json
    inputs=json.loads((here/'build/inputs.json').read_text('utf8'))
    if not (deps/'embed.zip').is_file():deps=here/inputs['deps']
    if not engine.is_dir():engine=here/inputs['engine']
if not (engine/'llama-server.exe').is_file() or not (deps/'embed.zip').is_file():
    sys.exit('Missing Windows dependencies. Run: python prepare.py windows')
out=here/'应用'
exe=out/'联算台.exe'
work=here/'build'
work.mkdir(exist_ok=True)
csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
def copy(src,dst):
    dst.parent.mkdir(exist_ok=True,parents=True)
    if not dst.exists() or dst.stat().st_mtime_ns!=src.stat().st_mtime_ns or dst.stat().st_size!=src.stat().st_size:
        shutil.copy2(src,dst)
def compile_cs(src,dst):
    subprocess.run([csc,'/nologo','/optimize+','/target:winexe','/platform:x64','/codepage:65001','/win32manifest:'+str(here/'app.manifest'),'/win32icon:'+str(out/'app/app.ico'),'/reference:System.IO.Compression.dll','/out:'+str(dst),str(here/src)],check=True)
py=out/'py'
if not (py/'python.exe').exists():
    with zipfile.ZipFile(deps/'embed.zip') as z:z.extractall(py)
(py/'python313._pth').write_text('python313.zip\n.\n../app\n',encoding='ascii')
qt='Core Gui Widgets Network WebEngineCore WebEngineWidgets WebChannel PrintSupport OpenGL OpenGLWidgets Qml QmlModels QmlWorkerScript QmlMeta QmlIntegration Quick QuickWidgets Positioning WebSockets Sql Svg Xml Pdf Concurrent DBus QuickControls2'.split()
for p in (deps/'wheels').glob('*.whl'):
    if not p.name.startswith(('pyside6_', 'shiboken6-')):continue
    with zipfile.ZipFile(p) as z:
        for n in z.namelist():
            if n.endswith('/'):continue
            part=n.split('/')[-1]
            if not (n.startswith('shiboken6/') or '/licenses/' in n or n.startswith('PySide6/resources/') and '.debug.' not in n or n.startswith(('PySide6/plugins/platforms/qwindows','PySide6/plugins/imageformats/qico','PySide6/plugins/styles/','PySide6/translations/qtwebengine_locales/zh-CN','PySide6/translations/qtwebengine_locales/en-US')) or n.startswith('PySide6/') and n.count('/')==1 and (part.endswith('.py') or part.startswith(('msvcp','vcruntime','concrt','pyside6','QtWebEngineProcess','opengl32sw')) or part in ['Qt6'+q+'.dll' for q in qt]+['Qt'+q+'.pyd' for q in qt])):continue
            if not (py/n).exists():z.extract(n,py)
for p in engine.iterdir():
    if p.name in ['ggml-rpc-server.exe','llama-server.exe','LICENSE-LLVM-OpenMP'] or p.suffix=='.dll' and (p.name.startswith(('ggml','cublas','cudart')) or p.name in ['libomp.dll','llama.dll','llama-common.dll','llama-server-impl.dll','mtmd.dll']):
        copy(p,out/'llama'/p.name)
for p in (here/'src').iterdir():
    if p.is_file():copy(p,out/'app'/p.name)
for p in (here/'licenses').iterdir():
    if p.is_file():copy(p,out/'licenses'/p.name)
for p in (py/'PySide6').glob('*.dll'):
    if p.name.startswith(('vcruntime140','msvcp140','concrt140')):copy(p,out/'llama'/p.name)
if (here/'使用说明.md').exists():copy(here/'使用说明.md',out/'使用说明.md')
if not (py/'PySide6/QtWebEngineWidgets.pyd').exists():sys.exit('Missing Qt wheels. Run: python prepare.py windows')
if (here/'launcher.cs').exists() and ('--installer-only' not in sys.argv or not exe.exists()):compile_cs('launcher.cs',exe)
if '--setup' in sys.argv or '--stub' in sys.argv:
    stub=work/'setup.exe'
    compile_cs('installer.cs',stub)
    if '--stub' in sys.argv:sys.exit(0)
    body=work/'payload.zip'
    with zipfile.ZipFile(body,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for p in out.rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts:z.write(p,p.relative_to(out))
    setup=work/'联算台-安装程序.exe'
    with setup.open('wb') as f:
        f.write(stub.read_bytes())
        with body.open('rb') as src:shutil.copyfileobj(src,f)
        f.write(body.stat().st_size.to_bytes(8,'little'))
        with body.open('rb') as src:f.write(hashlib.file_digest(src,'sha256').digest())
    if '--stage' not in sys.argv:
        setup=setup.replace(here/setup.name)
        with setup.open('rb') as src:sha=hashlib.file_digest(src,'sha256').hexdigest().upper()
        (here/'SHA256.txt').write_text(sha+'  '+setup.name+'\n',encoding='utf8')
    print(setup, setup.stat().st_size)
