"""Limited API adapter, deliberately excludes model management, file and agent routes."""
import http.client as hc
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from datetime import datetime,timezone
import threading, json, time, hashlib, socket, hmac

API_BIND='0.0.0.0'
import os, secrets
API_KEY=os.environ.get('LIANSUAN_API_KEY') or secrets.token_urlsafe(32)

def authorized(headers):
    # Reject duplicate or conflicting credentials. Never look in the URL.
    values=[(name,value) for name in ('Authorization','X-API-Key','Api_Key')
            for value in headers.get_all(name,[])]
    if len(values)!=1:return False
    name,value=values[0]
    if name=='Authorization':
        scheme,_,value=value.partition(' ')
        if scheme.lower()!='bearer':return False
    return hmac.compare_digest(value.strip().encode(),API_KEY.encode())

def now():return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
def encode(o):return json.dumps(o,ensure_ascii=False,separators=(',',':')).encode()
def upstream(port,key,path,body=None,timeout=600):
    c=hc.HTTPConnection('127.0.0.1',port,timeout=timeout)
    c.request('GET' if body is None else 'POST',path,None if body is None else encode(body),
              {'Authorization':'Bearer '+key,'Content-Type':'application/json','Connection':'close'})
    return c.getresponse()

def translate(body):
    opts=body.get('options') or {}
    stream=body.get('stream',True)
    if not isinstance(opts,dict) or not isinstance(stream,bool):raise ValueError('options 或 stream 参数无效')
    data=dict(stream=stream,model='liansuan')
    if stream:data['stream_options']={'include_usage':True}
    for k in ('temperature','top_p','top_k','seed','stop','min_p','repeat_penalty','presence_penalty','frequency_penalty'):
        if k in opts:data[k]=opts[k]
    if int(opts.get('num_predict',-1))>0:data['max_tokens']=int(opts['num_predict'])
    if body.get('format')=='json':data['response_format']={'type':'json_object'}
    elif isinstance(body.get('format'),dict):data['response_format']={'type':'json_schema','json_schema':{'name':'schema','schema':body['format']}}
    if body.get('images') or any(m.get('images') for m in body.get('messages',[])):raise ValueError('当前支持纯文本')
    if body.get('tools') or body.get('suffix') or body.get('template') or body.get('context'):raise ValueError('此兼容接口支持文本对话与生成，工具或自定义模板请使用 OpenAI 接口')
    if body.get('raw') and 'prompt' in body:
        data['prompt']=body['prompt'];return '/v1/completions',data
    if 'messages' in body:data['messages']=body['messages']
    else:
        data['messages']=[]
        if body.get('system'):data['messages'].append({'role':'system','content':body['system']})
        data['messages'].append({'role':'user','content':body.get('prompt','')})
    if isinstance(body.get('think'),bool):data['chat_template_kwargs']={'enable_thinking':body['think']}
    return '/v1/chat/completions',data

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def begin(self,status=200,mime='application/json',length=None):
        self.sent=True
        self.send_response(status);self.send_header('Content-Type',mime)
        if status==401:self.send_header('WWW-Authenticate','Bearer realm="Liansuan"')
        if length!=None:self.send_header('Content-Length',str(length))
        self.send_header('Cache-Control','no-store');self.send_header('Connection','close');self.end_headers()
    def out(self,obj,status=200):
        b=encode(obj);self.begin(status,length=len(b))
        if self.command!='HEAD':self.wfile.write(b)
    def line(self,o):self.wfile.write(encode(o)+b'\n');self.wfile.flush()
    def serve(self):
        self.sent=False
        try:
            self.connection.settimeout(25)
            g=self.server.gate
            host=self.headers.get('Host','').split(':')[0].lower()
            # A wildcard listener receives connections on multiple local addresses.
            if not host or host not in ('localhost',self.connection.getsockname()[0],socket.gethostname().lower(),g.ip) or self.headers.get('Origin') or self.headers.get('Sec-Fetch-Site')=='cross-site':
                return self.out({'error':'请通过主机 IP 使用 API 客户端连接'},403)
            if not authorized(self.headers):
                return self.out({'error':'Invalid or missing API key'},401)
            if not g.ready:return self.out({'error':'模型加载中'},503)
            path=self.path.partition('?')[0].rstrip('/') or '/'
            get=self.command!='POST'
            if get and path=='/':
                self.begin(200,'text/plain');self.wfile.write(b'Ollama compatible - Liansuan');return
            body=None
            if not get:
                n=int(self.headers.get('Content-Length','0'))
                if n<0 or n>8*1024*1024 or 'Transfer-Encoding' in self.headers:return self.out({'error':'请使用长度明确且不超过 8 MiB 的请求'},413)
                body=json.loads(self.rfile.read(n) or b'{}')
                if not isinstance(body,dict):raise ValueError('请求必须为 JSON 对象')
            if path=='/health' and get:return self.out({'status':'ok'})
            if path=='/api/version' and get:return self.out({'version':'0.1.0-liansuan','compatibility':'ollama-text'})
            if path in ('/api/tags','/api/ps') and get:return self.out({'models':[g.tag]})
            if not get and path.startswith('/api/'):
                name=body.get('model') or body.get('name') or 'liansuan'
                if name not in ['liansuan','liansuan:latest',g.model['name']]:return self.out({'error':'当前模型别名为 liansuan'},404)
                if path=='/api/show':
                    return self.out(dict(details=g.tag['details'],capabilities=['completion'],model_info={'general.architecture':g.model['arch'],g.model['arch']+'.context_length':g.context},parameters='num_ctx '+str(g.context)))
                if path in ('/api/chat','/api/generate'):
                    if not (body.get('messages') if path=='/api/chat' else body.get('prompt')):
                        return self.out({'model':name,'created_at':now(),'done':True,'done_reason':'load'})
                    return self.ollama(g,path,body,name)
            if get and path=='/v1/models' or not get and path in ('/v1/chat/completions','/v1/completions'):
                if body!=None:
                    if body.get('model','liansuan') not in ('liansuan','liansuan:latest',g.model['name']):return self.out({'error':'use model liansuan'},404)
                    body['model']='liansuan'
                    if path=='/v1/chat/completions' and any(not isinstance(m.get('content',''),str) for m in body.get('messages',[])):raise ValueError('当前只支持纯文本消息')
                    if any(k in body for k in ('lora','chat_template','tools_builtin','media_path')):raise ValueError('参数未开放')
                with upstream(g.port,g.key,path,body) as r:
                    if get and r.status==200:
                        return self.out({'object':'list','data':[{'id':'liansuan','object':'model','created':g.created,'owned_by':'local'}]})
                    self.begin(r.status,r.getheader('Content-Type','application/json'))
                    while b:=r.read1(65536):self.wfile.write(b)
                return
            self.out({'error':'未开放此接口'},404)
        except (BrokenPipeError,ConnectionResetError):pass
        except (ValueError,KeyError,TypeError,AttributeError) as e:
            if not self.sent:self.out({'error':str(e)},400)
        except Exception as e:
            if not self.sent:self.out({'error':'推理引擎未就绪 '+str(e)},502)
    do_POST=do_GET=do_HEAD=serve
    def ollama(self,g,path,body,name):
        t=time.perf_counter_ns()
        route,data=translate(body)
        stream=data['stream'];chat=path.endswith('chat')
        usage={};timings={};finish='stop'
        def frame(choice=None,done=False):
            o=dict(model=name,created_at=now(),done=done)
            choice=choice or {}
            msg=choice.get('delta') or choice.get('message') or {}
            value=msg.get('content') or choice.get('text') or ''
            if chat:o['message']={'role':'assistant','content':value}
            else:o['response']=value
            if msg.get('reasoning_content'):(o['message'] if chat else o)['thinking']=msg['reasoning_content']
            if done:o.update(done_reason=finish,total_duration=time.perf_counter_ns()-t,load_duration=0,prompt_eval_count=usage.get('prompt_tokens',0),eval_count=usage.get('completion_tokens',0),prompt_eval_duration=int(timings.get('prompt_ms',0)*1e6),eval_duration=int(timings.get('predicted_ms',0)*1e6))
            return o
        with upstream(g.port,g.key,route,data) as r:
            if r.status>=400:return self.out({'error':r.read(2000).decode('utf8','replace')},r.status)
            if not stream:
                item=json.load(r);usage=item.get('usage') or {};timings=item.get('timings') or {}
                choice=item['choices'][0];finish=choice.get('finish_reason') or 'stop'
                return self.out(frame(choice,True))
            self.begin(200,'application/x-ndjson')
            for line in r:
                if not line.startswith(b'data:'):continue
                raw=line[5:].strip()
                if raw==b'[DONE]':break
                item=json.loads(raw)
                if 'error' in item:return self.line({'error':str(item['error'])})
                usage=item.get('usage') or usage;timings=item.get('timings') or timings
                if item.get('choices'):
                    c=item['choices'][0];finish=c.get('finish_reason') or finish
                    o=frame(c)
                    if c.get('delta') or c.get('text'):self.line(o)
            self.line(frame(done=True))

