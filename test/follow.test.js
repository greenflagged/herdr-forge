// Following the focused terminal: the bookkeeping forge-requests and forge-window share
// (lib.js), the Requests panel's landing and folder (follow.js) and the Forge bar's stay
// rule (window.js), driven the way the two main.js files drive them; then the Requests
// panel's own followFocus, run with Herdr's APIs replaced.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  placeKey, focusKey, sameRepo, FOCUS_MEMO, focusTracker, focusStep, focusResolved, focusLook, focusForget,
} from "../shared/lib.js";
import { landing, folderOf } from "../mods/forge-requests/follow.js";
import { barLanding } from "../mods/forge-window/window.js";
import * as reqLib from "../mods/forge-requests/lib.js";
import * as reqCleanup from "../mods/forge-requests/cleanup.js";
import * as reqAgents from "../mods/forge-requests/agents.js";
import * as reqRequests from "../mods/forge-requests/requests.js";
import * as reqFollow from "../mods/forge-requests/follow.js";

const T = 1_000_000;
const A = { on: null, cwd: "/src/shop" };
const B = { on: null, cwd: "/src/other" };
const shop = { provider: "gitlab", host: "gitlab.com", repo: "acme/shop", on: null, folder: "/src/shop" };
const other = { provider: "gitlab", host: "gitlab.com", repo: "acme/other", on: null, folder: "/src/other" };

// A promise and the functions that settle it, so a lookup can be left running.
function deferred() {
  let resolve, reject;
  const promise = new Promise((y, n) => { resolve = y; reject = n; });
  return { promise, resolve, reject };
}

test("placeKey and focusKey: one key format, \"\" for no place, an undefined machine is null", () => {
  assert.equal(focusKey(null), "");
  assert.equal(focusKey({ on: undefined, cwd: "/x" }), placeKey(null, "/x"));
  assert.equal(focusKey({ on: "mac", cwd: "/x" }), placeKey("mac", "/x"));
  assert.notEqual(focusKey({ on: "mac", cwd: "/x" }), focusKey({ on: null, cwd: "/x" }));
});

test("sameRepo: the same project on the same machine, whatever the checkout", () => {
  assert.equal(sameRepo(shop, { ...shop, folder: "/wt/shop-fix" }), true);
  assert.equal(sameRepo({ ...shop, on: undefined }, { ...shop, on: null }), true);
  assert.equal(sameRepo(shop, other), false);
  assert.equal(sameRepo(shop, { ...shop, host: "gitlab.example.com" }), false);
  assert.equal(sameRepo(shop, { ...shop, provider: "github" }), false);
  assert.equal(sameRepo(shop, { ...shop, on: "mac" }), false);
  assert.equal(sameRepo(shop, null), false);
  assert.equal(sameRepo(null, shop), false);
  assert.equal(sameRepo(null, null), false);
  assert.equal(sameRepo(shop, { none: true, top: "/src/shop" }), false);
  assert.equal(sameRepo({ none: true, top: "/src/shop" }, shop), false);
});

test("the focus not moving is nothing to do; a new place is looked up", () => {
  const tr = focusTracker();
  const s = focusStep(tr, A, { now: T });
  assert.equal(s.do, "resolve");
  assert.equal(s.key, focusKey(A));
  assert.deepEqual(focusResolved(tr, s.token, s.key, shop, { now: T }), { found: shop });
  assert.deepEqual(focusStep(tr, A, { now: T + 1 }), { do: "none" });
});

test("a failed lookup is retried on the next tick; one that answered is not", () => {
  const tr = focusTracker();
  let s = focusStep(tr, A, { now: T });
  assert.equal(focusResolved(tr, s.token, s.key, null, { failed: true, now: T }), null);
  s = focusStep(tr, A, { now: T + 1 });
  assert.equal(s.do, "resolve", "the failure cleared the key");
  assert.deepEqual(focusResolved(tr, s.token, s.key, null, { now: T + 1 }), { found: null });
  assert.equal(focusStep(tr, A, { now: T + 2 }).do, "none");
});

test("a late answer for a place the focus has left is dropped, and the newer place stays current", () => {
  const tr = focusTracker();
  const a = focusStep(tr, A, { now: T });
  const b = focusStep(tr, B, { now: T + 1 });
  assert.equal(b.do, "resolve");
  assert.equal(focusResolved(tr, a.token, a.key, shop, { now: T + 2 }), null);
  assert.equal(tr.seen.size, 0, "nothing learned from the dropped answer");
  assert.equal(focusStep(tr, B, { now: T + 3 }).do, "none");
});

