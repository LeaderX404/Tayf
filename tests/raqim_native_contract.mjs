// Run the original pinned pure replay selectors against Tayf's session JSON.
// Requires Node 24+ for type stripping; no Zustand or UI is instantiated.
import { readFile, writeFile, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const [root,sessionPath,originText="0"] = process.argv.slice(2);
const origin=Number(originText);assert(Number.isSafeInteger(origin)&&origin>=0);
const store=await readFile(join(root,'apps/studio/src/studio/replay-store.ts'),'utf8');
const types=await readFile(join(root,'apps/studio/src/studio/types.ts'),'utf8');
function blob(content) {
  return createHash('sha1').update('blob '+Buffer.byteLength(content)+'\0').update(content).digest('hex');
}
assert.equal(blob(store),'6745907b046f598c07f3ad1ad2ae9f05c3f0c2cb');
assert.equal(blob(types),'d62030c3b494a42be070a360a2c2fff57dcf943f');
const start=store.indexOf('function clampCursor(');
const end=store.indexOf('export function createStudioReplayStore(');
assert(start>=0 && end>start);
const tmp=await mkdtemp(join(tmpdir(),'tayf-raqim-'));
try {
  // Extract verbatim pure functions, not the Zustand-dependent UI runtime.
  await writeFile(join(tmp,'selectors.ts'),store.slice(start,end));
  const {getVisibleEvents,getSelectedEvent}=await import(pathToFileURL(join(tmp,'selectors.ts')));
  const session=JSON.parse(await readFile(sessionPath,'utf8'));
  assert.equal(Object.keys(session).sort().join(','),'createdAt,events,id,model,title,updatedAt');
  assert.equal(session.events.length,3);
  assert.equal(getVisibleEvents({activeSession:session,cursor:2}).length,2);
  assert.equal(getSelectedEvent({activeSession:session,cursor:3,selectedEventId:session.events[2].id}).id,session.events[2].id);
  assert.deepEqual(session.events.slice(0,3).map(e=>JSON.parse(e.output).steps),[origin,origin+1,origin+2]);
  assert(session.events.every(e=>JSON.parse(e.output).arch==='riscv64'||JSON.parse(e.output).arch==='aarch64'));
  const pcs=session.events.map(e=>JSON.parse(e.output).pc);
  if(origin>0) {
    assert(pcs.every(pc=>typeof pc==="string"&&/^0x[0-9a-f]+$/.test(pc)));
    assert.notEqual(BigInt(pcs[0]),BigInt(pcs[1]));
  } else assert.notEqual(pcs[0],pcs[1]);
  console.log('RAQIM_NATIVE_SELECTORS=PASS');
} finally {
  await rm(tmp,{recursive:true,force:true});
}
