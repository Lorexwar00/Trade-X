import {proxyAuthRequest} from '../proxy';
export const runtime='nodejs';
export const dynamic='force-dynamic';
type Context={params:Promise<{segments:string[]}>};
async function handle(request:Request,context:Context){const {segments}=await context.params;return proxyAuthRequest(request,segments);}
export const GET=handle;export const POST=handle;export const HEAD=handle;export const PUT=handle;export const PATCH=handle;export const DELETE=handle;export const OPTIONS=handle;
