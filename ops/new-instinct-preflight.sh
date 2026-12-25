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
# Where the disk went: folder totals only, no file names. Each root has its own time limit.
df -Pk / | awk 'NR==2 {print "DISK_TOTAL_MIB=" int($2/1024)}'
for d in /var/opt /var/lib /var/log /var/www /var/backups /var/tmp /var/cache /home /srv /tmp /opt /root /usr /snap; do
  [[ -d $d ]] || continue
  timeout 35 ionice -c3 du -xk --max-depth=2 "$d" 2>/dev/null | awk '$1 > 512000 {printf "SIZE_MIB=%d %s\n", $1/1024, $2}' | sort -t= -k2 -rn | head -12 || true
done
for d in /var/lib/*/; do
  timeout 60 ionice -c3 du -xsk "$d" 2>/dev/null | awk '$1 > 512000 {printf "SIZE_MIB=%d %s\n", $1/1024, $2}' || echo "SIZE_TIMEOUT $d"
done
# SQL Server files by kind and size, without database names.
find /var/opt/mssql/data -xdev -type f -size +100M -printf '%s %f %TY-%Tm-%Td %TH:%TM\n' 2>/dev/null | awk '{n=split($2,p,"."); printf "MSSQL_MIB=%d kind=%s written=%s %s\n", $1/1048576, p[n], $3, substr($4,1,5)}' | sort -t= -k2 -rn | head -14 || true
docker system df 2>/dev/null | awk 'NR>1 {print "DOCKER " $0}' || true
docker images --format 'IMAGE {{.Repository}} {{.Size}} {{.CreatedSince}}' 2>/dev/null | sort -u | cut -c1-140 || true
# Folders holding large files written in the last 24 hours.
for d in /var/opt /var/lib/docker /var/lib /var/backups /var/tmp /tmp /home /srv /root; do
  [[ -d $d ]] || continue
  timeout 20 ionice -c3 find "$d" -xdev -type f -size +100M -mmin -1440 -printf '%s %TH:%TM %h\n' 2>/dev/null | awk '{n=split($3,p,"/"); d=""; for(i=2;i<=n&&i<=6;i++) d=d "/" p[i]; printf "RECENT_MIB=%d at=%s %s\n", $1/1048576, $2, d}' | sort -t= -k2 -rn | head -12 || true
done
echo NEW_INSTINCT_PREFLIGHT_COMPLETE
