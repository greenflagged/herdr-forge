// Shared helpers for the forge-* mods. Herdr mods can only import from their own folder,
// so every mod carries an identical copy: edit shared/lib.js and run `npm run sync`.
// Nothing here imports from Herdr (callers pass in what's needed), so the tests run
// under plain Node. The one import is Herdr's Node-compatible builtin (gpui-shell 0.7.1).

import { deflateSync } from "zlib";

// ---- forges ----

export const TERMS = {
  gitlab: {
    name: "GitLab", cli: "glab", request: "MR", requests: "Merge requests", reqPrefix: "!",
    ci: "Pipelines", ciRun: "pipeline", group: "stage", host: "gitlab.com",
  },
  github: {
    name: "GitHub", cli: "gh", request: "PR", requests: "Pull requests", reqPrefix: "#",
    ci: "Workflow runs", ciRun: "run", group: "workflow", host: "github.com",
  },
};

// A CI status as a one-glyph badge: glyph (null: spinner), theme color, still going.
// Statuses are GitLab's words on every forge (docs/contract.md).
export const CI = {
  created: [null, "working", true],
  waiting_for_resource: [null, "working", true],
  preparing: [null, "working", true],
  pending: [null, "working", true],
  running: [null, "working", true],
  scheduled: [null, "working", true],
  manual: ["▸", "muted", false],
  success: ["✓", "ansi2", false],
  failed: ["✗", "ansi1", false],
  canceled: ["–", "dim", false],
  skipped: ["–", "dim", false],
};

// The forge a host runs, or null for forges we don't support. props.forges can name
// self-hosted ones: { "git.example.com": "gitlab" }.
export function providerForHost(host, forges = {}) {
  if (!host) return null;
  if (forges[host]) return forges[host];
  // github.com, and GitHub Enterprise hosts that say so (github.acme.com, acme-github.io)
  if (/(^|[.-])github([.-]|$)/.test(host)) return "github";
  if (/(^|\.)(bitbucket\.org|codeberg\.org|sr\.ht)$/.test(host)) return null;
  return "gitlab";
}

// { provider, host, repo, on, terms } from a mod's props. provider defaults from host,
// host from provider; with neither it's GitLab on gitlab.com. provider is null for a
// host we don't support (Bitbucket, Codeberg): mods say so instead of calling it.
export function projectOf(p = {}) {
  const provider = p.provider ?? (p.host ? providerForHost(p.host, p.forges) : "gitlab");
  const terms = TERMS[provider] ?? TERMS.gitlab;
  return { provider: TERMS[provider] ? provider : null, host: p.host ?? terms.host, repo: p.repo ?? "", on: p.on ?? null, terms };
}

// git@host:group/proj.git, https://host/group/proj.git, ssh://git@host:22/group/proj
export function parseRemote(url) {
  const m = /^[\w.-]+@([^:/]+):(.+?)(?:\.git)?\/?$/.exec(url ?? "")
    ?? /^\w+:\/\/(?:[^@/]+@)?([^/:]+)(?::\d+)?\/(.+?)(?:\.git)?\/?$/.exec(url ?? "");
  return m ? { host: m[1], path: m[2] } : null;
}

// What `git` says about a folder, one `name\tvalue` line each: top (the checkout's top
// folder), url (origin's URL) and linked (1 in a linked worktree, 0 in the main checkout:
// a linked worktree's git dir differs from the repo's common dir). Nothing outside a repo.
// A panel without props.repo runs it for the focused terminal's folder, every time the
// focus moves to another one (forge-requests).
export const RESOLVE = `top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
printf 'top\\t%s\\n' "$top"
printf 'url\\t%s\\n' "$(git remote get-url origin 2>/dev/null)"
gd=$(cd "$(git rev-parse --git-dir)" && pwd -P)
cd=$(cd "$(git rev-parse --git-common-dir)" && pwd -P)
if [ "$gd" = "$cd" ]; then printf 'linked\\t0\\n'; else printf 'linked\\t1\\n'; fi`;

// The same, for Windows (runScript): Resolve-Path compares the two git dirs.
export const RESOLVE_PS = `$top = git rev-parse --show-toplevel 2>$null
if (-not $top) { exit 0 }
"top\t$top"
"url\t$(git remote get-url origin 2>$null)"
$gd = (Resolve-Path -LiteralPath (git rev-parse --git-dir)).ProviderPath
$cd = (Resolve-Path -LiteralPath (git rev-parse --git-common-dir)).ProviderPath
if ($gd -eq $cd) { "linked\t0" } else { "linked\t1" }`;

// RESOLVE's output as fields ({} for no output).
export const parseFields = (stdout) => Object.fromEntries(String(stdout ?? "").split("\n").filter(Boolean).map((l) => l.split("\t")));

// ---- following the focused terminal (forge-requests, forge-window) ----

// A folder on a machine, as a key (agents.js keys its places the same way).
export const placeKey = (machine, cwd) => JSON.stringify([machine, cwd]);
// The key of a focused place ({ on, cwd } | null): "" for none.
export const focusKey = (where) => (where ? placeKey(where.on ?? null, where.cwd) : "");
// The same project on the same machine (the checkout's folder doesn't count).
export const sameRepo = (a, b) => Boolean(a && b && a.provider === b.provider && a.host === b.host
  && a.repo === b.repo && (a.on ?? null) === (b.on ?? null));

// How long a remembered project is reused when the focus moves to its place (ms). The age
// is checked only on a move: while the focus stays on one place nothing is looked up again,
// however old the memo, until the focus moves or focusForget runs.
export const FOCUS_MEMO = 5 * 60 * 1000;
// Tracks which place the view last saw focused. first: the key to start from.
// The Forge bar passes the current place's key, so its first tick is not a move.
// A view that passes nothing acts on its first tick, even when nothing is focused.
export function focusTracker(first = null) { return { key: first, token: 0, seen: new Map() }; }

