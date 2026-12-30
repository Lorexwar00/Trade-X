import {test} from 'node:test';
import assert from 'node:assert/strict';
import {strictCsvInstant,strictTradingDay} from '../app/strategy-lab/strict-instant.ts';
test('exact dates and microseconds',()=>{
 for(const s of ['2024-02-29T23:59:59.123456Z','0001-01-01T00:00:00Z','9999-12-31T23:59:59.999999Z','2026-03-10T12:30:00+23:59'])assert.equal(strictCsvInstant(s),s);
 assert.equal(strictCsvInstant('2026-03-10 12:30:00.123456+01:00'),'2026-03-10T12:30:00.123456+01:00');
 assert.equal(strictTradingDay('2000-02-29'),'2000-02-29');
});
test('reject calendar rollover, unknown offset, malformed or overflowing UTC',()=>{
 for(const s of ['2026-02-30T00:00:00Z','1900-02-29T00:00:00Z','0000-01-01T00:00:00Z','2026-01-01T24:00:00Z','2026-01-01T00:60:00Z','2026-01-01T00:00:60Z','2026-01-01T00:00:00-00:00','2026-01-01T00:00:00+00:60','2026-01-01T00:00:00+24:00','0001-01-01T00:00:00+00:01','9999-12-31T23:59:59-00:01','2026-01-01T00:00:00.1234567Z','2026-01-01T00:00:00Z\n','2026-01-01T00:00:00',null])assert.throws(()=>strictCsvInstant(s),String(s));
 for(const s of ['2026-02-29','2026-02-30','0000-01-01','2026-04-31','2026-01-01\n'])assert.throws(()=>strictTradingDay(s),s);
});
