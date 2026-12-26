import type {Obj} from './builder-model';
import type {VerifiedVersion} from './version-policy';
export type GuidedQuantSource={versionId:string;versionHash:string;sourceSnapshotSha256:string;dataset:Obj};
export function guidedQuantUsable(source:GuidedQuantSource|null,version:VerifiedVersion):source is GuidedQuantSource{
 return source!==null&&source.versionId===version.version_id&&source.versionHash===version.content_hash&&/^[a-f0-9]{64}$/.test(source.sourceSnapshotSha256)&&source.dataset.rights_to_store===true&&new TextEncoder().encode(JSON.stringify(source.dataset)).length<=900000;
}
