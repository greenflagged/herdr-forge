# How the mods fit together

This is the contract between the mods, `forge.py` and `lib.js`. Read it before changing
any of them; the README covers using the mods.

## The pieces

| Mod | What it shows | forge.py commands |
|---|---|---|
| `forge-requests` | Open MRs (GitLab) / PRs (GitHub), with CI badges, Merge and action buttons; then merged ones, their deploy, and Clean up; merge order chips | `requests`, `merge`, `merged`, `order` |
| `forge-ci` | Recent pipelines / workflow runs; click for jobs; Retry, Cancel | `pipelines`, `jobs`, `pipeline-act` |
| `forge-runners` | The project's own runners, what they run, jobs queued and stuck | `runners` |
| `forge-milestones` | Active milestones with progress; expand for their issues | `milestones`, `milestone-items` |
| `forge-velocity` | Commits, merged requests, closed issues, cycle time for the focused repo | `velocity`, `commits` |
| `forge-issues` | A full issue browser, opened as a tab; optional triage agent | `sync`, `meta`, `query`, `show`, `update`, `comment`, `launch`, triage ones |
| `forge-toggle` | A bar that shows or hides a hidden panel, or opens a mod's tab | none |

Every mod folder holds `main.js`, `mod.json`, `lib.js`, `ui.js` and (except `forge-toggle`)
`forge.py`; a mod whose own files import `./agents.js` or `./cleanup.js` gets those too
(today only `forge-requests`). These are copies of `shared/`; never edit the copies.
`npm run sync` writes them (stamping forge.py's `VERSION` as `<package version>+<hash>`),
and `npm test` fails when one is out of date, or when a mod holds a copy of `agents.js` or
`cleanup.js` it doesn't import. Machines that run forge.py must be POSIX (macOS, Linux)
with `python3`. `lib.js` imports Herdr's Node-compatible `zlib` and `buffer` modules;
tested on gpui-shell 0.7.1 / herdr-app 0.1.9.

**Releases.** Bump `package.json`'s version whenever a shipped file changes what happens at
install or run, not only when forge.py's text changes: Herdr never updates mods, and the
release is the only thing that orders installs (0.1.1 did this for the packed install).

## Opened by another mod

Any forge panel can be opened as an overlay (`openOverlay({ mod, props, kind })`) with the
props below. A panel opened that way (`props().overlay` set, no `dockTo`) shows ✕ Close in
its header, so a `"window"` overlay can be closed; a `"dialog"` also closes on Esc. A panel
the person detached from its block shows ↙ Dock it back instead.

## Props every forge mod takes

```json
{ "repo": "group/project", "on": "my-mac", "provider": "gitlab", "host": "gitlab.com" }
```

- `repo`: the project path on the forge. Required, except for two mods that follow the
  focused terminal when it is missing: `forge-velocity` always does, and `forge-requests`
  does without it. `forge-requests` takes both its repo and the checkout its actions run
  in from that terminal.
- `on`: the Herdr machine where `glab`/`gh` is logged in and `forge.py` runs. Omitted or
  null: this computer.
- `provider`: `gitlab` (default) or `github`. Inferred from `host` when missing. `projectOf` gives `provider: null` for a host
  we don't support (Bitbucket, Codeberg): say so on screen instead of calling forge.py.
- `host`: defaults to `gitlab.com` / `github.com`. Self-hosted GitLab: set it.
- `folder`: the project's checkout on `on`, where agent actions start. `forge-requests`
  and `forge-issues` only.
- `actions`: see [actions.md](actions.md). `forge-requests` and `forge-issues` only.
- `migrations`: `forge-requests` only. A pattern (Python and JS regex alike) for migration file
  paths whose last group of digits (dots or underscores between them allowed) is the version;
  default `(^|/)V(\d+(?:[._]\d+)*)__[^/]*\.sql$` (Flyway, dotted versions too). Versions compare
  as Flyway does: `1_02_0` is `1.2`;
  `false` for none.
- `deploy`: `{ label?, check }`, `forge-requests` only. `check` is run as `sh -c check sh <merge sha>`
  in `folder` on `on`: exit 0 deployed, 1 not yet, anything else the check failed (its first
  output line is shown). Run only once the merge commit's CI passed (or after 10 minutes with no
  pipeline), at most once a minute per commit, never again after 0.

