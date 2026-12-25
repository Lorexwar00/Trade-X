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
