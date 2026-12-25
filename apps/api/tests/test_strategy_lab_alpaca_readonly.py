import json
import unittest
import time
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler
from email.message import Message
from dataclasses import replace
from app.strategy_lab import alpaca_readonly as ar
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from app.strategy_lab.alpaca_readonly import (
    AVAILABILITY_BASIS, MAX_RESPONSE_BYTES, AlpacaCredentials, AlpacaReadError,
    HistoricalBar, HistoricalResult, HttpResponse, ReadAccessProof, SessionWindow,
    aggregate_contiguous_bars, credentials_from_env, fetch_crypto_quotes,
    fetch_crypto_trades, fetch_stock_bars,
)

UTC = timezone.utc
ACCESS = ReadAccessProof(True, True, True, True, True)
CREDS = AlpacaCredentials("paper-key-id", "paper-secret-key")
NOW = datetime(2026, 6, 1, 23, 0, tzinfo=UTC)
START = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
END = datetime(2026, 6, 1, 10, 3, tzinfo=UTC)


def response(payload, status=200, headers=None):
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return HttpResponse(status, headers or {"content-type": "application/json"}, body)


def bar_row(ts, close="100.50", volume=10):
    return {"t": ts, "o": "100.00", "h": "101.00", "l": "99.50",
            "c": close, "v": volume, "n": 2, "vw": "100.25"}


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        if not self.responses:
            raise AssertionError("unexpected extra request")
        return self.responses.pop(0)


class AccessAndCredentialsTests(unittest.TestCase):
    def test_default_access_proof_denies_without_network(self):
        transport = FakeTransport(response({"bars": {"AAPL": []}}))
        with self.assertRaisesRegex(AlpacaReadError, "market_data_access_not_approved"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ReadAccessProof(),
                             credentials=CREDS, transport=transport)
        self.assertEqual(transport.calls, [])

    def test_credentials_read_only_from_server_variable_names(self):
        credentials = credentials_from_env({
            "TX_ALPACA_KEY_ID": "server-paper-id", "TX_ALPACA_SECRET_KEY": "server-paper-secret",
        })
        self.assertEqual(credentials.key_id, "server-paper-id")
        self.assertEqual(credentials.secret_key, "server-paper-secret")
        with self.assertRaisesRegex(AlpacaReadError, "credentials_missing"):
            credentials_from_env({})

    def test_credentials_repr_does_not_disclose_values(self):
        rendered = repr(CREDS)
        self.assertNotIn("paper-secret-key", rendered)
        self.assertNotIn("paper-key-id", rendered)


