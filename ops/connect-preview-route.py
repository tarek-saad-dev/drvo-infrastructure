#!/usr/bin/env python3
"""Insert exactly one preview-only proxy route into an existing verified TLS vhost."""
import os, re, sys, subprocess, pathlib, tempfile
DOMAIN = 'agents.drvotech.com'
PREFIX = '/_drvo-connect-preview/'
RUN = pathlib.Path('/opt/drvo-connect-preview/.route')
MARK = '\n    # DRVO-CONNECT-PREVIEW-BEGIN\n    location ^~ /_drvo-connect-preview/ {\n        proxy_pass http://127.0.0.1:18442/_drvo-connect-preview/;\n        access_log off;\n        error_log /dev/null crit;\n        client_max_body_size 8k;\n        proxy_set_header Host $host;\n        proxy_set_header X-Forwarded-Proto https;\n        proxy_buffering off;\n        proxy_request_buffering off;\n        proxy_cache off;\n    }\n    # DRVO-CONNECT-PREVIEW-END\n'
def run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
def atomic(p, s):
    st=p.stat()
    fd,tmp=tempfile.mkstemp(prefix='.drvo-connect-',dir=p.parent)
    try:
        with os.fdopen(fd,'w') as f:
            os.fchmod(f.fileno(),st.st_mode & 0o777)
            os.fchown(f.fileno(),st.st_uid,st.st_gid)
            f.write(s)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def discover():
    dump=run('nginx','-T').stdout.decode()
    candidates=[]
    # nginx -T separates each loaded file, including included vhosts.
    for m in re.finditer(r'^# configuration file ([^\n]+):\n',dump,re.M):
        p=pathlib.Path(m.group(1)).resolve()
        if not p.is_relative_to('/etc/nginx') or not p.is_file() or p.stat().st_uid!=0: continue
        s=p.read_text()
        # Tokens ignore quoted strings and comments, allowing braces inside them.
        tokens=list(re.finditer(r'''#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{};]|[^\s{};#]+''',s))
        depth=0; stmt=[]; server=None
        for t in tokens:
            v=t.group()
            if v.startswith('#'): continue
            if v=='{':
                if stmt==['server']:
                    server={'depth':depth+1,'pos':t.end(),'names':[],'ssl':False}
                depth+=1;stmt=[]
            elif v=='}':
                if server and depth==server['depth']:
                    if DOMAIN in server['names'] and server['ssl']:
                        candidates.append((p,s,server['pos']))
                    server=None
                depth-=1;stmt=[]
            elif v==';':
                if server and depth==server['depth'] and stmt:
                    if stmt[0]=='server_name': server['names']+=stmt[1:]
                    if stmt[0]=='listen' and 'ssl' in stmt[1:]: server['ssl']=True
                stmt=[]
            else: stmt.append(v)
    if len(candidates)!=1 or PREFIX in dump or 'DRVO-CONNECT-PREVIEW-BEGIN' in dump:
        raise RuntimeError('TLS target not unique or route conflict')
    return candidates[0]
def remove():
    record=RUN/'target'
    if not record.exists(): return
    p=pathlib.Path(record.read_text()).resolve()
    if not p.is_relative_to('/etc/nginx') or p.stat().st_uid!=0: raise RuntimeError('invalid target')
    s=p.read_text()
    if MARK not in s:
        if 'DRVO-CONNECT-PREVIEW-BEGIN' in s: raise RuntimeError('route changed')
        return
    if s.count(MARK)!=1: raise RuntimeError('duplicate route')
    atomic(p,s.replace(MARK,'',1))
    try:
        run('nginx','-t'); run('systemctl','reload','nginx')
    except Exception:
        atomic(p,s); raise
def add():
    p,s,pos=discover()
    (RUN/'target').write_text(str(p))
    if p.read_text()!=s: raise RuntimeError('concurrent nginx edit')
    atomic(p,s[:pos]+MARK+s[pos:])
    try:
        run('nginx','-t');run('systemctl','reload','nginx')
    except Exception:
        atomic(p,s);run('nginx','-t');run('systemctl','reload','nginx');raise
if __name__=='__main__':
    try:
        if sys.argv[1:]==['add']: add();print('CONNECT_PREVIEW_NGINX_ROUTE_VERIFIED')
        elif sys.argv[1:]==['remove']: remove();print('CONNECT_PREVIEW_NGINX_ROUTE_REMOVED')
        else: raise RuntimeError('invalid operation')
    except Exception as exc:
        print('CONNECT_PREVIEW_NGINX_FAILED',type(exc).__name__,file=sys.stderr);sys.exit(1)
