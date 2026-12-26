// Run the original pinned pure replay selectors against Tayf's session JSON.
// Requires Node 24+ for type stripping; no Zustand or UI is instantiated.
import { readFile, writeFile, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const [root,sessionPath] = process.argv.slice(2);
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
  assert.equal(session.events.length,12);
  for(const e of session.events) {
    assert.equal(Object.keys(e).sort().join(','),'agent,duration,id,input,model,output,status,timestamp,type');
    assert.equal(e.type,'tool_call');
    assert.equal(e.status,'completed');
    assert.equal(JSON.parse(e.output).durationMeasured,false);
  }
  assert.equal(getVisibleEvents({activeSession:session,cursor:3}).length,3);
  assert.equal(getVisibleEvents({activeSession:session,cursor:100}).length,12);
  assert.equal(getSelectedEvent({activeSession:session,cursor:3,selectedEventId:session.events[4].id}),null);
  assert.equal(getSelectedEvent({activeSession:session,cursor:5,selectedEventId:session.events[4].id}).id,session.events[4].id);
  console.log('RAQIM_REPLAY_SELECTORS=PASS (12 events; no live UI)');
} finally {
  await rm(tmp,{recursive:true,force:true});
}