class StockBarsTests(unittest.TestCase):
    def test_fixed_get_host_iex_raw_and_half_open_filter(self):
        transport = FakeTransport(response({"bars": {"AAPL": [
            bar_row("2026-06-01T10:00:00Z"),
            bar_row("2026-06-01T10:01:00Z", close="101.00"),  # exactly end: excluded
        ]}, "next_page_token": None}))
        result = fetch_stock_bars(["AAPL"], START, datetime(2026, 6, 1, 10, 1, tzinfo=UTC),
                                  timeframe="1Min", access=ACCESS, credentials=CREDS,
                                  transport=transport, clock=lambda: NOW, sleep=lambda _: None)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0].close, Decimal("100.50"))
        self.assertEqual(result.records[0].feed, "iex")
        self.assertEqual(result.records[0].adjustment, "raw")
        self.assertEqual(result.records[0].availability_basis, AVAILABILITY_BASIS)
        self.assertFalse(hasattr(result.records[0], "available_at"))
        url, headers, timeout = transport.calls[0]
        parts = urlsplit(url)
        self.assertEqual(parts.scheme, "https")
        self.assertEqual(parts.netloc, "data.alpaca.markets")
        self.assertEqual(parts.path, "/v2/stocks/bars")
        query = parse_qs(parts.query)
        self.assertEqual(query["feed"], ["iex"])
        self.assertEqual(query["adjustment"], ["raw"])
        self.assertEqual(query["timeframe"], ["1Min"])
        self.assertEqual(headers["APCA-API-KEY-ID"], "paper-key-id")
        self.assertEqual(headers["APCA-API-SECRET-KEY"], "paper-secret-key")
        self.assertGreater(timeout, 0)
        self.assertTrue(result.complete)
        self.assertEqual(result.pages_fetched, 1)
        self.assertEqual(result.missing_symbols, ())
        self.assertNotIn("paper-secret-key", repr(result))

    def test_pagination_is_bounded_and_incomplete_is_explicit(self):
        first = response({"bars": {"AAPL": [bar_row("2026-06-01T10:00:00Z")]},
                          "next_page_token": "page-two"})
        second = response({"bars": {"AAPL": [bar_row("2026-06-01T10:01:00Z")]},
                           "next_page_token": None})
        transport = FakeTransport(first, second)
        result = fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                                  credentials=CREDS, transport=transport, max_pages=2,
                                  clock=lambda: NOW, sleep=lambda _: None)
        self.assertTrue(result.complete)
        self.assertEqual(result.pages_fetched, 2)
        self.assertEqual(len(result.records), 2)
        self.assertEqual(parse_qs(urlsplit(transport.calls[1][0]).query)["page_token"], ["page-two"])

        bounded = FakeTransport(first)
        partial = fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                                   credentials=CREDS, transport=bounded, max_pages=1,
                                   clock=lambda: NOW, sleep=lambda _: None)
        self.assertFalse(partial.complete)
        self.assertEqual(partial.next_page_token, "page-two")
        self.assertEqual(partial.pages_fetched, 1)

    def test_repeated_token_is_rejected(self):
        transport = FakeTransport(
            response({"bars": {"AAPL": []}, "next_page_token": "again"}),
            response({"bars": {"AAPL": []}, "next_page_token": "again"}),
        )
        with self.assertRaisesRegex(AlpacaReadError, "provider_pagination_cycle"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                             credentials=CREDS, transport=transport, max_pages=3,
                             clock=lambda: NOW, sleep=lambda _: None)

    def test_missing_symbol_is_not_claimed_as_coverage(self):
        result = fetch_stock_bars(["AAPL", "MSFT"], START, END, timeframe="1Min", access=ACCESS,
                                  credentials=CREDS,
                                  transport=FakeTransport(response({"bars": {"AAPL": []}, "next_page_token": None})),
                                  clock=lambda: NOW, sleep=lambda _: None)
        self.assertTrue(result.complete)  # pagination only
        self.assertEqual(result.missing_symbols, ("AAPL", "MSFT"))

    def test_invalid_ohlc_and_unsupported_timeframe_fail_closed(self):
        malformed = {"t": "2026-06-01T10:00:00Z", "o": "100", "h": "99", "l": "99",
                     "c": "100", "v": 1}
        with self.assertRaisesRegex(AlpacaReadError, "bar_ohlc_invalid"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                             credentials=CREDS,
                             transport=FakeTransport(response({"bars": {"AAPL": [malformed]}, "next_page_token": None})),
                             clock=lambda: NOW, sleep=lambda _: None)
        with self.assertRaisesRegex(AlpacaReadError, "timeframe_invalid"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="20Sec", access=ACCESS, credentials=CREDS)


class ErrorAndBoundTests(unittest.TestCase):
    def test_403_does_not_leak_provider_body(self):
        transport = FakeTransport(response(b"subscription details/private", status=403))
        with self.assertRaises(AlpacaReadError) as caught:
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                             credentials=CREDS, transport=transport)
        self.assertEqual(caught.exception.code, "provider_access_or_entitlement_denied")
        self.assertNotIn("subscription details", str(caught.exception))

    def test_429_retry_after_is_respected_and_retry_count_bounded(self):
        transport = FakeTransport(
            response(b"rate limit private details", status=429, headers={"Retry-After": "9"}),
            response({"bars": {"AAPL": []}, "next_page_token": None}),
        )
        sleeps = []
        result = fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                                  credentials=CREDS, transport=transport, retries=1,
                                  sleep=sleeps.append, clock=lambda: NOW)
        self.assertTrue(result.complete)
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(sleeps, [9.0])

    def test_too_large_or_invalid_json_rejected(self):
        with self.assertRaisesRegex(AlpacaReadError, "provider_response_too_large"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                             credentials=CREDS,
                             transport=FakeTransport(HttpResponse(200, {}, b"x" * (MAX_RESPONSE_BYTES + 1))))
        with self.assertRaisesRegex(AlpacaReadError, "provider_response_invalid"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                             credentials=CREDS, transport=FakeTransport(response(b"{bad")))

    def test_redirect_is_not_followed_and_bounds_are_enforced(self):
        with self.assertRaisesRegex(AlpacaReadError, "provider_redirect_rejected"):
            fetch_stock_bars(["AAPL"], START, END, timeframe="1Min", access=ACCESS,
                             credentials=CREDS, transport=FakeTransport(response(b"", status=302)))
        with self.assertRaisesRegex(AlpacaReadError, "request_window_invalid"):
            fetch_stock_bars(["AAPL"], START, START + timedelta(days=32), timeframe="1Min",
                             access=ACCESS, credentials=CREDS, transport=FakeTransport())
        with self.assertRaisesRegex(AlpacaReadError, "symbols_invalid"):
            fetch_stock_bars(["aapl"], START, END, timeframe="1Min", access=ACCESS, credentials=CREDS)


