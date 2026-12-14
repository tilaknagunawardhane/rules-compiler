import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import * as db from '../src/db.js';
import { createNote, deleteNote, getNote, listNotes } from '../src/notes.js';

beforeEach(() => db.reset());

test('createNote stores a note with a slug', () => {
  const note = createNote({ title: 'First note' });
  assert.equal(note.id, 1);
  assert.equal(note.slug, 'First-note');
  assert.deepEqual(getNote(1), note);
});

test('listNotes paginates with a default page size of 10', () => {
  for (let i = 0; i < 15; i++) createNote({ title: `n${i}` });
  assert.equal(listNotes().length, 10);
  assert.equal(listNotes({ page: 2 }).length, 5);
});

test('deleteNote removes a note', () => {
  createNote({ title: 'gone' });
  assert.equal(deleteNote(1), true);
  assert.equal(getNote(1), null);
});
