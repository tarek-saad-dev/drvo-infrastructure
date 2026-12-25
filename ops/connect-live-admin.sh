#!/usr/bin/env bash
# Owner-only admin helper for DRVO Connect live service (invite / approve / status).
set -Eeuo pipefail
set +x
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
(( EUID == 0 && $# >= 1 ))

action=$1
arg=${2:-}
user=drvo-connect-live
service=drvo-connect-live.service
db_path=/var/lib/drvo-connect-live/control/control.sqlite
approvals=/etc/drvo-connect-live/approvals.json

exec 9>/run/lock/drvo-connect-live.lock
flock -n 9

systemctl is-active --quiet "$service"
systemctl is-active --quiet drvo-instinct-bridge.service

case "$action" in
  invite)
    [[ "$arg" =~ ^[a-f0-9]{64}$ ]]
    runuser -u "$user" -- node -e '
      const {DatabaseSync}=require("node:sqlite");
      const digest=process.argv[1];
      const db=new DatabaseSync(process.argv[2]);
      try{
        db.exec("PRAGMA busy_timeout=3000;BEGIN IMMEDIATE");
        try{
          const now=Date.now();
          db.prepare("DELETE FROM invite WHERE expires<=?").run(now);
          db.prepare("INSERT OR IGNORE INTO invite(digest,expires) VALUES(?,?)").run(digest,now+86400000);
          db.exec("COMMIT");
        }catch(e){db.exec("ROLLBACK");throw e}
      }finally{db.close()}
    ' "$arg" "$db_path"
    echo CONNECT_LIVE_INVITE_ISSUED_24H
    ;;

  approve)
    [[ "$arg" =~ ^[a-z0-9][a-z0-9_.-]{2,39}$ ]]
    tenant_id=$(runuser -u "$user" -- node -e '
      const {DatabaseSync}=require("node:sqlite");
      const db=new DatabaseSync(process.argv[2],{readOnly:true});
      try{
        const row=db.prepare("SELECT id FROM tenant WHERE login=?").get(process.argv[1]);
        if(!row)process.exit(2);
        process.stdout.write(row.id);
      }finally{db.close()}
    ' "$arg" "$db_path")
    [[ "$tenant_id" =~ ^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$ ]]
    node -e '
      const fs=require("node:fs");
      const file=process.argv[1], tenantId=process.argv[2], login=process.argv[3];
      const data=fs.existsSync(file)?JSON.parse(fs.readFileSync(file,"utf8")):{version:1,approvals:[]};
      const now=Date.now();
      data.version=1;
      data.approvals=(data.approvals||[]).filter(x=>x&&x.tenantId!==tenantId);
      data.approvals.push({
        tenantId,
        scope:"private-telegram-whatsapp-text-pilot",
        revoked:false,
        instinctEvidence:"owner-approved-private-friend:"+login,
        whatsappEvidence:"owner-approved-private-friend:"+login,
        notBefore:now-60000,
        expires:now+29*86400000
      });
      const tmp=file+".tmp";
      fs.writeFileSync(tmp,JSON.stringify(data,null,2)+"\n",{mode:0o644});
      fs.chownSync(tmp,0,0);
      fs.chmodSync(tmp,0o644);
      fs.renameSync(tmp,file);
    ' "$approvals" "$tenant_id" "$arg"
    echo "CONNECT_LIVE_APPROVED_LOGIN=$arg"
    ;;

  status)
    echo "SERVICE=$(systemctl is-active "$service")"
    echo "PERSONAL_BRIDGE=$(systemctl is-active drvo-instinct-bridge.service)"
    runuser -u "$user" -- node -e '
      const fs=require("node:fs");
      const {DatabaseSync}=require("node:sqlite");
      const db=new DatabaseSync(process.argv[1],{readOnly:true});
      const manifest=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
      const approved=new Set((manifest.approvals||[]).filter(x=>!x.revoked&&x.expires>Date.now()).map(x=>x.tenantId));
      try{
        const rows=db.prepare("SELECT t.id,t.login,t.label,(SELECT 1 FROM verified_binding vb WHERE vb.tenant_id=t.id) AS paired FROM tenant t ORDER BY t.login").all();
        for(const r of rows){
          console.log(`TENANT login=${r.login} approved=${approved.has(r.id)} paired=${Boolean(r.paired)}`);
        }
      }finally{db.close()}
    ' "$db_path" "$approvals"
    ;;

  logs)
    echo "=== SERVICE STATUS ==="
    systemctl status "$service" --no-pager -l | head -n 25 || true
    echo "=== RECENT LOGS ==="
    journalctl -u "$service" -n 80 --no-pager || true
    ;;

  *)
    echo "INVALID_ACTION" >&2
    exit 1
    ;;
esac
