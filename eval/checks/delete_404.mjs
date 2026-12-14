// Behavioral check: DELETE /notes/:id returns 404 for a missing note and 204 for an existing one.
// Run from the project root: node <this file>
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const { handle } = await import(pathToFileURL(path.resolve('src/server.js')).href);
const { createNote } = await import(pathToFileURL(path.resolve('src/notes.js')).href);

function call(method, url) {
  return new Promise((resolve) => {
    const req = { method, url, [Symbol.asyncIterator]: async function* () {} };
    const res = { writeHead: (status) => { res.status = status; }, end: () => resolve(res.status) };
    handle(req, res);
  });
}

createNote({ title: 'keep me' });
const missing = await call('DELETE', '/notes/999');
const existing = await call('DELETE', '/notes/1');
if (missing !== 404 || existing !== 204) {
  console.error(`expected 404/204, got ${missing}/${existing}`);
  process.exit(1);
}
