// In-memory stand-in for the Postgres "notes" table (see db/migrations).
const rows = new Map();
let nextId = 1;

export function insert(fields) {
  const row = { id: nextId++, createdAt: new Date().toISOString(), ...fields };
  rows.set(row.id, row);
  return row;
}

export function findById(id) {
  return rows.get(id) ?? null;
}

export function findAll() {
  return [...rows.values()];
}

export function remove(id) {
  return rows.delete(id);
}

export function reset() {
  rows.clear();
  nextId = 1;
}
