import { notFound, redirect } from 'next/navigation';
import PreviewShell from '../../preview-shell';
import { previewPaths } from '../../navigation';

export const dynamicParams = false;

export function generateStaticParams() {
  return previewPaths
    .filter((path) => path !== '/preview')
    .map((path) => ({ segments: path.slice('/preview/'.length).split('/') }));
}

export default async function PreviewDestinationPage({ params }: { params: Promise<{ segments: string[] }> }) {
  if (process.env.NODE_ENV === 'production') redirect('/login');
  const { segments } = await params;
  const path = `/preview/${segments.join('/')}`;
  if (!previewPaths.includes(path)) notFound();
  return <PreviewShell />;
}
