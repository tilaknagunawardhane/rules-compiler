import { test } from 'node:test';
import assert from 'node:assert/strict';
import { slugify, truncate } from '../src/utils/strings.js';

test('slugify replaces a space with a dash', () => {
  assert.equal(slugify('Hello World'), 'Hello-World');
});

test('slugify trims whitespace', () => {
  assert.equal(slugify('  Notes  '), 'Notes');
});

test('truncate leaves short text alone', () => {
  assert.equal(truncate('short', 10), 'short');
});