// One tick. where: the focused place or null. Answers what the view does now:
//   { do: "none" }                  the focus hasn't moved
//   { do: "nowhere" }               focus moved to no terminal; with claimOnNone, any lookup still running is dropped
//   { do: "land", found }           a place whose project is remembered: no lookup
//   { do: "resolve", token, key }   look it up, then give the answer to focusResolved
export function focusStep(tr, where, { claimOnNone = false, now = Date.now() } = {}) {
  const key = focusKey(where);
  if (key === tr.key) return { do: "none" };
  tr.key = key;
  if (!where) { if (claimOnNone) tr.token++; return { do: "nowhere" }; }
  const token = ++tr.token;
  const e = tr.seen.get(key);
  if (e && now - e.at < FOCUS_MEMO) return { do: "land", found: e.found };
  return { do: "resolve", token, key };
}

// The end of a lookup. found: the project, or null for none; failed: the lookup threw.
// Answers null (drop it) when the focus moved on or the lookup failed; after a failure the next tick looks again.
// Otherwise answers { found }.
// Only a project is remembered, under the place and under its checkout's top folder.
// "No project" is never remembered, so a folder that becomes a repo is seen on the next move to it.
export function focusResolved(tr, token, key, found, { failed = false, now = Date.now() } = {}) {
  if (token !== tr.token) return null;
  if (failed) { tr.key = null; return null; }
  if (found) {
    if (tr.seen.size >= 64) tr.seen.clear();
    tr.seen.set(key, { found, at: now });
    if (found.folder) tr.seen.set(placeKey(found.on ?? null, found.folder), { found, at: now });
  }
  return { found: found ?? null };
}

// Runs a lookup claimed by focusStep ({ do: "resolve" }) and ends it: lookup() resolves to
// the project or null, and a throw counts as failed. Answers what focusResolved answers.
export async function focusLook(tr, step, lookup, { now } = {}) {
  let found = null, failed = false;
  try { found = await lookup(); } catch { failed = true; }
  return focusResolved(tr, step.token, step.key, found, { failed, now });
}

// Forgets every remembered place, so the next tick looks up the focused place again.
// A lookup still running is dropped too (the token moves on). Otherwise its late answer,
// requested before the forget, would be remembered again.
export function focusForget(tr) { tr.seen.clear(); tr.key = null; tr.token++; }

// ---- running forge.py ----

// macOS, Linux and Windows: the script goes over as one argument, packed (packScript).
// `python` last: on a machine with python2 there (and no python3 on exec's PATH) it
// answers "Unknown option: -I" with exit 2 — not one of the skip codes — and would be
// cached as that machine's python. The absolute paths come before it; `python` is only
// for a Windows where a python.org install names it that and nothing else.
const PYTHONS = ["python3", "/usr/bin/python3", "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "python"];
// The same folder forge.py uses: $HERDR_FORGE_HOME, else $XDG_DATA_HOME/herdr-forge.
const DIR = `d=os.environ.get("HERDR_FORGE_HOME") or os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),"herdr-forge")`;

// Runs the installed copy of this exact version, or says it isn't there. Touching it
// marks it used, so cleanup only removes versions nothing runs.
const boot = (ver) => `import os,sys
${DIR}
p=os.path.join(d,"forge-${ver}.py")
if not os.path.exists(p):
    print('{"install": true, "win": %s}' % ("true" if os.name == "nt" else "false")); sys.exit(0)
try: os.utime(p)
except OSError: pass
sys.argv=[p]+sys.argv[1:]
exec(compile(open(p,"rb").read(),p,"exec"),{"__name__":"__main__","__file__":p})`;

// Writes forge-<version>.py (what boot runs), and forge.py (the stable path agents and
// skills call) unless a newer release is already there; removes versions unused for two
// weeks. Every mod may install at once on first start: each writes its own temp file.
// The folder also holds the caches (issue text): private to its owner, like forge.py makes it.
// The script arrives packed (packScript) and is written as the bytes it was, whatever the locale.
const INSTALL = `import os,sys,glob,time,re,zlib,base64
os.umask(0o077)
${DIR}
os.makedirs(d,mode=0o700,exist_ok=True)
try: os.chmod(d,0o700)
except OSError: pass
v,t=sys.argv[1],zlib.decompress(base64.b64decode(sys.argv[2]))
rel=lambda s:tuple(int(x) for x in re.findall(r"\\d+",s.split("+")[0]))
def put(n):
    f=os.path.join(d,n); tmp="%s.%d"%(f,os.getpid())
    with open(tmp,"wb") as o: o.write(t)
    try:
        os.replace(tmp,f)
    except PermissionError:
        # Windows: another mod installing this same version has the file open.
        try: os.remove(tmp)
        except OSError: pass
        if not os.path.exists(f): raise
put("forge-%s.py"%v)
try:
    with open(os.path.join(d,"forge.py"),"rb") as o: old=re.search(rb'^VERSION = "([^"]+)"',o.read(),re.M).group(1).decode()
except Exception: old="0"
if rel(v)>=rel(old): put("forge.py")
for f in glob.glob(os.path.join(d,"forge-*.py")):
    try:
        if not f.endswith("forge-%s.py"%v) and time.time()-os.path.getmtime(f)>14*86400: os.remove(f)
    except OSError: pass
print('{"ok": true}')`;

// INSTALL reading the pack from a file instead ($2: its path): Windows caps the command
// line well below a pack of forge.py, so a long pack is written to a file first (CHUNK).
const INSTALL_FILE = INSTALL.replace("base64.b64decode(sys.argv[2])", "base64.b64decode(open(sys.argv[2],'rb').read())");

// Appends one piece of the pack to that file, as bytes ($1: path, $2: mode, $3: text).
const CHUNK = `import sys
open(sys.argv[1],sys.argv[2]).write(sys.argv[3].encode("ascii"))`;
// One python argument's worth: Windows' cmd line caps at 8,191 characters, and the
// python call and its script take some of it.
const CHUNK_SIZE = 3000;

// What goes over to INSTALL: base64(zlib(text)). Linux caps one argument at 131,072 bytes;
// packed, forge.py is a third of that (test/lib.test.js guards it).
// Base64 of bytes, by hand: Herdr's Buffer builtin gives "" for the bytes zlib returns
// (Herdr's engine, not Node's), and this is the one encoding the pack needs.
const B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
export function base64(bytes) {
  let out = "";
  for (let i = 0; i < bytes.length; i += 3) {
    const a = bytes[i], b = i + 1 < bytes.length ? bytes[i + 1] : 0, c = i + 2 < bytes.length ? bytes[i + 2] : 0;
    out += B64[a >> 2] + B64[((a & 3) << 4) | (b >> 4)]
      + (i + 1 < bytes.length ? B64[((b & 15) << 2) | (c >> 6)] : "=")
      + (i + 2 < bytes.length ? B64[c & 63] : "=");
  }
  return out;
}

export function packScript(text) {
  return base64(deflateSync(text));
}

export function versionOf(text) {
  return /^VERSION = "([^"]+)"/m.exec(text ?? "")?.[1] ?? "dev";
}

