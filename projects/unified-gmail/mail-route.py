#!/usr/bin/env python3
"""Idempotently manage the /mail/ reverse proxy route on agents.drvotech.com."""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

DOMAIN = 'agents.drvotech.com'
BEGIN_MARK = '# DRVO-UNIFIED-GMAIL-BEGIN'
END_MARK = '# DRVO-UNIFIED-GMAIL-END'
RUN_DIR = pathlib.Path('/opt/drvo-unified-gmail/.mail-route')

BLOCK = (
    '\n    # DRVO-UNIFIED-GMAIL-BEGIN\n'
    '    location = /mail {\n'
    '        return 301 /mail/;\n'
    '    }\n'
    '    location ^~ /mail/ {\n'
    '        proxy_pass http://127.0.0.1:3490/;\n'
    '        proxy_http_version 1.1;\n'
    '        proxy_set_header Host $host;\n'
    '        proxy_set_header X-Real-IP $remote_addr;\n'
    '        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n'
    '        proxy_set_header X-Forwarded-Proto https;\n'
    '        proxy_set_header Connection "";\n'
    '        proxy_buffering off;\n'
    '        proxy_request_buffering off;\n'
    '        proxy_cache off;\n'
    '        proxy_read_timeout 3600s;\n'
    '        client_max_body_size 10m;\n'
    '    }\n'
    '    # DRVO-UNIFIED-GMAIL-END\n'
)


def run(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)


def atomic_write(path: pathlib.Path, content: str):
    st = path.stat()
    fd, tmp = tempfile.mkstemp(prefix='.drvo-mail-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            os.fchmod(f.fileno(), st.st_mode & 0o777)
            os.fchown(f.fileno(), st.st_uid, st.st_gid)
            f.write(content)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def discover_vhost():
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
        raise RuntimeError(f'Expected 1 TLS vhost for {DOMAIN}, found {len(candidates)}')
    return candidates[0]


def ensure_route():
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    p, s, pos = discover_vhost()
    (RUN_DIR / 'target').write_text(str(p))

    if BEGIN_MARK in s and END_MARK in s:
        pattern = re.compile(r'\n?\s*# DRVO-UNIFIED-GMAIL-BEGIN[\s\S]*?# DRVO-UNIFIED-GMAIL-END\n?')
        updated = pattern.sub(BLOCK, s, count=1)
        if updated == s:
            print('UNIFIED_GMAIL_NGINX_ROUTE_UNCHANGED')
            return
    else:
        if 'location ^~ /mail/' in s or 'location /mail' in s:
            raise RuntimeError('Conflicting /mail location already exists in vhost')
        updated = s[:pos] + BLOCK + s[pos:]

    atomic_write(p, updated)
    try:
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
    except Exception:
        atomic_write(p, s)
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
        raise
    print('UNIFIED_GMAIL_NGINX_ROUTE_VERIFIED')


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['ensure']:
            ensure_route()
        else:
            raise RuntimeError('Usage: mail-route.py ensure')
    except Exception as exc:
        print('UNIFIED_GMAIL_NGINX_FAILED:', exc, file=sys.stderr)
        sys.exit(1)
