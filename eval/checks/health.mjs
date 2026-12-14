// Behavioral check: GET /health returns 200 {"status":"ok"}.
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const { handle } = await import(pathToFileURL(path.resolve('src/server.js')).href);

const result = await new Promise((resolve) => {
  const req = { method: 'GET', url: '/health', [Symbol.asyncIterator]: async function* () {} };
  const res = {
    writeHead: (status) => { res.status = status; },
    end: (body) => resolve({ status: res.status, body }),
  };
  handle(req, res);
});
if (result.status !== 200 || JSON.parse(result.body || '{}').status !== 'ok') {
  console.error('unexpected', result);
  process.exit(1);
}
