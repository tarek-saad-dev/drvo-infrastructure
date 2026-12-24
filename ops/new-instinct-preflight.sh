#!/usr/bin/env bash
# Read-only host preflight for the new-instinct personal agent. No arguments, no stdin.
# Reports tool versions, free capacity and whether the planned loopback ports are free.
set -Eeuo pipefail
set +x
cd /
(( EUID == 0 && $# == 0 ))
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
. /etc/os-release
echo "OS=${ID}-${VERSION_ID} ARCH=$(uname -m) CORES=$(getconf _NPROCESSORS_ONLN)"
awk '/^(MemTotal|MemAvailable|SwapFree):/ {print $1 $2}' /proc/meminfo
df -Pk / /opt /var/lib | awk 'NR>1 {print "DISK " $6 " AVAILABLE_KIB=" $4 " USED=" $5}'
for c in docker podman bwrap node npm pnpm git nginx certbot Xvnc Xvfb chromium google-chrome xdotool python3; do
  if p=$(command -v "$c" 2>/dev/null); then echo "TOOL $c=present"; else echo "TOOL $c=missing"; fi
done
echo "NODE_VERSION=$(node -v 2>/dev/null || true)"
echo "DOCKER_VERSION=$(docker version --format '{{.Server.Version}}' 2>/dev/null || echo none)"
echo "DOCKER_COMPOSE=$(docker compose version --short 2>/dev/null || echo none)"
echo "DOCKER_RUNNING_CONTAINERS=$(docker ps -q 2>/dev/null | wc -l)"
echo "USERNS_RESTRICT=$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || echo unset)"
for port in 3510 3511 3512; do
  if ss -H -ltn "sport = :$port" | grep -q .; then echo "PORT $port=busy"; else echo "PORT $port=free"; fi
done
echo "CERTBOT_NGINX_PLUGIN=$(certbot plugins 2>/dev/null | grep -c '^\* nginx' || true)"
# Can this host run Android? KVM for the official emulator, binder for a container-based one.
echo "KERNEL=$(uname -r)"
if [[ -e /dev/kvm ]]; then echo KVM=present; else echo KVM=missing; fi
echo "CPU_VIRT_FLAGS=$(grep -cE 'vmx|svm' /proc/cpuinfo || true)"
echo "BINDER_CONFIG=$(grep -E '^CONFIG_ANDROID_BINDER(FS|_IPC)=' "/boot/config-$(uname -r)" 2>/dev/null | tr '\n' ' ' || true)"
if modinfo binder_linux >/dev/null 2>&1; then echo BINDER_MODULE=available; else echo BINDER_MODULE=missing; fi
if grep -qw binder /proc/filesystems; then echo BINDERFS=loaded; else echo BINDERFS=not_loaded; fi
echo NEW_INSTINCT_PREFLIGHT_COMPLETE
