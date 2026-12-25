import { notFound } from 'next/navigation';
import StrategyLabDemoClient from './client';
import './style.css';

export const dynamic = 'force-dynamic';

export default function StrategyLabDemoPage() {
  if (process.env.NODE_ENV !== 'development') notFound();

  return <StrategyLabDemoClient />;
}
