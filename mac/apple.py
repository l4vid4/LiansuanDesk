"""Apple silicon hardware and macOS login keychain."""
import functools,json,re,subprocess,time

def system(*args):
    return subprocess.check_output(args, text=True, timeout=4, stderr=subprocess.DEVNULL,
                                   env={'LC_ALL':'C','PATH':'/usr/bin:/bin:/usr/sbin:/sbin'}).strip()

def processor():
    try:return system('/usr/sbin/sysctl','-n','machdep.cpu.brand_string')
    except (OSError,subprocess.SubprocessError):return 'Apple Silicon'

def addresses():
    try:return re.findall(r'\binet\s+(\d+\.\d+\.\d+\.\d+)\s',system('/sbin/ifconfig','-a'))
    except (OSError,subprocess.SubprocessError):return []

@functools.lru_cache(maxsize=1)
def sample(tick):
    total=int(system('/usr/sbin/sysctl','-n','hw.memsize'))>>20
    stats=system('/usr/bin/vm_stat')
    page=int(re.search(r'page size of (\d+)',stats)[1])
    pages=sum(map(int,re.findall(r'Pages (?:free|inactive|speculative):\s+(\d+)',stats)))
    return total,min(total,pages*page>>20)

def memory():
    try:return sample(int(time.monotonic()//2))
    except Exception:return 0,0

def partition(gpus,free,mode):
    # Preserve a single system-wide pool even with a Windows host.
    cap=free if mode=='gpu' else max(0,min(free-2048,free*3//4))
    out=[]
    for g in gpus:
        amount=min(cap,g['free'],g['total'])
        out.append(dict(g,free=amount))
        free-=amount
        cap-=amount
    return out,free

def usage(pid):
    try:
        kb,elapsed=system('/bin/ps','-p',str(pid),'-o','rss=','-o','time=').split()
        seconds=0
        for part in elapsed.split(':'):seconds=seconds*60+float(part)
        return dict(seconds=round(seconds,3),rss=int(kb)>>10)
    except (ValueError,OSError,subprocess.SubprocessError):return {}

def lookup(sec):
    return {sec.kSecClass:sec.kSecClassGenericPassword,sec.kSecAttrService:'cn.liansuan.desk',
            sec.kSecAttrAccount:'pairing-v1'}

def load_pairs():
    import Security as sec
    status,data=sec.SecItemCopyMatching({**lookup(sec),sec.kSecReturnData:True},None)
    if status==sec.errSecItemNotFound:return None
    if status:raise ValueError(f'钥匙串读取失败 ({status})')
    pairs=json.loads(bytes(data))
    if not isinstance(pairs['history'],dict):raise ValueError('配对记录格式错误')
    return pairs

def store_pairs(pairs):
    import Security as sec,objc
    from Foundation import NSData
    with objc.autorelease_pool():
        blob=json.dumps(pairs,ensure_ascii=False,separators=(',',':')).encode()
        update={sec.kSecValueData:NSData.dataWithBytes_length_(blob,len(blob))}
        query=lookup(sec)
        status=sec.SecItemUpdate(query,update)
        if status==sec.errSecItemNotFound:status,_=sec.SecItemAdd({**query,**update},None)
        if status:raise ValueError(f'无法保存配对信息，请检查登录钥匙串权限 ({status})')