// Where one install's pack is written on the machine it runs on, and that install only:
// a file made by Python there (mkstemp) inside forge.py's own folder, which is private to
// its owner (0700), so no other user can swap the pack before INSTALL_FILE runs it.
// `appHome` is this window's machine's, but forge.py runs on `on`, which may not have that
// folder, and two installs at once must not write the same file. The file is kept (not
// unlinked and reopened by name); packFile removes it. The answer is its path, as JSON.
const TMP = `import os,tempfile
os.umask(0o077)
${DIR}
os.makedirs(d,mode=0o700,exist_ok=True)
try: os.chmod(d,0o700)
except OSError: pass
fd,p=tempfile.mkstemp(prefix="pack-",suffix=".packed",dir=d)
os.close(fd)
print('{"path": '+json.dumps(p)+'}')`;

function parseOut(r, what) {
  try { return JSON.parse(r.stdout); }
  catch { throw new Error((r.stderr || r.stdout).trim().split("\n").pop() || `${what} exited ${r.code}`); }
}

// A function that runs forge.py commands on a machine and returns their JSON:
//   const forge = forgeClient({ exec, readTextFile }, `${appHome()}/mods/forge-ci/forge.py`);
//   await forge(["pipelines", provider, host, repo, 60, 0], { on });
// The script goes over once per machine and version; after that only a short boot does.
// An answer with `error` is returned, not thrown: callers keep stale data and show why.
export function forgeClient(h, scriptPath) {
  let text = null, ver = null, packed = null; // packed only when an install needs it
  const bins = new Map(); // machine -> the python that started there
  async function py(args, on) {
    const known = bins.get(on);
    let last;
    for (const bin of known ? [known] : PYTHONS) {
      let r;
      try { r = await h.exec(bin, args, { on }); }
      catch (e) { last = e; continue; }
      // Windows answers 9009 (and a shell 127) for a command it doesn't have, without
      // failing the spawn: that's a launcher to skip, not an answer.
      if ((r.code === 9009 || r.code === 127) && !String(r.stdout ?? "").trim()) {
        last = new Error(`${bin} isn't installed`);
        continue;
      }
      bins.set(on, bin);
      return r;
    }
    throw last ?? new Error("python3 not found");
  }
  // The pack, written to a file on `on` in CHUNK_SIZE pieces (Windows caps the whole
  // command line well below the pack of forge.py). A piece failing fails the install:
  // a silent gap would surface only as a zlib error, long after the cause.
  async function packFile(on) {
    const where = parseOut(await py(["-I", "-c", `import json\n${TMP}`], on), "python3");
    if (!where?.path) throw new Error("couldn't name a temp file for the pack");
    const file = where.path;
    try {
      for (let i = 0; i < packed.length; i += CHUNK_SIZE) {
        const r = await py(["-I", "-c", CHUNK, file, i ? "ab" : "wb", packed.slice(i, i + CHUNK_SIZE)], on);
        if (r.code !== 0) throw new Error((r.stderr || `python3 exited ${r.code}`).trim());
      }
      return parseOut(await py(["-I", "-c", INSTALL_FILE, ver, file], on), "python3");
    } finally {
      try { await py(["-I", "-c", `import os,sys
os.remove(sys.argv[1])`, file], on); } catch {}
    }
  }
  return async function forge(args, { on = null } = {}) {
    if (text == null) {
      text = await h.readTextFile(scriptPath);
      if (!text) throw new Error(`missing ${scriptPath}`);
      ver = versionOf(text);
    }
    for (let i = 0; i < 2; i++) {
      const out = parseOut(await py(["-I", "-c", boot(ver), ...args.map(String)], on), "python3");
      if (!out?.install) return out;
      packed ??= packScript(text);
      // Windows caps the whole command line (both args and program) well below the pack of
      // forge.py, so there it goes to a file on the machine that runs it, in pieces. boot says
      // which OS that machine is; elsewhere one argument holds it (Linux: 131,072 bytes).
      const done = out.win && packed.length > 6000
        ? await packFile(on)
        : parseOut(await py(["-I", "-c", INSTALL, ver, packed], on), "python3");
      if (!done?.ok) throw new Error(done?.error ?? "couldn't install forge.py");
    }
    throw new Error("couldn't install forge.py");
  };
}