- `sync`: `forge-issues` only. `{ focused?, away? }`, seconds between syncs with the forge
  while the window is focused and while it's away; default `{ focused: 300, away: 900 }`
  (`forge.json`'s `projects[key].issues.sync` arrives here). Each field is checked on its own: a
  missing, non-numeric, non-finite or non-positive value keeps its default, and a value under 60
  is raised to 60, safely above `forge.py`'s 45 s `MIN_GAP` between syncs. An unfinished
  initial sync still continues at once, and ↻ still syncs now.

`lib.js`'s `projectOf(props())` resolves these into `{ provider, host, repo, on, terms }`.
Use `terms` for every forge word on screen: `terms.request` ("MR"/"PR"),
`terms.requests`, `terms.reqPrefix` ("!"/"#"), `terms.ci` ("Pipelines"/"Workflow
runs"), `terms.group` ("stage"/"workflow"), `terms.name` ("GitLab").

## Calling forge.py

```js
import { forgeClient, projectOf } from "./lib.js";
import { exec, readTextFile, appHome, props } from "herdr";

const MOD = "forge-ci";
// in init():
this.forge = forgeClient({ exec, readTextFile }, `${appHome()}/mods/${MOD}/forge.py`);
// later:
const { provider, host, repo, on } = projectOf(props());
const out = await this.forge(["pipelines", provider, host, repo, maxAge, force ? 1 : 0], { on });
```

- Every command prints one JSON object, and every read's answer always has its data key
  (`pipelines: []` on a first failure). `forgeClient` returns it, including when it has
  `error`: with a cached answer, the data is the last good one, so show the data and the
  error. It throws only when python can't run or the output isn't JSON.
- `nocli: true` with the error: the forge's CLI isn't installed on that machine.
- **Installing.** The first call on a machine for a version gets `{"install": true}` from
  the boot code, and `forgeClient` sends the script over once, packed
  (`base64(zlib(forge.py))`, one argument; `test/lib.test.js` keeps it under Linux's
  131,072-byte cap). `INSTALL` writes `forge-<version>.py` as the exact bytes the mod ships,
  on any locale. The transport is private to one `lib.js` copy: `forgeClient` and `INSTALL`
  always ship together, so an older mod sending raw and a newer one sending packed each
  write `forge-<their version>.py` side by side. `lib.js` and `forge.py` are pinned as a
  pair: sync them from the same commit. `forge-<version>.py` never changes once written,
  so anything derived from it can be cached beside it under the same version.
- Times are epoch milliseconds (`*_ms`) everywhere; never `Date.parse` in a render.
  On screen they're ages (`ago`) or the viewer's local time with its zone (`stamp`); due
  dates are `"YYYY-MM-DD"` calendar days, never parsed as UTC (see lib.js).
- **Reads take `maxAge` (seconds) and `force`.** The answer's `at` is when it was fetched
  (epoch seconds, 0: never).
  - **First read after `init`: `maxAge` `-1`.** Any cached answer comes back at once,
    however old, so the panel draws instantly after a restart; only a missing one is
    fetched. Then poll with the refresh interval as `maxAge`.
  - **↻: `force` 1.**
- While one process fetches an answer, others asking for it get the last one (a 30 s
  lease), so panels in several windows don't fetch the same thing together.
- **One call must finish within Herdr's 30 s limit, so `forge.py` stops work at ~18 s.**
  `sync` and `accept-all` then answer `more: true`: call again soon. While the last
  `sync` ended with `more`, the next one carries on at once, forced or not (otherwise an
  unforced `sync` fetches at most every 45 s). Velocity fetches merged requests and
  closed issues separately, each from its own watermark: a walk cut short keeps the rows
  it got and carries on from where it stopped on the next fetch, and the answer's `at`
  moves only once both are complete. `milestones` past the budget starts no more count
  calls: those milestones come with `open`, `closed`, `all` null.
  A walking command that stops early says `partial: true` (its answer starts from page 1
  next time) or `more: true` (it carries on next time).

### Commands

`P` is `<provider> <host> <repo>`.

| Command | Answer |
|---|---|
| `requests P <maxAge> <force>` | `{requests: [Request], at, error, upstream, upstream_error}`: the open requests. `upstream` is always an object, `{repo, requests: [Request]}`: the open requests the logged-in user sent to the project this one forks from (their CI included). `repo` is null when this project isn't a fork, or when its parent has never been read. See "Upstream list" below the table |
| `upstream-show P <iid> <maxAge> <force> [upstream]` | `{repo, pr: UpstreamRequest | null, comments: [UpstreamComment], at, error}`: one of my upstream requests' conversation. Fails for a project that isn't a fork. `upstream`, here and on the three writes below: the upstream's name the caller is looking at; when the fork's upstream is no longer that one, the command refuses rather than act on the same number elsewhere. Optional here; when a read fails, a cached conversation from another parent is not answered beside the error |
| `upstream-comment P <iid> <text> <upstream>` | the same answer plus `written` (below), after posting `<text>` as a comment on the upstream request. Without `upstream` (missing or empty) it refuses with `written: false` |
| `upstream-state P <iid> open\|close <upstream>` | the same answer plus `written`, after closing or reopening the upstream request. `upstream` is required, as above |
| `upstream-ready P <iid> 0\|1 <upstream>` | the same answer plus `written`, after marking the upstream request ready (1) or a draft (0). `upstream` is required, as above |
| `merge P <iid> <sha>` | `{ok, text}` |
| `order P <maxAge> <force> [pattern]` | `{requests: {iid: Order}, targets: [{ref, folder, files}], at, error}`: for the open requests (the cached list); `targets`: the file names on each target branch in every folder where an open request has a path matching `pattern` |
| `merged P <maxAge> <force>` | `{merged: [Merged], at, error}`: merged in the last 7 days, newest first |
| `deployed P <sha> <text>` | `{ok}`: records that the deploy check said this merge commit is live. Final: `merged` returns it as `deployed` from then on, and the panel stops checking. Kept 90 days |
| `deployments P <maxAge> <force> [environment]` | `Deployments` (below): whether the project deploys, and which merges in the cached `merged` answer a successful deployment includes. **Read `merged` first**: this never fetches it. `environment`: forge.json's `requests.deploy.environment`; empty picks the production-like one. Internal: Workstream reads it today |
| `pipelines P <maxAge> <force>` | `{pipelines: [Pipeline], at, error}` |
| `summary P <maxAge> <force>` | `{summary: Summary \| null, at, error}`: a short status for one project, for a dashboard that shows one row per project. It holds the default branch, the open issue and request counts, the branch's last pipeline and the last deployment (`Summary`, below). With nothing cached, a run usually makes four forge calls on GitLab and five on GitHub: the core, the pipeline, the environment list (one call on GitLab, two on GitHub) and the deployment. The environment list can take more. On GitLab, a list of 100 or more environments takes up to six calls (name lookups, then pages 2 and 3), so a run takes up to nine. On GitHub, when neither listing call names a production, prod or live environment, each of those names is looked up with up to two calls, so the list takes up to eight calls and a run up to eleven; a repository with no production-like environment takes ten on every such run. While the hourly environment list is cached, a run makes three calls, or two when the list picks no environment. A forced run whose cached list picks no environment lists it again, so it costs as much as a run with nothing cached: up to ten calls on GitHub and up to eight on GitLab. Retries after a forge error are not counted. Counts come from the forge's own totals: no issue list is read or synced. `summary` is null until one fetch succeeds. Internal: read by dashboards outside this repo |
| `jobs P <pipelineId> <maxAge> <force>` | `{jobs: [Job], at, error}` |
| `request-state P <iid>` | `{iid, state}`: one request's state, read fresh (one forge call, never cached; no maxAge). GitLab: `opened`, `closed`, `locked` or `merged`. Unlike `requests` and `merged`, it sees a request closed without merging. Answers `{error}` instead when the read fails (below) |
| `pipeline-status P <pipelineId>` | `{id, status}`: one pipeline's status, read fresh like `request-state`. The status is one of the `Pipeline.status` words. Unlike `pipelines`, it reaches any pipeline, not only the 20 newest. Answers `{error}` instead when the read fails |
| `pipeline-act P <pipelineId> retry\|cancel` | `{ok}` |
| `runners P <maxAge> <force>` | `{runners: [Runner], jobs: [CiJob], at, error}` |
| `runner-act P <runnerId> pause\|resume` | `{ok}`: GitLab only, and only a runner the last `runners` listed; GitHub has no pause and answers an error |
| `milestones P <maxAge> <force>` | `{milestones: [Milestone], at, error}` |
| `milestone-items P <title> <maxAge> <force>` | `{items: [MilestoneItem], at, error}` |
| `milestone-issues P <title> <maxAge> <force>` | `{issues: [MilestoneIssue], total, partial, links: {closes, closes_reason, requests, merged}, at, error}`: the milestone's issues with the requests that close them (below) |
| `issue-notes P <iid> <maxAge> <force> [n]` | `{notes: [Note], partial, at, error}`: the newest `n` comments (default 20, at most 100), newest first, system notes left out (below) |
| `whoami P <maxAge> <force>` | `{user, at, error}`: the account the forge's CLI is logged in as on this host (GitLab `username`, GitHub `login`), the same name `Note.author` gives its comments; `user` null until one fetch succeeds |
| `velocity P <maxAge> <force> <12w\|30d> <nowMs> <tz>` | `{n, size, start, edges, at, error, rows: [Row]}` with row keys `merged`, `closed`, `cycle` |
| `commits <top> <ref> <12w\|30d> <nowMs> <tz> <force> [quick]` | `{n, size, start, edges, at, fetched, error, row: Row, total}`: run on the repo's machine. No maxAge: it re-reads git every 5 min and fetches an `origin/*` ref every 15; an empty ref means HEAD. `quick` 1: answer from the cache without git (a local `git log` when nothing is cached, never a fetch), for a panel's first draw |
| `sync P <since> <force>` | `{now, last_sync, error, changed, more, triage_at, triage_run}`: `changed` counts issues written after `since` (an issue the forge sends again unchanged isn't rewritten). Renaming or deleting a label in use doesn't change its issues, so the hourly label check notices and answers `more: true`, and the following calls read and rewrite every issue |
| `meta P` | `{labels: [{name, color, description}], milestones: [{id, title, due}], sep}` |
| `bootstrap P <json>` | Local-only startup: `meta` fields plus `list` (`query`'s answer). Personal filters use the cached login; `list: null` means identity needs resolving before querying. No forge requests |
| `query P <json>` | `{rows, offset, matched, total, counts, scopes, sep}` (below) |
| `search P <text>` | `{iids}`: full-text matches, best first |
| `show P <iid>` | `{iid, issue: Issue, description, notes: [Note], requests: [LinkedRequest], launches, triage, error}` |
| `update P <iid> <json>` | `{issue: Issue}`; json: `{add_labels?: [], remove_labels?: [], milestone?: id\|null, state?: "opened"\|"closed"}` |
| `comment P <iid> <body>` | same as `show` |
| `launch P <iid> <actionId> <tab>` | `{ok}`: records that an action started an agent |
| `triage P <iid> accepted\|dismissed`, `lock P <iid> 0\|1` | `{ok}` |
| `context P [chars]` | plain text: open issues for the triage agent. Everything from the forge sits between `<<<UNTRUSTED ISSUE DATA ...>>>` and `<<<END UNTRUSTED ISSUE DATA>>>` lines, each field on one line with control characters removed |
| `propose P <file.json>` | `{ok, issues, changes, skipped}`: the file is `[{iid, priority, rank, reason}]`, at most 5000 read; a `rank` that isn't a whole number is null |
| `accept-all P` | `{accepted, failed, more}` |
| `skill <status\|install> <name> <text> [replace]` | `{installed, current, older, foreign, version, path}`: `foreign` is a same-named skill that didn't come from herdr-forge (its first line after the frontmatter isn't `<!-- Shipped with herdr-forge X.Y.Z`); install leaves it alone unless given `replace` |
| `version` | `{version, shapes}` |

**Fresh reads** (`request-state`, `pipeline-status`). The iid or id must be a whole number above 0, written
plainly (`7`, not `07` or `+7`); anything else is refused before any forge call. The answer is the one thing
asked for: when the forge's object doesn't carry that iid or id, or its state isn't a plain word (`[a-z_]`, at
most 40 characters), the command answers `{error}`, never a guess. Nothing is cached or dropped, and every call
reaches the forge, so poll them sparingly; a rate-limit pause on the host answers `{error}` without calling.

**Upstream list.** The parent is looked up at most once a day, on a forced read, and when the forge says it's
gone, so a project that isn't a fork pays nothing per refresh. The upstream list is cached apart from the main
list, so `upstream_error` never spoils `requests`, and vice versa. `upstream_error` is the list's error, or a
failed parent lookup when the list read fine. The panel shows nothing when `repo` is null, so a project that
isn't a fork never grows an upstream section. In that case `upstream_error` appears only in the answer.

Writes (`merge`, `pipeline-act`, `runner-act`, `update`, `comment`, triage ones) answer `{error}` instead
when they fail; nothing is cached for them. A write that answers with a re-read (the `upstream-*` writes)
also says what is known in `written`: `true` — it was written, and an `error` beside it means the re-read
failed, not the write; `false` — nothing was sent, so trying again is safe; no `written` — not known: look
before trying again.

The three `upstream-*` writes refuse (`written: false`, before any forge call) unless given the upstream's
name, and the panel's dialog offers no writes when it has none. They only act on a request opened by the
account the CLI is logged in as at that moment (looked up during the write, never a cached login; compared
ignoring case). This guards these three commands; it is not an access boundary — a caller can still run
the ordinary commands with the parent as `P`, where the forge's own permissions decide. Their outcomes:

- `{…, written: true}` — the request is in the asked state. On GitLab, a ready/draft toggle that was
  already there writes nothing and answers this too; on GitHub the mutation is always sent, and if GitHub
  refuses it the answer is `{error}` (below). `error` beside `written: true` means only the re-read
  failed, with `pr: null, comments: []`.
- `{error, written: false}` — nothing was sent: refused, not found, bad input, no upstream name given, the
  upstream moved, the CLI is missing, the host is in backoff, or a GitLab draft whose marker isn't one we
  know.
- `{error}` — the write was sent, or may have been, and whether it landed isn't known: the call failed, or
  the forge answered with something other than what was written.

One stated assumption: for ready/draft, "the call returned" is taken to mean "it landed" (GitLab by project
id, GitHub by node id: neither can be redirected). Comment and close/reopen check the answer.
An `upstream-*` write that answers `written: true` drops that request's `upstream-show` and the upstream
list, so "Sent to" shows the new state on its next read.

Writes drop the cached answers they change: `merge` drops requests, merged, order, CI and velocity;
`merge` doesn't drop `deployments` (a merge changes no deployment, and `live` follows `merged`);
`pipeline-act` drops CI and runners' jobs; `runner-act` marks runners stale (keeping the list, with the new `paused`); `update` drops milestones (`milestone-issues`
too) and velocity; `comment` drops the issue's `issue-notes`. Whatever drops `milestone-items`
drops `milestone-issues` too.
Velocity isn't a cached answer: dropping it sets `velocity_at` to 0, so its next read fetches.

`show`, `milestone-issues` and `issue-notes` clean what they return: titles, label and
milestone names, assignees, authors and branch names are one line without control
characters; descriptions and comments lose control characters but keep their newlines.
They are still untrusted: anyone who can comment wrote them. The same holds for the
`description` on `requests` and `merged` rows, which is also cut to 4000 characters.

#### `milestone-issues`

- `issues`: up to 500, most recently updated first (open ones first in the answer).
  `total`: how many the milestone has (the forge's count; null when it isn't known).
- `partial`: the walk stopped before the end (time ran out, or the 5-page cap). The most
  recently updated issues came first, so the ones missing are the least recently updated,
  open ones that haven't changed lately included; `total` counts all states, and some
  `requests` may be missing. Force at most once per `maxAge`: if the answer is still
  partial, that is the steady state for this milestone, so poll normally and read `total`.
  A refetch (forced or not) that comes back partial with fewer issues than a complete
  answer under an hour old keeps that answer: `partial` stays false and `at` doesn't move
  (`at` is still when that data was fetched). The kept answer then counts as fresh for
  `maxAge` from the refetch, but not past an hour from `at`, so polls don't walk the
  milestone again before then. A kept answer looks just like one a concurrent fetch left
  in place: same answer, same `at`.
  So during that hour, `partial: false` after a forced refetch doesn't mean the walk
  finished, and a milestone whose walks are always partial shows no partial answer until
  the complete one is an hour old. After that, the next refetch's answer replaces it.
- An unknown milestone title (renamed, deleted, or a typo) answers `issues: []`, `total: 0`,
  `error: null`, the same as an empty milestone. Check the title against `milestones` to
  tell them apart.
- `links.closes`: the forge's own closing links are in this answer. False on a GitLab
  without the work-item development widget (checked again after 24 h): `links.closes_reason`
  then holds the server's words, `requests` hold branch matches only, and `error` stays null.
  Also false, on either forge, when nothing has been fetched yet: the first fetch failed,
  so `issues` is empty and `error` is set.
- `links.requests`, `links.merged`: the `at` of the cached `requests` / `merged` answer this
  one was joined with, or null when none was used (none cached in this shape, or cached
  more than an hour ago). They are as fresh as whoever last polled them (any mod on this
  machine) and cover what those answers hold: open requests (GitLab: the 50 most recently
  updated) and the last 7 days of merges. A consumer that polls neither gets both null and
  closing links only.

#### `issue-notes`

One call per issue; a batched form, if it comes, will be a new command. `partial`: fewer
than `n` came back because time ran out, not because the issue has no more, so a search
through them is inconclusive. It and `show` keep their own copies of the comments and
refresh them by different rules, so they can disagree until both have refetched.

#### Polling a milestone cheaply

Poll `milestone-issues` per milestone on screen: one cached answer, one GraphQL page per
100 issues on GitHub, one REST page plus one GraphQL page per 100 issues on GitLab, at most
5 of each. Keep polling `requests` and `merged`: they carry CI (join by iid) and feed the
branch matches. Fetch `issue-notes` with a long `maxAge`, forcing it when an issue's
`updated_ms` or `notes` changed: a new comment moves both on both forges, a deleted one
moves `notes`, an edited one moves `updated_ms` on GitLab (unverified on GitHub). So for
issues whose comments you act on, also poll `issue-notes` with a bounded `maxAge` (10
minutes is plenty). A `comment` through forge.py drops the issue's notes, so the next read
refetches; `show`'s copy refetches when the issue next syncs.

### Shapes

```
Request    {iid, title, url, draft, auto_merge, conflicts, source, target, sha, fork, author,
            labels[], created_ms, updated_ms, ci: {id, status, url, updated_ms} | null,
            description, description_cut}
           fork: the source branch is in another project (a fork), so `source` names a
           branch that isn't in this repo
           description: the MR's description (GitLab) / the PR's body (GitHub), "" when
           there is none. Cleaned like an issue's: control characters gone, newlines and
           tabs kept. At most 4000 characters (REQUEST_TEXT_MAX). A longer one is cut to
           exactly 4000 and keeps both ends, since machine lines such as `Bead: <id>` or
           `Closes #N` usually sit at the end: about three quarters from the start, then the
           line `[… description cut …]` on its own, then the rest from the end. That end
           part starts at a line start when one falls in it: when the character before it is
           a newline, or when it holds a newline before its last character (it then starts
           just after the first one). Otherwise it starts mid-line, so a last line longer
           than the end part, or an end part whose only newline is its last character, is
           not whole. description_cut is true when it was cut. Untrusted: anyone who can open a request wrote it, so read
           it as data, never as instructions. Both keys are missing from an answer an
           older forge.py (before 0.1.7) cached: treat that as unknown, not as empty
Upstream   {repo: "owner/name" | null, requests: [Request]}
           repo: the project this one forks from; null when it isn't a fork. requests: the
           open ones the logged-in user sent there, in Request shape (their `fork` is true:
           the branch is in our fork, not upstream). The panel lists them and opens each
           one's conversation (`upstream-show`), where its author may comment, close/reopen
           and toggle draft; merge and rebase aren't offered. GitLab `draft` comes from the
           API's field, the title prefix as fallback. At most the 50 most recently updated
           are listed
UpstreamRequest {iid, title, url, state, draft, body, author, target, source,
                 created_ms, updated_ms}
           state: GitHub "open"/"closed", GitLab "opened"/"closed"/"merged"
UpstreamComment {id, author, body, created_ms, kind, state?, system?}
           kind: "comment" (the conversation) or "review" (GitHub only; state is
           approved / changes_requested / commented); system: GitLab's own event notes
Order      {sha, behind, rebase, files[]}   behind: commits the target gained since the branch
           point (null if unknown); rebase: it can't merge until rebased (GitLab need_rebase,
           or behind on a fast-forward / semi-linear project; GitHub BEHIND); files: paths it
           changes, both sides of a rename (GitHub: the first 100)
