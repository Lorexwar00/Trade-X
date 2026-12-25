import StrategyLabClient from './client';
import './style.css';

export const dynamic = 'force-dynamic';
export const metadata = {title: 'Strategy Lab | Trade-X'};

export default function StrategyLabPage() {
  // No server-side tenant data, public fixtures, credentials or identity claims.
  // Owner-scoped API and CSRF verifier remain the only authorization boundary.
  return <StrategyLabClient />;
}