class CryptoTests(unittest.TestCase):
    def test_crypto_historical_quote_preserves_sizes_and_timestamp_text(self):
        raw_ts = "2026-06-01T10:00:00.123456789Z"
        transport = FakeTransport(response({"quotes": {"BTC/USD": [{
            "t": raw_ts, "bp": "100.1", "bs": "0.125", "ap": "100.2", "as": "0.250",
        }]}, "next_page_token": None}))
        result = fetch_crypto_quotes(["BTC/USD"], START, END, access=ACCESS, credentials=CREDS,
                                     transport=transport, clock=lambda: NOW, sleep=lambda _: None)
        quote = result.records[0]
        self.assertEqual(quote.source_timestamp, raw_ts)
        self.assertEqual(quote.bid_size, Decimal("0.125"))
        self.assertEqual(quote.ask_size, Decimal("0.250"))
        self.assertEqual(quote.location, "us")
        self.assertEqual(urlsplit(transport.calls[0][0]).path, "/v1beta3/crypto/us/quotes")

    def test_crypto_historical_trade_preserves_fractional_size_and_no_book_depth_claim(self):
        transport = FakeTransport(response({"trades": {"BTC/USD": [{
            "t": "2026-06-01T10:00:00Z", "p": "101.125", "s": "0.0045",
        }]}, "next_page_token": None}))
        result = fetch_crypto_trades(["BTC/USD"], START, END, access=ACCESS, credentials=CREDS,
                                     transport=transport, clock=lambda: NOW, sleep=lambda _: None)
        trade = result.records[0]
        self.assertEqual(trade.price, Decimal("101.125"))
        self.assertEqual(trade.size, Decimal("0.0045"))
        self.assertFalse(hasattr(trade, "bid_size"))
        self.assertEqual(urlsplit(transport.calls[0][0]).path, "/v1beta3/crypto/us/trades")

    def test_crypto_symbol_must_be_pair(self):
        with self.assertRaisesRegex(AlpacaReadError, "symbols_invalid"):
            fetch_crypto_quotes(["BTCUSD"], START, END, access=ACCESS, credentials=CREDS)