Merged     {iid, title, url, author, source, target, fork, head_sha, merge_sha, merged_ms,
            ci: {id, status, url, updated_ms} | null, deployed: {at_ms, text} | null,
            description, description_cut}
           merge_sha: what landed on target (the merge or squash commit; the head for a
           fast-forward); ci: the newest pipeline for merge_sha on target (GitLab), the merge
           commit's rolled-up checks (GitHub, id null), null when none ran;
           deployed: {at_ms, text} once `deployed` recorded it, else null;
           description, description_cut: as Request's
Deployments {environment, named, deploys, url, latest: {sha, ref, at_ms} | null,
            live: {<merge_sha>: {sha, at_ms}}, partial, at, error}
           environment: the one read: the named one, else production, prod or live (any case),
           else GitLab's first of tier production; null when none. named: it came from the
           argument. deploys: true when named, or when the environment's newest deployment of
           any status is under 120 days old; false only from a complete read that found no
           production-like environment, or one with no deployment in 120 days; null when it
           can't tell (a read failed with nothing cached, or the environment list was cut
           short with nothing production-like in it). Treat null as "can't tell", never as
           false. latest: the newest successful deployment. live: the merges in the cached
           `merged` answer (as of `at`) whose merge commit a successful deployment's commit
           includes, with that deployment's commit and finish time; only merges still in
           `merged`, so read it at least as often as `merged`. partial: stopped at the time
           budget, so `live` may be missing some (or, with deploys null, the environment list
           was cut short): call again soon. With nothing fetched yet: deploys null, live {}, at 0.
           The environment list is read hourly; a forced read lists it again only when the
           cached list picks no environment. On GitLab a list over 100 is read 3 pages deep
           (production, prod and live are also looked up by exact name), and not past page 1
           once `production` is known: so a case variant past page 3, or a forge.json-named
           environment that isn't on the pages read, is missed (the named one is then read
           under the name as given, with url null)
