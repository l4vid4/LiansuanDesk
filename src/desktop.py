import sys,os,asyncio,threading,json,traceback,contextlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ['LOCALAPPDATA'])/'LiansuanDesk'
DATA.mkdir(parents=True,exist_ok=True)
def fail(kind,value,tb):
    (DATA/'error.log').write_text(''.join(traceback.format_exception(kind,value,tb)),encoding='utf8')
    if sys.stderr:sys.__excepthook__(kind,value,tb)
    elif not globals().get('started'):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,str(value)+'\n'+str(DATA/'error.log'),'联算台启动失败',16)
sys.excepthook=fail
from PySide6.QtCore import QObject,QUrl,QTimer,Signal,Slot,QLockFile,Qt
from PySide6.QtWidgets import QApplication,QMessageBox,QFileDialog
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineCore import QWebEnginePage,QWebEngineProfile,QWebEngineUrlRequestInterceptor,QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebChannel import QWebChannel
from core import Core
HOMEPAGE=QUrl.fromLocalFile(str(ROOT/'index.html'))
PREF=DATA/'folder.txt'
class Block(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self,info):
        url=info.requestUrl()
        if url.scheme() in ('qrc','data'):return
        if url.isLocalFile() and not url.host() and Path(url.toLocalFile()).resolve().parent==ROOT:return
        info.block(True)
class Page(QWebEnginePage):
    def acceptNavigationRequest(self,url,*_):return url==HOMEPAGE
    def createWindow(self,*_):return None
    def javaScriptConsoleMessage(self,level,message,line,src):
        if sys.stderr:print('UI',line,message,file=sys.stderr)
class Window(QWebEngineView):
    def closeEvent(self,event):
        if self.busy and QMessageBox.question(self,'退出联算台','退出会立即停止模型或算力共享。确认退出吗？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            event.ignore();return
        super().closeEvent(event)
class Bridge(QObject):
    event=Signal(str)
    def __init__(self,view):
        super().__init__(view)
        self.view=view;self.closed=False
        self.loop=asyncio.new_event_loop()
        pref=PREF.read_text('utf8').strip() if PREF.exists() else ''
        self.c=Core(pref if pref and Path(pref).exists() else '')
        self.lock=asyncio.Lock()
        self.t=threading.Thread(target=self.loop.run_forever,daemon=True)
        self.t.start()
        self.submit(self.main())
    def submit(self,coro):return asyncio.run_coroutine_threadsafe(coro,self.loop)
    async def main(self):
        await self.c.boot()
        while not self.closed:
            self.send()
            await asyncio.sleep(1)
    def send(self,action='',err=''):
        if self.closed:return
        s=self.c.state()
        self.view.busy=bool(s['worker']) or s['stage']!='idle'
        self.event.emit(json.dumps(dict(action=action,error=err,state=s),ensure_ascii=False))
    async def command(self,action,obj):
        async with self.lock:
            if self.closed:return
            try:
                if action!='sync':await self.c.execute(action,obj)
                if action=='scan':PREF.write_text(self.c.folder,'utf8')
                self.send(action)
            except Exception as e:self.send(action,str(e))
    @Slot(str,str)
    def request(self,action,body):
        obj=json.loads(body)
        if action=='copy':
            QApplication.clipboard().setText(str(obj['text'])[:20000]);return
        if action in ('folder','file'):
            base=self.c.folder or str(Path.home())
            if action=='folder':path=QFileDialog.getExistingDirectory(self.view,'选择 GGUF 模型目录',base)
            else:path=QFileDialog.getOpenFileName(self.view,'选择主模型或分片',base,'GGUF 模型 (*.gguf)')[0]
            if not path:return
            action='scan';obj={'folder':path}
        self.submit(self.command(action,obj))
    def shutdown(self):
        self.closed=True
        async def shutdown():
            async with self.lock:await self.c.close()
        with contextlib.suppress(Exception):self.submit(shutdown()).result(7)
        self.loop.call_soon_threadsafe(self.loop.stop);self.t.join(1)

def run():
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Liansuan.Desktop.1')
    app=QApplication(sys.argv[:1])
    app.setApplicationName('联算台')
    lock=QLockFile(str(DATA/'running.lock'))
    if not lock.tryLock(10):
        QMessageBox.information(None,'联算台','联算台已在运行，请在任务栏切换到现有窗口。');return
    app.setWindowIcon(QIcon(str(ROOT/'app.ico')))
    window=Window();window.busy=False
    window.setWindowTitle('联算台  ·  局域网推理集群')
    rect=app.primaryScreen().availableGeometry()
    window.setMinimumSize(min(990,rect.width()-20),min(648,rect.height()-50))
    window.resize(min(1280,rect.width()-24),min(862,rect.height()-65))
    window.setContextMenuPolicy(Qt.NoContextMenu)
    profile=QWebEngineProfile(app)
    block=Block(profile);profile.setUrlRequestInterceptor(block)
    page=Page(profile,window);window.setPage(page)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)
    page.settings().setAttribute(QWebEngineSettings.JavascriptCanOpenWindows,False)
    bridge=Bridge(window);channel=QWebChannel(page);channel.registerObject('desk',bridge);page.setWebChannel(channel)
    window.load(HOMEPAGE)
    if '--render' in sys.argv:
        mode=sys.argv[sys.argv.index('--render')+1]
        window.resize(1240,825);window.setAttribute(Qt.WA_DontShowOnScreen,True)
        def capture():
            if mode in ('deploy','worker','logs','service','overview'):page.runJavaScript('go("'+mode+'")')
            elif mode=='add':page.runJavaScript('openNodes()')
            def save():
                window.grab().save(str(Path.cwd()/(mode+'.png')));app.quit()
            QTimer.singleShot(1100,save)
        QTimer.singleShot(4700,capture)
    window.show();app.aboutToQuit.connect(bridge.shutdown)
    globals()['started']=True
    app.exec();window.deleteLater();lock.unlock()
if __name__=='__main__':run()
