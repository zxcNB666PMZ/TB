"""Restore only into a fresh temporary PostgreSQL database and private folder."""
import datetime, gzip, hashlib, json, shutil, subprocess, tempfile
from pathlib import Path
base=Path('/opt/finance-backup')
status=json.loads((base/'latest-status.json').read_text())
assert status['backup']=='success'
bundle=Path(status['directory'])
manifest=json.loads((bundle/'manifest.json').read_text())
for name,digest in manifest['archives'].items():
    assert hashlib.sha256((bundle/name).read_bytes()).hexdigest()==digest
name='finance_restore_drill_'+datetime.datetime.now().strftime('%Y%m%d%H%M%S')
assert name.startswith('finance_restore_drill_')
def pg(*args,**kw):
    return subprocess.run(['runuser','-u','postgres','--',*args],check=True,capture_output=True,**kw)
created=False
try:
    pg('createdb',name);created=True
    with gzip.open(bundle/'database.sql.gz','rb') as f:
        pg('psql','-X','-v','ON_ERROR_STOP=1','-d',name,input=f.read())
    tables=pg('psql','-X','-At','-d',name,'-c',"SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename").stdout.decode().splitlines()
    counts={}
    for t in tables:
        q='SELECT count(*) FROM public."'+t.replace('"','""')+'"'
        counts[t]=int(pg('psql','-X','-At','-d',name,'-c',q).stdout)
    assert counts.get('invoices',0)>0
    # Validate restored document bytes in a private temp directory; never overwrite production uploads.
    import tarfile
    with tempfile.TemporaryDirectory(prefix='finance-restore-drill-') as folder:
        target=Path(folder)
        with tarfile.open(bundle/'originals.tar.gz','r:gz') as tar:
            for member in tar.getmembers():
                assert member.isfile() and member.name in manifest['original_sha256']
                out=target/member.name
                assert out.resolve().is_relative_to(target.resolve())
                out.parent.mkdir(parents=True,exist_ok=True)
                out.write_bytes(tar.extractfile(member).read())
                assert hashlib.sha256(out.read_bytes()).hexdigest()==manifest['original_sha256'][member.name]
        # Ensure every database original reference is present in the restored document set.
        columns=pg('psql','-X','-At','-d',name,'-c',"SELECT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='原件路径'").stdout.decode().splitlines()
        refs=0
        for t in columns:
            q='SELECT "原件路径" FROM public."'+t.replace('"','""')+'" WHERE coalesce("原件路径",\'\')<>\'\''
            for raw in pg('psql','-X','-At','-d',name,'-c',q).stdout.decode().splitlines():
                p=Path(raw)
                if p.is_absolute(): p=p.relative_to('/opt/finance-ai')
                elif not p.parts or p.parts[0]!='uploads': p=Path('uploads')/p
                assert (target/p).is_file(), 'Referenced original missing from restored backup'
                refs+=1
        report={'backup':bundle.name,'restore':'success','tables':counts,'original_count':manifest['original_count'],'referenced_originals_verified':refs,'production_database_modified':False,'limitations':'Database rows and original bytes verified; browser login/download flows not exercised.'}
        (bundle/'restore-drill.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False))
finally:
    if created: pg('dropdb',name)