// ---- small formatting ----

export function ago(t, now = Date.now()) {
  if (t == null) return "";
  const s = Math.max(0, (now - t) / 1000);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400) return `${Math.round(s / 3600)}h`;
  if (s < 86400 * 60) return `${Math.round(s / 86400)}d`;
  return `${Math.round(s / (86400 * 30))}mo`;
}

// Seconds as 42s / 3m07s / 1h05m.
export function clock(sec) {
  if (sec == null) return "";
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m${String(sec % 60).padStart(2, "0")}s`;
  return `${Math.floor(sec / 3600)}h${String(Math.floor(sec / 60) % 60).padStart(2, "0")}m`;
}

// This runtime's toLocaleString ignores fraction digits: round by hand.
export function num(x, d = 0) {
  const [whole, frac] = (+x.toFixed(d)).toString().split(".");
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (frac ? `.${frac}` : "");
}

// Milliseconds as 40m / 5.2h / 3.1d.
export function span(msec) {
  if (msec == null) return "–";
  const h = msec / 3600000;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))}m` : h < 48 ? `${num(h, h < 10 ? 1 : 0)}h` : `${num(h / 24, 1)}d`;
}

// ---- times in the viewer's zone ----
//
// Ages ("2h") need no zone; anything absolute is local and says its zone. Herdr's engine
// has no Intl (it's undefined, and toLocaleString ignores its options), but local Date
// getters and getTimezoneOffset follow the OS zone, DST included. So the zone is
// written from its offset: "UTC−7" (a real minus), "UTC+5:30", "UTC".

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const DAY_MS = 86400000;

function offsetLabel(min) { // min: getTimezoneOffset(), so UTC−7 is +420
  if (!min) return "UTC";
  const a = Math.abs(min), m = a % 60;
  return `UTC${min > 0 ? "−" : "+"}${Math.floor(a / 60)}${m ? `:${String(m).padStart(2, "0")}` : ""}`;
}

// The viewer's zone at that moment (DST: January and July can differ).
export function zoneLabel(ms = Date.now()) {
  return offsetLabel(new Date(ms).getTimezoneOffset());
}

// "Oct 31, 1:40 PM UTC−7"; another year than now's adds it: "Oct 31 2025, 1:40 PM UTC−7".
export function localTime(ms, now = Date.now()) {
  if (ms == null || !Number.isFinite(ms)) return "";
  const d = new Date(ms), h = d.getHours();
  const year = d.getFullYear() !== new Date(now).getFullYear() ? ` ${d.getFullYear()}` : "";
  return `${MONTHS[d.getMonth()]} ${d.getDate()}${year}, ${h % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")} `
    + `${h < 12 ? "AM" : "PM"} ${offsetLabel(d.getTimezoneOffset())}`;
}

// localTime, remembered: for tooltips built in render. Forgotten every hour (a new year,
// a laptop that moved zones) and when it gets big.
const seen = new Map();
let seenUntil = 0;
export function stamp(ms) {
  if (ms == null) return "";
  const now = Date.now();
  if (now >= seenUntil || seen.size > 2000) { seen.clear(); seenUntil = now + 3600000; }
  let s = seen.get(ms);
  if (s === undefined) seen.set(ms, (s = localTime(ms, now)));
  return s;
}

// A tooltip's age with the time itself: "2h ago (Oct 31, 1:40 PM UTC−7)".
export function agoAt(ms, now = Date.now()) {
  if (ms == null) return "";
  const a = ago(ms, now);
  return `${a === "now" ? "just now" : `${a} ago`} (${stamp(ms)})`;
}

// Due dates are calendar days ("YYYY-MM-DD"), not instants: never parse them as UTC
// (`new Date("2026-11-01")` is Oct 31 in the Americas). -> [y, m (1-12), d] | null
function ymd(date) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date ?? "");
  return m ? [+m[1], +m[2], +m[3]] : null;
}

// "YYYY-MM-DD" -> that day's local midnight, epoch ms (for sorting). null if not a date.
export function localDay(date) {
  const d = ymd(date);
  return d ? new Date(d[0], d[1] - 1, d[2]).getTime() : null;
}

// Whole calendar days from today (the viewer's) to that date: 0 today, -2 two days ago.
// Counted on dates, so a DST change between them doesn't matter.
export function daysUntil(date, now = Date.now()) {
  const d = ymd(date);
  if (!d) return null;
  const t = new Date(now);
  return Math.round((Date.UTC(d[0], d[1] - 1, d[2]) - Date.UTC(t.getFullYear(), t.getMonth(), t.getDate())) / DAY_MS);
}

// "Sat Nov 1", or "Sat Nov 1 2027" in another year than now's. No zone: it's a date.
export function dateLabel(date, now = Date.now()) {
  const d = ymd(date);
  if (!d) return "";
  const wd = WEEKDAYS[new Date(Date.UTC(d[0], d[1] - 1, d[2])).getUTCDay()];
  return `${wd} ${MONTHS[d[1] - 1]} ${d[2]}${d[0] !== new Date(now).getFullYear() ? ` ${d[0]}` : ""}`;
}

