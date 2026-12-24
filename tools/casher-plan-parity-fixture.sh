# Sourced only by the hosted network-none fixture harness.
verify_casher_plan_parity() {
  [[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted && "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$name")" == none ]]
  local root candidate stage core sha manifest digest state node_result rc
  root="$(dirname -- "${BASH_SOURCE[0]}")"
  sha=7e9cafc9a722f110390d77b521200c85b7e80e95
  candidate="$(mktemp -d)"; stage="$(mktemp -d)"
  git -C "$candidate" init -q
  git -C "$candidate" fetch -q --no-tags --depth=1 https://github.com/tarek-saad-dev/casher.git "$sha"
  [[ "$(git -C "$candidate" rev-parse "$sha:scripts/drvo/casher-accounting-bundle-core.ts")" == dac0c9d5195bc7d57ef2a5caee8609aac74932e1 ]]
  git -C "$candidate" show "$sha:scripts/drvo/casher-accounting-bundle-core.ts" > "$stage/core.ts"
  echo 'PARITY_EXACT_CORE_BLOB=PASS'
  # Fixture-only export to diagnose exact state representation (no live schema data).
  printf '\nexport {readSchemaState};\n' >> "$stage/core.ts"
  manifest="$(PYTHONPATH="$root" python3 -B - "$candidate" "$stage" "$sha" <<'PY'
import subprocess,sys
from pathlib import Path
import casher_plan_operator as p
git,stage,sha=sys.argv[1:]
for name,_ in p.FILES:
 file=Path(stage)/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(subprocess.check_output(['git','-C',git,'show',sha+':'+name]))
print(p.manifest(Path(stage),sha))
PY
)"
  state="$({ cat "$root/casher_plan_metadata_state.sql"; printf '\nGO\n'; } | docker exec -i -e SQLCMDPASSWORD="$reader_password" "$name" "$client" -S 127.0.0.1 -U drvo_casher_metadata_reader -d last132 -C -b -y 0 -w 65535 -x)"
  digest="$(PYTHONPATH="$root" python3 -B -c 'import json,sys;from casher_metadata_provision_operator import plan_digest;print(plan_digest(json.loads((lambda s:s[s.index("{"):])("".join(sys.stdin.read().splitlines()))),sys.argv[1],sys.argv[2]))' "$sha" "$manifest" <<< "$state")"
  echo 'PARITY_METADATA_DIGEST_BUILT=PASS'
  registry_rows="$({ printf '%s\n' 'SET NOCOUNT ON; DECLARE @rows nvarchar(max)=(SELECT MigrationId,MigrationKey,Checksum FROM dbo.DrvoSchemaMigration ORDER BY MigrationId FOR JSON PATH,INCLUDE_NULL_VALUES); SELECT @rows AS result;' GO; } | docker exec -i -e SQLCMDPASSWORD="$reader_password" "$name" "$client" -S 127.0.0.1 -U drvo_casher_metadata_reader -d last132 -C -b -y 0 -w 65535 -x)"
  PYTHONPATH="$root" python3 -B - "$sha" <<'PY' "$registry_rows"
import hashlib,json,sys
from casher_metadata_provision_operator import registry_evidence
raw=''.join(sys.argv[2].splitlines());rows=json.loads(raw[raw.index('['):]);entries=[dict(migrationId=1,migrationKey='fixture-old',checksum='a'*64),dict(migrationId=53,migrationKey='casher-accounting-additive-v1',checksum='b'*64)]
digest=hashlib.sha256(json.dumps(entries,separators=(',',':')).encode()).hexdigest();proof=registry_evidence(dict(sourceSha=sys.argv[1],manifest=entries),sys.argv[1],digest,rows)
assert proof['pendingMigrationId']==53
print('ACTUAL_REGISTRY_PENDING_IDENTITY=PASS')
PY
  cat > "$stage/parity.ts" <<'TS'
import sql from 'mssql';
import {loadAccountingBundle,planAccountingBundle,readSchemaState} from './core';
async function main(){
 const pool=await new sql.ConnectionPool({server:'127.0.0.1',database:'last132',user:'drvo_casher_metadata_reader',password:process.env.SQL_FIXTURE_PASSWORD!,options:{encrypt:false,trustServerCertificate:true}}).connect();
 try{
  const p=await planAccountingBundle(pool,loadAccountingBundle(__dirname,process.argv[2]),'production');
  if(p.status!=='ready-to-apply')throw Error('fixture PLAN blocked');
  console.log(p.manifestDigest+'|'+p.planDigest);
  console.log(JSON.stringify(await readSchemaState(pool)));
 }finally{await pool.close();}
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
TS
  npm install --prefix "$stage" --ignore-scripts --no-audit --no-fund mssql@12.2.1 tsx@4.23.11
  echo 'PARITY_NODE_DEPS_READY=PASS'
  cp "$(command -v node)" "$stage/node"
  chmod -R a+rX "$stage"
  docker cp "$stage" "$name:/tmp/casher-plan-parity"
  docker exec -u 0 "$name" chmod a+rx /tmp/casher-plan-parity
  node_result="$(SQL_FIXTURE_PASSWORD="$reader_password" docker exec -e SQL_FIXTURE_PASSWORD "$name" /tmp/casher-plan-parity/node /tmp/casher-plan-parity/node_modules/tsx/dist/cli.mjs /tmp/casher-plan-parity/parity.ts "$sha")"
  if [[ "$(head -n1 <<< "$node_result")" != "$manifest|$digest" ]]; then echo 'PARITY_DIGEST_MISMATCH'; printf 'Fixture infra=%s|%s core=%s\n' "$manifest" "$digest" "$node_result"; exit 1; fi
  rm -rf -- "$candidate" "$stage"
  echo 'EXACT_CASHER_CORE_METADATA_PLAN_DIGEST_PARITY=PASS'
}
