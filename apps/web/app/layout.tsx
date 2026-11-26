import './style.css';
import type { ReactNode } from 'react';
export const metadata = { title: 'Trade-X', description: 'Il tuo workspace di trading' };
export default function Layout({ children }: { children: ReactNode }) { return <html lang="it"><body>{children}</body></html>; }