// forge.py's `tz` argument for velocity buckets: the offset now, then the offset at each
// local midnight that bounds the last `days` days (oldest first, through tomorrow's), so
// days across a DST change still run midnight to midnight.
export function tzArg(now = Date.now(), days = 30) {
  const t = new Date(now), y = t.getFullYear(), m = t.getMonth(), d = t.getDate();
  const offs = [t.getTimezoneOffset()];
  for (let i = 0; i <= days; i++) offs.push(new Date(y, m, d - days + 1 + i).getTimezoneOffset());
  return offs.join(",");
}

// An absolute http(s) URL: the only kind of link the mods open.
export const isWebUrl = (url) => /^https?:\/\//.test(String(url ?? ""));

// Opens a link through Herdr (cx.open_url), but only an absolute http(s) URL. Anything else
// (empty, javascript:, file:, a custom scheme) is dropped: links come from the forge, and some
// are set by third parties, such as a commit status's target URL or a pipeline's link.
export function openLink(cx, url) { if (isWebUrl(url)) cx.open_url(url); }

// A PowerShell single-quoted string literal. PowerShell also treats the four curly single
// quotes (U+2018 to U+201B) as delimiters, so each of them and the ASCII ' is doubled,
// as itself. A branch name or URL can carry any of the five.
export function psQuote(s) {
  return "'" + String(s).replace(/['\u2018\u2019\u201A\u201B]/g, "$&$&") + "'";
}

// Opens a URL through the platform's own commands. The mods use Herdr's `cx.open_url(url)`
// instead (it hands the URL to the system opener itself); this stays for callers without a
// context, where PowerShell 7 or powershell.exe is the Windows fallback.
export function openUrl(exec, url) {
  if (!isWebUrl(url)) return;
  // Windows has neither xdg-open nor open: PowerShell opens the default browser there.
  const viaPs = () => withPowerShell((bin) => exec(bin, ["-NoProfile", "-NonInteractive", "-Command",
    PS_START + "Start-Process -FilePath " + psQuote(url)])).catch(() => {});
  // A missing command on Windows resolves (instead of throwing) with 9009, and a shell
  // answers 127: those are misses too, so the next opener gets its turn.
  const miss = (r) => r && (r.code === 9009 || r.code === 127) && !String(r.stdout ?? "").trim();
  const tryOpen = async (bin) => {
    const r = await exec(bin, [url]).catch(() => null);
    if (miss(r)) throw new Error(`${bin} isn't installed`);
    return r;
  };
  tryOpen("xdg-open").catch(() => tryOpen("open").catch(viaPs));
}

// ---- running a shell snippet on a machine ----
//
// The snippets below (RESOLVE, GIT_LOOK, WORKTREE, CLEAN_WORKTREE, a deploy check) are
// written for sh, and each has a PowerShell twin for Windows. `win` says the machine the
// snippet runs on is Windows: the views know for this computer (window().platform). A
// machine's OS isn't in Herdr's model for other machines, so sh is tried there and only a
// machine without it (Windows without Git Bash) falls back to PowerShell.
export async function runScript(h, s, { on = null, cwd, args = [], win = false } = {}) {
  const a = args.map(String);
  if (win) return psRun(h, s.ps, { on, cwd, args: a });
  try {
    const r = await h.exec("sh", ["-c", s.sh, "sh", ...a], { cwd, on });
    // Windows answers 9009 for a command it doesn't have, without failing the spawn.
    if (on != null && r.code === 9009 && !String(r.stdout ?? "").trim()) return psRun(h, s.ps, { on, cwd, args: a });
    return r;
  } catch (e) {
    if (on == null) throw e; // this computer's OS was known: no sh here is a real failure
    // Another machine's OS isn't in Herdr's model: only a missing sh (Windows without
    // Git Bash) falls back; a snippet's own failure is the snippet's.
    if (!/not found|no such file|ENOENT|cannot find/i.test(String(e?.message ?? e))) throw e;
    return psRun(h, s.ps, { on, cwd, args: a });
  }
}

// PowerShell prints CRLF and starts in its own encoding: translate both for the parsers.
// Herdr runs a mod's `exec` with an empty environment on Windows (the system's variables
// only), so the user's PATH and PATHEXT — git's, necessarily — come from the registry.
const PS_BOOT = "try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}; " +
  "try { $env:PATHEXT = [Environment]::GetEnvironmentVariable('PATHEXT', 'Machine') } catch {}; " +
  "if (-not $env:PATHEXT) { $env:PATHEXT = '.COM;.EXE;.BAT;.CMD' }; " +
  "try { $m = [Environment]::GetEnvironmentVariable('Path', 'Machine'); $u = [Environment]::GetEnvironmentVariable('Path', 'User'); " +
  "$env:PATH = (@($m, $u, $env:PATH) | Where-Object { $_ }) -join ';' } catch {}; ";
async function psRun(h, script, { on, cwd, args }) {
  const quoted = args.map(psQuote);
  const cmd = (quoted.length ? "$args = @(" + quoted.join(", ") + "); " : "") + script;
  const r = await withPowerShell((bin) =>
    h.exec(bin, ["-NoProfile", "-NonInteractive", "-Command", PS_START + PS_BOOT + cmd], { cwd, on }));
  const lf = (s) => String(s ?? "").replace(/\r\n/g, "\n");
  return { ...r, stdout: lf(r.stdout), stderr: lf(r.stderr) };
}

// The first statement of every PowerShell command: it prints PS_MARK before anything else
// runs, so a PowerShell that started always says so on stdout, whatever the script does next.
export const PS_MARK = "herdr-forge:powershell-started";
const PS_START = "[Console]::Out.WriteLine('" + PS_MARK + "'); ";

// Runs `run(bin)` (a command that begins with PS_START) in pwsh, else in powershell.exe,
// and removes the mark from stdout.
// pwsh is PowerShell 7; stock Windows ships only powershell.exe (5.1), so fall back to it
// only when pwsh is missing. pwsh is missing when the spawn throws not-found, or when the
// call returns 9009 (Windows' "command not found", 127 from a shell) without the mark.
// Any other result, even a failing one, came from pwsh itself and is returned as is. The
// mark is what keeps a script from running twice: a script that pwsh started has printed
// it, even if the script then exits 9009 or 127 with no output of its own.
async function withPowerShell(run) {
  let r = null;
  try { r = await run("pwsh"); }
  catch (e) {
    if (!/not found|no such file|ENOENT|cannot find/i.test(String(e?.message ?? e))) throw e;
  }
  const started = (x) => String(x?.stdout ?? "").includes(PS_MARK);
  if (!r || ((r.code === 9009 || r.code === 127) && !started(r))) r = await run("powershell.exe");
  return { ...r, stdout: String(r.stdout ?? "").replace(new RegExp(PS_MARK + "\\r?\\n?"), "") };
}

// ---- layout ----

// Whether a copy of this mod (with these props, where given) is on screen. Herdr keeps
// hidden mods running, so polling mods check this before fetching.
// - A layout block: not hidden, not under a hidden node, not an inactive stack child.
// - A mod pane (a tab opened with { mod }): its tab is the shown tab of the shown space.
//   Pass live = { panes: panes(), spaces: spaces() } for this.
// - Neither (an overlay, a layout still loading): shown, so it fails safe.
// It answers for any copy, not this one: Herdr doesn't tell a block its own id, so two
// copies with the same props poll while either is shown. A minimized window counts as
// shown; check window().active to slow down.
export function isShown(tree, mod, match = {}, live = {}) {
  const inTree = shownInTree(tree, mod, match);
  if (inTree != null) return inTree;
  const panes = (live.panes ?? []).filter((p) => p.mod === mod);
  if (!panes.length) return true;
  const showing = new Set();
  for (const s of live.spaces ?? []) if (s.active) for (const t of s.tabs ?? []) if (t.active) showing.add(t.id);
  return panes.some((p) => showing.has(p.tab));
}

// true / false for a block in the layout tree; null when the mod has no block there.
function shownInTree(tree, mod, match) {
  let found = false, shown = false;
  const walk = (n, hidden) => {
    if (!n || typeof n !== "object") return;
    const h = hidden || Boolean(n.hidden);
    const c = n.content;
    if (c?.mod === mod && Object.entries(match).every(([k, v]) => v == null || c.props?.[k] === v)) {
      found = true;
      if (!h) shown = true;
    }
    const kids = Array.isArray(n.children) ? n.children : [];
    const active = n.type === "stack" ? (n.active ?? kids[0]?.id) : null;
    for (const k of kids) walk(k, h || (active != null && k.id !== active));
    for (const f of Array.isArray(n.floating) ? n.floating : []) walk(f, h);
  };
  walk(tree, false);
  return found ? shown : null;
}

// The layout blocks showing this mod (with these props, where given): [{ id, size, hidden }].
// The layout blocks showing this mod (with these props, where given):
// [{ id, size, hidden, parent }], parent being the containing node's type ("row",
// "column", "stack", "floating").
export function findBlocks(tree, mod, match = {}) {
  const out = [];
  const walk = (n, parent) => {
    if (!n || typeof n !== "object") return;
    const c = n.content;
    if (c?.mod === mod && n.id && Object.entries(match).every(([k, v]) => v == null || c.props?.[k] === v)) {
      out.push({ id: n.id, size: n.size ?? null, min: n.min ?? null, hidden: Boolean(n.hidden), parent });
    }
    for (const k of Array.isArray(n.children) ? n.children : []) walk(k, n.type ?? null);
    for (const f of Array.isArray(n.floating) ? n.floating : []) walk(f, "floating");
  };
  walk(tree, null);
  return out;
}

// Panel chrome (ui.js) collapses a block in place by sizing it to its header. A block
// that size is collapsed; expanding gives back the size it had (or a share of the column).
export const HEADER_PX = 34;
export const isCollapsed = (block) => block?.size?.px === HEADER_PX;
// How a block's ▾ collapses it: "resize" to its header (a bar in a column, a strip in a
// row), "hide" when its `min` won't let it shrink that far but a forge-toggle bar can bring
// it back, or null (no ▾) when neither works.
export function collapseMode(block, tree) {
  if (!block || (block.parent !== "column" && block.parent !== "row")) return null;
  if (!(block.min > HEADER_PX)) return "resize";
  let toggled = false;
  const walk = (n) => {
    if (!n || typeof n !== "object" || toggled) return;
    if (n.content?.mod === "forge-toggle" && n.content.props?.target === block.id) toggled = true;
    for (const k of [...(Array.isArray(n.children) ? n.children : []), ...(Array.isArray(n.floating) ? n.floating : [])]) walk(k);
  };
  walk(tree);
  return toggled ? "hide" : null;
}

export function expandedSize(saved) {
  if (saved && typeof saved === "object" && (saved.px > HEADER_PX || saved.weight > 0)) return saved;
  return { weight: 1 };
}

// ---- actions: buttons people add to issues and requests ----
//
// An action is { id, label, tooltip?, when?, confirm?, primary?, ...one of }:
//   agent:   { agent?: "claude", task, tab?, folder? }   start an agent in a new tab
//   exec:    { exec: [program, ...args], local?, cwd? }   run a program (on `on`, or here if local)
//   command: { command, args? }                           any Herdr command, including <mod>.<command>
//   overlay: { overlay: { mod, kind?, width?, height?, props? } }   open your own mod with the item
// Strings in task, tab, folder, exec, cwd, args and overlay.props fill {placeholders}
// from the item (docs/actions.md lists them). exec never goes through a shell: put
// placeholders in their own arguments, not inside an `sh -c` script. A placeholder that
// is a whole argument may not fill in something starting with "-" (it would read as an
// option): runAction refuses it.

// The fields an action sees for a request or an issue (see docs/actions.md).
export function requestItem(r, project) {
  return {
    kind: "request", iid: r.iid, ref: `${project.terms.reqPrefix}${r.iid}`, title: r.title, url: r.url,
    repo: project.repo, host: project.host, provider: project.provider, author: r.author ?? null,
    labels: r.labels ?? [], created_ms: r.created_ms ?? null, source: r.source ?? null, target: r.target ?? null,
    sha: r.sha ?? null, draft: Boolean(r.draft), conflicts: Boolean(r.conflicts), ci_status: r.ci?.status ?? null,
    fork: Boolean(r.fork),
  };
}

export function issueItem(i, project, sep = "::") {
  const scoped = {};
  for (const l of i.labels ?? []) {
    const k = l.lastIndexOf(sep);
    if (k > 0) scoped[l.slice(0, k)] = l.slice(k + sep.length);
  }
  return {
    kind: "issue", iid: i.iid, ref: `#${i.iid}`, title: i.title, url: i.url,
    repo: project.repo, host: project.host, provider: project.provider, author: i.author ?? null,
    labels: i.labels ?? [], created_ms: i.created_ms ?? null, state: i.state, assignees: i.assignees ?? [],
    milestone: i.milestone?.title ?? null, scoped,
  };
}

// The folder with a request's branch checked out, on `on`: its worktree if it has one,
// else a new one next to Herdr's (~/.herdr/worktrees/<checkout>/<branch>). Runs in the
// checkout (the main one or any linked worktree) with the branch as $1; prints the folder.
// <checkout> is the main checkout's folder name: the first entry of `git worktree list`,
// as CLEAN_WORKTREE finds it, so a run from a linked worktree or a subfolder still uses it.
// A bare repo's entry is the repo itself: shop.git and shop/.bare (or shop/.git) give shop.
export const WORKTREE = `b="$1"
wt=$(git worktree list --porcelain | awk -v ref="refs/heads/$b" '/^worktree /{w=substr($0,10)} $0=="branch "ref{print w; exit}')
if [ -z "$wt" ]; then
  git fetch -q origin "$b" || exit 1
  main=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
  main=\${main%/}; main=\${main%/.bare}; main=\${main%.git}; main=\${main%/}
  [ -n "$main" ] || exit 1
  wt="$HOME/.herdr/worktrees/$(basename "$main")/$(printf %s "$b" | tr / -)"
  git worktree add -q "$wt" "$b" >&2 || exit 1
fi
printf %s "$wt"`;

// The same, for Windows (runScript).
export const WORKTREE_PS = `$b = $args[0]
$lines = @(git worktree list --porcelain 2>$null)
$cur = $null; $wt = $null
foreach ($l in $lines) {
  if ($l -like 'worktree *') { $cur = $l.Substring(9) }
  elseif ($l -eq ('branch refs/heads/' + $b)) { $wt = $cur; break }
}
if (-not $wt) {
  git fetch -q origin $b
  if ($LASTEXITCODE -ne 0) { exit 1 }
  $main = ($lines | Where-Object { $_ -like 'worktree *' } | Select-Object -First 1)
  if (-not $main) { exit 1 }
  $main = $main.Substring(9).TrimEnd('/')
  $main = $main -replace '(\\.bare|\\.git)$',''
  $main = $main.TrimEnd('/')
  $wt = Join-Path $env:USERPROFILE ('.herdr\\worktrees\\' + (Split-Path -Leaf $main) + '\\' + ($b -replace '/','-'))
  $out = git worktree add -q $wt $b 2>&1
  if ($LASTEXITCODE -ne 0) { $out; exit 1 }
}
Write-Output $wt`;

export function fill(v, ctx) {
  if (typeof v === "string") {
    return v.replace(/\{([\w.]+)\}/g, (m, path) => {
      const x = path.split(".").reduce((o, k) => (o == null ? o : o[k]), ctx);
      return x == null ? m : Array.isArray(x) ? x.join(",") : String(x);
    });
  }
  if (Array.isArray(v)) return v.map((x) => fill(x, ctx));
  if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, fill(x, ctx)]));
  return v;
}

