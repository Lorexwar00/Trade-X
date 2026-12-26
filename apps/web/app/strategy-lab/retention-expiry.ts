/** UI cache expiry is conservative, not a server retention/erasure claim. */
export const MAX_TIMER_DELAY=2147483647;
export type RetentionDeadline={id:string;at:number};
type Clock<T>={now:()=>number;schedule:(cb:()=>void,delay:number)=>T;cancel:(handle:T)=>void};
// Browsers clamp overflowed timers. Re-evaluate the *actual* clock on every
// bounded wake, retire all expired IDs and keep re-arming for later ones.
export function watchRetentionDeadlines<T>(entries:readonly RetentionDeadline[],expire:(ids:string[])=>void,clock:Clock<T>):()=>void{
 const pending=new Map<string,number>();
 for(const row of entries)if(Number.isFinite(row.at))pending.set(row.id,Math.min(pending.get(row.id)??Infinity,row.at));
 let stopped=false,scheduled:T|undefined;
 function wake(){
  scheduled=undefined;if(stopped)return;
  const now=clock.now(),due=[...pending].filter(([,at])=>at<=now).map(([id])=>id);
  for(const id of due)pending.delete(id);
  if(due.length)expire(due);
  if(!stopped&&pending.size)scheduled=clock.schedule(wake,Math.max(1,Math.min(MAX_TIMER_DELAY,Math.min(...pending.values())-clock.now())));
 }
 wake();return()=>{stopped=true;if(scheduled!==undefined)clock.cancel(scheduled);};
}
