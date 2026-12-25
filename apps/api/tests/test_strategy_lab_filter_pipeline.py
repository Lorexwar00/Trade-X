"""Synthetic unit tests only; no provider data, network, DB or orders."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, Inexact, localcontext
import json
from unittest import TestCase
from unittest.mock import patch

from app.strategy_lab.core import Bar
from app.strategy_lab import filter_pipeline as fp

T0 = datetime(2026, 1, 5, 14, 30, tzinfo=timezone.utc)
STEP = timedelta(minutes=5)


def bar(i, close='100', volume=100, delay=0, symbol='TEST', duration=STEP, high=None):
    start = T0 + STEP * i
    price = D(close)
    end = start + duration
    return Bar(symbol, start, end, end + timedelta(seconds=delay), price, price if high is None else D(high), price, price, volume)


def filt(metric='close_vs_sma_pct', period=2, operator='gt', threshold='0', **extra):
    return {'metric': metric, 'period': period, 'operator': operator, 'threshold': threshold, **extra}


def stage(*filters, mode='all'):
    return {'mode': mode, 'filters': list(filters)}


def document(*stages, symbol='TEST', seconds=300):
    return {'schema': fp.SCHEMA, 'symbol': symbol, 'interval_seconds': seconds, 'stages': list(stages)}


def run(doc, bars, *, end=None, as_of=None, gap=None):
    expected = end or bars[-1].bar_end
    return fp.evaluate_pipeline(fp.parse_pipeline(doc), bars, as_of=as_of or expected,
                                expected_bar_end=expected, scheduled_gap=gap)


class StrictPipelineContractTests(TestCase):
    def test_exact_canonical_immutable_internal_ast_and_catalog(self):
        data = document(stage(filt(threshold='0.00'), filt('relative_volume', threshold='1.50')))
        spec = fp.parse_pipeline(data)
        self.assertEqual(fp.parse_pipeline_json(spec.canonical_json()), spec)
        self.assertEqual(spec.document()['stages'][0]['filters'][0]['threshold'], '0')
        self.assertEqual(spec.document()['stages'][0]['filters'][1]['threshold'], '1.5')
        other = deepcopy(data)
        other['stages'][0]['filters'][0]['threshold'] = '-0'
        self.assertEqual(spec.canonical_json(), fp.parse_pipeline(other).canonical_json())
        with self.assertRaises(FrozenInstanceError):
            spec.symbol = 'OTHER'
        data['stages'][0]['filters'][0]['threshold'] = '8'
        self.assertEqual(spec.stages[0].filters[0].threshold, D('0'))
        catalog = fp.catalog()
        self.assertEqual(catalog['metrics']['relative_volume']['unit'], 'ratio')
        self.assertTrue(catalog['metrics']['relative_volume']['requires_volume'])
        self.assertEqual(catalog['metrics']['rsi_wilder']['threshold_max'], '100')
        catalog['metrics'].clear()
        self.assertEqual(len(fp.catalog()['metrics']), 4)

    def test_reject_unknown_fields_disabled_visual_and_temporal_mode(self):
        base = document(stage(filt()))
        for mutate in (
            lambda d: d.update(schema='filter-pipeline-v2'),
            lambda d: d.update(then_within=3),
            lambda d: d.update(layout={'x': 3}),
            lambda d: d['stages'][0].update(mode='then'),
            lambda d: d['stages'][0]['filters'][0].update(enabled=False),
            lambda d: d['stages'][0]['filters'][0].update(metric='EMA'),
            lambda d: d['stages'][0]['filters'][0].update(operator='eval'),
            lambda d: d['stages'][0]['filters'][0].update(timeframe='1h'),
            lambda d: d['stages'][0]['filters'][0].update(upper='5'),
        ):
            with self.subTest(mutate=mutate):
                value = deepcopy(base); mutate(value)
                with self.assertRaises(ValueError):
                    fp.parse_pipeline(value)

    def test_reject_ranges_bad_decimal_bools_counts(self):
        for condition in (filt(period=1), filt(period=201), filt(period=True), filt(period='2'),
                          filt(threshold='NaN'), filt(threshold='Infinity'), filt(threshold='1e3'),
                          filt(threshold=True), filt(threshold=0), filt(threshold='0.0000000000001'),
                          filt('rsi_wilder', threshold='101'), filt('rsi_wilder', threshold='-1'),
                          filt('relative_volume', threshold='-0.1'), filt(threshold='-101'),
                          filt(operator='between'), filt(operator='between', threshold='2', upper='1')):
            with self.subTest(condition=condition), self.assertRaises(ValueError):
                fp.parse_pipeline(document(stage(condition)))
        for value in (document(), document(stage()), document(stage(*[filt()]*5)),
                      document(*[stage(filt())]*7), document(stage(filt()), seconds=20),
                      document(stage(filt()), seconds=True), document(stage(filt()), symbol='test')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fp.parse_pipeline(value)

    def test_duplicate_keys_oversized_input_and_nonfinite_json(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            fp.parse_pipeline_json('{"schema":"filter-pipeline-v1","schema":"filter-pipeline-v1"}')
        with self.assertRaises(ValueError):
            fp.parse_pipeline_json('x' * (fp.MAX_SPEC_BYTES + 1))
        with self.assertRaises(ValueError):
            fp.parse_pipeline_json('{"x":NaN}')
        with self.assertRaises(ValueError):
            fp.parse_pipeline_json('[' * 2000 + ']' * 2000)


class MetricAndCausalityTests(TestCase):
    def test_sma_prior_high_rsi_and_volume_exact_semantics(self):
        bars = [bar(0, '100', 10), bar(1, '100', 20), bar(2, '110', 30)]
        trace = run(document(stage(filt('close_vs_sma_pct', threshold='4'),
                                   filt('close_vs_prior_max_close_pct', threshold='9'),
                                   filt('rsi_wilder', threshold='100', operator='ge'),
                                   filt('relative_volume', threshold='2', operator='ge'))), bars)
        self.assertEqual(trace.verdict, fp.Verdict.PASS)
        first, second, third, fourth = trace.stages[0].filters
        with localcontext() as ctx:
            ctx.prec = 34
            self.assertEqual(first.value, (D('110')/D('105')-1)*100)
        self.assertEqual(second.value, D('10'))  # current is excluded from reference
        self.assertEqual(third.value, D('100'))
        self.assertEqual(fourth.value, D('2'))  # prior volume mean 15, excludes current

    def test_prior_max_close_uses_closes_not_intrabar_highs(self):
        doc = document(stage(filt('close_vs_prior_max_close_pct', threshold='9')))
        bars = [bar(0, '100', high='150'), bar(1, '100', high='130'), bar(2, '110', high='180')]
        result = run(doc, bars)
        self.assertEqual(result.verdict, fp.Verdict.PASS)
        self.assertEqual(result.stages[0].filters[0].value, D('10'))
        self.assertIn('close_vs_prior_max_close_pct', fp.catalog()['metrics'])
        self.assertNotIn('close_vs_prior_high_pct', fp.catalog()['metrics'])

    def test_wilder_rsi_retains_warmup_and_is_not_sma(self):
        bars = [bar(i, value) for i, value in enumerate(('100','101','102','101','102'))]
        trace = run(document(stage(filt('rsi_wilder', period=2, operator='between', threshold='74', upper='76'))), bars)
        self.assertEqual(trace.verdict, fp.Verdict.PASS)
        self.assertEqual(trace.stages[0].filters[0].value, D('75'))

    def test_threshold_operators_and_inclusive_between(self):
        bars = [bar(0, '100'), bar(1, '100'), bar(2, '110')]
        for operator, threshold, upper, verdict in (
            ('gt','10',None,fp.Verdict.FAIL), ('ge','10',None,fp.Verdict.PASS),
            ('lt','10',None,fp.Verdict.FAIL), ('le','10',None,fp.Verdict.PASS),
            ('between','9','10',fp.Verdict.PASS), ('between','10','11',fp.Verdict.PASS),
            ('between','11','12',fp.Verdict.FAIL),
        ):
            with self.subTest(operator=operator, threshold=threshold, upper=upper):
                kwargs = {} if upper is None else {'upper':upper}
                result = run(document(stage(filt('close_vs_prior_max_close_pct', operator=operator,
                                                  threshold=threshold, **kwargs))), bars)
                self.assertEqual(result.verdict, verdict)

    def test_crossover_at_equality_and_reverse(self):
        up = [bar(i, price) for i, price in enumerate(('100','100','100','110'))]
        down = [bar(i, price) for i, price in enumerate(('100','100','100','90'))]
        a = run(document(stage(filt('close_vs_prior_max_close_pct', operator='cross_up'))), up)
        b = run(document(stage(filt('close_vs_prior_max_close_pct', operator='cross_down'))), down)
        self.assertEqual((a.verdict, b.verdict), (fp.Verdict.PASS, fp.Verdict.PASS))
        self.assertEqual(a.stages[0].filters[0].previous_value, D('0'))
        self.assertEqual(b.stages[0].filters[0].value, D('-10'))

    def test_previous_bar_not_available_at_its_own_close_blocks_cross(self):
        bars = [bar(0),bar(1),bar(2,delay=1),bar(3,'110')]
        result = run(document(stage(filt('close_vs_prior_max_close_pct', operator='cross_up'))), bars)
        self.assertEqual(result.verdict, fp.Verdict.UNKNOWN)
        self.assertIn('previous_expected_bar_unavailable', result.stages[0].filters[0].reason)
        self.assertEqual(result.stages[0].filters[0].value, D('10'))

    def test_future_and_other_symbol_values_invariant_even_if_large(self):
        bars = [bar(0),bar(1),bar(2,'110')]
        doc = document(stage(filt('close_vs_prior_max_close_pct')))
        initial = run(doc, bars)
        later = run(doc, bars+[bar(3,'90000000'), bar(2,'90000000',symbol='OTHER')], end=bars[-1].bar_end)
        self.assertEqual(initial, later)

    def test_expected_bar_late_missing_or_wrong_interval_unknown(self):
        base = [bar(0),bar(1)]
        doc = document(stage(filt()))
        for bars, end, reason in (
            (base+[bar(2,'110',delay=1)],bar(2).bar_end,'expected_bar_unavailable'),
            (base,bar(2).bar_end,'expected_bar_unavailable'),
            (base+[bar(2,'110',duration=timedelta(minutes=4))],bar(2,duration=timedelta(minutes=4)).bar_end,'unexpected_bar_interval'),
        ):
            with self.subTest(reason=reason):
                result = run(doc,bars,end=end)
                self.assertEqual(result.verdict,fp.Verdict.UNKNOWN)
                self.assertEqual(result.stages[0].filters[0].reason,reason)

    def test_missing_gap_no_signal_and_calendar_only_explicit(self):
        bars = [bar(0),bar(1),bar(3,'110')]
        doc = document(stage(filt('close_vs_prior_max_close_pct')))
        result = run(doc,bars)
        self.assertEqual(result.verdict,fp.Verdict.UNKNOWN)
        self.assertEqual(result.stages[0].filters[0].reason,'incomplete_continuity')
        allowed = lambda left,right: (left,right)==(bars[1].bar_end,bars[2].bar_start)
        self.assertEqual(run(doc,bars,gap=allowed).verdict,fp.Verdict.PASS)
        self.assertEqual(run(doc,bars,gap=lambda *_: 1).verdict,fp.Verdict.UNKNOWN)

    def test_late_historical_bar_cannot_fill_current_gap(self):
        bars = [bar(0),bar(1,delay=1000),bar(2,'110')]
        result = run(document(stage(filt('close_vs_prior_max_close_pct'))), bars)
        self.assertEqual(result.verdict, fp.Verdict.UNKNOWN)

    def test_missing_or_zero_denominator_volume_is_unknown_not_zero(self):
        doc = document(stage(filt('relative_volume', threshold='0', operator='ge')))
        for volumes,reason in (((None,100,100),'volume_unavailable'), ((0,0,100),'volume_reference_zero'), ((100,100,None),'volume_unavailable')):
            result = run(doc,[bar(i,volume=volume) for i,volume in enumerate(volumes)])
            self.assertEqual(result.verdict,fp.Verdict.UNKNOWN)
            self.assertEqual(result.stages[0].filters[0].reason,reason)
        self.assertEqual(run(doc,[bar(0),bar(1),bar(2,volume=0)]).verdict,fp.Verdict.PASS)

    def test_insufficient_warmup_rsi_no_fabricated_values(self):
        result = run(document(stage(filt('rsi_wilder',period=20))),[bar(0),bar(1)])
        self.assertEqual(result.verdict,fp.Verdict.UNKNOWN)
        self.assertEqual(result.stages[0].filters[0].reason,'insufficient_warmup')

    def test_duplicate_bar_and_future_expected_end_rejected(self):
        spec = fp.parse_pipeline(document(stage(filt())))
        bars = [bar(0),bar(1),bar(1,'200')]
        with self.assertRaisesRegex(ValueError,'duplicate'):
            fp.evaluate_pipeline(spec,bars,as_of=bars[-1].bar_end,expected_bar_end=bars[-1].bar_end)
        with self.assertRaisesRegex(ValueError,'future'):
            fp.evaluate_pipeline(spec,bars,as_of=T0,expected_bar_end=bars[-1].bar_end)

    def test_decimal_context_does_not_inherit_external_rounding_or_traps(self):
        bars = [bar(0,'99'),bar(1,'100'),bar(2,'101')]
        doc = document(stage(filt('close_vs_prior_max_close_pct')))
        normal = run(doc,bars)
        with localcontext() as ctx:
            ctx.prec=3; ctx.traps[Inexact]=True
            self.assertEqual(run(doc,bars),normal)


class GroupAndBoundTests(TestCase):
    def setUp(self):
        self.bars=[bar(0),bar(1),bar(2,'110')]
        self.passed=filt('close_vs_prior_max_close_pct',threshold='9')
        self.failed=filt('close_vs_prior_max_close_pct',threshold='11')
        self.unknown=filt('rsi_wilder',period=20)

    def test_all_fail_shortcircuits_group_and_all_later_stages(self):
        doc=document(stage(self.failed,self.unknown),stage(self.passed))
        with patch.object(fp,'_metric',wraps=fp._metric) as metric:
            trace=run(doc,self.bars)
            self.assertEqual(metric.call_count,1)
        self.assertEqual(trace.verdict,fp.Verdict.FAIL)
        self.assertEqual([x.verdict for x in trace.stages],[fp.Verdict.FAIL,fp.Verdict.SKIPPED])
        self.assertEqual([x.verdict for x in trace.stages[0].filters],[fp.Verdict.FAIL,fp.Verdict.SKIPPED])

    def test_any_known_pass_advances_after_unknown(self):
        trace=run(document(stage(self.unknown,self.passed,mode='any'),stage(self.passed)),self.bars)
        self.assertEqual(trace.verdict,fp.Verdict.PASS)
        self.assertEqual([x.verdict for x in trace.stages[0].filters],[fp.Verdict.UNKNOWN,fp.Verdict.PASS])
        self.assertEqual(trace.stages[1].verdict,fp.Verdict.PASS)

    def test_unknown_not_coerced_to_false_or_true(self):
        for filters,mode,verdict in (
            ((self.unknown,self.passed),'all',fp.Verdict.UNKNOWN),
            ((self.failed,self.unknown),'any',fp.Verdict.UNKNOWN),
            ((self.unknown,self.failed),'all',fp.Verdict.FAIL),
            ((self.failed,self.failed),'any',fp.Verdict.FAIL),
            ((self.passed,self.passed),'all',fp.Verdict.PASS),
        ):
            trace=run(document(stage(*filters,mode=mode),stage(self.passed)),self.bars)
            self.assertEqual(trace.verdict,verdict)
            self.assertEqual(trace.stages[1].verdict,fp.Verdict.PASS if verdict is fp.Verdict.PASS else fp.Verdict.SKIPPED)

    def test_any_pass_skips_remaining_filters(self):
        trace=run(document(stage(self.passed,self.unknown,mode='any')),self.bars)
        self.assertEqual(trace.stages[0].filters[1].verdict,fp.Verdict.SKIPPED)

    def test_count_work_bounded_even_before_evaluation(self):
        cross=filt('close_vs_sma_pct',operator='cross_up')
        spec=fp.parse_pipeline(document(*[stage(*[cross]*4)]*6))
        with self.assertRaisesRegex(ValueError,'work budget'):
            fp.evaluate_pipeline(spec,[bar(0)]*fp.MAX_BARS,as_of=bar(0).bar_end,expected_bar_end=bar(0).bar_end)
        with self.assertRaisesRegex(ValueError,'oversized'):
            fp.evaluate_pipeline(spec,[bar(0)]*(fp.MAX_BARS+1),as_of=bar(0).bar_end,expected_bar_end=bar(0).bar_end)

    def test_repeated_metric_computation_shared_without_hiding_stage_trace(self):
        with patch.object(fp,'_metric',wraps=fp._metric) as metric:
            trace=run(document(stage(self.passed),stage(self.passed)),self.bars)
            self.assertEqual(metric.call_count,1)
        self.assertEqual([x.verdict for x in trace.stages],[fp.Verdict.PASS,fp.Verdict.PASS])