class AggregationTests(unittest.TestCase):
    def make_bar(self, minute, *, open_, high, low, close, volume=10):
        start = datetime(2026, 6, 1, 14, 30, tzinfo=UTC) + timedelta(minutes=minute)
        return HistoricalBar("AAPL", start, start + timedelta(minutes=1),
                             start.isoformat().replace("+00:00", "Z"), timedelta(minutes=1),
                             Decimal(open_), Decimal(high), Decimal(low), Decimal(close),
                             volume, 1, Decimal(close), "iex", "raw", NOW)

    def make_result(self, bars):
        return HistoricalResult(("AAPL",), tuple(bars), bars[0].bar_start,
                                bars[-1].bar_end, NOW, True, 1, (), None,
                                "alpaca_stock_bars", "iex")

    def test_five_minute_aggregation_is_ohlcv_and_session_anchored(self):
        bars = [self.make_bar(i, open_=str(100+i), high=str(102+i), low=str(99+i),
                              close=str(101+i), volume=10+i) for i in range(5)]
        session = SessionWindow(bars[0].bar_start, bars[0].bar_start + timedelta(minutes=10))
        out = aggregate_contiguous_bars(self.make_result(bars), target_interval=timedelta(minutes=5),
                                        sessions=(session,))
        self.assertEqual(len(out.bars), 1)
        aggregate = out.bars[0]
        self.assertEqual((aggregate.open, aggregate.high, aggregate.low, aggregate.close),
                         (Decimal("100"), Decimal("106"), Decimal("99"), Decimal("105")))
        self.assertEqual(aggregate.volume, 60)
        self.assertEqual(aggregate.child_count, 5)
        self.assertEqual(aggregate.availability_basis, AVAILABILITY_BASIS)

    def test_gapped_bucket_is_dropped_not_filled(self):
        bars = [self.make_bar(i, open_="100", high="101", low="99", close="100")
                for i in (0, 1, 3, 4)]
        session = SessionWindow(bars[0].bar_start, bars[0].bar_start + timedelta(minutes=5))
        out = aggregate_contiguous_bars(self.make_result(bars), target_interval=timedelta(minutes=5),
                                        sessions=(session,))
        self.assertEqual(out.bars, ())
        self.assertEqual(out.dropped_incomplete_buckets, 1)

    def test_unknown_volume_remains_unknown(self):
        bars = [self.make_bar(i, open_="100", high="101", low="99", close="100",
                              volume=None if i == 2 else 1) for i in range(5)]
        session = SessionWindow(bars[0].bar_start, bars[0].bar_start + timedelta(minutes=5))
        out = aggregate_contiguous_bars(self.make_result(bars), target_interval=timedelta(minutes=5),
                                        sessions=(session,))
        self.assertIsNone(out.bars[0].volume)

    def test_incomplete_pagination_cannot_be_aggregated(self):
        bars = [self.make_bar(i, open_="100", high="101", low="99", close="100") for i in range(5)]
        base = self.make_result(bars)
        partial = HistoricalResult(base.requested_symbols, base.records, base.requested_start,
                                   base.requested_end, base.retrieved_at, False, 1,
                                   (), "next", base.source, base.feed)
        session = SessionWindow(bars[0].bar_start, bars[0].bar_start + timedelta(minutes=5))
        with self.assertRaisesRegex(AlpacaReadError, "aggregation_source_incomplete"):
            aggregate_contiguous_bars(partial, target_interval=timedelta(minutes=5), sessions=(session,))


