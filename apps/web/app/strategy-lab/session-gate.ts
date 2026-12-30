export const SESSION_GENERATION_HEADER = 'x-tx-session-generation';
const GENERATION = /^[A-Za-z0-9_-]{43}$/;

/** Private memory-only session generation and current request/action ticket. */
export class StrategySessionGate {
  private known: string | null = null;
  private operation: AbortController | null = null;
  get marker(): string | null { return this.known; }
  get current(): AbortController | null { return this.operation; }
  begin(): AbortController | null {
    if (this.operation) return null;
    this.operation = new AbortController();
    return this.operation;
  }
  isCurrent(ticket: AbortController): boolean {
    return this.operation === ticket && !ticket.signal.aborted;
  }
  finish(ticket: AbortController): boolean {
    if (!this.isCurrent(ticket)) return false;
    this.operation = null;
    return true;
  }
  interrupt(forgetMarker: boolean): void {
    this.operation?.abort();
    this.operation = null;
    if (forgetMarker) this.known = null;
  }
  observe(received: string | null): boolean {
    if (received === null || !GENERATION.test(received)) return false;
    // Never silently switch an established generation to another owner.
    if (this.known !== null && this.known !== received) return false;
    this.known = received;
    return true;
  }
}

/** Exact non-persisting research endpoints; genuine writes never qualify. */
export function isTemporaryPreviewPath(path:string,root:string):boolean {
  const relative=path.startsWith(root+'/')?path.slice(root.length+1):'';
  if(/^manual-instruments\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/alert-preview$/i.test(relative))return true;
  if(['validate','calendar-preview','adjustment-preview','builder-preview','advanced-preview','portfolio-preview','screen-preview','news-preview','monitoring-fixture'].includes(relative))return true;
  const parts=relative.split('/');return parts.length===2&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(parts[0])&&['import-validate','market-preview','capital-preview','research-preview','adaptive-preview','context-ranking','quant-import-validate','session-orb-preview'].includes(parts[1]);
}