class Server(ThreadingHTTPServer):
    allow_reuse_address=False
    def server_bind(self):
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        self.socket.bind(self.server_address)
        self.server_address=self.socket.getsockname()
    def handle_error(self,*args):pass
class Gate:
    def __init__(self,port,key,api,model,ctx):
        self.ready=False;self.port=port;self.key=key;self.ip=API_BIND;self.api=api
        self.servers=[];self.token=API_KEY
        self.model=model;self.context=ctx;self.created=int(time.time())
        self.tag=dict(name='liansuan:latest',model='liansuan:latest',size=model['size'],modified_at=now(),
            digest=hashlib.sha256((model['name']+str(model['size'])).encode()).hexdigest(),
            details=dict(format='gguf',family=model['arch'],families=[model['arch']],parameter_size='',quantization_level='GGUF'),context_length=ctx)
        try:
            s=Server((self.ip,api),Handler);s.gate=self
            threading.Thread(target=s.serve_forever,args=(.1,),daemon=True).start()
            self.servers.append(s)
        except OSError as e:
            self.close()
            raise RuntimeError(f'无法监听 {api}，请检查地址，或改用 11435 等空闲端口。{e}')
    def close(self):
        self.ready=False
        for s in self.servers:s.shutdown();s.server_close()
        self.servers=[]
