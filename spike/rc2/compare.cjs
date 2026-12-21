// Compare two capture reports leaf by leaf. Test use only.
// Usage: node compare.cjs OLD.json NEW.json
// Prints each leaf that differs, then each leaf that is the same, by path.
const fs = require('node:fs');
const [a, b] = process.argv.slice(2).map((f) => JSON.parse(fs.readFileSync(f, 'utf8')));
function leaves(value, prefix, out) {
  if (value && typeof value === 'object' && !(Array.isArray(value) && value.every((v) => typeof v !== 'object')))
    for (const [k, v] of Object.entries(value)) leaves(v, prefix + '.' + k, out);
  else out.set(prefix, JSON.stringify(value));
  return out;
}
const x = leaves(a, '', new Map()), y = leaves(b, '', new Map());
const keys = [...new Set([...x.keys(), ...y.keys()])].sort();
console.log('## differ');
for (const k of keys) if (x.get(k) !== y.get(k)) console.log(k, '|', x.get(k) ?? '-', '->', y.get(k) ?? '-');
console.log('## same');
for (const k of keys) if (x.get(k) === y.get(k)) console.log(k, '|', (x.get(k) ?? '').slice(0, 160));
