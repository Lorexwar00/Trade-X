// Controllo di salute per il deploy. Non legge dati né chiama servizi esterni.
export function GET() {
  return Response.json({ status: 'ok' });
}