class ReviewProviderRegressionTests(unittest.TestCase):
    def fetch_bars(self, rows, *, end=END, now=NOW):
        return fetch_stock_bars(["AAPL"], START, end, timeframe="1Min", access=ACCESS,
            credentials=CREDS, transport=FakeTransport(response({"bars":{"AAPL":rows}})),
            clock=lambda:now,sleep=lambda _:None)

    def test_completed_bar_required_inside_requested_window_and_retrieval(self):
        base=bar_row("2026-06-01T10:00:00Z")
        with self.assertRaisesRegex(AlpacaReadError,"bar_not_complete_as_of_retrieval"):
            self.fetch_bars([base],end=START+timedelta(seconds=30))
        with self.assertRaisesRegex(AlpacaReadError,"bar_not_complete_as_of_retrieval"):
            self.fetch_bars([base],now=START+timedelta(seconds=30))
        closed=self.fetch_bars([base],end=START+timedelta(minutes=1),now=START+timedelta(minutes=1))
        self.assertEqual(len(closed.records),1)
        self.assertEqual(closed.records[0].bar_end,START+timedelta(minutes=1))
        with self.assertRaisesRegex(AlpacaReadError,"provider_bar_off_minute_grid"):
            self.fetch_bars([bar_row("2026-06-01T10:00:00.1Z")])

    def test_duplicate_stock_interval_across_pages_refused(self):
        row=bar_row("2026-06-01T10:00:00Z")
        transport=FakeTransport(response({"bars":{"AAPL":[row]},"next_page_token":"more"}),
            response({"bars":{"AAPL":[row]},"next_page_token":None}))
        with self.assertRaisesRegex(AlpacaReadError,"provider_duplicate_bar"):
            fetch_stock_bars(["AAPL"],START,END,timeframe="1Min",access=ACCESS,credentials=CREDS,
                transport=transport,clock=lambda:NOW)

    def test_provider_direct_daily_and_larger_bars_are_not_supported(self):
        for timeframe in ("1Day","4Hour","1Hour","5Min"):
            with self.subTest(timeframe=timeframe):
                transport=FakeTransport()
                with self.assertRaisesRegex(AlpacaReadError,"timeframe_invalid"):
                    fetch_stock_bars(["AAPL"],START,END,timeframe=timeframe,access=ACCESS,
                        credentials=CREDS,transport=transport)
                self.assertEqual(transport.calls,[])

    def test_retry_after_exceeding_total_budget_defers_without_early_retry(self):
        transport=FakeTransport(response(b"private body",status=429,headers={"Retry-After":"60"}))
        sleeps=[]
        with self.assertRaisesRegex(AlpacaReadError,"provider_rate_limited"):
            fetch_stock_bars(["AAPL"],START,END,timeframe="1Min",access=ACCESS,credentials=CREDS,
                transport=transport,retries=1,sleep=sleeps.append,clock=lambda:NOW)
        self.assertEqual(len(transport.calls),1)
        self.assertEqual(sleeps,[])

    def test_total_budget_and_one_concurrent_fetch_gate(self):
        url=ar.HOST+ar.STOCK_BARS_PATH+"?symbols=AAPL"
        transport=FakeTransport(response({"bars":{}}))
        with self.assertRaisesRegex(AlpacaReadError,"provider_total_budget_exceeded"):
            ar._get_json(transport,url,CREDS,timeout=1,retries=0,sleep=lambda _:None,
                budget=ar._RequestBudget(time.monotonic()+1,bytes_left=1))
        expired=FakeTransport()
        with self.assertRaisesRegex(AlpacaReadError,"provider_deadline_exceeded"):
            ar._get_json(expired,url,CREDS,timeout=1,retries=0,sleep=lambda _:None,
                budget=ar._RequestBudget(time.monotonic()-1))
        self.assertEqual(expired.calls,[])
        self.assertTrue(ar._FETCH_GATE.acquire(blocking=False))
        try:
            busy=FakeTransport()
            with self.assertRaisesRegex(AlpacaReadError,"provider_busy"):
                fetch_stock_bars(["AAPL"],START,END,timeframe="1Min",access=ACCESS,
                    credentials=CREDS,transport=busy)
            self.assertEqual(busy.calls,[])
        finally: ar._FETCH_GATE.release()

    def test_url_allowlist_and_actual_urllib_opener_configuration(self):
        url=ar.HOST+ar.STOCK_BARS_PATH+"?symbols=AAPL"
        for wrong in ("https://data.alpaca.markets.evil/v2/stocks/bars",
                      "http://data.alpaca.markets/v2/stocks/bars",
                      "https://data.alpaca.markets/v2/orders",
                      "https://data.alpaca.markets:443/v2/stocks/bars",
                      "https://data.alpaca.markets/v2/stocks/bars#fragment",
                      "https://data.alpaca.markets@evil.example/v2/stocks/bars"):
            with self.subTest(wrong=wrong),patch.object(ar,"build_opener") as blocked:
                with self.assertRaisesRegex(AlpacaReadError,"provider_url_rejected"):
                    ar.UrllibTransport().get(wrong,CREDS._headers(),1)
                blocked.assert_not_called()
        err=HTTPError(url,302,"redirect",Message(),None)
        err.read=Mock(side_effect=AssertionError("provider error body read"))
        err.close=Mock()
        fake_opener=Mock(); fake_opener.open.side_effect=err
        with patch.object(ar,"build_opener",return_value=fake_opener) as builder:
            out=ar.UrllibTransport().get(url,CREDS._headers(),1)
        self.assertEqual(out.status,302)
        self.assertEqual(out.body,b"")
        err.read.assert_not_called(); err.close.assert_called_once()
        proxy,redirect=builder.call_args.args
        self.assertIsInstance(proxy,ProxyHandler)
        self.assertEqual(proxy.proxies,{})
        self.assertIsInstance(redirect,ar._NoRedirect)
        self.assertIsNone(redirect.redirect_request(None,None,302,"redirect",{},"https://evil.example/"))
        request=fake_opener.open.call_args.args[0]
        self.assertEqual(request.method,"GET")
        self.assertEqual(request.full_url,url)
        self.assertEqual(fake_opener.open.call_count,1)

    def test_duplicate_json_keys_deep_nesting_and_exponents_are_rejected(self):
        for body in (b'{"bars":{},"bars":{}}',b'{"x":'+b'['*40+b'0'+b']'*40+b'}',
                     b'{"n":NaN}',b'{"n":1e9999}',b'{"n":0e-9999}',b'{"n":'+b'9'*80+b'}'):
            with self.subTest(body=body[:40]),self.assertRaisesRegex(AlpacaReadError,"provider_response_invalid"):
                ar._json_object(body)
        self.assertEqual(ar._json_object(b'{"s":"[x]","n":0.125}')['n'],Decimal("0.125"))


