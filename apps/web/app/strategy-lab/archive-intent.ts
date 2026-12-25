// Archive confirmation is a short-lived, owner-session-bound intent, not a write.
// The server still enforces owner, CSRF, revision CAS and immutable history.
export type ArchiveTarget = {id:string;revision:number;archived_at:string|null};
export type ArchiveIntent = Readonly<{strategyId:string;revision:number;archived:boolean;generation:string}>;
const GENERATION = /^[A-Za-z0-9_-]{43}$/;
export function makeArchiveIntent(target:ArchiveTarget,generation:string|null):ArchiveIntent {
  if(!generation||!GENERATION.test(generation)||!Number.isSafeInteger(target.revision)||target.revision<1)throw new Error('Sessione o revisione da verificare prima di confermare.');
  return Object.freeze({strategyId:target.id,revision:target.revision,archived:target.archived_at===null,generation});
}
export function archiveRequest(intent:ArchiveIntent,target:ArchiveTarget|null,generation:string|null):{expected_revision:number;archived:boolean} {
  if(!target||generation!==intent.generation||!generation||!GENERATION.test(generation)||target.id!==intent.strategyId||target.revision!==intent.revision||(target.archived_at===null)!==intent.archived)throw new Error('La conferma è scaduta: seleziona la strategia aggiornata.');
  return {expected_revision:intent.revision,archived:intent.archived};
}