const asList = (v) => (Array.isArray(v) ? v : [v]);

// when: { labels: all of, without: none of, minAgeHours, <field>: value | [values] }.
export function matches(when, ctx, now = Date.now()) {
  if (!when) return true;
  for (const [k, v] of Object.entries(when)) {
    if (k === "labels") { if (!asList(v).every((l) => ctx.labels?.includes(l))) return false; }
    else if (k === "without") { if (asList(v).some((l) => ctx.labels?.includes(l))) return false; }
    else if (k === "minAgeHours") { if (!(ctx.created_ms != null && now - ctx.created_ms >= v * 3600000)) return false; }
    else if (Array.isArray(v)) { if (!v.includes(ctx[k])) return false; }
    else if (ctx[k] !== v) return false;
  }
  return true;
}

// Registered actions older than this are dropped: a mod that registers refreshes its
// entry (re-registers) at least every half hour, so an uninstalled or crashed one's
// buttons go away by themselves.
export const REGISTRATION_TTL = 3600000;

// The actions a mod shows: props.actions (null: the mod's defaults; "defaults" inside
// it: the defaults there), then ones other mods registered in shared state
// ({ owner: { at, actions } }). The first action with an id wins.
export function actionList(fromProps, defaults = [], registered = null, now = Date.now()) {
  const base = fromProps == null ? defaults : asList(fromProps).flatMap((a) => (a === "defaults" ? defaults : [a]));
  const extra = registered && typeof registered === "object"
    ? Object.values(registered).filter((r) => r && now - (r.at ?? 0) < REGISTRATION_TTL).flatMap((r) => asList(r.actions ?? []))
    : [];
  const seen = new Set(), out = [];
  for (const a of [...base, ...extra]) {
    if (!a || typeof a !== "object" || !a.id || !a.label || seen.has(a.id)) continue;
    seen.add(a.id);
    out.push(a);
  }
  return out;
}

