"""Build a macOS component package (flat XAR with a payload-free installer script)."""
import gzip,hashlib,struct,zlib
from xml.etree import ElementTree as ET

def scripts(entries):
    buf=bytearray()
    for inode,(name,mode,body) in enumerate([('.',0o40755,b''),*entries,('TRAILER!!!',0,b'')],1):
        filename=name.encode()+b'\0'
        buf.extend(('070707'+('%06o'*7+'%011o%06o%011o')%(0,inode,mode,0,0,1,0,0,len(filename),len(body))).encode())
        buf.extend(filename+body)
    buf.extend(bytes(-len(buf)%512))
    return gzip.compress(buf,compresslevel=1,mtime=0)

def archive(entries):
    root=ET.Element('xar')
    toc=ET.SubElement(root,'toc')
    sub=ET.SubElement
    check=sub(toc,'checksum',style='sha1')
    sub(check,'offset').text='0'
    sub(check,'size').text='20'
    payload=bytearray()
    def add(parent,items):
        for name,body in items.items():
            f=sub(parent,'file',id=str(len(root.findall('.//file'))+1))
            sub(f,'name').text=name
            isdir=isinstance(body,dict)
            sub(f,'type').text='directory' if isdir else 'file'
            sub(f,'mode').text='0755' if isdir else '0644'
            sub(f,'uid').text='0'
            sub(f,'gid').text='0'
            if isdir:
                add(f,body)
                continue
            d=sub(f,'data')
            sub(d,'length').text=str(len(body))
            sub(d,'offset').text=str(len(payload)+20)
            sub(d,'size').text=str(len(body))
            sub(d,'encoding',style='application/octet-stream')
            for how in ['archived','extracted']:
                sub(d,how+'-checksum',style='sha1').text=hashlib.sha1(body).hexdigest()
            payload.extend(body)
    add(toc,entries)
    raw=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    tocdata=zlib.compress(raw)
    return struct.pack('>4sHHQQI',b'xar!',28,1,len(tocdata),len(raw),1)+tocdata+hashlib.sha1(tocdata).digest()+payload

def package(post,zipdata,kb):
    dist=f"""<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
<title>联算台 · Apple 芯片版</title>
<options customize="never" require-scripts="false" hostArchitectures="arm64" rootVolumeOnly="true"/>
<volume-check><allowed-os-versions><os-version min="13.3"/></allowed-os-versions></volume-check>
<choices-outline><line choice="default"/></choices-outline>
<choice id="default" title="联算台" visible="false"><pkg-ref id="cn.liansuan.desktop.install"/></choice>
<pkg-ref id="cn.liansuan.desktop.install" version="1.0.0" installKBytes="{kb}" auth="Root">#Desk.pkg</pkg-ref>
</installer-gui-script>"""
    info="""<?xml version="1.0" encoding="utf-8"?>
<pkg-info format-version="2" identifier="cn.liansuan.desktop.install" version="1.0.0" install-location="/" auth="root" relocatable="false" overwrite-permissions="true">
<payload numberOfFiles="0" installKBytes="0"/>
<scripts><postinstall file="./postinstall"/></scripts>
</pkg-info>"""
    cp=scripts([('./postinstall',0o100755,post),('./app.zip',0o100644,zipdata)])
    return archive({'Distribution':dist.encode(),'Desk.pkg':{'PackageInfo':info.encode(),'Scripts':cp}})
