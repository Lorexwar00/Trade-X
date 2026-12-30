"""Reproducible parity audit. From apps/api run python tests/f2c_matrix.py OUTPUT_DIRECTORY."""
import csv,json,operator,subprocess,sys
from pathlib import Path
from datetime import timedelta
from decimal import Decimal,localcontext
from dataclasses import replace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.strategy_lab.advanced_pipeline import catalog,parse_json,evaluate,Evidence,Verdict
from app.strategy_lab.advanced_indicators import parse_indicator
from app.strategy_lab.core import _decimal_context
from test_strategy_lab_advanced_pipeline import O,evidence

def family(key):
    if key in ('sma','ema','rma','high','low','close','donchian_prior_low','donchian_prior_high'):return 'level'
    if key.startswith('macd_'):return 'macd'
    if key=='rsi_wilder':return 'oscillator'
    if key=='atr':return 'range'
    return 'event'

def allowed(key,op,kind,target):
    group=family(key)
    if group=='event':
        return kind=='threshold' and (op,target) in {('eq','0'),('eq','1'),('ge','1'),('gt','0'),('le','0'),('lt','1')}
    if kind!='threshold':
        return family(target)==group and (op in ('eq','le','ge','lt','gt') or (kind=='series' and op in ('cross_up','cross_down')))
    n=int(target)
    if op=='between' and n>=100:return False
    if op.startswith('delta_'):return group!='oscillator' or abs(n)<=100
    if group=='oscillator':return 0<=n<=100
    return group=='macd' or n>=0

def independent_verdict(trace):
    f=trace.condition
    def val(obs):return obs.reading.value if obs else None
    a=val(trace.left)
    b=f.threshold if f.right is None else val(trace.right)
    if a is None or b is None:return Verdict.UNKNOWN
    op=f.operator
    if op=='between':ok=b<=a<=f.upper
    elif op.startswith('cross_'):
        prev=val(trace.previous_left)
        other=f.threshold if f.right is None else val(trace.previous_right)
        if prev is None or other is None:return Verdict.UNKNOWN
        ok=(a>b and not prev>other) if op=='cross_up' else (a<b and not prev<other)
    elif op.startswith('delta_'):
        prev=val(trace.previous_left)
        if prev is None:return Verdict.UNKNOWN
        with localcontext(_decimal_context()):ok=operator.gt(a-prev,b) if op=='delta_gt' else operator.lt(a-prev,b)
    else:ok=getattr(operator,op)(a,b)
    return Verdict.PASS if ok else Verdict.FAIL

def audit(dest):
    assert __debug__, 'do not disable assertions'
    c=catalog()
    active={k:m for k,m in c['metrics'].items() if m['workflow_v1']}
    assert len(active)==23
    with (dest/'registro.csv').open('w',newline='',encoding='utf-8-sig') as out:
        w=csv.writer(out)
        w.writerow('chiave versione formula campi parametri default minimo_barre_default massimo_storico_default tipo unità famiglia soglie serie evento_precedente dominio delta cross intervallo ripetizione finestra combinazione'.split())
        for k,m in sorted(active.items()):
            policy=m['workflow_policy']
            assert family(k)==policy['family']
            ind=parse_indicator(m['defaults'])
            domain={'level':'>=0','range':'>=0','macd':'signed','oscillator':'0..100','event':json.dumps(policy.get('values'))}[family(k)]
            params=['N %d..%d'%(m['period_min'],m['period_max'])]+[p+(' N+1..200' if p=='slow_period' else ' 2..200') for p in m['parameters']]
            w.writerow([k,m['formula_version'],m['formula'],','.join(m['input_fields']),', '.join(params),json.dumps(m['defaults']),ind.minimum_bars,ind.required_history,
             'Decimal 0/1' if family(k)=='event' else 'Decimal',m['unit'],family(k),*(','.join(policy[t]) for t in ('threshold','series','previous_event')),domain,
             'no' if family(k)=='event' else ('-100..100' if family(k)=='oscillator' else 'signed'),
             'no' if family(k)=='event' else 'threshold/series','no' if family(k)=='event' else '[a,b] a<b','1..16 PASS consecutivi','1..32 chiusure','AND / OR esplicito, UNKNOWN blocca'])
    proc=subprocess.Popen(['node','../web/tests/f2c-cases.mjs'],stdout=subprocess.PIPE,text=True)
    total=accepted=0
    with (dest/'combinazioni.csv').open('w',newline='',encoding='utf-8-sig') as out:
        w=csv.writer(out)
        w.writerow(['chiave','operatore','tipo','destro','UI','API','esito','barra assente'])
        for line in proc.stdout:
            ui,doc=json.loads(line)
            f=doc['stages'][1]['group']['filters'][0]
            key=f['left']['indicator']['metric']
            r=f['right']
            args=(key,f['operator'],r['kind'],r['value'] if 'value' in r else r['ref']['indicator']['metric'])
            try:spec=parse_json(json.dumps(doc))
            except ValueError:spec=None
            assert ui==bool(spec)==allowed(*args),(args,ui,bool(spec))
            total+=1
            status=missing='—'
            if spec:
                if not accepted:
                    a,b=spec.streams
                    data=[100+(n*7%17) for n in range(180)]
                    ev=Evidence((evidence(a,data),evidence(b,list(reversed(data)))),'synthetic',True)
                    gap=replace(ev,streams=(replace(ev.streams[0],bars=ev.streams[0].bars[:-1]),ev.streams[1]))
                accepted+=1
                assert parse_json(spec.canonical_json())==spec
                def decide(e):
                    return evaluate(spec,e,requested_start=O+timedelta(minutes=179),requested_end=O+timedelta(minutes=181))['decisions'][-1]
                d=decide(ev)
                assert d.stage_index==1 and d.verdict==independent_verdict(d.groups[1].filters[0]),args
                status=d.verdict.value
                missing=decide(gap).verdict.value
                assert missing=='unknown',args
            w.writerow([*args,ui,bool(spec),status,missing])
    assert proc.wait()==0 and total==23*10*(5+2*23)
    print('UI / API / independent policy',total,'accepted',accepted,'rejected',total-accepted,'missing blocked',accepted)

if __name__=='__main__':audit(Path(sys.argv[1]))
