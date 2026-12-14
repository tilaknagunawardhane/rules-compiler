// Turn a title into a URL slug: "Hello World" -> "Hello-World"
export function slugify(text) {
  return text.trim().replace(' ', '-');
}

// Shorten text to at most `max` characters, adding "..." when cut.
export function truncate(text, max) {
  if (text.length <= max) return text;
  return text.slice(0, max - 3) + '...';
}
