#!/usr/bin/env bash
# Acceptance test only. No VPS, production DB, SSH, or persistent database access.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || {
  echo 'This test is restricted to an ephemeral GitHub-hosted runner.' >&2
  exit 1
}
[[ "${GITHUB_RUN_ID:-}" =~ ^[0-9]+$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[0-9]+$ ]]
name="drvo-mysql-smoke-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
# Fixture-only passwords are generated locally and never used outside this container.
password="$(openssl rand -hex 24)"
reader_password="$(openssl rand -hex 24)"
created=false
volumes=()
cleanup() {
  rc=$?
  trap - EXIT
  if [[ "$created" == true ]]; then
    mapfile -t volumes < <(docker inspect --format '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}' "$name" 2>/dev/null | sed '/^$/d')
    docker rm -fv "$name" >/dev/null || rc=1
    for volume in "${volumes[@]}"; do
      if docker volume inspect "$volume" >/dev/null 2>&1; then
        echo 'FIXTURE_VOLUME_CLEANUP=FAIL'
        rc=1
      fi
    done
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo 'FIXTURE_CLEANUP=FAIL'
      rc=1
    else
      echo 'FIXTURE_CLEANUP=PASS'
    fi
  fi
  exit "$rc"
}
trap cleanup EXIT
# No published port, external network, host mount, or production credentials.
docker run --detach --name "$name" --network none --memory 1200m --cpus 1 \
  -e MYSQL_ROOT_PASSWORD="$password" mysql:8.4 >/dev/null
created=true
admin() {
  docker exec -i -e MYSQL_PWD="$password" "$name" mysql --protocol=socket -uroot -N -B "$@"
}
reader() {
  docker exec -i -e MYSQL_PWD="$reader_password" "$name" mysql --protocol=socket -udrvo_fixture_reader -N -B drvo_fixture
}
ready=false
for i in $(seq 1 45); do
  if [[ "$(docker exec "$name" cat /proc/1/comm 2>/dev/null || true)" == mysqld && "$(admin -e 'SELECT 1' 2>/dev/null || true)" == 1 ]]; then ready=true; break; fi
  sleep 2
done
[[ "$ready" == true ]]
[[ "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$name")" == none ]]
[[ -z "$(docker port "$name")" ]]
echo 'FIXTURE_ISOLATION=PASS'
source "$(dirname -- "${BASH_SOURCE[0]}")/database-create-fixture.sh"
create_fixture_database mysql
if create_fixture_database mysql; then
  echo 'CREATE_DUPLICATE_REFUSAL=FAIL'; exit 1
else
  [[ "$?" == 73 ]]
fi
echo 'CREATE_DUPLICATE_REFUSAL=PASS'
admin drvo_fixture <<'SQL'
CREATE TABLE migration_history (version INT PRIMARY KEY);
CREATE TABLE items (id INT PRIMARY KEY, label VARCHAR(64) NOT NULL);
INSERT INTO items VALUES (1,'fixture-only');
SQL
[[ "$(admin -e "SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name='drvo_fixture'")" == 1 ]]
echo 'DATABASE_CREATE=PASS'
# Explicit migration plan: no schema changes during the check.
[[ "$(admin drvo_fixture -e 'SELECT COUNT(*) FROM migration_history WHERE version=1')" == 0 ]]
[[ "$(admin -e "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='drvo_fixture' AND table_name='items' AND column_name='quantity'")" == 0 ]]
echo 'MIGRATION_PLAN=PASS'
apply_fixture_migration() {
  local applied
  applied="$(admin drvo_fixture -e 'SELECT COUNT(*) FROM migration_history WHERE version=1')"
  case "$applied" in
    0)
      admin drvo_fixture <<'SQL'
ALTER TABLE items ADD COLUMN quantity INT NOT NULL DEFAULT 1;
INSERT INTO migration_history VALUES (1);
SQL
      echo applied
      ;;
    1) echo skipped ;;
    *) return 1 ;;
  esac
}
[[ "$(apply_fixture_migration)" == applied ]]
[[ "$(admin drvo_fixture -e 'SELECT quantity FROM items WHERE id=1')" == 1 ]]
[[ "$(admin drvo_fixture -e 'SELECT COUNT(*) FROM migration_history WHERE version=1')" == 1 ]]
echo 'MIGRATION_APPLY=PASS'
[[ "$(apply_fixture_migration)" == skipped ]]
[[ "$(admin drvo_fixture -e 'SELECT COUNT(*) FROM migration_history WHERE version=1')" == 1 ]]
echo 'MIGRATION_REPEAT_SKIP=PASS'
admin <<SQL
CREATE USER 'drvo_fixture_reader'@'localhost' IDENTIFIED BY '$reader_password';
GRANT SELECT (quantity) ON drvo_fixture.items TO 'drvo_fixture_reader'@'localhost';
SQL
[[ "$(reader <<< 'SELECT SUM(quantity) FROM items;')" == 1 ]]
if reader <<< 'UPDATE items SET quantity=99 WHERE id=1;' >/dev/null 2>&1; then exit 1; fi
if reader <<< 'SELECT label FROM items;' >/dev/null 2>&1; then exit 1; fi
if reader <<< 'SELECT User FROM mysql.user;' >/dev/null 2>&1; then exit 1; fi
echo 'SCOPED_READ_AND_WRITE_DENIAL=PASS'
# Test a reversible fixture migration; MySQL DDL is not transaction rollback.
admin drvo_fixture <<'SQL'
ALTER TABLE items DROP COLUMN quantity;
DELETE FROM migration_history WHERE version=1;
SQL
[[ "$(admin -e "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='drvo_fixture' AND table_name='items' AND column_name='quantity'")" == 0 ]]
[[ "$(admin drvo_fixture -e 'SELECT label FROM items WHERE id=1')" == fixture-only ]]
[[ "$(admin drvo_fixture -e 'SELECT COUNT(*) FROM migration_history')" == 0 ]]
echo 'FIXTURE_MIGRATION_REVERSE=PASS'
echo 'MYSQL_LIFECYCLE_ACCEPTANCE=PASS'
