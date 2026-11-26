import { notFound } from 'next/navigation';

// Fail closed until a server-verified session adapter and owner-scoped data layer exist.
export default function ProtectedApplicationNotAvailable(): never {
  notFound();
}