export function describe(a) {
  if (a.tooltip) return a.tooltip;
  if (isAgentAction(a)) return `Starts ${a.agent ?? "claude"} in a new tab`;
  if (a.exec) return `Run ${asList(a.exec)[0]}`;
  if (a.command) return `Run ${a.command}`;
  if (a.overlay) return `Open ${a.overlay.mod}`;
  return a.label;
}

// Agent actions (they start a tab with an agent) vs the rest, as runAction tells them apart.
export const isAgentAction = (a) => a.task != null || Boolean(a.agent);

// A button's text: ✦ marks every action that starts an agent, the defaults and yours alike,
// so it's clear which buttons hand work to AI and which act at once.
export const AGENT_MARK = "✦";
export function actionLabel(a) {
  return isAgentAction(a) ? `${AGENT_MARK} ${a.label}` : a.label;
}

// Where agents start for a project: props.folder, else a space on `on` whose folder is
// named after the repo, exactly: "shop" or "acme-shop" for acme/shop (not "other-shop",
// which is some other project), else null.
export function checkoutOf(folder, spaces, on, repo) {
  if (folder) return folder;
  const parts = (repo ?? "").split("/");
  const name = parts[parts.length - 1];
  if (!name) return null;
  const names = new Set([name]);
  if (parts.length > 1) names.add(`${parts[parts.length - 2]}-${name}`);
  return spaces.find((s) => (s.machine ?? null) === (on ?? null) && typeof s.folder === "string"
    && names.has(s.folder.replace(/\/+$/, "").split("/").pop()))?.folder ?? null;
}

