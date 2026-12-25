// Test harness boundary: only seed/verifier get disposable admin credentials.
// Runtime children receive fixed local origins; Next never receives a DB DSN.
export function browserChildEnv(inherited, runtime, nextSettings) {
 const clean={...inherited};
 for(const k of Object.keys(clean))if(k.startsWith('TX_')||k.startsWith('PG')||k==='DATABASE_URL')delete clean[k];
 const api={...clean,...runtime};
 const web={...clean,...nextSettings};
 for(const e of [api,web])if(Object.keys(e).some(k=>k.startsWith('TX_TEST_')||k==='TX_MIGRATOR_DATABASE_URL'))throw Error('test/admin environment leaked to runtime child');
 if('TX_DATABASE_URL' in web)throw Error('database connection must not reach web');
 return {api,web};
}