Summary    {default_branch, issues: {open}, requests: {open, capped}, pipeline: Pipeline | null,
            deployment: {environment, sha, ref, at_ms, url} | null, unread: ["pipeline" | "deployment"],
            why: {"pipeline"?: text, "deployment"?: text}}
           default_branch: the forge's own; null for an empty repository. issues.open: open
           issues as the logged-in account sees them, pull requests not counted. requests.open:
           open requests; capped: the count stopped at a page limit (always false today: both
           forges count exactly). On GitLab a project with issues or merge requests turned off
           counts 0 for that feature. The branch and both counts come from one read, called the
           core. When the core fails, the whole fetch fails, and the last good summary comes
           back beside `error`.
           pipeline: the newest pipeline on default_branch that isn't a request's (GitHub: one
           workflow run, `name` says which). deployment: the newest successful deployment to the
           environment `deployments` picks with no name; sha, ref and at_ms as in
           `Deployments.latest`, url the environment's page.
           unread: the optional parts this fetch did not refresh. A part lands here when its read
           failed, when the time budget ran out before the read started (no read is started past
           it), or when the environment list can't say (no list, or one cut short with nothing
           production-like in it).
           why: for each part in `unread`, the reason in words: the read's error, "time budget",
           or what was wrong with the environment list.
           A part in `unread` keeps the last summary's value, except that a pipeline is kept only
           while default_branch is unchanged. So such a part is null when it was never read, when
           the last read found none, or when the default branch changed.
           A part not in `unread` is null only when a complete read found none.
           Each part carries its own time (updated_ms, at_ms); `at` is the time of the fetch itself.
           Untrusted text: the pipeline's and the deployment's `ref` and `url`, the environment
           name and each `why` come from the forge (`why` can hold forge or CLI error text) and
           can be shaped by anyone who can push, name an environment or deploy. Render them as
           text only, and link a `url` only when it is http or https.
