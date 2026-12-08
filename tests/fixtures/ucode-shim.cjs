// Minimal host shim that runs the repository's simple ucode modules under Node.
// It covers only the builtins those modules use. It is not a substitute for native ucode.
"use strict";
const crypto = require("node:crypto");
const fs = require("node:fs");

// ucode-style broken-down time.
function clock(d, utc) {
  const get = name => d[(utc ? "getUTC" : "get") + name]();
  const year = get("FullYear"), mon = get("Month") + 1, mday = get("Date");
  const yday = Math.round((Date.UTC(year, mon - 1, mday) - Date.UTC(year, 0, 1)) / 86400000) + 1;
  return { year, mon, mday, hour: get("Hours"), min: get("Minutes"), sec: get("Seconds"), yday };
}

function ucSprintf(fmt, ...args) {
  let i = 0;
  return String(fmt).replace(/%(%|J|s|0?\d*d)/g, (m, spec) => {
    if (spec === "%") return "%";
    const v = args[i++];
    if (spec === "J") return JSON.stringify(v).replace(/\//g, "\\/");
    if (spec === "s") return String(v);
    const n = Math.trunc(Number(v));
    const width = spec.length > 1 ? parseInt(spec.slice(0, -1), 10) : 0;
    const s = String(n);
    return width && spec.startsWith("0") ? s.padStart(width, "0") : s;
  });
}

const builtins = {
  type: v => v === null || v === undefined ? null : Array.isArray(v) ? "array"
    : typeof v === "number" ? (Number.isInteger(v) ? "int" : "double")
    : typeof v === "boolean" ? "bool" : typeof v === "function" ? "function" : typeof v,
  length: v => v == null ? null : typeof v === "string" ? Buffer.byteLength(v, "utf8") : typeof v === "object" && !Array.isArray(v) ? Object.keys(v).length : v.length,
  index: (a, v) => a.indexOf(v),
  ord: (s, i = 0) => String(s).charCodeAt(i),
  max: Math.max,
  time: () => Math.floor(Date.now() / 1000),
  stat: () => null,
  mkdir: () => false,
  rmdir: () => false,
  popen: () => null,
  push: (a, v) => (a.push(v), v),
  slice: (a, from, to) => a.slice(from, to),
  substr: (s, from, n) => n === undefined ? String(s).slice(from) : String(s).substr(from, n),
  sort: (a, fn) => a.sort(fn),
  keys: o => Object.keys(o),
  int: v => Math.trunc(Number(v)),
  hex: s => parseInt(String(s), 16),
  b64enc: s => Buffer.from(String(s), "utf8").toString("base64"),
  hexenc: s => Buffer.from(String(s), "latin1").toString("hex"),
  hexdec: s => Buffer.from(String(s), "hex").toString("latin1"),
  sha256: s => crypto.createHash("sha256").update(String(s), "utf8").digest("hex"),
  split: (s, sep) => String(s).split(sep),
  trim: s => String(s).trim(),
  join: (sep, a) => a.join(sep),
  filter: (a, fn) => a.filter(fn),
  map: (a, fn) => a.map(fn),
  match: (s, re) => String(s).match(re),
  json: s => JSON.parse(s),
  sprintf: ucSprintf,
  open: (path, mode = "r") => {
    if (path === "/dev/urandom" && String(mode).startsWith("r")) {
      return {
        read: n => crypto.randomBytes(Math.max(0, Number(n) || 0)).toString("latin1"),
        write: () => 0,
        close: () => true,
        lock: () => true,
      };
    }
    try {
      const fd = fs.openSync(path, mode);
      return {
        read: n => {
          const cap = Math.max(0, Number(n) || 0);
          const buf = Buffer.alloc(cap);
          const got = fs.readSync(fd, buf, 0, cap, null);
          return buf.subarray(0, got).toString("utf8");
        },
        write: s => fs.writeSync(fd, String(s)),
        close: () => fs.closeSync(fd),
        lock: () => true,
      };
    } catch {
      return null;
    }
  },
  readfile: (path, limit) => {
    try { const text = fs.readFileSync(path, "utf8"); return limit ? text.slice(0, limit) : text; } catch { return null; }
  },
  writefile: (path, body) => { try { fs.writeFileSync(path, body); return body.length; } catch { return null; } },
  rename: (a, b) => { try { fs.renameSync(a, b); return true; } catch { return null; } },
  unlink: path => { try { fs.unlinkSync(path); return true; } catch { return null; } },
  lsdir: path => { try { return fs.readdirSync(path); } catch { return null; } },
  chmod: () => true,
  localtime: t => clock(new Date(t * 1000), false),
  gmtime: t => clock(new Date(t * 1000), true),
  timelocal: v => Math.trunc(new Date(v.year, v.mon - 1, v.mday, v.hour, v.min, v.sec).getTime() / 1000),
  __each: v => v == null ? [] : Array.isArray(v) ? v : Object.keys(v),
  __in: (needle, hay) => Array.isArray(hay) ? hay.includes(needle) : (hay != null && typeof hay === "object" && needle in hay),
};

// `for (let x in y)` iterates values in ucode; rewrite it with balanced parentheses.
function loops(source) {
  const head = /for \(let (\w+) in /g;
  let out = "", last = 0, found;
  while ((found = head.exec(source))) {
    let depth = 1, at = head.lastIndex;
    for (; depth; at++) depth += source[at] === "(" ? 1 : source[at] === ")" ? -1 : 0;
    out += source.slice(last, found.index) + `for (let ${found[1]} of __each(${source.slice(head.lastIndex, at - 1)}))`;
    last = at;
    head.lastIndex = at;
  }
  return out + source.slice(last);
}

// Rewrite ucode `expr in container` (array membership or object key) and POSIX `[[:space:]]`.
function rewriteUcode(source) {
  let out = loops(source).replace(/\[\[:space:\]\]/g, "\\s").replace(/\[\[:cntrl:\]\]/g, "[\\x00-\\x1f\\x7f]");
  out = out.replace(/,\s*0([0-7]{3})\b/g, ", 0o$1");
  out = out.replace(/([A-Za-z0-9_.'"]+(?:\([^)]*\))?)\s+in\s+(\[(?:'[^']*'|"[^"]*"|[^\]])+\]|[A-Za-z0-9_.]+)/g, "__in($1, $2)");
  return out;
}

// Native ucode strings are byte strings. A JavaScript string cannot hold a split character, so byte
// semantics are applied only to the Transmission modules, which cut on character boundaries.
const byteStrings = {
  ord: (s, i = 0) => {
    const b = Buffer.from(String(s), "utf8");
    const idx = i < 0 ? b.length + i : i;
    return idx >= 0 && idx < b.length ? b[idx] : null;
  },
  substr: (s, from, n) => {
    const b = Buffer.from(String(s), "utf8");
    const start = from < 0 ? Math.max(0, b.length + from) : from;
    if (start >= b.length) return "";
    const end = n === undefined ? b.length : (n < 0 ? Math.max(start, b.length + n) : Math.min(b.length, start + n));
    return b.subarray(start, end).toString("utf8");
  },
};

function load(path, extra = {}) {
  let source = fs.readFileSync(path, "utf8").replace(/^import\s+[\s\S]*?\s+from\s+['"][^'"]+['"];\r?\n?/gm, "");
  // Native ucode rejects xport in a file that is also run as a script, so the production scripts declare none;
  // every top-level function and constant is exposed here (and xport is still accepted in pure libraries).
  const exported = [...new Set([...source.matchAll(/^(?:export )?(?:const|function) (\w+)/gm)].map(m => m[1]))];
  source = rewriteUcode(source.replace(/^export /gm, ""));
  const scope = { ...builtins, ...(/transmission|collect/.test(path) ? byteStrings : {}), ARGV: ["--lib"], getenv: () => null, exit: () => {}, ...extra };
  return new Function(...Object.keys(scope), `"use strict";\n${source}\nreturn {${exported.map(n => `get ${n}() { try { return ${n}; } catch { return undefined; } }`).join(",")}};`)(...Object.values(scope));
}

module.exports = { load };
