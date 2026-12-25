"""Opt-in post-selection OOS diagnostics. No storage, no model fit, no live data."""
from decimal import Decimal as D, localcontext
from datetime import timedelta
from app.strategy_lab.core import _decimal_context
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal
from app.strategy_lab.portfolio_simulation import ExecutionShock

def parse_diagnostics(raw):
    d=_shape(raw,{'periods_per_year','adverse_open_gap_bps','delay_expected_opens'},'OOS diagnostics')
    annual=d['periods_per_year'];delay=d['delay_expected_opens'];gap=_parse_decimal(d['adverse_open_gap_bps'])
    if type(annual) is not int or not 1<=annual<=525600 or type(delay) is not int or not 1<=delay<=4 or not D(0)<gap<=D(1000):raise ValueError('bounded diagnostics: periods/year 1..525600, gap (0,1000] bps and latency 1..4 opens')
    return {'periods_per_year':annual,'gap_shock':ExecutionShock(gap,0),'latency_shock':ExecutionShock(D(0),delay)}

def periodic_metrics(result,window,primary,periods_per_year):
    """Equity and price-only benchmark measured on the very same closed grid.
    Zero rate baseline; annualization is explicitly user-declared, never an
    inference from market/calendar. No estimates from missing or irregular rows.
    """
    with localcontext(_decimal_context()):
        closes=tuple(window.decisions);marks={m['at']:m['equity'] for m in result['equity_series']}
        bars={b.bar_end:b for b in primary.bars if b.available_at==b.bar_end}
        eq=[marks.get(t) for t in closes]
        rows=[bars.get(t) for t in closes]
        out={'periods_per_year_declared':periods_per_year,'risk_free_period_return':'0','benchmark_instrument':primary.stream.mic+':'+primary.stream.symbol,'benchmark_basis':'primary close-to-close price only; no dividends/costs/FX; same requested closes; caller-declared source','equity_basis':'post-event marks on same declared close grid; first to last close, excludes pre-first-close performance','sample_returns':max(0,len(closes)-1),'same_window_equity_return_pct':None,'benchmark_return_pct':None,'sharpe':None,'sortino':None,'cagr_pct':None,'reasons':[]}
        reasons=out['reasons']
        if len(closes)<2 or any(b is None for b in rows):reasons.append('benchmark_missing_or_late_closes')
        else:out['benchmark_return_pct']=(rows[-1].close/rows[0].close-1)*100
        if len(closes)<2 or any(x is None or x<=0 for x in eq) or result['open_positions']:
            reasons.append('equity_missing_nonpositive_or_unresolved');return out
        out['same_window_equity_return_pct']=(eq[-1]/eq[0]-1)*100
        elapsed=closes[-1]-closes[0]
        if elapsed>=timedelta(days=365):
            seconds=D(elapsed.days*86400+elapsed.seconds)+D(elapsed.microseconds)/D(1000000)
            out['cagr_pct']=((eq[-1]/eq[0]).ln()*(D(365*86400)/seconds)).exp()*100-100
        else:reasons.append('CAGR_requires_365_days_elapsed')
        periods=[b-a for a,b in zip(closes,closes[1:])]
        if len(periods)<3 or len(set(periods))!=1 or any(b is None for b in rows):
            reasons.append('Sharpe_Sortino_require_3_returns_regular_complete_close_grid');return out
        returns=[b/a-1 for a,b in zip(eq,eq[1:])];n=D(len(returns));mean=sum(returns,D(0))/n
        volatility=(sum(((x-mean)**2 for x in returns),D(0))/(n-1)).sqrt()
        downside=(sum((min(D(0),x)**2 for x in returns),D(0))/n).sqrt();scale=D(periods_per_year).sqrt()
        if volatility:out['sharpe']=mean/volatility*scale
        else:reasons.append('zero_sample_variance')
        if downside:out['sortino']=mean/downside*scale
        else:reasons.append('no_downside_sample')
        return out