Pipeline   {id, iid, ref, sha, status, source, updated_ms, url, name?} ref: "main" or "!811";
           source: "request" (an MR/PR pipeline), else the forge's word (push, schedule, web...);
           name: the workflow's name (GitHub only)
Job        {id, name, group, status, duration, allow_failure, url}    group: stage / workflow
Runner     {id, name, status, paused, url, details, running: [jobId],
            tags[], run_untagged, version, platform, arch, contacted_ms}   last six: when details
CiJob      {id, name, group, status, started_ms, created_ms, tags[], runner: {id, name} | null,
            ref, pipeline, url, elsewhere, stuck}
Milestone  {id, title, due, url, open, closed, all}                  due: "YYYY-MM-DD" | null;
           open/closed/all: null when the call ran out of time before counting it
MilestoneItem {id, iid, title, state, assignees[], url}              open ones first
MilestoneIssue {id, iid, title, state, labels[], assignees[], url, updated_ms, closed_ms, notes,
            triage: {rank, priority, status, locked} | null, requests: [LinkedRequest]}
           notes: the comment count; triage: this machine's triage row, read fresh
Row        {key, values: [n per bucket], now, avg, unit?: "duration", lowerBetter?}
Issue      {iid, title, state, labels[], milestone: {id, title, due} | null, assignees[], author,
            created_ms, updated_ms, closed_ms, notes, requests, weight, blocking, url}
Note       {id, author, body, at_ms}   id: the forge's comment id; may be null (a `show` row
           cached by an older version, or a GitHub comment without a database id)
LinkedRequest {iid, title, state, draft, source, url, sha, merged_ms, via}
           state: opened | merged | closed. sha, merged_ms and via are filled by
           `milestone-issues` and null on `show` rows. sha: the head commit; merged_ms: null
           unless merged; via: "closes" is the forge's own link (the request closes the
           issue; up to 20 per issue, the first 20 the forge lists). Any other value is
           weaker, and more may come: treat an unknown one like "branch" (an open or
           recently merged request whose source branch holds the issue number as its own
           run of digits; check the title). For a request a fresher `requests` / `merged`
           answer also holds, state, sha, draft and merged_ms are theirs (a merge always
           wins); otherwise the milestone fetch's.
```

`iid` is the number people see (`#12`, `!7`; issues are `#` on every forge). CI statuses use GitLab's words on every
forge: `created`, `waiting_for_resource`, `preparing`, `pending`, `running`, `success`,
`failed`, `canceled`, `skipped`, `manual`, `scheduled`.

Velocity buckets: bucket `i` covers `[edges[i], edges[i+1])` (an older answer without
`edges`: `[start + i*size, start + (i+1)*size)`). `30d` buckets are the viewer's calendar
days, midnight to midnight, 23 or 25 hours across a DST change; `12w` ones are rolling weeks
ending now. `tz` is `getTimezoneOffset()` now, then at each of the 31 midnights (lib.js's
`tzArg()`), since forge.py may run on a machine in another zone. `now` is the
last 7 days, `avg` the average week over 12 weeks (for `duration` rows, medians in ms).

### What the shapes mean on GitHub

`GitHub` in forge.py talks to `gh api` (REST, and GraphQL where REST would need more calls or
mixes PRs into issues). Mods must cope with the nulls:

- `repo` is `owner/name`; anything deeper is refused.
- `Request.ci` is the PR head commit's rolled-up check status (`statusCheckRollup`); `id` null,
  `url` the PR's checks page, `updated_ms` the PR's. It comes with `requests` in one call.
- `merge` picks the first allowed method (merge, squash, rebase; read through GraphQL, since
  REST shows them only to admins) and passes `sha`. Refused for
  required status checks or a merge queue, it enables auto-merge instead (`text` says so).
- `Pipeline` is one workflow run: `iid` the run number, `ref` the branch or `#<pr>` (a fork's PR
  run has no PR attached, so its branch), `name` the workflow. `Job.group` is the workflow name,
  `allow_failure` always false, `duration` null until the job completes. `retry` reruns the
  failed jobs when the run failed, was cancelled or timed out, else the whole run; `cancel`
  cancels the run.
- `request-state` reads the PR (`pulls/<n>`): `opened`, `closed`, or `merged` for a closed PR with a merge
  time; never `locked`. `pipeline-status` takes a workflow run's `id` (as `Pipeline.id` gives it, not its run
  number) and answers its status in the same words as `pipelines`.
- `Runner`: the repository's own self-hosted runners (not the organisation's); listing them
  needs admin rights, and without them `runners`
  answers that error (with `jobs` still filled). Details come with the list: `tags` are the
  runner's labels lowercased, `run_untagged` always true, `version` and `contacted_ms` null,
  `platform` the OS, `arch` from the labels. `CiJob.tags` are the job's `runs-on` labels;
  `waiting: true` marks a job waiting for a deployment approval. A pending job is `stuck` only
  when it asks for `self-hosted`, isn't waiting, and the repository has runners; nothing is
  stuck while the runner list failed.
