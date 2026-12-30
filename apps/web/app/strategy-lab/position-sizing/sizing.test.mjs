import test from 'node:test'
import assert from 'node:assert/strict'
import {simulate} from './model.ts'

const fx = {symbol:'EUR/USD',unit:'pip',capital:'10000',account:'USD',quote:'USD',
  mode:'%',risk:'1',stop:'20',contract:'100000',pip:'0,0001',at:'2025-01-01T10:00Z',
  min:'0.01',step:'0.01',spread:'0',slippage:'0',fees:'0'}
const run = changes => simulate({...fx,...changes})
test('EUR/USD',()=>{
  const r=run({notional:'110000'})
  assert.deepEqual([r.perUnit,r.size,r.effective,r.residual,r.leverage],['10','0.5','100','0','5.5'])
})
test('JPY',()=>assert.equal(run({symbol:'USDJPY',quote:'JPY',pip:'0.01',rate:'0.0065'}).perUnit,'6.5'))
test('cross',()=>assert.equal(run({symbol:'EUR/GBP',quote:'GBP',rate:'1.25'}).size,'0.4'))
test('costi',()=>{
  const r=run({spread:'1',slippage:'0.5',fees:'5'})
  assert.deepEqual([r.size,r.costs,r.effective,r.residual],['0.45','9','99','1'])
})
const future={symbol:'ES',unit:'tick',value:'12.5',min:'1',step:'1',mode:'cash',risk:'210',stop:'8'}
test('futures',()=>assert.equal(run(future).size,'2'))
test('punti',()=>assert.equal(run({...future,unit:'punto',value:'50',stop:'2'}).size,'2'))
test('margine',()=>assert.equal(run({margin:'1000',available:'237'}).size,'0.23'))
test('griglia dal minimo',()=>assert.equal(run({min:'0.03',step:'0.1'}).size,'0.43'))
test('precisione',()=>assert.equal(run({mode:'cash',risk:'99.999999999999'}).size,'0.49'))
for (const bad of [{stop:'0'},{capital:'0'},{risk:'101'},{mode:'cash',risk:'1'},
  {at:'2025-02-29T10:00Z'},{quote:'JPY',symbol:'EURJPY'},{fees:''},{spread:'-1'},
  {margin:'1000',available:'9'},{available:'1'},{step:'0'},{...future,stop:'1.1'},
  {...future,step:'0.5'},{...future,value:''},{risk:'1e2'},{contract:''}])
  test('rifiuta '+JSON.stringify(bad),()=>assert.throws(()=>run(bad)))
