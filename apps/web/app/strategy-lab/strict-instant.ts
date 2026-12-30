/** Exact Gregorian dates and explicit UTC instants compatible with Python datetime.
 * A single ASCII space is accepted for legacy CSV fields and mapped to T;
 * fractional seconds are preserved in full rather than round-tripped through Date.
 */
const DAY=/^([0-9]{4})-([0-9]{2})-([0-9]{2})$/;
const INSTANT=/^([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}):([0-9]{2}):([0-9]{2})(\.[0-9]{1,6})?(Z|([+-])([0-9]{2}):([0-9]{2}))$/;
function calendarDay(value:unknown):value is string {
 if(typeof value!=='string'||value.length!==10)return false;
 const m=DAY.exec(value);
 if(!m)return false;
 const y=Number(m[1]),month=Number(m[2]),d=Number(m[3]);
 if(y<1||month<1||month>12||d<1)return false;
 const leap=y%4===0&&(y%100!==0||y%400===0);
 return d<=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31][month-1];
}
export function strictTradingDay(value:unknown):string{
 if(!calendarDay(value))throw Error('Trading day ISO valido richiesto.');
 return value;
}
export function strictCsvInstant(value:unknown):string{
 const invalid=()=>new Error('Timestamp ISO valido con fuso esplicito, massimo sei decimali.');
 if(typeof value!=='string'||value.length>32||/[\r\n]/.test(value))throw invalid();
 const m=INSTANT.exec(value);
 if(!m||!calendarDay(m[1]))throw invalid();
 const h=Number(m[2]),min=Number(m[3]),sec=Number(m[4]);
 const oh=Number(m[8]??0),om=Number(m[9]??0);
 if(h>23||min>59||sec>59||oh>23||om>59||m[6]==='-00:00')throw invalid();
 // Offset conversion always stays within one adjacent calendar day.
 const localSeconds=h*3600+min*60+sec;
 const offset=(oh*60+om)*60*(m[7]==='-'?-1:1);
 const utcSeconds=localSeconds-offset;
 if((m[1]==='0001-01-01'&&utcSeconds<0)||(m[1]==='9999-12-31'&&utcSeconds>=86400))throw invalid();
 return value.replace(' ','T');
}