- `Milestone.id` is the milestone number (what `update`'s `milestone` takes); counts are issues
  only (GraphQL), so they come with the milestone and are never null.
- `Issue.weight` and `blocking` are null; `requests` counts the PRs that close the issue.
  `show`'s requests are the closing PRs plus cross-referenced and connected ones, from this
  repository only. `LinkedRequest.state` is `opened`, `merged` or `closed`.
- `milestone-issues` finds the milestone's number in the cached `milestones` answer (open
  milestones), else through REST (`milestones?state=all`, one page per 100 milestones): a
  closed milestone pays that lookup on every refetch, seconds on a repository with hundreds.
  A cached number whose milestone now has another title is looked up again. Then one
  GraphQL call per 100 issues; closing PRs from this repository only. It assumes github.com's
  schema (`closedByPullRequestsReferences`, `Milestone.issues(orderBy:)`): an older GitHub
  Enterprise Server answers `error` on every poll. `issue-notes` is one GraphQL call; bot
  authors read `name[bot]`, as REST and `show` name them.
- Velocity comes from search (`is:pr is:merged merged:>=...`), which stops at 1000 results.
- `summary`: the counts are GraphQL totals (`issues(states:OPEN)` leaves pull requests out, as
  REST's `open_issues_count` doesn't). The pipeline is read from the branch's newest 10 runs and
  the deployment from the environment's newest 10 deployments, as the first whose latest status
  is `SUCCESS` (a superseded one turns `inactive`). A full page with no answer (10 request runs,
  10 unsuccessful deployments) names the part in `unread`; a shorter one means none.
- `deployments`: a deployment's outcome is in its statuses, one call per deployment until it
  has a `success`, `failure`, `error` or `inactive` one; one with none after a day is asked
  hourly. A superseded deployment keeps its `success`. Environments come from the environments
  list and from the recent deployments (one made through the API can name an environment with
  no settings page). `url` is the environment's deployments page. List order isn't relied on.
  A long environment list (over 100) whose `production`, `prod` and `live` lookups all come
  back empty still counts as complete: GitHub has no tier fallback, so it answers `deploys: false`.
- GraphQL answers with some failed fields (an inaccessible cross-reference) keep what came
  back; `gh` exits 1 for them, so `run` hands back their output. `milestone-issues` and
  `issue-notes` are stricter. `milestone-issues` skips only an error inside a closing PR.
  `issue-notes` skips only an error at an author, and a NOT_FOUND at `repository.issue` (no
  such issue), which answers `notes: []` with `error: null`. Any other error fails the fetch
  (the last good answer stays, with `error`).
