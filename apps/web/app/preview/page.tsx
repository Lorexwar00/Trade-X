import { redirect } from 'next/navigation';
import PreviewShell from '../preview-shell';

export default function PreviewPage() {
  if (process.env.NODE_ENV === 'production') redirect('/login');
  return <PreviewShell />;
}
