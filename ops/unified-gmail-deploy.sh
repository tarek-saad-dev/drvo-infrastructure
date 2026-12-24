#!/usr/bin/env bash
# Idempotent deployment of Unified Gmail personal multi-account inbox.
# Reads exact 40-char git SHA from stdin, builds as unprivileged user drvo-mail,
# preserves SQLite data and secrets, activates drvo-unified-gmail.service on 127.0.0.1:3490,
# and configures https://agents.drvotech.com/mail/ with automatic rollback on failure.
set -Eeuo pipefail
set +x
umask 077
cd /

(( EUID == 0 && $# == 0 )) || exit 1
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

read -r sha
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo 'UNIFIED_GMAIL_INVALID_SHA'; exit 1; }

root=/opt/drvo-unified-gmail
data_dir=/var/lib/drvo-unified-gmail
etc_dir=/etc/drvo-unified-gmail
env_file="$etc_dir/env"
unit_file=/etc/systemd/system/drvo-unified-gmail.service
user=drvo-mail
service=drvo-unified-gmail.service
port=3490
remote=https://github.com/tarek-saad-dev/drvo-infrastructure.git

exec 9>/run/lock/drvo-unified-gmail-deploy.lock
flock -n 9 || { echo 'UNIFIED_GMAIL_DEPLOY_LOCK_BUSY'; exit 1; }

# Resource and runtime checks
df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_BEFORE="$4; if($4<524288) exit 1}'
awk '/^MemAvailable:/ {print "MEM_AVAILABLE_KIB="$2; if($2<262144) exit 1}' /proc/meminfo
command -v node >/dev/null && command -v npm >/dev/null && command -v git >/dev/null && command -v python3 >/dev/null
node -e 'if(Number(process.versions.node.split(".")[0])<22)process.exit(1)'

# Ensure port is not taken by an unrelated process
if ss -H -ltn "sport = :$port" | grep -q . && ! systemctl is-active --quiet "$service"; then
  echo "UNIFIED_GMAIL_PORT_${port}_CONFLICT"
  exit 1
fi

# Create unprivileged system user if needed
if ! getent passwd "$user" >/dev/null; then
  useradd --system --user-group --no-create-home --home-dir "$root" --shell /usr/sbin/nologin "$user"
fi

install -d -m 0750 -o root -g "$user" "$root"
install -d -m 0700 -o "$user" -g "$user" "$data_dir"
install -d -m 0750 -o root -g "$user" "$etc_dir"

# Generate encryption/session secrets once if env file does not exist
if [[ ! -f "$env_file" ]]; then
  enc_key=$(node -e "console.log(require('crypto').randomBytes(32).toString('hex'))")
  sess_sec=$(node -e "console.log(require('crypto').randomBytes(32).toString('hex'))")
  cat > "$env_file" <<EOF
PORT=${port}
DB_PATH=${data_dir}/unified-gmail.sqlite
INITIAL_SYNC_LIMIT=30
COOKIE_SECURE=true
ENCRYPTION_KEY=${enc_key}
SESSION_SECRET=${sess_sec}
EOF
  chown root:"$user" "$env_file"
  chmod 0640 "$env_file"
  unset enc_key sess_sec
fi

stage=$(mktemp -d "$root/.candidate.XXXXXXXX")
chown "$user:$user" "$stage"
switched=false

cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$rc" != 0 && "$switched" == true && -d "$root/previous" ]]; then
    mv "$root/release" "$root/.failed.$$" 2>/dev/null || true
    mv "$root/previous" "$root/release" 2>/dev/null || true
    systemctl restart "$service" >/dev/null 2>&1 || true
    rm -rf -- "$root/.failed.$$" 2>/dev/null || true
    echo 'UNIFIED_GMAIL_ROLLBACK_ATTEMPTED'
  fi
  if [[ -n "${stage:-}" && "$stage" == "$root"/.candidate.* && -d "$stage" && ! -L "$stage" ]]; then
    rm -rf -- "$stage"
  fi
  exit "$rc"
}
trap cleanup EXIT

# Fetch exact reviewed SHA as unprivileged user
runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage" init -q src
timeout 90s runuser -u "$user" -- env HOME="$stage" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 git -C "$stage/src" fetch -q --depth=1 --no-tags "$remote" "$sha"
[[ "$(runuser -u "$user" -- git -C "$stage/src" rev-parse FETCH_HEAD)" == "$sha" ]]

runuser -u "$user" -- mkdir "$stage/app"
runuser -u "$user" -- bash -c 'set -euo pipefail; git -C "$1/src" archive "$2:projects/unified-gmail" | tar -xf - -C "$1/app"' _ "$stage" "$sha"

# Install dependencies, compile TypeScript, prune devDependencies
timeout 180s runuser -u "$user" -- env HOME="$stage" npm_config_cache="$stage/npm-cache" npm_config_audit=false npm_config_fund=false npm --prefix "$stage/app" ci --ignore-scripts
timeout 90s runuser -u "$user" -- env HOME="$stage" npm --prefix "$stage/app" run build
timeout 90s runuser -u "$user" -- env HOME="$stage" npm_config_audit=false npm_config_fund=false npm --prefix "$stage/app" prune --omit=dev

# Make release immutable to runtime user
chown -R --no-dereference root:"$user" "$stage/app"
chmod -R g+rX,o-rwx "$stage/app"
printf '%s\n' "$sha" > "$stage/app/.release-sha"
chmod 0640 "$stage/app/.release-sha"
chown root:"$user" "$stage/app/.release-sha"

# Swap release with rollback slot
rm -rf -- "$root/previous"
if [[ -d "$root/release" ]]; then
  mv "$root/release" "$root/previous"
fi
mv "$stage/app" "$root/release"
switched=true

# Write hardened systemd unit
cat > "$unit_file" <<EOF
[Unit]
Description=DRVO Unified Gmail Personal Inbox
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${user}
Group=${user}
WorkingDirectory=${root}/release
EnvironmentFile=${env_file}
ExecStart=/usr/bin/node ${root}/release/dist/server.js
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=${data_dir}

[Install]
WantedBy=multi-user.target
EOF
chmod 0644 "$unit_file"
chown root:root "$unit_file"

systemctl daemon-reload
systemctl enable "$service" >/dev/null 2>&1
systemctl restart "$service"

# Verify local health
healthy=false
for _ in $(seq 1 15); do
  if curl -fsS --max-time 3 "http://127.0.0.1:${port}/api/health" | grep -q '"ok":true'; then
    healthy=true
    break
  fi
  sleep 1
done
if [[ "$healthy" != true ]]; then
  journalctl -u "$service" -n 30 --no-pager || true
  echo 'UNIFIED_GMAIL_LOCAL_HEALTH_FAILED'
  exit 1
fi
echo 'UNIFIED_GMAIL_LOCAL_HEALTH_VERIFIED=true'

# Configure /mail/ Nginx proxy route on agents.drvotech.com
python3 "$root/release/mail-route.py" ensure

# Verify local HTTPS through Nginx
if curl -fsS --max-time 5 --resolve "agents.drvotech.com:443:127.0.0.1" "https://agents.drvotech.com/mail/api/health" | grep -q '"ok":true'; then
  echo 'UNIFIED_GMAIL_LOCAL_HTTPS_VERIFIED=true'
else
  echo 'UNIFIED_GMAIL_LOCAL_HTTPS_FAILED'
  exit 1
fi

df -Pk /opt | awk 'NR==2 {print "DISK_AVAILABLE_KIB_AFTER="$4}'
echo "UNIFIED_GMAIL_DEPLOY_COMPLETE sha=${sha}"
