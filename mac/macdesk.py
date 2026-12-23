"""Native AppKit shell for the same local UI and cluster controller."""
import asyncio,contextlib,fcntl,json,sys,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
sys.path.insert(1,str(ROOT.parent/'packages'))
DATA=Path.home()/'Library/Application Support/LiansuanDesk'
DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
PREF=DATA/'folder.txt'
from Cocoa import (NSApplication,NSWindow,NSAlert,NSMenu,NSPasteboard,NSPasteboardTypeString,
                   NSOpenPanel,NSModalResponseOK,NSAlertFirstButtonReturn,NSScreen,NSMakeRect,
                   NSMakeSize,NSApplicationActivationPolicyRegular,NSObject,NSURL,NSMenuItem)
from WebKit import WKWebView,WKWebViewConfiguration,WKWebsiteDataStore
from PyObjCTools import AppHelper
import objc
from core import Core

def confirm(text):
    alert=NSAlert.alloc().init()
    alert.setMessageText_(text)
    alert.addButtonWithTitle_('继续')
    alert.addButtonWithTitle_('取消')
    return alert.runModal()==NSAlertFirstButtonReturn

class Desk(NSObject):
    @objc.python_method
    def setup(self,app):
        self.closed=False
        self.ready=False
        self.loop=asyncio.new_event_loop()
        self.lock=asyncio.Lock()
        folder=PREF.read_text('utf8') if PREF.exists() else ''
        self.c=Core(folder if folder and Path(folder).exists() else '')
        menu=NSMenu.alloc().init()
        for label,items in [('联算台',[('退出联算台','terminate:','q')]),
                            ('编辑',[('剪切','cut:','x'),('复制','copy:','c'),('粘贴','paste:','v'),('全选','selectAll:','a')])]:
            top=NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(label,None,'')
            menu.addItem_(top)
            sub=NSMenu.alloc().initWithTitle_(label)
            for text,act,key in items:sub.addItemWithTitle_action_keyEquivalent_(text,act,key)
            top.setSubmenu_(sub)
        app.setMainMenu_(menu)
        size=NSScreen.mainScreen().visibleFrame().size
        rect=NSMakeRect(0,0,min(1280,size.width-20),min(860,size.height-55))
        self.window=NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(rect,15,2,False)
        self.window.setReleasedWhenClosed_(False)
        self.window.setMinSize_(NSMakeSize(min(990,rect.size.width),min(648,rect.size.height)))
        self.window.setTitle_('联算台  ·  局域网推理集群')
        self.window.center()
        cfg=WKWebViewConfiguration.alloc().init()
        cfg.setWebsiteDataStore_(WKWebsiteDataStore.nonPersistentDataStore())
        cfg.userContentController().addScriptMessageHandler_name_(self,'desk')
        self.web=WKWebView.alloc().initWithFrame_configuration_(rect,cfg)
        self.web.setUIDelegate_(self)
        self.web.setNavigationDelegate_(self)
        self.window.setContentView_(self.web)
        self.window.makeKeyAndOrderFront_(None)
        self.web.loadFileURL_allowingReadAccessToURL_(NSURL.fileURLWithPath_(str(ROOT/'index.html')),
                                                     NSURL.fileURLWithPath_isDirectory_(str(ROOT),True))
        threading.Thread(target=self.loop.run_forever,daemon=True).start()
        self.submit(self.watch())

    def webView_decidePolicyForNavigationAction_decisionHandler_(self,view,action,reply):
        url=action.request().URL()
        reply(1 if url and url.isFileURL() and Path(str(url.path())).resolve()==ROOT/'index.html' else 0)

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(self,view,text,frame,reply):
        reply(confirm(str(text)))

    @objc.python_method
    def submit(self,job):
        return asyncio.run_coroutine_threadsafe(job,self.loop)

    @objc.python_method
    async def watch(self):
        await self.c.boot()
        while not self.closed:
            if self.ready:self.emit()
            await asyncio.sleep(1)

    @objc.python_method
    def display(self,js):
        if not self.closed:self.web.evaluateJavaScript_completionHandler_(js,None)

    @objc.python_method
    def emit(self,action='',error=''):
        if self.closed:return
        raw=json.dumps(dict(state=self.c.state(),action=action,error=error),ensure_ascii=False)
        with objc.autorelease_pool():
            AppHelper.callAfter(self.display,'window.receiveDesk('+json.dumps(raw)+')')

    @objc.python_method
    async def execute(self,act,params):
        async with self.lock:
            if self.closed:return
            try:
                if act!='sync':await self.c.execute(act,params)
                if act=='scan':PREF.write_text(self.c.folder,encoding='utf8')
                self.emit(act)
            except Exception as exc:self.emit(act,str(exc))

    def userContentController_didReceiveScriptMessage_(self,ctrl,msg):
        if not msg.frameInfo().isMainFrame() or self.closed:return
        act,params=json.loads(str(msg.body()))
        if act=='sync':self.ready=True
        if act=='copy':
            pb=NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.setString_forType_(str(params['text'])[:20000],NSPasteboardTypeString)
            return
        if act in ('folder','file'):
            picker=NSOpenPanel.openPanel()
            picker.setCanChooseDirectories_(act=='folder')
            picker.setCanChooseFiles_(act=='file')
            picker.setAllowsMultipleSelection_(False)
            if act=='file':picker.setAllowedFileTypes_(['gguf'])
            if picker.runModal()!=NSModalResponseOK:return
            act,params='scan',{'folder':str(picker.URL().path())}
        self.submit(self.execute(act,params))

    def applicationShouldTerminateAfterLastWindowClosed_(self,app):
        return True

    def applicationShouldTerminate_(self,app):
        if self.c.worker or self.c.stage!='idle':
            if not confirm('退出将停止模型或算力共享，确定继续吗？'):
                self.window.makeKeyAndOrderFront_(None)
                return 0
        return 1

    def applicationWillTerminate_(self,notification):
        self.closed=True
        async def close():
            async with self.lock:await self.c.close()
        try:self.submit(close()).result(10)
        except Exception:
            for p in (self.c.proc,getattr(self.c.worker,'proc',None)):
                if p and p.poll() is None:
                    with contextlib.suppress(OSError):p.kill()
        self.loop.call_soon_threadsafe(self.loop.stop)

if __name__=='__main__':
    lock=(DATA/'run.lock').open('a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:sys.exit(0)
    app=NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    delegate=Desk.alloc().init()
    app.setDelegate_(delegate)
    delegate.setup(app)
    app.activateIgnoringOtherApps_(True)
    app.run()
