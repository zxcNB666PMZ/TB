"""Daily PostgreSQL and original-document backup; no credentials in archives."""
import datetime as dt
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from dotenv import dotenv_values

ROOT = Path('/opt/finance-ai')
DEST = Path('/opt/finance-backup')

def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    tmp.replace(path)

def main():
    os.umask(0o077)
    DEST.mkdir(exist_ok=True)
    with (DEST/'.backup.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        now = dt.datetime.now().astimezone()
        stamp = now.strftime('%Y%m%d_%H%M%S')
        stage = DEST/('.partial-'+stamp)
        final = DEST/('bundle-'+stamp)
        stage.mkdir()
        config = dotenv_values(ROOT/'.env')
        env = dict(os.environ)
        env['PGPASSWORD'] = config.get('PGPASSWORD') or env.get('PGPASSWORD', '')
        status = {'started_at': now.isoformat(), 'backup': 'running', 'notification': 'pending', 'offsite': 'not_configured'}
        try:
            # pg_dump produces a consistent database snapshot while the app keeps running.
            with (stage/'database.sql.gz').open('wb') as raw:
                with gzip.GzipFile(fileobj=raw, mode='wb') as zipped:
                    proc = subprocess.Popen(['pg_dump','-h','127.0.0.1','-U','finance','-d','finance','--no-owner','--no-acl','--clean','--if-exists'], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    shutil.copyfileobj(proc.stdout, zipped)
                    assert proc.wait() == 0, 'pg_dump failed'
            with gzip.open(stage/'database.sql.gz', 'rb') as src:
                assert b'CREATE TABLE' in src.read(), 'Invalid database dump'
            uploads = ROOT/'uploads'
            assert uploads.is_dir(), 'Original-document directory missing'
            originals = {}
            with tarfile.open(stage/'originals.tar.gz', 'w:gz') as archive:
                for path in sorted(uploads.rglob('*')):
                    assert not path.is_symlink(), 'Symlink in document directory'
                    if path.is_file():
                        rel = path.relative_to(ROOT).as_posix()
                        originals[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
                        archive.add(path, arcname=rel, recursive=False)
            with tarfile.open(stage/'originals.tar.gz', 'r:gz') as archive:
                members = archive.getmembers()
                assert len(members) == len(originals)
                for member in members:
                    assert member.isfile() and member.name in originals
                    assert hashlib.sha256(archive.extractfile(member).read()).hexdigest() == originals[member.name], 'Document changed during backup; retry'
            manifest = {'created_at': now.isoformat(), 'original_count': len(originals), 'original_sha256': originals,
                        'archives': {name: hashlib.sha256((stage/name).read_bytes()).hexdigest() for name in ['database.sql.gz','originals.tar.gz']},
                        'consistency': 'Database snapshot followed by immutable originals; extra unreferenced originals may be included.'}
            save(stage/'manifest.json', manifest)
            stage.rename(final)
            status.update(backup='success', directory=str(final), original_count=len(originals))
            # Only prune completed bundles created by this script, after successful verification.
            cutoff = now.timestamp() - 8*86400
            for old in DEST.glob('bundle-*'):
                if old.is_dir() and not old.is_symlink() and old != final and (old/'manifest.json').is_file() and old.stat().st_mtime < cutoff:
                    shutil.rmtree(old)
        except Exception as exc:
            status.update(backup='failed', error=type(exc).__name__)
        save(DEST/'latest-status.json', status)
        try:
            from feishu_notify import send_text
            chat = config.get('ALERT_CHAT_ID')
            assert chat, 'Missing notification destination'
            text = '财务本机备份：' + ('成功' if status['backup']=='success' else '失败') + '\n时间：' + now.isoformat()
            if status['backup']=='success':
                text += '\n数据库及发票原件已校验，原件数：' + str(status['original_count']) + '\n异地备份尚未配置'
            code, body = send_text(chat, text)
            ok = 200 <= code < 300 and isinstance(body,dict) and body.get('code') == 0
            status.update(notification='success' if ok else 'failed', notification_http=code, notification_api_code=body.get('code') if isinstance(body,dict) else None)
        except Exception as exc:
            status.update(notification='failed', notification_error=type(exc).__name__)
        status['finished_at'] = dt.datetime.now().astimezone().isoformat()
        save(DEST/'latest-status.json', status)
        if final.is_dir(): save(final/'result.json', status)
        print(json.dumps(status, ensure_ascii=False))
        return 0 if status['backup']=='success' and status['notification']=='success' else 1

if __name__ == '__main__':
    raise SystemExit(main())
