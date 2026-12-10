import db
with db.get_conn() as c, c.cursor() as cur:
    cur.execute("DELETE FROM invoices WHERE \"发票号码\"=%s", ("ARCHIVETEST001",))
    print("删除行数:", cur.rowcount)
    cur.execute("SELECT count(*) FROM invoices")
    print("当前发票总数:", cur.fetchone()[0])
