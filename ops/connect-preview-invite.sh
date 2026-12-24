#!/usr/bin/env bash
# Owner-only, bounded one-time preview invitation; no service restart or existing account modification.
set -Eeuo pipefail
set +x
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
(( EUID==0 && $#==2 ))
sha=$1 digest=$2
[[ "$sha" =~ ^[a-f0-9]{40}$ && "$digest" =~ ^[a-f0-9]{64}$ ]]
root=/opt/drvo-connect-preview
state=/var/lib/drvo-connect-preview
service=drvo-connect-preview.service
user=drvo-connect-preview
expected=45133691e79757558313d99284d37c704d7225ab
exec 9>/run/lock/drvo-connect-preview.lock
flock -n 9
[[ "$(cat "$root/.release-sha")" == "$expected" ]]
systemctl is-active --quiet "$service"
systemctl is-active --quiet drvo-instinct-bridge.service
[[ "$(systemctl show "$service" -p User --value)" == "$user" ]]
[[ -d "$state" && ! -L "$state" && "$(stat -c %U:%G:%a "$state")" == "$user:$user:700" ]]
[[ -f "$state/control.sqlite" && ! -L "$state/control.sqlite" && "$(stat -c %U:%G:%a "$state/control.sqlite")" == "$user:$user:600" ]]
receipts="$root/.invite-receipts"
if [[ ! -e "$receipts" && ! -L "$receipts" ]];then install -d -m 0700 -o root -g root "$receipts";fi
[[ -d "$receipts" && ! -L "$receipts" && "$(stat -c %U:%G:%a "$receipts")" == root:root:700 ]]
(( $(find "$receipts" -mindepth 1 -maxdepth 1 -type f | wc -l) < 20 ))
# Record the unique request before writing. A repeated digest must never recreate a consumed invite.
( set -o noclobber; printf '%s\n' "$sha" > "$receipts/$digest" )
runuser -u "$user" -- node -e '
 const {DatabaseSync}=require("node:sqlite");
 const digest=process.argv[1];
 if(!/^[a-f0-9]{64}$/.test(digest))process.exit(1);
 const db=new DatabaseSync("/var/lib/drvo-connect-preview/control.sqlite");
 try{
  db.exec("PRAGMA busy_timeout=3000;BEGIN IMMEDIATE");
  try{
   const now=Date.now();
   if(db.prepare("SELECT count(*) AS n FROM invite WHERE expires>?").get(now).n>=10)throw Error("invite-capacity-reached");
   db.prepare("INSERT INTO invite(digest,expires) VALUES(?,?)").run(digest,now+86400000);
   db.exec("COMMIT");
  }catch(e){db.exec("ROLLBACK");throw e}
  if(!db.prepare("SELECT 1 FROM invite WHERE digest=? AND expires>?").get(digest,Date.now()))throw Error("invite-verification-failed");
 }finally{db.close()}
' "$digest"
systemctl is-active --quiet "$service"
systemctl is-active --quiet drvo-instinct-bridge.service
echo CONNECT_PREVIEW_INVITE_ISSUED_24H