test("a late failure for a place the focus has left does not clear the newer place's key", () => {
  const tr = focusTracker();
  const a = focusStep(tr, A, { now: T });
  focusStep(tr, B, { now: T + 1 });
  assert.equal(focusResolved(tr, a.token, a.key, null, { failed: true, now: T + 2 }), null);
  assert.equal(tr.key, focusKey(B));
  assert.equal(focusStep(tr, B, { now: T + 3 }).do, "none");
});

test("the Forge bar's first tick is not a move; a panel's first tick acts, even with no focus", () => {
  const bar = focusTracker(focusKey(A));
  assert.equal(focusStep(bar, A, { now: T }).do, "none");
  assert.equal(focusStep(bar, B, { now: T }).do, "resolve");
  const unfocused = focusTracker(focusKey(null));
  assert.equal(focusStep(unfocused, null, { now: T }).do, "none");

  const panel = focusTracker();
  assert.deepEqual(focusStep(panel, null, { claimOnNone: true, now: T }), { do: "nowhere" });
});

test("moving to no terminal drops a running look only when the view claims it", () => {
  const panel = focusTracker();
  let s = focusStep(panel, A, { now: T });
  assert.equal(focusStep(panel, null, { claimOnNone: true, now: T }).do, "nowhere");
  assert.equal(focusResolved(panel, s.token, s.key, shop, { now: T }), null);

  const bar = focusTracker();
  s = focusStep(bar, A, { now: T });
  assert.equal(focusStep(bar, null, { now: T }).do, "nowhere");
  assert.deepEqual(focusResolved(bar, s.token, s.key, shop, { now: T }), { found: shop });
});

test("a place seen within FOCUS_MEMO lands with no lookup; at FOCUS_MEMO it is looked up again", () => {
  const tr = focusTracker();
  const s = focusStep(tr, A, { now: T });
  focusResolved(tr, s.token, s.key, shop, { now: T });
  focusStep(tr, B, { now: T + 1 });
  assert.deepEqual(focusStep(tr, A, { now: T + FOCUS_MEMO - 1 }), { do: "land", found: shop });
  focusStep(tr, B, { now: T + FOCUS_MEMO - 1 });
  const again = focusStep(tr, A, { now: T + FOCUS_MEMO });
  assert.equal(again.do, "resolve");
});

test("no project is never remembered", () => {
  const tr = focusTracker();
  const s = focusStep(tr, B, { now: T });
  assert.deepEqual(focusResolved(tr, s.token, s.key, null, { now: T }), { found: null });
  assert.equal(tr.seen.size, 0);
  focusStep(tr, A, { now: T + 1 });
  assert.equal(focusStep(tr, B, { now: T + 2 }).do, "resolve");
});

test("a project is also remembered under its checkout's top folder, on its own machine only", () => {
  const tr = focusTracker();
  const s = focusStep(tr, { on: null, cwd: "/src/shop/app/models" }, { now: T });
  focusResolved(tr, s.token, s.key, shop, { now: T });
  assert.deepEqual(focusStep(tr, { on: null, cwd: "/src/shop" }, { now: T + 1 }), { do: "land", found: shop });
  assert.equal(focusStep(tr, { on: "mac", cwd: "/src/shop" }, { now: T + 2 }).do, "resolve");
});

test("focusForget makes the same place be looked up again", () => {
  const tr = focusTracker();
  const s = focusStep(tr, A, { now: T });
  focusResolved(tr, s.token, s.key, shop, { now: T });
  focusForget(tr);
  assert.equal(tr.seen.size, 0);
  assert.equal(focusStep(tr, A, { now: T + 1 }).do, "resolve");
});

test("focusForget drops a look still running, so its answer is not remembered again", () => {
  const tr = focusTracker();
  const s = focusStep(tr, A, { now: T });
  focusForget(tr);
  assert.equal(focusResolved(tr, s.token, s.key, shop, { now: T }), null);
  assert.equal(tr.seen.size, 0);
  const again = focusStep(tr, A, { now: T + 1 });
  assert.equal(again.do, "resolve");
  assert.notEqual(again.token, s.token);
});

test("the memo is cleared when a learn finds 64 or more entries in it", () => {
  const tr = focusTracker();
  for (let i = 0; tr.seen.size < 64; i++) {
    const where = { on: null, cwd: `/src/p${i}` };
    const s = focusStep(tr, where, { now: T });
    focusResolved(tr, s.token, s.key, { ...shop, repo: `acme/p${i}`, folder: `/src/p${i}/` }, { now: T });
  }
  assert.ok(tr.seen.size >= 64);
  const s = focusStep(tr, A, { now: T });
  focusResolved(tr, s.token, s.key, shop, { now: T });
  // Cleared, then A's two keys (the place and the top folder: the same here, so one).
  assert.equal(tr.seen.size, 1);
  assert.deepEqual(tr.seen.get(focusKey(A)).found, shop);
});

