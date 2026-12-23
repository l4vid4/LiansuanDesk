"""Fetch pinned engine archives and optional packaging dependencies into the project."""
from pathlib import Path
import argparse, hashlib, os, shutil, subprocess, sys, urllib.request, zipfile

ROOT=Path(__file__).resolve().parent
LLAMA='https://github.com/ggml-org/llama.cpp/releases/download/b13267/'
WIN={
    'llama-b13267-bin-win-cuda-13.5-x64.zip':'279713af21bac6d4d254b9d6639bdb0d1f64f69e2d86febec71e1d084647647c',
    'cudart-llama-bin-win-cuda-13.5-x64.zip':'c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba',
}
NEEDED={'llama-server.exe','ggml-rpc-server.exe','ggml-cuda.dll','ggml-rpc.dll',
        'cudart64_13.dll','cublas64_13.dll','cublasLt64_13.dll','ggml.dll',
        'ggml-base.dll','llama.dll','llama-common.dll','llama-server-impl.dll','mtmd.dll'}
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def fetch(url,target,sha):
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.is_file() and digest(target)==sha:return target
    print('Downloading',target.name,flush=True)
    tmp=target.with_suffix(target.suffix+'.part')
    try:
        with urllib.request.urlopen(url,timeout=120) as response,tmp.open('wb') as dest:
            shutil.copyfileobj(response,dest,1024*1024)
        if digest(tmp)!=sha:raise ValueError('SHA-256 mismatch: '+target.name)
        tmp.replace(target)
    except Exception:
        print('Manual download:',url,'\nSave as:',target, file=sys.stderr)
        raise
    finally:tmp.unlink(missing_ok=True)
    return target

def engine():
    dest=ROOT/'llama'
    cache=ROOT/'build/deps'
    archives=[fetch(LLAMA+name,cache/name,sha) for name,sha in WIN.items()]
    dest.mkdir(exist_ok=True)
    installed=set()
    for file in archives:
        with zipfile.ZipFile(file) as z:
            for item in z.infolist():
                name=Path(item.filename).name
                if item.is_dir() or not (name in NEEDED or name in ('libomp.dll','LICENSE-LLVM-OpenMP') or
                        name.startswith('ggml-') and name.endswith('.dll')):continue
                tmp=dest/(name+'.part')
                with z.open(item) as src,tmp.open('wb') as out:shutil.copyfileobj(src,out)
                tmp.replace(dest/name)
                installed.add(name)
    if NEEDED-installed or not any(n.startswith('ggml-cpu') for n in installed):
        raise RuntimeError('Missing engine files: '+str(NEEDED-installed))
    print('Engine ready:',dest)

def wheels(dest,platform,requirements):
    subprocess.run([sys.executable,'-m','pip','download','--only-binary=:all:','--platform',platform,
                    '--implementation','cp','--python-version','3.13','--abi','cp313',
                    '--dest',str(dest),*requirements],check=True)

def main():
    args=argparse.ArgumentParser()
    args.add_argument('target',choices=['engine','windows','mac'])
    target=args.parse_args().target
    if target=='mac':
        m=ROOT/'build/mac'
        fetch(LLAMA+'llama-b13267-bin-macos-arm64.tar.gz',m/'engine.tar.gz',
              '8823f4d9c70b8e69e51c86d361a7050bfa9a2b04d5ea2565f43e1757c8833a47')
        fetch('https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz',
              m/'py.tar.gz','d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8')
        wheels(m/'wheels','macosx_14_0_arm64',['-r',str(ROOT/'mac/requirements.txt')])
        return
    if os.name!='nt' or sys.maxsize<=2**32:raise RuntimeError('Use 64-bit Windows Python')
    engine()
    if target=='windows':
        cache=ROOT/'build/deps'
        fetch('https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip',cache/'embed.zip',
              '91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a')
        wheels(cache/'wheels','win_amd64',['-r',str(ROOT/'requirements.txt')])

if __name__=='__main__':main()