// Fills a list of arguments, refusing a whole-argument placeholder that turns into an option.
function fillArgs(list, ctx) {
  return asList(list).map((t) => {
    const v = fill(t, ctx);
    if (typeof t === "string" && /^\{[\w.]+\}$/.test(t) && typeof v === "string" && v.startsWith("-")) {
      throw new Error(`Refusing ${t} = "${v}": it would read as an option.`);
    }
    return v;
  });
}

// Runs one action for one item. env: { on, folder } from the mod's props (folder: the
// checkout agents start in). h: Herdr's { exec, run, spaces, knownAgents, openOverlay }.
// Resolves with { text?, tab? }.
export async function runAction(a, ctx, env, h) {
  const on = env.on ?? null;
  if (a.task != null || a.agent) {
    let folder = fill(a.folder, ctx) ?? env.folder;
    if (!folder) throw new Error("No checkout set (props.folder).");
    if (a.worktree) {
      // The worktree is found and fetched by branch name in our repo: a fork's branch of
      // the same name would be someone else's code, or not there at all.
      if (ctx.fork) throw new Error("This request comes from a fork: check out fork MRs by hand.");
      if (!ctx.source || ctx.source.startsWith("-")) throw new Error("No branch to check out.");
      const r = await runScript(h, { sh: WORKTREE, ps: WORKTREE_PS }, { cwd: folder, on, args: [ctx.source], win: on == null && Boolean(h.win?.()) });
      if (r.code !== 0 || !r.stdout.trim()) throw new Error(r.stderr.trim() || `Couldn't check out ${ctx.source}`);
      folder = r.stdout.trim();
    }
    const key = a.agent ?? "claude";
    const agent = (await h.knownAgents({ on })).find((x) => x.key === key && x.installed);
    if (!agent) throw new Error(`${key} isn't installed on ${on ?? "this computer"}.`);
    const tab = fill(a.tab ?? `${a.id} ${ctx.ref ?? ""}`.trim(), ctx);
    const task = fill(a.task ?? "", ctx);
    const space = h.spaces().find((s) => s.machine === on && s.folder === folder);
    if (space) h.run("tab.new", { name: tab, space: space.id, folder, argv: agent.run, task });
    else h.run("space.new", { folder, machine: on, tab, argv: agent.run, task });
    return { tab, text: `Started ${agent.name ?? key} in "${tab}"` };
  }
  if (a.exec) {
    const [cmd, ...args] = fillArgs(a.exec, ctx);
    const cwd = fill(a.cwd, ctx) ?? env.folder ?? undefined;
    const r = await h.exec(cmd, args, { on: a.local ? null : on, ...(cwd && !a.local ? { cwd } : {}) });
    const last = (s) => (s ?? "").trim().split("\n").filter(Boolean).pop();
    if (r.code !== 0) throw new Error(last(r.stderr) || last(r.stdout) || `${cmd} exited ${r.code}`);
    return { text: last(r.stdout) || `${a.label}: done` };
  }
  if (a.command) {
    h.run(a.command, fill(a.args ?? {}, ctx));
    return {};
  }
  if (a.overlay?.mod) {
    const { mod, kind = "dialog", width = 520, height = 420, props = {} } = a.overlay;
    h.openOverlay({ mod, kind, width, height, props: { ...fill(props, ctx), item: ctx, action: a.id, on, folder: env.folder ?? null } });
    return {};
  }
  throw new Error(`Action ${a.id} has nothing to do: give it agent/task, exec, command or overlay.`);
}