class ReviewCryptoRegressionTests(unittest.TestCase):
    @staticmethod
    def quote(ts,bp="100",bs="1",ap="101",ass="2"):
        return {"t":ts,"bp":bp,"bs":bs,"ap":ap,"as":ass}

    @staticmethod
    def trade(ts="2026-06-01T10:00:00Z",**fields):
        return {"t":ts,"p":"100","s":"0.001",**fields}

    def quotes(self,rows,*,now=NOW):
        return fetch_crypto_quotes(["BTC/USD"],START,END,access=ACCESS,credentials=CREDS,
            transport=FakeTransport(response({"quotes":{"BTC/USD":rows}})),clock=lambda:now)

    def trades(self,*pages,now=NOW):
        return fetch_crypto_trades(["BTC/USD"],START,END,access=ACCESS,credentials=CREDS,
            transport=FakeTransport(*pages),clock=lambda:now)

    def test_nanosecond_order_no_microsecond_loss_or_text_sort(self):
        later="2026-06-01T10:00:00.1000009Z"
        earlier="2026-06-01T10:00:00.1Z"
        middle="2026-06-01T11:00:00.1000008+01:00"
        records=self.quotes([self.quote(later),self.quote(middle),self.quote(earlier)]).records
        self.assertEqual([x.source_timestamp for x in records],[earlier,middle,later])
        self.assertEqual(len(records),3)
        self.assertEqual(records[0].event_time,records[2].event_time) # datetime is us; source text exact

    def test_zero_and_crossed_quotes_are_raw_but_not_usable_l1(self):
        rows=[self.quote("2026-06-01T10:00:00Z"),
              self.quote("2026-06-01T10:00:01Z",bs="0"),
              self.quote("2026-06-01T10:00:02Z",bp="102",ap="101"),
              self.quote("2026-06-01T10:00:03Z",bp="0",bs="0")]
        results=self.quotes(rows).records
        self.assertEqual([x.l1_feature_usable for x in results],[True,False,False,False])
        self.assertEqual(len(results),4)

    def test_future_event_nanosecond_rejected_and_inclusive_end_excluded(self):
        future="2026-06-01T10:00:00.000000001Z"
        with self.assertRaisesRegex(AlpacaReadError,"provider_event_after_retrieval"):
            self.quotes([self.quote(future)],now=START)
        with self.assertRaisesRegex(AlpacaReadError,"provider_event_after_retrieval"):
            self.trades(response({"trades":{"BTC/USD":[self.trade(future)]}}),now=START)
        just_inside="2026-06-01T10:02:59.999999999Z"
        end="2026-06-01T10:03:00Z"
        self.assertEqual([x.source_timestamp for x in self.quotes([self.quote(end),self.quote(just_inside)]).records],[just_inside])

    def test_trade_identity_side_and_missing_id_do_not_collapse_events(self):
        first=self.trade(i=123,tks="B")
        second=self.trade(i=124,tks="S")
        unknown=self.trade()
        out=self.trades(response({"trades":{"BTC/USD":[second,first,unknown,unknown]},"next_page_token":"more"}),
            response({"trades":{"BTC/USD":[first]},"next_page_token":None}))
        self.assertEqual(len(out.records),4)
        identified=[(x.trade_id,x.taker_side) for x in out.records if x.trade_id is not None]
        self.assertEqual(identified,[(123,"B"),(124,"S")])
        self.assertEqual(sum(x.trade_id is None and x.taker_side is None for x in out.records),2)
        with self.assertRaisesRegex(AlpacaReadError,"provider_trade_id_conflict"):
            self.trades(response({"trades":{"BTC/USD":[first]},"next_page_token":"more"}),
                response({"trades":{"BTC/USD":[self.trade(i=123,tks="S")]}}))
        with self.assertRaisesRegex(AlpacaReadError,"trade_id_invalid"):
            self.trades(response({"trades":{"BTC/USD":[self.trade(i=True)]}}))
        with self.assertRaisesRegex(AlpacaReadError,"trade_side_invalid"):
            self.trades(response({"trades":{"BTC/USD":[self.trade(tks="unknown")]}}))


    def test_same_trade_id_equivalent_offset_encoding_deduplicates(self):
        first=self.trade("2026-06-01T10:00:00.1Z",i=123,tks="B")
        equivalent=self.trade("2026-06-01T05:00:00.100000000-05:00",i=123,tks="B")
        out=self.trades(response({"trades":{"BTC/USD":[first]},"next_page_token":"more"}),
            response({"trades":{"BTC/USD":[equivalent]},"next_page_token":None}))
        self.assertEqual(len(out.records),1)
        self.assertEqual(out.records[0].source_timestamp,first["t"])


