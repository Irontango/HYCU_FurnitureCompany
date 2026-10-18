"""Integer-won double-entry ledger and historical balances."""
ACCOUNTS = {
 'CASH':('현금','asset'), 'RM':('원자재','asset'), 'WIP':('재공품','asset'),
 'FG':('완제품','asset'), 'AR':('매출채권','asset'), 'EQUIPMENT':('설비','asset'),
 'ACC_DEP':('감가상각누계액','contra_asset'), 'AP':('매입채무','liability'),
 'CAPITAL':('자본금','equity'), 'RETAINED':('이익잉여금','equity'),
 'SALES':('매출','income'), 'COGS':('매출원가','expense'),
 'IDLE':('유휴설비비용','expense'), 'OH_CONTROL':('간접비통제','clearing'),
 'OH_APPLIED':('간접비배부','clearing'), 'OTHER_EXPENSE':('기타비용','expense')}

class BusinessError(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise BusinessError(message)

def post(db, event_id, day, lines):
    lines = [(a,d,c) for a,d,c in lines if d or c]
    require(len(lines)>=2, '분개에는 최소 2개 행이 필요합니다')
    require(sum(x[1] for x in lines)==sum(x[2] for x in lines),'차변·대변 불일치')
    for account, debit, credit in lines:
        require(account in ACCOUNTS and type(debit) is int and type(credit) is int,
                '허용 계정·정수 금액만 사용합니다')
        require(debit>=0 and credit>=0 and bool(debit)!=bool(credit),'분개 행 금액 오류')
        db.execute('INSERT INTO journal(event_id,date,account,debit,credit) VALUES(?,?,?,?,?)',
                   (event_id,day,account,debit,credit))

def balances(db, day='9999-12-31', start=None, operating_only=False):
    query='SELECT j.account, SUM(j.debit-j.credit) amount FROM journal j JOIN events e ON e.id=j.event_id WHERE j.date<=?'
    args=[day]
    if start:
        query+=' AND j.date>=?'; args.append(start)
    if operating_only:
        query+=" AND e.kind!='year_close'"
    query+=' GROUP BY j.account'
    result={a:0 for a in ACCOUNTS}
    result.update({r['account']:r['amount'] for r in db.execute(query,args)})
    return result

def profit(db, start, end):
    b=balances(db,end,start,True)
    return -sum(b[a] for a,(_,kind) in ACCOUNTS.items() if kind in ('income','expense'))

def position(db, day):
    b=balances(db,day)
    assets=sum(b[a] for a,(_,kind) in ACCOUNTS.items() if kind in ('asset','contra_asset','clearing'))
    liabilities=-sum(b[a] for a,(_,kind) in ACCOUNTS.items() if kind=='liability')
    unclosed=-sum(b[a] for a,(_,kind) in ACCOUNTS.items() if kind in ('income','expense'))
    equity=-sum(b[a] for a,(_,kind) in ACCOUNTS.items() if kind=='equity')+unclosed
    return dict(assets=assets,liabilities=liabilities,equity=equity,unclosed_profit=unclosed)

def split_amount(total, weights):
    """Deterministic integer allocation; final nonzero weight receives remainder."""
    weights=[(k,w) for k,w in weights if w>0]
    require(bool(weights),'배부 기준이 없습니다')
    denominator=sum(w for _,w in weights)
    sign=1 if total>=0 else -1
    remaining=abs(total); result=[]
    for i,(key,weight) in enumerate(weights):
        part=remaining if i==len(weights)-1 else abs(total)*weight//denominator
        remaining-=part; result.append((key,sign*part))
    return result