test("focusLook: a project is answered and remembered", async () => {
  const tr = focusTracker();
  const s = focusStep(tr, A, { now: T });
  assert.deepEqual(await focusLook(tr, s, async () => shop), { found: shop });
  assert.equal(tr.seen.get(focusKey(A)).found, shop);
});

test("focusLook: no project is answered and not remembered", async () => {
  const tr = focusTracker();
  const s = focusStep(tr, B, { now: T });
  assert.deepEqual(await focusLook(tr, s, async () => null), { found: null });
  assert.equal(tr.seen.size, 0);
});

test("focusLook: a lookup that throws is dropped and the same place is looked up again on the next tick", async () => {
  const tr = focusTracker();
  const s = focusStep(tr, A, { now: T });
  assert.equal(await focusLook(tr, s, async () => { throw new Error("ssh: no route"); }), null);
  assert.equal(focusStep(tr, A).do, "resolve");
});

test("focusLook: a lookup whose place the focus left while it ran is dropped, answered or failed", async () => {
  for (const settle of ["resolve", "reject"]) {
    const tr = focusTracker();
    const s = focusStep(tr, A, { now: T });
    const d = deferred();
    const look = focusLook(tr, s, () => d.promise);
    focusStep(tr, B, { now: T + 1 });
    if (settle === "resolve") d.resolve(shop); else d.reject(new Error("gone"));
    assert.equal(await look, null, settle);
    assert.equal(tr.key, focusKey(B), settle);
    assert.equal(tr.seen.size, 0, settle);
  }
});

test("barLanding: the Forge bar stays for no project and for the repo it shows, in any checkout", () => {
  assert.equal(barLanding(null, shop), "stay");
  assert.equal(barLanding({ none: true, top: "/src/x" }, shop), "stay");
  assert.equal(barLanding(shop, shop), "stay");
  assert.equal(barLanding({ ...shop, folder: "/wt/shop-fix" }, shop), "stay", "another checkout: the window keeps the first");
  assert.equal(barLanding(other, shop), "show");
  assert.equal(barLanding({ ...shop, host: "gitlab.example.com" }, shop), "show");
  assert.equal(barLanding({ ...shop, on: "mac" }, shop), "show");
  assert.equal(barLanding(shop, null), "show");
  assert.equal(barLanding(shop, { none: true, top: "/src/shop" }), "show");
});

test("landing: the same checkout, another checkout of the same repo, another repo", () => {
  assert.equal(landing(shop, { ...shop }), "same");
  assert.equal(landing({ ...shop, folder: undefined }, { ...shop, folder: null }), "same");
  assert.equal(landing(shop, { ...shop, folder: "/wt/shop-fix" }), "checkout");
  assert.equal(landing(shop, other), "repo");
  assert.equal(landing(shop, null), "repo");
  assert.equal(landing(null, shop), "repo");
  assert.equal(landing(null, null), "repo");
});

test("folderOf: following takes the resolved project's folder; pinned takes props.folder, else a space", () => {
  const spaces = [{ machine: null, folder: "/home/me/shop" }];
  assert.equal(folderOf({ pinned: false, project: shop, folder: "/elsewhere", spaces }), "/src/shop");
  assert.equal(folderOf({ pinned: false, project: { ...shop, folder: undefined }, folder: "/elsewhere", spaces }), null);
  assert.equal(folderOf({ pinned: true, project: shop, folder: "/elsewhere", spaces }), "/elsewhere");
  assert.equal(folderOf({ pinned: true, project: shop, folder: undefined, spaces }), "/home/me/shop");
  assert.equal(folderOf({ pinned: true, project: shop, folder: undefined, spaces: [] }), null);
});

// ---- the Requests panel's own followFocus and land (main.js), with Herdr's APIs replaced ----

const requestsSource = readFileSync(new URL("../mods/forge-requests/main.js", import.meta.url), "utf8")
  .replace(/^import[\s\S]*?from "[^"]+";\n/gm, "")
  .replace("export default class ForgeRequests", "return class ForgeRequests");

