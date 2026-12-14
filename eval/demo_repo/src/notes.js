import * as db from './db.js';
import { slugify } from './utils/strings.js';

const DEFAULT_PAGE_SIZE = 10;

export function listNotes({ page = 1, pageSize = DEFAULT_PAGE_SIZE } = {}) {
  const all = db.findAll();
  const start = (page - 1) * pageSize;
  return all.slice(start, start + pageSize);
}

export function getNote(id) {
  return db.findById(id);
}

export function createNote({ title, body = '', tags = [] }) {
  return db.insert({ title, slug: slugify(title), body, tags });
}

export function deleteNote(id) {
  return db.remove(id);
}