class ReviewAggregationRegressionTests(unittest.TestCase):
    make_bar=AggregationTests.make_bar
    make_result=AggregationTests.make_result
    def contiguous(self,count):
        return [self.make_bar(i,open_="100",high="101",low="99",close="100") for i in range(count)]

    def test_empty_coverage_unknown_no_synthetic_bars(self):
        result=HistoricalResult(("AAPL",),(),START,END,NOW,True,1,("AAPL",),None,"alpaca_stock_bars","iex")
        session=SessionWindow(START,END+timedelta(minutes=2))
        out=aggregate_contiguous_bars(result,target_interval=timedelta(minutes=5),sessions=(session,))
        self.assertEqual(out.bars,())
        self.assertIn("coverage is unknown",out.note)
        self.assertEqual(out.dropped_incomplete_buckets,0)

    def test_missing_full_bucket_counted_and_future_bucket_not_called_missing(self):
        rows=self.contiguous(5); base=self.make_result(rows)
        opens=rows[0].bar_start; closes=opens+timedelta(minutes=10)
        session=SessionWindow(opens,closes)
        out=aggregate_contiguous_bars(replace(base,requested_end=closes),target_interval=timedelta(minutes=5),sessions=(session,))
        self.assertEqual(len(out.bars),1); self.assertEqual(out.dropped_incomplete_buckets,1)
        cutoff=opens+timedelta(minutes=5)
        observed=replace(base,records=tuple(replace(x,retrieved_at=cutoff) for x in rows),requested_end=closes,retrieved_at=cutoff)
        out=aggregate_contiguous_bars(observed,target_interval=timedelta(minutes=5),sessions=(session,))
        self.assertEqual(len(out.bars),1);self.assertEqual(out.dropped_incomplete_buckets,0)

    def test_four_hour_aggregation_reports_short_session_tail(self):
        rows=self.contiguous(390)
        session=SessionWindow(rows[0].bar_start,rows[-1].bar_end)
        out=aggregate_contiguous_bars(self.make_result(rows),target_interval=timedelta(hours=4),sessions=(session,))
        self.assertEqual(len(out.bars),1)
        self.assertEqual(out.bars[0].child_count,240)
        self.assertEqual(out.dropped_incomplete_buckets,1)

    def test_invalid_or_unbounded_sessions_rejected_before_iteration(self):
        rows=self.contiguous(5);base=self.make_result(rows);opens=rows[0].bar_start
        short=SessionWindow(opens,opens+timedelta(minutes=5))
        for windows in ((object(),),(SessionWindow(opens,opens+timedelta(days=9000)),),
                        tuple(short for _ in range(ar.MAX_SESSION_WINDOWS+1)),
                        (SessionWindow(opens+timedelta(seconds=1),opens+timedelta(minutes=5)),)):
            with self.subTest(windows=type(windows)),self.assertRaisesRegex(AlpacaReadError,"session_window_invalid"):
                aggregate_contiguous_bars(base,target_interval=timedelta(minutes=5),sessions=windows)
        with self.assertRaisesRegex(AlpacaReadError,"higher_interval_requires_verified_daily_close"):
            aggregate_contiguous_bars(base,target_interval=timedelta(days=1),sessions=(short,))
        with self.assertRaisesRegex(AlpacaReadError,"request_window_invalid"):
            aggregate_contiguous_bars(replace(base,requested_end=opens+timedelta(days=32)),target_interval=timedelta(minutes=5),sessions=(short,))


if __name__ == "__main__":
    unittest.main()
