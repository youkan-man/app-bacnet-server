"""HMAC-linked audit retention with an authenticated head/anchor checkpoint.

Protects against alteration of the database without the separate key. It does
not protect against an administrator who can replace both database and key, or
rollback of a matching complete pair. Export checkpoints to an independent
system for rollback detection.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets

ZERO="0"*64


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


class AuditChain:
    def __init__(self, db, path):
        self.db=db
        columns={r[1] for r in db.execute("PRAGMA table_info(events)")}
        if "event_hash" not in columns:
            db.execute("ALTER TABLE events ADD COLUMN previous_hash TEXT")
            db.execute("ALTER TABLE events ADD COLUMN event_hash TEXT")
        db.execute("CREATE TABLE IF NOT EXISTS audit_checkpoint (singleton INTEGER PRIMARY KEY CHECK(singleton=1), document TEXT NOT NULL, seal TEXT NOT NULL)")
        existing=db.execute("SELECT document FROM audit_checkpoint WHERE singleton=1").fetchone()
        if str(path)==":memory:":
            self.key=secrets.token_bytes(32)
        else:
            key_path=Path(path).with_suffix(".audit-key")
            if key_path.is_symlink():
                raise RuntimeError("Audit key must not be a symlink")
            if not key_path.exists():
                if existing:
                    raise RuntimeError("Audit key is missing; restore the matched key and database")
                fd=os.open(key_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,"wb") as stream:
                    stream.write(secrets.token_bytes(32));stream.flush();os.fsync(stream.fileno())
            self.key=key_path.read_bytes()
            if len(self.key)!=32:
                raise RuntimeError("Invalid audit key")
        self.key_id=hashlib.sha256(self.key).hexdigest()[:16]
        if not existing:
            # Old records become a migrated baseline; their original provenance
            # cannot be retroactively established by adding a hash chain now.
            db.execute("BEGIN IMMEDIATE")
            try:
                rows=db.execute("SELECT id,time,kind,document FROM events ORDER BY id").fetchall()
                checkpoint={"version":1,"anchor_id":rows[0][0]-1 if rows else 0,"anchor_hash":ZERO,
                            "head_id":rows[0][0]-1 if rows else 0,"head_hash":ZERO,
                            "migrated_through":rows[-1][0] if rows else 0,"key_id":self.key_id}
                for i,t,k,d in rows:
                    value=self.event_hash(i,t,k,d,checkpoint["head_hash"])
                    db.execute("UPDATE events SET previous_hash=?,event_hash=? WHERE id=?",(checkpoint["head_hash"],value,i))
                    checkpoint.update(head_id=i,head_hash=value)
                self.save(checkpoint)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK");raise
        verdict=self.verify()
        if not verdict["valid"]:
            raise RuntimeError("Audit integrity verification failed: "+verdict["reason"])

    def sign(self,value):
        return hmac.new(self.key,canonical(value),hashlib.sha256).hexdigest()

    def event_hash(self,i,t,k,d,previous):
        return self.sign(["bacnet-audit-v1",i,t,k,d,previous])

    def checkpoint(self):
        document,seal=self.db.execute("SELECT document,seal FROM audit_checkpoint WHERE singleton=1").fetchone()
        value=json.loads(document)
        if not hmac.compare_digest(self.sign(value),seal):
            raise RuntimeError("Audit checkpoint has been altered")
        return value

    def save(self,value):
        self.db.execute("INSERT INTO audit_checkpoint VALUES(1,?,?) ON CONFLICT(singleton) DO UPDATE SET document=excluded.document,seal=excluded.seal",
                        (canonical(value).decode(),self.sign(value)))

    def append(self,i,t,k,d,limit):
        head=self.checkpoint()
        digest=self.event_hash(i,t,k,d,head["head_hash"])
        self.db.execute("UPDATE events SET previous_hash=?,event_hash=? WHERE id=?",(head["head_hash"],digest,i))
        cutoff=i-limit
        row=self.db.execute("SELECT id,event_hash FROM events WHERE id<=? ORDER BY id DESC LIMIT 1",(cutoff,)).fetchone()
        if row:
            head.update(anchor_id=row[0],anchor_hash=row[1])
            self.db.execute("DELETE FROM events WHERE id<=?",(cutoff,))
        head.update(head_id=i,head_hash=digest)
        self.save(head)
        return digest

    def verify(self):
        try:
            head=self.checkpoint()
            previous=head["anchor_hash"];last=head["anchor_id"];count=0
            for i,t,k,d,prev,digest in self.db.execute("SELECT id,time,kind,document,previous_hash,event_hash FROM events ORDER BY id"):
                if i!=last+1 or prev!=previous or not hmac.compare_digest(self.event_hash(i,t,k,d,prev),digest or ""):
                    return {"valid":False,"reason":"event_chain_mismatch","event_id":i}
                previous,last,count=digest,i,count+1
            if last!=head["head_id"] or previous!=head["head_hash"]:
                return {"valid":False,"reason":"tail_missing_or_changed"}
            return {"valid":True,"checked":count,"checkpoint":head,"seal":self.sign(head),
                    "algorithm":"HMAC-SHA256","external_checkpoint_required_for_rollback_detection":True}
        except (ValueError,TypeError,RuntimeError):
            return {"valid":False,"reason":"checkpoint_invalid"}
