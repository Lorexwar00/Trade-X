/** A transient capital result belongs to one exact local draft generation. */
export function capitalPreviewFence(){
 let generation=0;
 return {invalidate(){generation++;},capture(){const expected=generation;return ()=>generation===expected;}};
}
export function isTransientCapitalDetails(value:{title:string;data:Record<string,unknown>}|null):boolean{
 return value!==null&&value.data.persisted===false&&['Simulazione di capitale · non salvata','Portfolio simulato · non salvato'].includes(value.title);
}
