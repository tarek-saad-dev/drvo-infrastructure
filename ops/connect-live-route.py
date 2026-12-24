#!/usr/bin/env python3
"""Insert or remove the /connect/ proxy route in the existing verified agents.drvotech.com TLS vhost."""
import os, re, sys, subprocess, pathlib, tempfile

DOMAIN = 'agents.drvotech.com'
PREFIX = '/connect/'
RUN = pathlib.Path('/opt/drvo-connect-live/.route')
BEGIN = '# DRVO-CONNECT-LIVE-BEGIN'
END = '# DRVO-CONNECT-LIVE-END'
MARK = (
    '\n    # DRVO-CONNECT-LIVE-BEGIN\n'
    '    location = /connect {\n'
    '        return 301 /connect/;\n'
    '    }\n'
    '    location ^~ /connect/ {\n'
    '        proxy_pass http://127.0.0.1:18443/connect/;\n'
    '        access_log off;\n'
    '        error_log /dev/null crit;\n'
    '        client_max_body_size 16k;\n'
    '        proxy_set_header Host $host;\n'
    '        proxy_set_header X-Forwarded-Proto https;\n'
    '        proxy_buffering off;\n'
    '        proxy_request_buffering off;\n'
    '        proxy_cache off;\n'
    '    }\n'
    '    # DRVO-CONNECT-LIVE-END\n'
)


def run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


def atomic(p, s):
    st = p.stat()
    fd, tmp = tempfile.mkstemp(prefix='.drvo-connect-live-', dir=p.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            os.fchmod(f.fileno(), st.st_mode & 0o777)
            os.fchown(f.fileno(), st.st_uid, st.st_gid)
            f.write(s)
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def discover():
    dump = run('nginx', '-T').stdout.decode()
    candidates = []
    for m in re.finditer(r'^# configuration file ([^\n]+):\n', dump, re.M):
        p = pathlib.Path(m.group(1)).resolve()
        if not p.is_relative_to('/etc/nginx') or not p.is_file() or p.stat().st_uid != 0:
            continue
        s = p.read_text()
        tokens = list(re.finditer(r'''#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{};]|[^\s{};#]+''', s))
        depth = 0
        stmt = []
        server = None
        for t in tokens:
            v = t.group()
            if v.startswith('#'):
                continue
            if v == '{':
                if stmt == ['server']:
                    server = {'depth': depth + 1, 'pos': t.end(), 'names': [], 'ssl': False}
                depth += 1
                stmt = []
            elif v == '}':
                if server and depth == server['depth']:
                    if DOMAIN in server['names'] and server['ssl']:
                        candidates.append((p, s, server['pos']))
                    server = None
                depth -= 1
                stmt = []
            elif v == ';':
                if server and depth == server['depth'] and stmt:
                    if stmt[0] == 'server_name':
                        server['names'] += stmt[1:]
                    if stmt[0] == 'listen' and 'ssl' in stmt[1:]:
                        server['ssl'] = True
                stmt = []
            else:
                stmt.append(v)
    if len(candidates) != 1:
        raise RuntimeError('TLS target not unique')
    return candidates[0], dump


def add():
    (p, s, pos), dump = discover()
    RUN.mkdir(parents=True, exist_ok=True)
    if BEGIN in s and END in s:
        (RUN / 'target').write_text(str(p))
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
        return
    if PREFIX in dump or BEGIN in dump:
        raise RuntimeError('route conflict')
    (RUN / 'target').write_text(str(p))
    if p.read_text() != s:
        raise RuntimeError('concurrent nginx edit')
    atomic(p, s[:pos] + MARK + s[pos:])
    try:
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
    except Exception:
        atomic(p, s)
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
        raise


def remove():
    record = RUN / 'target'
    if not record.exists():
        return
    p = pathlib.Path(record.read_text().strip()).resolve()
    if not p.is_relative_to('/etc/nginx') or p.stat().st_uid != 0:
        raise RuntimeError('invalid target')
    s = p.read_text()
    if MARK not in s:
        return
    atomic(p, s.replace(MARK, '', 1))
    try:
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
    except Exception:
        atomic(p, s)
        raise


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['add']:
            add()
            print('CONNECT_LIVE_NGINX_ROUTE_VERIFIED')
        elif sys.argv[1:] == ['remove']:
            remove()
            print('CONNECT_LIVE_NGINX_ROUTE_REMOVED')
        else:
            raise RuntimeError('invalid operation')
    except Exception as exc:
        print('CONNECT_LIVE_NGINX_FAILED', type(exc).__name__, file=sys.stderr)
        sys.exit(1)