// A follow-mode panel (no props.repo). exec answers RESOLVE: /src/shop and anything under
// /wt/ are checkouts of acme/shop (their own top folder); /src/other is acme/other.
function requestsPanel() {
  const focus = { space: "s", tab: "t", cwd: null };
  const calls = [];
  const platform = { ...reqLib, ...reqCleanup, ...reqAgents, ...reqRequests, ...reqFollow, View: class {},
    props: () => ({}), appHome: () => "/app", window: () => ({ platform: "linux" }), agents: () => [], terminals: () => [],
    readTextFile: async () => { throw new Error("no forge.json"); },
    focused: () => (focus.cwd ? focus : null), spaces: () => [{ id: "s", machine: null, folder: "/src" }], panes: () => [],
    exec: async (_bin, args, opts) => {
      if (args?.[0] === "worktree") { // WORKTREE_LIST: the checkout, then one linked worktree
        return { code: 0, stdout: `worktree ${opts.cwd}\nHEAD a1\nbranch refs/heads/main\n\nworktree /wt/shop-x\nHEAD b2\nbranch refs/heads/x\n` };
      }
      calls.push(opts.cwd);
      const repo = opts.cwd.startsWith("/src/other") ? "acme/other" : "acme/shop";
      const top = opts.cwd.startsWith("/wt/") ? opts.cwd.split("/").slice(0, 3).join("/") : `/src/${repo.split("/")[1]}`;
      return { code: 0, stdout: `top\t${top}\nurl\tgit@gitlab.com:${repo}.git\n` };
    },
  };
  const ForgeRequests = new Function(...Object.keys(platform), requestsSource)(...Object.values(platform));
  const tasks = [];
  const cx = { notify() {}, spawn: (fn) => tasks.push(fn) };
  const view = Object.assign(new ForgeRequests(), {
    pinned: false, follow: null, focus: focusTracker(), requests: [], merged: [], upstream: null, order: null,
    at: 0, asked: 0, error: null, worktrees: reqCleanup.worktreeState(), refreshed: 0,
  });
  view.refresh = () => { view.refreshed++; };
  const tick = async () => { view.followFocus(cx); while (tasks.length) await tasks.shift()(cx); };
  return { view, focus, calls, tick };
}

test("Requests panel: another checkout of the same repo only changes the folder actions use", async () => {
  const { view, focus, calls, tick } = requestsPanel();
  focus.cwd = "/src/shop";
  await tick();
  assert.equal(view.follow.repo, "acme/shop");
  assert.equal(view.refreshed, 1);
  view.requests = [{ iid: 7 }];
  const oldWorktrees = Object.assign(view.worktrees, { list: [{ path: "/wt/shop-fix" }], machine: null, at: 5 });

  focus.cwd = "/wt/shop-fix";
  await tick();
  assert.equal(view.follow.folder, "/wt/shop-fix");
  assert.equal(view.folderFor(view.project()), "/wt/shop-fix", "actions and checks use the new checkout");
  assert.deepEqual(view.requests, [{ iid: 7 }], "the lists stay");
  assert.equal(view.refreshed, 1, "nothing is fetched again");
  assert.notEqual(view.worktrees, oldWorktrees, "a fresh worktree state: a listing still running writes elsewhere");
  assert.deepEqual(view.worktrees.list, [{ path: "/wt/shop-fix" }], "the list stays on screen");
  assert.equal(view.worktrees.at, 0, "and is read again when due");

  const looks = calls.length;
  focus.cwd = "/src/shop"; // seen a moment ago: no lookup
  await tick();
  assert.equal(calls.length, looks);
  assert.equal(view.follow.folder, "/src/shop");
  assert.equal(view.refreshed, 1);

  focus.cwd = "/src/other";
  await tick();
  assert.equal(view.follow.repo, "acme/other");
  assert.deepEqual(view.requests, [], "another repo clears the lists");
  assert.equal(view.refreshed, 2);
});

test("Requests panel: no focused terminal clears the project and says so", async () => {
  const { view, focus, tick } = requestsPanel();
  focus.cwd = "/src/shop";
  await tick();
  focus.cwd = null;
  await tick();
  assert.equal(view.follow, null);
  assert.match(view.error, /Focus a terminal/);
});

test("Requests panel: a worktree listing scheduled before a checkout swap writes to the old state", async () => {
  const { view, focus, tick } = requestsPanel();
  focus.cwd = "/src/shop";
  await tick();
  view.merged = [{ iid: 1 }];
  const tasks = [];
  const cx = { notify() {}, spawn: (fn) => tasks.push(fn) };
  view.lookAtWorktrees(cx); // scheduled in /src/shop, not run yet
  const old = view.worktrees;
  view.land({ ...shop, folder: "/wt/shop-fix" }, cx); // the swap lands first
  while (tasks.length) await tasks.shift()(cx);
  assert.equal(old.folder, "/src/shop", "the listing wrote to the state it was scheduled with");
  assert.notEqual(view.worktrees, old);
  assert.notEqual(view.worktrees.folder, "/src/shop", "the new checkout's state holds no listing from the old folder");
});

test("Requests panel: the refresh button forgets the remembered places, so the same place is looked up again", async () => {
  const { view, focus, calls, tick } = requestsPanel();
  focus.cwd = "/src/shop";
  await tick();
  const looks = calls.length;
  view.reload({ notify() {} });
  assert.equal(view.refreshed, 2, "and fetches now");
  await tick();
  assert.equal(calls.length, looks + 1, "one lookup for the place that didn't move");
  assert.equal(view.follow.repo, "acme/shop");
});
