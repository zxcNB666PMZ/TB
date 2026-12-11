from datetime import date
from decimal import Decimal,InvalidOperation
from fastapi import HTTPException

def where_clause(values):
    clauses=['1=1'];params=[]
    def text(key,column,wide=False):
        value=values.get(key,'').strip()
        if not value:return
        escaped=value.replace('\\','\\\\').replace('%',r'\%').replace('_',r'\_')
        if wide:
            clauses.append('("发票号码" ILIKE %s OR "销售方名称" ILIKE %s OR "购买方名称" ILIKE %s)');params.extend(['%'+escaped+'%']*3)
        else:clauses.append('"'+column+'" ILIKE %s');params.append('%'+escaped+'%')
    text('q','',True);text('seller','销售方名称');text('buyer','购买方名称')
    for prefix,column in [('booking','入账日期'),('issued','开票日期')]:
        dates={}
        for suffix,op in [('from','>='),('to','<=')]:
            value=values.get(prefix+'_'+suffix,'')
            if not value:continue
            try:dates[suffix]=date.fromisoformat(value)
            except ValueError:raise HTTPException(400,'日期格式应为 YYYY-MM-DD')
            clauses.append('"'+column+'" '+op+' %s');params.append(dates[suffix])
        if len(dates)==2 and dates['from']>dates['to']:raise HTTPException(400,'开始日期不能晚于结束日期')
    amounts={}
    for key,op in [('min_amount','>='),('max_amount','<=')]:
        if not values.get(key):continue
        try:
            value=Decimal(values[key]);assert value.is_finite()
        except (InvalidOperation,ValueError,AssertionError):raise HTTPException(400,'金额范围格式不正确')
        amounts[key]=value;clauses.append('"价税合计" '+op+' %s');params.append(value)
    if len(amounts)==2 and amounts['min_amount']>amounts['max_amount']:raise HTTPException(400,'最低金额不能大于最高金额')
    archive=values.get('archive','')
    if archive not in ('','yes','no'):raise HTTPException(400,'原件筛选值不正确')
    if archive:clauses.append(('' if archive=='yes' else 'NOT ')+'''(coalesce("原件路径",'')<>'')''')
    booking=values.get('booking_status','')
    if booking not in ('','filled','missing'):raise HTTPException(400,'入账日期状态不正确')
    if booking:clauses.append('"入账日期" IS '+('NOT NULL' if booking=='filled' else 'NULL'))
    if values.get('missing','').lower()=='true':clauses.append('''("销售方名称" IS NULL OR trim("销售方名称")='')''')
    return ' WHERE '+' AND '.join(clauses),params