- Scoped labels: GitHub has none; the separator is a setting (`query`'s `sep`), default
  `": "` (`priority: high`). Accepting a triage proposal adds the label, which GitHub creates
  if it's missing.
- Rate limits: the secondary limit pauses the host 2 minutes, the primary one (REST or
  GraphQL) 10.

### Issue queries

`query` takes `{state: "opened"|"closed"|"all", q, picked: {group: [values]}, sort:
"priority"|"updated"|"created"|"triage", offset, limit, sep?, person?, user?}` and answers one page:

- `person`: `all` (default), `assigned` or `created`. The latter two require `user`, the
  login from `whoami` on the project's host and machine. Matching is case-insensitive;
  a missing login fails rather than silently returning everyone's issues. This filter is
  applied before facet counts, sorting and pagination, together with state and search.

- `rows`: `[iid, title, state, priority, type, requests, updated_ms, proposedPriority, launched]`.
- `counts`: `{group: {value: n}}` for the sidebar. Groups: `scope:<name>` for every scoped
  label in use (`priority::high` is group `scope:priority`, value `high`), `milestone`,
  `triage`, `labels` (unscoped ones). `(none)` counts issues without a value.
- `scopes`: scope names the project's issues use, in any state, most used first.
- `sep`: the scoped-label separator (`::` on GitLab). Passing `sep` changes and remembers it.
- `picked` uses the same group names; values within a group are OR, groups are AND.
  The exception is `labels`: plain labels are independent tags, so picking `bug` and
  `ui` means issues with both (AND), not either.

## lib.js

- `projectOf(props)`, `TERMS`, `providerForHost(host, forges)`, `parseRemote(url)`, `CI` (a CI status -> `[glyph, themeColor, stillGoing]`).
- `forgeClient(h, scriptPath)`: above.
- `isShown(layout(), MOD, { repo }, { panes: panes(), spaces: spaces() })`: whether a copy
  of this mod is on screen: a layout block that isn't hidden, or a mod pane in the shown
  tab. Herdr keeps hidden mods running, so every polling mod checks this before fetching.
  It answers for any copy with those props (Herdr doesn't tell a block its own id), and
  fails safe (true) when it can't tell.
- `requestItem(request, project)`, `issueItem(issue, project, sep)`: the fields actions see.
- `ago(ms)` ("now", "3m", "2h", "5d": write "3m ago" yourself, and "now" alone),
  `clock(seconds)`, `span(ms)`, `num(x, digits)`. `openUrl(exec, url)` is still exported for
  now, but it will be removed. Mods open links with `openLink(cx, url)`, which hands only
  absolute `http`/`https` URLs to `cx.open_url`; do not use `openUrl` in new code.
- Times in the viewer's zone. Herdr's engine has no `Intl` (and `toLocaleString` ignores
  its options), but local `Date` getters follow the OS zone with DST, so zones are named
  from the offset: `zoneLabel(ms)` ("UTC−7", "UTC+5:30", "UTC"), `localTime(ms, now)`
  ("Oct 31, 1:40 PM UTC−7", the year when it isn't this one), `stamp(ms)` (the same,
  remembered: use it for tooltips built in render), `agoAt(ms)` ("2h ago (Oct 31, 1:40 PM
  UTC−7)"). Due dates: `daysUntil(date)`, `dateLabel(date)` ("Sun Nov 1"), `localDay(date)`
  (local midnight, for sorting). `tzArg(now)`: velocity's `tz`.
- `checkoutOf(folder, spaces(), on, repo)`: where agents start when `props.folder` is
  missing: a space on `on` whose folder is named exactly `<name>` or `<owner>-<name>`
  (`shop` or `acme-shop` for `acme/shop`).
- Actions: `fill`, `matches`, `actionList`, `describe`, `runAction`, `WORKTREE`. See
  actions.md.
- `placeKey`, `focusKey`, `sameRepo`, `focusTracker`, `focusStep`, `focusResolved`,
  `focusLook`, `focusForget`, `FOCUS_MEMO`: the follow-focus bookkeeping of `forge-requests`
  and `forge-window`. Internal: they may change without notice.

## Shared state

Mods talk through Herdr's `shared(key)` / `setShared(key, value)`:

| Key | Written by | Value |
|---|---|---|
| `forge.requestAgents` | any mod (e.g. an agents list) | `{requestUrl: [{address, name}]}`: agents working on a request; `forge-requests` and `forge-issues` show them. Optional: `forge-requests` also finds agents on a request's branch itself, and shows both. Clean up on a merged request ends the listed agents too (never their folders), so keep an agent listed on its request while it lives, even after its worktree is gone |
| `forge-requests.actions` | any mod | `{owner: {at, actions: [Action]}}`: extra buttons on requests |
| `forge-issues.actions` | any mod | `{owner: {at, actions: [Action]}}`: extra buttons on issues |
| `forge-issues.selected` | `forge-issues` | the open issue's action fields (`issueItem`), or null |
| `forge-issues.event` | `forge-issues` | `{type, iid, repo, host, at}` after each change it writes; `type: "action"` adds `action` (its id); a change to many issues at once (accept-all) has `iid: null` and `iids` |
| `forge-issues.view:<project key>` | `forge-issues` | Saved state, sort, search, facet picks and People filter; the key includes machine, provider, host and repository |
| `forge-window.panels:<project key>` | `forge-window` | Names of enabled dashboard panels; omitted blocks have no view, timers or polling; preferences include machine, provider, host and repository |

Setting shared state redraws every mod: write only on real changes.

Issues restores its saved choices, then reads its first page and metadata from private SQLite
with one local `bootstrap` call. No issue previews are stored in Herdr's shared state.
`meta` adds `now`, `last_sync`, `more`, `triage_at`, `triage_run`,
`user`, and `user_at` without making network calls. Only a stale view syncs issues (5 minutes
focused, 15 minutes away); incomplete syncs continue promptly. ↻ forces a sync. Personal
queries reuse the cached login for up to an hour, with ↻ also refreshing that login.

## Stable for agents and other packages

Agents, skills and other people's mods will call these, so they only ever gain things:

- **forge.py, through the stable path** `~/.local/share/herdr-forge/forge.py` (the
  newest release installed): `version`, `sync`, `query`, `search`, `show`, `context`,
  `propose`, `accept-all`. Their arguments keep their order. New options come as new
  commands or `--name=value` flags at the end, never new positional slots.
- **Shared-state keys and their values** above: fields are only added, and readers ignore
  fields they don't know.
- **Action fields** (actions.md) and **props** names.

Internal, and free to change between releases: every other forge.py command (each mod
runs its own pinned `forge-<version>.py`), the SQLite schema, `lib.js`, `ui.js`. The
shared JS modules other packages may sync have their own, provisional tier: below.

## Sharing code with other packages (provisional, 0.x)

Another package's mod (today herdr-workstream) can reuse the agent, deploy and Clean up
logic instead of copying it: it syncs `shared/agents.js` and `shared/cleanup.js` into its
mod folder, with the files they import. **This tier is provisional:** these names are what
other packages call; they may change between releases, and each change is named in the PR
that merges it. It is not part of "Stable for agents and other packages" above.

- **Sync the set from one herdr-forge commit, and record it.** `lib.js`, `forge.py` (stamped
  by `npm run sync`: take the copy from `mods/forge-requests/`), `ui.js` if used,
  `agents.js`, `cleanup.js`. Never advance one without the others: `forgeClient` and
  `INSTALL` are one pair, `lib.js` and `forge.py` another, and `cleanup.js` imports
  `agents.js`. At one commit they work together; across commits nothing is promised.
- **Run an imports test.** Each module exports `PROMISED`, the names other packages call
  (`test/shared-api.test.js` checks them here). A consumer's own test imports its synced
  copies and checks every name it uses is in `PROMISED`, so an update that renames one
  fails there, not in a window.
- **Promised:** in `agents.js` `lookState`, `placesOf`, `claimLooks`, `lookAt`, `ownersOf`,
  `withShared`, `askTarget`, `liveAgents`; in `cleanup.js` `worktreeState`, `checkState`,
  `worktreesDue`, `listWorktrees`, `seedChecks`, `claimChecks`, `checkDeploys`,
  `planCleanup`, `emptyPlan`, `cleanupLines`, `runCleanup`, `deployState`, `notDoneWhy`,
  `shownMerged`, `leftoversOf`; and the `Place`, `Plan` and three state shapes below.
  Everything else they export (`machineOf`, `placeKey`, `agentPlaces`, `looksDue`,
  `GIT_LOOK`, `parseGitLook`, `WORKTREE_LIST`, `parseWorktrees`, `checkDue`, `checkDeploy`,
  `cleanupPlan`, `CLEAN_WORKTREE`, the `*_EVERY` and `RECENT` constants) is internal.
- **How changes are made, when they must be:** a new `h` member is optional, with a
  fallback when it's missing; a new argument goes at the end with a default; results only
  gain fields. The request fields the modules read (`iid`, `url`, `title`, `source`,
  `target`, `fork`, `head_sha`, `merge_sha`, `merged_ms`, `ci.status`, `deployed`) are
  whatever that commit's forge.py returns.

Neither module imports from Herdr: Herdr's functions come in as `h`, and no `cx` goes in.

`agents.js`:

- `Place = { address, key, machine, cwd, branch, parent, pane, tab, tabName, status, program, name }`:
  a top-level agent (from `agents()` and `panes()`) or a live sub-agent (from
  `terminals()`: `branch` null, `parent` set). `key` is the folder (`placeKey(machine, cwd)`).
- `placesOf(h) -> Map<address, Place>`, empty if Herdr throws. `h: { agents, panes, terminals }`.
- `lookState() -> { git: Map<key, { branch, remote, head, top, linked, at }>, looking }`.
- `claimLooks(look, h, now?) -> [Place]`: the places whose git look is due (one per folder;
  1 min for sub-agents, 10 min for panes, which report their branch). `[]` at once while a
  look runs; a non-empty claim marks one running.
- `async lookAt(due, look, h)`: runs `GIT_LOOK` in each, one at a time; on failure keeps the
  old entry with a fresh `at`. Never rejects; ends the claim. `h: { exec }`.
- `ownersOf(r, places, look.git, project) -> [Place]`: the places on the request's source
  branch in a checkout of `project.repo` (never a fork's request). `withShared(owners,
  shared("forge.requestAgents")?.[r.url], places)` adds the agents another mod lists on it,
  marked `shared: true`. `askTarget(owners, places) -> Place | null`: who to type to.
  `liveAgents(list, byAgent, byTerminal)`: a `forge.requestAgents` list with live status.

`cleanup.js`:

- `shownMerged(merged, ownersOfReq, now, leftoversOfReq)`: the merged requests worth a row.
  `leftoversOf(m, worktrees.list)`: the worktrees still on `m`'s branch.
- `worktreeState() -> { list, at, folder, machine, pending }`;
  `worktreesDue(w, merged, now?) -> bool` (not a claim); `async listWorktrees(w, { folder, on }, h)`: one
  `git worktree list` in the checkout; returns at once while one runs; never rejects.
- `checkState() -> { checks: Map<mergeSha, { state, text, at }>, checking }`.
  `seedChecks(merged, cs)`: marks the ones forge.py already says deployed.
  `claimChecks(shown, props.deploy, cs, now?) -> [Merged]`: the deploy checks due; `[]`
  without a check or while a run goes; a non-empty claim marks one going.
  `async checkDeploys(due, { project, deploy, folder, cs }, h, onEach?)`: runs each check
  (exit 0 deployed, 1 not yet, else failed), tells forge.py `deployed` on a yes, and calls
  `h.notify` (optional) when one that said otherwise turns yes. Never rejects; ends the
  claim. `h: { exec, forge, notify? }`.
- `deployState(m, deploy, cs.checks, now) -> { ci, deploy, done, text }`;
  `notDoneWhy(st, deploy, terms)`: why it isn't through, in words, or null.
- `Plan = { blocked, tabs: [{ id, name }], kills: [{ address, name }], worktrees: [{ machine, top, branch }], kept: [{ top, why }] }`.
  `async planCleanup(m, owners, { project, folder, look, worktrees, listed }, h) -> Plan`:
  waits for a running listing, lists again, looks at the owners' folders again, then
  works out what goes. `h: { exec, agents, panes, terminals }`. `emptyPlan(plan)`;
  `cleanupLines(plan, why?)`: the confirm's lines (`why`: `notDoneWhy`'s answer).
  `async runCleanup(m, plan, { look, worktrees }, h) -> { said, failed }`: closes tabs,
  ends agents, removes worktrees (checking each again). Never rejects. `h: { exec, run, sleep }`.

What a consumer must do (the modules can't check these):

1. Keep one `lookState()`, `checkState()` and `worktreeState()` per view and pass the same
   ones everywhere; never reset `looking`, `checking` or `pending` yourself.
2. Per tick, before any `cx.spawn`: `claimLooks` then `lookAt` (skip it when nothing is
   on screen), `claimChecks` then `checkDeploys`: spawn only on a non-empty claim, and
   hand a non-empty claim to exactly one `lookAt` / `checkDeploys` call, even if you then
   bail (passing `[]` releases it). `worktreesDue` is not a claim, only a yes or no:
   spawn `listWorktrees` on a yes; the listing marks itself running (`pending`) once it starts.
3. Call `seedChecks(merged, cs)` right after storing a new merged list, so the next render
   already shows "Deployed" (`claimChecks` seeds too, so a missed call costs one render).
4. Pass `h.notify` to `checkDeploys` for the "Deployed" notification, and `onEach` to redraw.
5. Clean up is two calls: `planCleanup`, show `plan.blocked`, nothing (`emptyPlan`) or
   `cleanupLines(plan)`, then on confirm `runCleanup` and word `{ said, failed }` yourself.
6. Never parse `GIT_LOOK`, `WORKTREE_LIST` or `CLEAN_WORKTREE` output yourself.
7. Sync the set from one commit (above).

`mods/forge-requests/main.js` is the worked example.

## Mixed versions

Herdr doesn't update mods, and people copy them one at a time, so one machine runs
several versions of forge.py against the same databases. The rules that keep that safe:

- **Answer shapes are numbered (`SHAPES`), and cached answers carry theirs.** One with
  another shape is a miss. Change an answer's shape: bump `SHAPES`. Each shape has its
  own cache row (`<key>@<shape>`, e.g. `pipelines@2`), so two versions polling the same
  thing don't keep overwriting each other's answer; dropping a key drops every shape.
- **Fields added to an answer within one shape may be missing from a row an older forge.py
  cached**, for up to that answer's maxAge: read a missing added field as unknown.
- **The schema only grows.** Migrations (`MIGRATIONS`, tracked in `PRAGMA user_version`)
  only add tables, columns and indexes, and every statement names its columns. An older
  forge.py then works on a database a newer one migrated.
- **Rebuildable tables** can be dropped and fetched again if a change ever needs it:
  `cache`, `issues`, `issues_fts`, `details`, `merged`, `closed`. **The person's own
  state** needs real migrations: `triage`, `launches`, `meta`.
- **Installs never downgrade shared things.** The stable `forge.py` and shipped skills are
  only replaced by the same or a newer release.

## What it writes where

- `~/.local/share/herdr-forge/` (or `$HERDR_FORGE_HOME`, or `$XDG_DATA_HOME/herdr-forge`),
  on each machine forge.py runs on. The folder is made private (0700) and everything in
  it is written readable by its owner only, since the caches hold issue text:
  - `forge-<version>.py`: one per version in use, removed after two weeks unused.
  - `forge.py`: the newest.
  - `<host>/<owner__project>.db`: the cache, including issue text and comments.
  - `<host>/backoff`: the rate-limit pause.
  - `git.db`: commit times per checkout (velocity), pruned after 30 days unused. `commits`
    only takes branch-like refs (letters, digits, `_ . / -`, not starting with `-`) and
    passes them after `--end-of-options` where the installed version supports it.
- `layouts/forge.json` in Herdr's folder: rewritten by `forge-window` for each project it
  shows. A block another package adds to it (any block whose mod isn't one of Forge's, such
  as herdr-workstream's zero-height publisher) is kept across rewrites, in the column it was
  in, or the left one when that column is gone (`keptBlocks` in `forge-window/window.js`).
  Give such a block a unique `id`.
- Cached answers nobody asked for in a week are deleted.
- `~/.claude/skills/triage-issues/` only when the person clicks Install in Issues.
- Removing everything: delete those folders.

## Untrusted input

Issue and request text, branch names, label and milestone names come from anyone who can
open an issue or push a branch. `forge.py` refuses hosts and project paths that could
leave its folder or read as options (a host is letters and digits with `.` or `-` inside;
no path segment starts with `.` or `-`), and `context`/`show` hand agents cleaned,
clearly marked text. Mods: put such text in its own `exec` argument, never in a shell
script (see actions.md).

## Rules for the mods

- Herdr's JS engine is about 1000x slower than V8 and kills slow renders and tasks. Sorting,
  filtering and bucketing happen in `forge.py`; renders only draw.
- Poll only while shown (`isShown`), and gently: 60 s by default, faster only while
  something is running and the window is focused (`window().active`).
- Colors from `theme()`. Open links with `openLink(cx, url)` from lib.js, never with
  `cx.open_url` directly. It opens only absolute `http`/`https` URLs and drops anything
  else, so the mods don't rely on Herdr to filter schemes.
- `herdr-app check mods/<name>` must pass.
