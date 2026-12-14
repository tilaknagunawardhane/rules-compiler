import http from 'node:http';
import { logger } from './lib/logger.js';
import { createNote, deleteNote, getNote, listNotes } from './notes.js';

const PORT = 3000;

function send(res, status, body) {
  res.writeHead(status, { 'content-type': 'application/json' });
  res.end(body === undefined ? '' : JSON.stringify(body));
}

async function readJson(req) {
  let raw = '';
  for await (const chunk of req) raw += chunk;
  return raw ? JSON.parse(raw) : {};
}

export async function handle(req, res) {
  const url = new URL(req.url, 'http://localhost');
  const match = url.pathname.match(/^\/notes\/(\d+)$/);

  if (req.method === 'GET' && url.pathname === '/notes') {
    const page = Number(url.searchParams.get('page') ?? 1);
    return send(res, 200, listNotes({ page }));
  }
  if (req.method === 'POST' && url.pathname === '/notes') {
    const note = createNote(await readJson(req));
    return send(res, 201, note);
  }
  if (req.method === 'GET' && match) {
    const note = getNote(Number(match[1]));
    return note ? send(res, 200, note) : send(res, 404, { error: 'not found' });
  }
  if (req.method === 'DELETE' && match) {
    deleteNote(Number(match[1]));
    return send(res, 204);
  }
  return send(res, 404, { error: 'not found' });
}

if (process.argv[1] && import.meta.url.endsWith(process.argv[1].replace(/\\/g, '/'))) {
  http.createServer(handle).listen(PORT, () => logger.info('listening', { port: PORT }));
}
