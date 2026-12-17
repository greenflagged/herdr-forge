"""forge.py's GitHub provider against a fake gh, in a throwaway HOME."""
import json, os, sqlite3, subprocess, sys, tempfile, time, unittest

from test_forge import FAKES, LONG, NOW, SCRIPT, check_cut, iso

P = ["github", "github.com", "acme/shop"]
UP = "up/proj"  # the upstream's name, the writes' last argument
DAY = 86400000
URL = "https://github.com/acme/shop"


def conn(nodes, more=False, cursor=None):
    return {"pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": nodes}


def repo(**fields):
    return {"out": {"data": {"repository": fields}}}


def pr(n, rollup="SUCCESS", **kw):
    return {"number": n, "title": f"PR {n}", "url": f"{URL}/pull/{n}", "isDraft": False, "mergeable": "MERGEABLE",
            "autoMergeRequest": None, "headRefName": f"b{n}", "baseRefName": "main", "headRefOid": f"sha{n}",
            "isCrossRepository": False, "author": {"login": "ann"}, "labels": {"nodes": [{"name": "bug"}]},
            "createdAt": iso(NOW - 3 * DAY), "updatedAt": iso(NOW - 3600000),
            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": rollup} if rollup else None}}]}, **kw}


def issue(n, labels=(), state="OPEN", **kw):
    return {"number": n, "databaseId": 1000 + n, "title": f"Issue {n}", "body": f"text {n}", "state": state,
            "url": f"{URL}/issues/{n}", "createdAt": iso(NOW - 10 * DAY), "updatedAt": iso(NOW - n * 60000),
            "closedAt": None, "labels": {"nodes": [{"name": l} for l in labels]}, "milestone": None,
            "assignees": {"nodes": []}, "author": {"login": "bo"}, "comments": {"totalCount": 2},
            "closedByPullRequestsReferences": {"totalCount": 1}, **kw}


def run(i, **kw):
    return {"id": i, "run_number": i - 100, "head_branch": "main", "head_sha": f"s{i}", "status": "completed",
            "conclusion": "success", "event": "push", "pull_requests": [], "updated_at": iso(NOW),
            "html_url": f"{URL}/actions/runs/{i}", "name": "CI", **kw}


def job(i, **kw):
    return {"id": i, "name": f"job {i}", "workflow_name": "CI", "status": "completed", "conclusion": "success",
            "started_at": iso(NOW - 90000), "completed_at": iso(NOW), "created_at": iso(NOW - 100000),
            "html_url": f"{URL}/actions/runs/1/job/{i}", "labels": ["ubuntu-latest"], "runner_id": None,
            "runner_name": None, **kw}


def gdep(i, sha, at, env="production"):
    return {"id": i, "sha": sha, "ref": "main", "environment": env, "created_at": iso(at)}


def status(state, at):
    return {"state": state, "created_at": iso(at)}


def gh_parent(name="up/proj", id=9):
    """The fork probe: this repository forks from `name` (repository id `id`)."""
    o, n = name.split("/")
    return [r"isFork", repo(isFork=True, parent={"databaseId": id, "owner": {"login": o}, "name": n})]


def there(at="up/proj", id=9, **fields):
    """The parent as the upstream queries see it: its id and current name."""
    return {"databaseId": id, "nameWithOwner": at, **fields}


def gh_search(nodes, at="up/proj", id=9, q=None, viewer="ann"):
    """The upstream list's search; q: route only the search for `repo:<q>`."""
    return [r"search\(query:\$q" + (f".*repo:{q} " if q else ""), {"out": {"data": {
        "viewer": {"login": viewer}, "repository": there(at, id), "search": {"nodes": nodes}}}}]


def gh_mine(author="ann", viewer="ann", at="up/proj", id=9, o=None):
    """The write's check; o: route only the query on that owner."""
    return [r"pullRequest\(number:\$i\)\{id author" + (f".*-f o={o} " if o else ""), {"out": {"data": {
        "viewer": {"login": viewer},
        "repository": there(at, id, pullRequest={"id": "PR_id", "author": {"login": author} if author else None})}}}]


UP_PR = {"id": "PR_id", "number": 34, "title": "Add Windows support", "url": "https://github.com/up/proj/pull/34",
         "state": "OPEN", "isDraft": False, "body": "body text", "author": {"login": "ann"},
         "baseRefName": "main", "headRefName": "fix/win", "createdAt": iso(NOW - 3 * DAY), "updatedAt": iso(NOW - 3600000),
         "comments": {"nodes": [{"id": "C1", "author": {"login": "bo"}, "body": "looks good", "createdAt": iso(NOW - 7200000)}]},
         "reviews": {"nodes": [{"author": {"login": "sean"}, "state": "CHANGES_REQUESTED", "body": "fix it",
                                "submittedAt": iso(NOW - 3600000)}]}}


def gh_show(at="up/proj", id=9):
    """The conversation (UPR_Q)."""
    return [r"pullRequest\(number:\$i\)\{ id number", {"out": {"data": {
        "viewer": {"login": "ann"}, "repository": there(at, id, pullRequest=UP_PR)}}}]


# gh's answer for a repository that isn't there: partial data (viewer), the error, exit 1.
MISSING = {"out": {"data": {"viewer": {"login": "ann"}, "repository": None},
                   "errors": [{"type": "NOT_FOUND", "message": "Could not resolve to a Repository with the name 'up/proj'."}]},
           "exit": 1, "stderr": "gh: Could not resolve to a Repository with the name 'up/proj'."}


GENVS = r"repos/acme/shop/environments\?per_page=100$"
ALL_DEPS = r"repos/acme/shop/deployments\?per_page=100$"
PDEPS = r"deployments\?environment=production&per_page=10$"
PROD_ONLY = [[GENVS, {"out": {"total_count": 1, "environments": [{"name": "production"}]}}], [ALL_DEPS, {"out": []}]]


class GitHub(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.fake = os.path.join(self.home, "fake")
        os.makedirs(self.fake)
        self.routes([])

    def tearDown(self):
        self.tmp.cleanup()

    def routes(self, routes):
        with open(os.path.join(self.fake, "routes.json"), "w") as f:
            json.dump(routes, f)

    def calls(self):
        try:
            with open(os.path.join(self.fake, "calls.log")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def run_forge(self, *args, **extra):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "HERDR_FORGE_BIN": FAKES, "FAKE_GLAB": self.fake, **extra}
        r = subprocess.run([sys.executable, "-I", SCRIPT, *map(str, args)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    # -- request-state, pipeline-status: fresh, uncached reads --

    def test_request_state_in_gitlabs_words(self):
        for answer, state in (({"state": "open", "merged_at": None}, "opened"),
                              ({"state": "closed", "merged_at": None}, "closed"),
                              ({"state": "closed", "merged_at": "2026-12-01T00:00:00Z"}, "merged")):
            self.routes([[r"api --hostname github.com repos/acme/shop/pulls/12$", {"out": {"number": 12, **answer}}]])
            self.assertEqual(self.run_forge("request-state", *P, 12), {"iid": 12, "state": state}, answer)
        self.assertEqual(len(self.calls()), 3, "never cached")
        self.routes([[r"pulls/12$", {"out": {"number": 13, "state": "open"}}]])
        self.assertIn("not with pull request 12", self.run_forge("request-state", *P, 12)["error"])
        self.routes([[r"pulls/12$", {"out": {"number": 12, "state": "draft"}}]])
        self.assertIn("isn't a plain word", self.run_forge("request-state", *P, 12)["error"])

    def test_pipeline_status_is_one_workflow_run_by_id(self):
        self.routes([[r"api --hostname github.com repos/acme/shop/actions/runs/900$",
                      {"out": {"id": 900, "run_number": 4, "status": "completed", "conclusion": "cancelled"}}]])
        self.assertEqual(self.run_forge("pipeline-status", *P, 900), {"id": 900, "status": "canceled"})
        self.routes([[r"actions/runs/900$", {"out": {"id": 900, "status": "in_progress", "conclusion": None}}]])
        self.assertEqual(self.run_forge("pipeline-status", *P, 900)["status"], "running")
        self.routes([[r"actions/runs/900$", {"out": {"id": 4, "status": "completed", "conclusion": "success"}}]])
        self.assertIn("not with workflow run 900", self.run_forge("pipeline-status", *P, 900)["error"])
        self.assertIn("whole number above 0", self.run_forge("pipeline-status", *P, "0")["error"])

    def sync_issues(self, issues):
        self.routes([[r"issues\(first:100,after:\$after,orderBy", repo(issues=conn(issues))],
                     [r"repos/acme/shop/labels", {"out": [{"name": "bug", "color": "d73a4a", "description": ""}]}],
                     [r"milestones\?state=open", {"out": [{"number": 3, "title": "v1", "due_on": "2026-11-01T07:00:00Z"}]}],
                     [r"nodes\{number\}", repo(issues=conn([{"number": i["number"]} for i in issues]))]])
        out = self.run_forge("sync", *P, 0, 1)
        self.assertIsNone(out["error"])
        return out

    # -- pull requests --

    def test_pull_requests_carry_their_checks(self):
        self.routes([
            [r"isFork", repo(isFork=False, parent=None)],
            [r"pullRequests\(states:OPEN", repo(pullRequests=conn([
                pr(7), pr(8, rollup="FAILURE", mergeable="CONFLICTING", isDraft=True, isCrossRepository=True,
                          autoMergeRequest={"enabledAt": iso(NOW)}),
                pr(9, rollup=None)]))]])
        out = self.run_forge("requests", *P, 60, 0)
        self.assertIsNone(out["error"])
        a, b, c = out["requests"]
        self.assertEqual((a["iid"], a["source"], a["sha"], a["labels"], a["conflicts"]), (7, "b7", "sha7", ["bug"], False))
        self.assertEqual(a["ci"], {"id": None, "status": "success", "url": f"{URL}/pull/7/checks", "updated_ms": a["updated_ms"]})
        self.assertTrue(b["conflicts"] and b["draft"] and b["fork"] and b["auto_merge"])
        self.assertEqual(b["ci"]["status"], "failed")
        self.assertIsNone(c["ci"], "no checks at all")
        self.assertEqual(out["upstream"], {"repo": None, "requests": []}, "not a fork: no upstream list")
        self.assertEqual(len(self.calls()), 2, "the PRs and the fork probe; the checks come with the PRs")

    def test_upstream_lists_my_open_prs_on_the_project_the_fork_came_from(self):
        self.routes([
            gh_parent(),
            # The local list (our fork): PRs into the fork, none ours.
            [r"pullRequests\(states:OPEN.*-f o=acme -f n=shop$", repo(pullRequests=conn([]))],
            # The parent, searched for mine: ours (ann), someone else's, and a hit that isn't a PR.
            gh_search([pr(5), pr(6, author={"login": "bo"}), {}]),
        ])
        out = self.run_forge("requests", *P, 0, 0)
        self.assertIsNone(out["error"])
        self.assertIsNone(out["upstream_error"])
        self.assertEqual(out["upstream"]["repo"], "up/proj")
        r, = out["upstream"]["requests"]
        self.assertEqual((r["iid"], r["source"], r["author"]), (5, "b5", "ann"))
        self.assertEqual(r["ci"]["status"], "success", "the check rollup comes with the PR")
        self.assertTrue(any("repo:up/proj is:pr is:open author:@me" in c for c in self.calls()))
        self.run_forge("requests", *P, 0, 0)
        self.assertEqual(sum("isFork" in c for c in self.calls()), 1, "the parent is kept a day")
        self.run_forge("requests", *P, 0, 1)
        self.assertEqual(sum("isFork" in c for c in self.calls()), 2, "a forced read asks again")

    def test_a_fork_whose_parent_isnt_visible_isnt_taken_for_not_a_fork(self):
        self.routes([[r"isFork", repo(isFork=True, parent=None)],
                     [r"pullRequests\(states:OPEN", repo(pullRequests=conn([]))]])
        out = self.run_forge("requests", *P, 0, 0)
        self.assertIn("isn't visible", out["upstream_error"])
        self.run_forge("requests", *P, 0, 0)
        self.assertEqual(sum("isFork" in c for c in self.calls()), 2, "nothing was stored")

    def test_upstream_list_follows_a_renamed_parent(self):
        local = [r"pullRequests\(states:OPEN", repo(pullRequests=conn([]))]
        self.routes([gh_parent(), gh_search([pr(5)]), gh_show(), local])
        self.run_forge("requests", *P, 0, 0)
        self.run_forge("upstream-show", *P, 34, 0, 0)  # a cached conversation on up/proj
        # Search on the old name is silent about the move; repository() names the new one.
        moved = gh_search([], at="new/proj", q="up/proj")
        self.routes([moved, gh_parent("new/proj"), gh_search([pr(5)], at="new/proj", q="new/proj"),
                     gh_show(at="new/proj"), local])
        out = self.run_forge("requests", *P, 0, 0)
        self.assertIsNone(out["upstream_error"])
        self.assertEqual(out["upstream"]["repo"], "new/proj")
        self.assertEqual([r["iid"] for r in out["upstream"]["requests"]], [5])
        self.assertEqual(sum("isFork" in c for c in self.calls()), 2)
        self.assertTrue(any("repo:new/proj" in c for c in self.calls()))
        n = sum("pullRequest(number:$i){ id number" in c for c in self.calls())
        self.run_forge("upstream-show", *P, 34, 3600, 0)
        self.assertEqual(sum("pullRequest(number:$i){ id number" in c for c in self.calls()), n + 1,
                         "the old parent's conversation was dropped")
        # The same parent again: it stays an error.
        self.routes([gh_search([], at="new/proj", q="new/proj", id=9 + 1), gh_parent("new/proj"), local])
        out = self.run_forge("requests", *P, 0, 0)
        self.assertIn("isn't there any more", out["upstream_error"], "a name reused by another repository")
        self.assertEqual(sum("isFork" in c for c in self.calls()), 3)

    def test_upstream_list_when_the_retry_on_a_new_parent_fails(self):
        local = [r"pullRequests\(states:OPEN", repo(pullRequests=conn([]))]
        self.routes([gh_parent(), gh_search([pr(5)]), local])
        self.run_forge("requests", *P, 0, 0)
        self.routes([gh_search([], at="new/proj", q="up/proj"), gh_parent("new/proj"),
                     [r"search\(query:\$q.*repo:new/proj", {"err": "HTTP 502"}], local])
        out = self.run_forge("requests", *P, 0, 0)
        self.assertTrue(out["upstream_error"])
        # Nothing stored for the new parent: a later read, well inside maxAge, asks again.
        self.routes([gh_parent("new/proj"), gh_search([pr(7)], at="new/proj", q="new/proj"), local])
        n = len(self.calls())
        out = self.run_forge("requests", *P, 3600, 0)
        self.assertTrue(any("repo:new/proj" in c for c in self.calls()[n:]))
        self.assertEqual((out["upstream"]["repo"], [r["iid"] for r in out["upstream"]["requests"]]), ("new/proj", [7]))

    def test_an_upstream_prs_conversation_and_the_writes_its_author_makes(self):
        self.routes([
            gh_parent(), gh_mine(), gh_show(),
            [r"repos/up/proj/issues/34/comments", {"out": {"id": 1}}],
            [r"repos/up/proj/pulls/34", {"out": {"state": "closed"}}],
            [r"markPullRequestReadyForReview", {"out": {"data": {"markPullRequestReadyForReview": {"pullRequest": {"id": "PR_id"}}}}}],
            [r"convertPullRequestToDraft", {"out": {"data": {"convertPullRequestToDraft": {"pullRequest": {"id": "PR_id"}}}}}],
        ])
        out = self.run_forge("upstream-show", *P, 34, 0, 1)
        self.assertIsNone(out["error"])
        self.assertEqual(out["repo"], "up/proj")
        self.assertEqual((out["pr"]["iid"], out["pr"]["state"], out["pr"]["target"]), (34, "open", "main"))
        self.assertEqual([(c["author"], c["kind"]) for c in out["comments"]], [("bo", "comment"), ("sean", "review")])
        self.assertEqual(out["comments"][1]["state"], "changes_requested")
        out = self.run_forge("upstream-comment", *P, 34, "thanks", UP)
        self.assertIs(out["written"], True)
        self.assertEqual(out["pr"]["iid"], 34)
        self.assertTrue(any("repos/up/proj/issues/34/comments" in c and "thanks" in c for c in self.calls()))
        out = self.run_forge("upstream-state", *P, 34, "close", "Up/Proj")
        self.assertIs(out["written"], True)
        self.assertTrue(any("repos/up/proj/pulls/34" in c and '"state": "closed"' in c for c in self.calls()))
        self.run_forge("upstream-ready", *P, 34, "1", UP)
        self.assertTrue(any("markPullRequestReadyForReview" in c and "id=PR_id" in c for c in self.calls()))
        self.run_forge("upstream-ready", *P, 34, "0", UP)
        self.assertTrue(any("convertPullRequestToDraft" in c for c in self.calls()))

    def test_upstream_writes_are_refused_unless_i_opened_the_request(self):
        cases = {"someone else's": gh_mine(author="bo"), "another account now": gh_mine(viewer="bo"),
                 "no author": gh_mine(author=None)}
        for name, mine in cases.items():
            with self.subTest(name):
                self.tearDown(); self.setUp()
                self.routes([gh_parent(), mine, gh_show()])
                for cmd, arg in (("upstream-comment", "hi"), ("upstream-state", "close"), ("upstream-ready", "0")):
                    out = self.run_forge(cmd, *P, 34, arg, UP)
                    self.assertIn("only its author", out["error"])
                    self.assertIs(out["written"], False)
                self.assertFalse(any("-X" in c or "mutation(" in c for c in self.calls()), "nothing was written")

    def test_upstream_writes_fail_closed_and_compare_logins_ignoring_case(self):
        self.routes([gh_parent(), [r"pullRequest\(number:\$i\)\{id author", {"out": {"data": {
            "viewer": {"login": "ann"}, "repository": there(pullRequest=None)}}}]])
        out = self.run_forge("upstream-comment", *P, 34, "hi", UP)
        self.assertIn("not found", out["error"])
        self.assertIs(out["written"], False)
        self.routes([gh_parent(), gh_mine(viewer="Ann"), gh_show(),
                     [r"repos/up/proj/issues/34/comments", {"out": {"id": 1}}]])
        self.assertIs(self.run_forge("upstream-comment", *P, 34, "hi", UP)["written"], True)

    def test_upstream_write_answers_say_what_is_known(self):
        self.routes([gh_parent(), gh_mine(), gh_show(),
                     [r"repos/up/proj/issues/34/comments", {"out": []}],
                     [r"repos/up/proj/pulls/34", {"out": {"state": "open"}}]])
        for cmd, arg in (("upstream-comment", "hi"), ("upstream-state", "close")):
            out = self.run_forge(cmd, *P, 34, arg, UP)
            self.assertIn("not with what was written", out["error"])
            self.assertNotIn("written", out)
        self.routes([gh_parent(), gh_mine(), [r"repos/up/proj/issues/34/comments", {"err": "HTTP 500"}]])
        out = self.run_forge("upstream-comment", *P, 34, "hi", UP)
        self.assertTrue(out["error"])
        self.assertNotIn("written", out)
        # Written; the re-read failed.
        self.routes([gh_parent(), gh_mine(), [r"pullRequest\(number:\$i\)\{ id number", {"err": "HTTP 502"}],
                     [r"repos/up/proj/issues/34/comments", {"out": {"id": 1}}]])
        out = self.run_forge("upstream-comment", *P, 34, "hi", UP)
        self.assertIs(out["written"], True)
        self.assertIsNone(out["pr"])
        self.assertTrue(out["error"])

    def test_upstream_writes_refuse_a_renamed_parent_until_sent_its_new_name(self):
        self.routes([gh_parent(), gh_search([])])
        self.run_forge("requests", *P, 0, 0)  # remembers up/proj, 9
        self.routes([
            gh_mine(at="new/proj", o="up"), gh_mine(o="new", at="new/proj"), gh_parent("new/proj"),
            gh_show(at="new/proj"),
            [r"repos/new/proj/issues/34/comments", {"out": {"id": 1}}]])
        # Sent with the old name (a dialog opened before the rename): looked up again, then refused.
        out = self.run_forge("upstream-comment", *P, 34, "hi", UP)
        self.assertIs(out["written"], False)
        self.assertIn("is now new/proj", out["error"])
        self.assertFalse(any("-X" in c for c in self.calls()))
        # With the name the list now shows, it is written there.
        out = self.run_forge("upstream-comment", *P, 34, "hi", "new/proj")
        self.assertIs(out["written"], True)
        self.assertEqual(out["repo"], "new/proj")
        writes = [c for c in self.calls() if "-X" in c]
        self.assertEqual(len(writes), 1)
        self.assertIn("repos/new/proj/issues/34/comments", writes[0])

    def test_an_iid_is_not_carried_over_to_another_upstream(self):
        def replaced():
            self.tearDown(); self.setUp()
            self.routes([gh_parent(), gh_search([])])
            self.run_forge("requests", *P, 0, 0)  # remembers up/proj, 9
            self.routes([
                [r"pullRequest\(number:\$i\).*-f o=up -f n=proj", MISSING],
                gh_parent("other/proj", 5), gh_mine(at="other/proj", id=5, o="other"), gh_show(at="other/proj", id=5)])
        replaced()
        out = self.run_forge("upstream-show", *P, 34, 0, 1)
        self.assertIsNone(out["pr"])
        self.assertIn("is now other/proj", out["error"])
        self.assertFalse(any("-f o=other" in c for c in self.calls()), "#34 there is another request")
        replaced()
        out = self.run_forge("upstream-comment", *P, 34, "hi", UP)
        self.assertIs(out["written"], False)
        self.assertIn("is now other/proj", out["error"])
        self.assertFalse(any("-X" in c or "-f o=other" in c for c in self.calls()))
        # The cache now holds other/proj. With the name the dialog means: refused before any call.
        n = len(self.calls())
        out = self.run_forge("upstream-comment", *P, 34, "hi", "up/proj")
        self.assertIs(out["written"], False)
        self.assertEqual(len(self.calls()), n)
        # Without the name every write refuses before any call.
        out = self.run_forge("upstream-ready", *P, 34, "1")
        self.assertIs(out["written"], False)
        self.assertIn("upstream's name is missing", out["error"])
        self.assertEqual(len(self.calls()), n)

    def test_upstream_show_notices_a_parent_that_is_gone(self):
        self.routes([gh_parent(), [r"pullRequest\(number:\$i\)", MISSING]])
        out = self.run_forge("upstream-show", *P, 34, 0, 1)
        self.assertIn("isn't there any more", out["error"])
        self.assertEqual(sum("isFork" in c for c in self.calls()), 2, "looked up again")

    def test_upstream_writes_are_refused_for_a_repository_that_is_not_a_fork(self):
        self.routes([[r"isFork", repo(isFork=False, parent=None)]])
        out = self.run_forge("upstream-comment", *P, 1, "hi", UP)
        self.assertIn("isn't a fork", out["error"])
        self.assertIs(out["written"], False)
        self.assertEqual([], [c for c in self.calls() if "up/proj" in c], "nothing was written")

    def test_merged_pull_requests_carry_their_merge_commits_checks(self):
        now = time.time() * 1000
        def merged(n, at, commit):
            return {**pr(n), "mergedAt": iso(at), "mergeCommit": commit}
        self.routes([[r"pullRequests\(states:MERGED", repo(pullRequests=conn([
            merged(7, now - 3600000, {"oid": "m7", "statusCheckRollup": {"state": "PENDING"}}),
            merged(8, now - 600000, {"oid": "m8", "statusCheckRollup": None}),
            merged(9, now - 30 * DAY, {"oid": "m9", "statusCheckRollup": None})]))]])
        out = self.run_forge("merged", *P, 60, 0)
        self.assertIsNone(out["error"])
        b, a = out["merged"]
        self.assertEqual((a["iid"], a["merge_sha"], a["head_sha"], a["source"]), (7, "m7", "sha7", "b7"))
        self.assertEqual((a["ci"]["status"], a["ci"]["url"]), ("running", f"{URL}/commit/m7"))
        self.assertIsNone(b["ci"], "no checks on the merge commit")
        self.assertEqual(len(out["merged"]), 2, "a month-old merge is left out")

    def test_pull_requests_and_merged_carry_their_cleaned_capped_body_as_description(self):
        now = time.time() * 1000
        self.routes([
            [r"viewer\{login\}", {"out": {"data": {"viewer": {"login": "ann"},
                                                   "repository": {"isFork": False, "parent": None}}}}],
            [r"pullRequests\(states:MERGED", repo(pullRequests=conn([
                {**pr(6), "mergedAt": iso(now - 3600000), "body": "Bead: hf-3\u200b",
                 "mergeCommit": {"oid": "m6", "statusCheckRollup": None}},
                {**pr(5), "mergedAt": iso(now - 7200000), "body": None,
                 "mergeCommit": {"oid": "m5", "statusCheckRollup": None}},
                {**pr(4), "mergedAt": iso(now - 10800000), "body": LONG,
                 "mergeCommit": {"oid": "m4", "statusCheckRollup": None}}]))],
            [r"pullRequests\(states:OPEN", repo(pullRequests=conn([
                pr(7, body="Fix it\x1b[2J\n\nBead: hf-12\tdone"), pr(8, body=None), pr(9, body="y" * 4500),
                pr(10, body="z" * 4000), pr(11, body=LONG)]))]])
        a, b, c, d, e = self.run_forge("requests", *P, 60, 0)["requests"]
        self.assertEqual((a["description"], a["description_cut"]), ("Fix it[2J\n\nBead: hf-12\tdone", False),
                         "control characters gone, newlines and tabs kept")
        self.assertEqual((b["description"], b["description_cut"]), ("", False))
        check_cut(self, c, "y" * 4500, line_start=False)
        self.assertEqual((d["description"], d["description_cut"]), ("z" * 4000, False), "exactly the cap isn't cut")
        check_cut(self, e, LONG)
        self.assertTrue(e["description"].endswith("\nCloses #12\nBead: hf-9"), "the machine lines at the end survive")
        self.assertTrue(any("updatedAt body commits" in c for c in self.calls()), "the open query asks for body")
        merged = {r["iid"]: r for r in self.run_forge("merged", *P, 60, 0)["merged"]}
        self.assertEqual((merged[6]["description"], merged[6]["description_cut"]), ("Bead: hf-3", False))
        self.assertEqual((merged[5]["description"], merged[5]["description_cut"]), ("", False), "no description: empty")
        check_cut(self, merged[4], LONG)
        self.assertTrue(any("author{login} body mergeCommit" in c for c in self.calls()), "the merged query asks for body")

    def test_order_asks_compare_for_how_far_behind(self):
        nodes = [{"number": 7, "headRefOid": "sha7", "baseRefName": "main", "mergeStateStatus": "BEHIND",
                  "files": {"totalCount": 1, "nodes": [{"path": "a.py"}]}},
                 {"number": 9, "headRefOid": "sha9", "baseRefName": "main", "mergeStateStatus": "CLEAN",
                  "files": {"totalCount": 0, "nodes": []}}]
        self.routes([[r"pullRequests\(states:OPEN,first:50,\s*orderBy:\{field:UPDATED_AT,direction:DESC\}\)\{nodes\{number headRefOid", repo(pullRequests=conn(nodes))],
                     [r"pullRequests\(states:OPEN", repo(pullRequests=conn([pr(7)]))],
                     [r"compare/main\.\.\.sha7", {"out": {"behind_by": 4}}]])
        out = self.run_forge("order", *P, 60, 0)
        self.assertIsNone(out["error"])
        self.assertEqual(out["requests"], {"7": {"sha": "sha7", "behind": 4, "rebase": True, "files": ["a.py"]}},
                         "only open PRs the list shows")
        self.assertEqual(out["targets"], [], "no migration pattern: no folders listed")

    def test_merge_uses_a_method_the_repo_allows(self):
        self.routes([[r"-X PUT .*repos/acme/shop/pulls/7/merge", {"out": {"merged": True, "message": "Pull Request successfully merged"}}],
                     [r"mergeCommitAllowed", repo(mergeCommitAllowed=False, squashMergeAllowed=True, rebaseMergeAllowed=True)]])
        out = self.run_forge("merge", *P, 7, "sha7")
        self.assertEqual(out, {"ok": True, "text": "Pull Request successfully merged"})
        body = json.loads(self.calls()[-1].split(" <<< ")[1])
        self.assertEqual(body, {"merge_method": "squash", "sha": "sha7"})

    def test_merge_waits_for_required_checks_with_auto_merge(self):
        self.routes([[r"-X PUT", {"err": 'gh: Required status check "build" is expected. (HTTP 405)'}],
                     [r"repos/acme/shop/pulls/7$", {"out": {"node_id": "PR_x"}}],
                     [r"enablePullRequestAutoMerge", {"out": {"data": {"enablePullRequestAutoMerge": {"clientMutationId": None}}}}],
                     [r"mergeCommitAllowed", repo(mergeCommitAllowed=True)]])
        out = self.run_forge("merge", *P, 7, "sha7")
        self.assertEqual(out["text"], "Set to merge when checks pass")
        last = self.calls()[-1]
        for part in ["id=PR_x", "m=MERGE", "sha=sha7"]:
            self.assertIn(part, last)

    def test_merge_reports_other_refusals(self):
        self.routes([[r"-X PUT", {"err": "gh: Pull Request is not mergeable (HTTP 405)"}], [r"mergeCommitAllowed", repo(mergeCommitAllowed=True)]])
        self.assertIn("not mergeable", self.run_forge("merge", *P, 7, "sha7")["error"])
        self.assertFalse(any("enablePullRequestAutoMerge" in c for c in self.calls()))

    # -- deployments --

    def merged_cache(self, *rows, extra=()):
        """Caches `merged` with (number, merge oid, merged_ms) rows."""
        self.routes([[r"pullRequests\(states:MERGED", repo(pullRequests=conn([
            {**pr(n), "mergedAt": iso(at), "mergeCommit": {"oid": oid, "statusCheckRollup": None}} for n, oid, at in rows]))],
            *extra])
        self.assertIsNone(self.run_forge("merged", *P, 600, 1)["error"])

    def test_deployment_statuses_say_which_deployments_count(self):
        now = time.time() * 1000
        self.merged_cache((1, "m1", now - 3 * 3600000), extra=[*PROD_ONLY,
            [PDEPS, {"out": [gdep(5, "d5", now - 3600000), gdep(6, "d6", now - 3500000), gdep(7, "d7", now - 3400000)]}],
            [r"deployments/5/statuses", {"out": [status("inactive", now - 60000), status("success", now - 3000000),
                                                  status("in_progress", now - 3300000)]}],
            [r"deployments/6/statuses", {"out": [status("failure", now - 3000000)]}],
            [r"deployments/7/statuses", {"out": [status("in_progress", now - 3000000)]}],
            [r"compare/m1\.\.\.d5\?per_page=1", {"out": {"status": "ahead"}}]])
        out = self.run_forge("deployments", *P, 60, 0)
        self.assertIsNone(out["error"])
        self.assertEqual((out["environment"], out["deploys"]), ("production", True))
        self.assertEqual(out["url"], f"{URL}/deployments/activity_log?environments_filter=production")
        self.assertEqual(out["live"], {"m1": {"sha": "d5", "at_ms": int((now - 3000000) // 1000 * 1000)}},
                         "a superseded success still counts, from when it succeeded")
        self.assertEqual(out["latest"]["sha"], "d5", "the newest successful one")
        self.assertFalse(any("compare/m1...d6" in c or "compare/m1...d7" in c for c in self.calls()))
        n = len(self.calls())
        self.run_forge("deployments", *P, 0, 0)
        asked = [c for c in self.calls()[n:] if "statuses" in c]
        self.assertEqual(len(asked), 1, "settled ones, failed included, aren't asked again")
        self.assertIn("deployments/7/statuses", asked[0])

    def test_a_deployment_with_no_outcome_after_a_day_is_asked_hourly(self):
        now = time.time() * 1000
        routes = [*PROD_ONLY, [PDEPS, {"out": [gdep(8, "m1", now - 2 * DAY), gdep(9, "d9", now - 2 * DAY + 1000)]}],
                  [r"deployments/8/statuses", {"out": [status("waiting", now - 2 * DAY)]}],
                  [r"deployments/9/statuses", {"out": []}]]
        self.merged_cache((1, "m1", now - 3 * DAY), extra=routes)
        out = self.run_forge("deployments", *P, 60, 0)
        self.assertEqual((out["live"], out["latest"]), ({}, None))
        n = len(self.calls())
        self.run_forge("deployments", *P, 0, 0)
        self.assertFalse(any("statuses" in c for c in self.calls()[n:]), "not again within the hour")
        db = sqlite3.connect(os.path.join(self.home, ".local/share/herdr-forge/github.com/acme__shop.db"))
        self.addCleanup(db.close)
        k, raw = db.execute("SELECT k, json FROM cache WHERE k LIKE 'deployments:production@%'").fetchone()
        data = json.loads(raw)
        self.assertEqual(sorted(data["_seen"]), ["8", "9"])
        data["_seen"] = {i: {"next": 0} for i in data["_seen"]}
        db.execute("UPDATE cache SET json=? WHERE k=?", (json.dumps(data), k))
        db.commit()
        self.routes([*routes[:3], [r"deployments/8/statuses", {"out": [status("success", now - 60000)]}],
                     [r"deployments/9/statuses", {"out": []}]])
        out = self.run_forge("deployments", *P, 0, 0)
        self.assertIn("m1", out["live"], "a late approval still counts")

    def test_compare_says_whether_a_deployment_holds_the_merge(self):
        now = time.time() * 1000
        rows = [(1, "m1", now - 4 * 3600000), (2, "m2", now - 3 * 3600000), (3, "m3", now - 2 * 3600000)]
        self.merged_cache(*rows, extra=[*PROD_ONLY, [PDEPS, {"out": [gdep(5, "d5", now - 3600000)]}],
            [r"deployments/5/statuses", {"out": [status("success", now - 3500000)]}],
            [r"compare/m1\.\.\.d5", {"out": {"status": "identical"}}],
            [r"compare/m2\.\.\.d5", {"out": {"status": "behind"}}],
            [r"compare/m3\.\.\.d5", {"out": {"status": "diverged"}}]])
        self.assertEqual(list(self.run_forge("deployments", *P, 60, 0)["live"]), ["m1"])

    def test_environments_come_from_the_list_and_from_deployments(self):
        now = time.time() * 1000
        self.routes([[GENVS, {"out": {"total_count": 1, "environments": [{"name": "staging"}]}}],
                     [ALL_DEPS, {"out": [gdep(1, "x", now, env="production")]}],
                     # Oldest first: the order isn't relied on.
                     [PDEPS, {"out": [gdep(3, "old", now - 7200000), gdep(4, "new", now - 60000)]}],
                     [r"deployments/3/statuses", {"out": [status("success", now - 7000000)]}],
                     [r"deployments/4/statuses", {"out": [status("success", now - 50000)]}]])
        out = self.run_forge("deployments", *P, 60, 0)
        self.assertEqual((out["environment"], out["latest"]["sha"]), ("production", "new"))
        self.assertFalse(any("environments/production" in c for c in self.calls()), "already known")

    def test_a_long_environment_list_looks_production_up_by_name(self):
        now = time.time() * 1000
        listed = [[GENVS, {"out": {"total_count": 150, "environments": [{"name": "staging"}]}}], [ALL_DEPS, {"out": []}]]
        self.routes([*listed, [r"environments/production$", {"out": {"name": "production"}}],
                     [PDEPS, {"out": [gdep(4, "d4", now - 60000)]}],
                     [r"deployments/4/statuses", {"out": [status("success", now - 50000)]}]])
        out = self.run_forge("deployments", *P, 60, 0)
        self.assertEqual((out["environment"], out["deploys"]), ("production", True))
        self.tmp.cleanup(); self.setUp()
        self.routes([*listed, [r"environments/(production|prod|live)$", {"err": "gh: Not Found (HTTP 404)"}],
                     [r"deployments\?environment=\w+&per_page=1$", {"out": []}]])
        out = self.run_forge("deployments", *P, 60, 0)
        self.assertEqual((out["environment"], out["deploys"], out["error"]), (None, False, None),
                         "capped, but no production-like name exists and GitHub has no tier fallback: complete")
        self.tmp.cleanup(); self.setUp()
        # Not capped, and nothing production-like: no deploy step.
        self.routes([[GENVS, {"out": {"total_count": 1, "environments": [{"name": "staging"}]}}], [ALL_DEPS, {"out": []}],
                     [r"environments/(production|prod|live)$", {"err": "gh: Not Found (HTTP 404)"}],
                     [r"deployments\?environment=\w+&per_page=1$", {"out": []}]])
        self.assertEqual(self.run_forge("deployments", *P, 60, 0)["deploys"], False)

    def test_a_pair_github_cant_compare_is_asked_again(self):
        now = time.time() * 1000
        self.merged_cache((1, "m1", now - 3 * 3600000), extra=[*PROD_ONLY, [PDEPS, {"out": [gdep(5, "d5", now - 3600000)]}],
            [r"deployments/5/statuses", {"out": [status("success", now - 3500000)]}],
            [r"compare/m1", {"err": "gh: Not Found (HTTP 404)"}]])
        out = self.run_forge("deployments", *P, 60, 0)
        self.assertEqual((out["error"], out["live"]), (None, {}))
        n = len(self.calls())
        self.run_forge("deployments", *P, 0, 0)
        self.assertEqual(sum("compare/m1" in c for c in self.calls()[n:]), 1)

    # -- CI --

    # -- summary --

    def summary_routes(self, runs=None, deploys=None, issues=7):
        now = time.time() * 1000
        if runs is None:
            runs = [run(301, event="pull_request", pull_requests=[{"number": 4}]), run(300, name="Deploy")]
        if deploys is None:
            deploys = [{"commitOid": "f1", "ref": {"name": "main"}, "latestStatus": {"state": "FAILURE", "createdAt": iso(now)}},
                       {"commitOid": "d9", "ref": None, "latestStatus": {"state": "SUCCESS", "createdAt": iso(now - 60000)}}]
        return [[r"defaultBranchRef", repo(defaultBranchRef={"name": "main"}, issues={"totalCount": issues},
                                           pullRequests={"totalCount": 2})],
                [r"actions/runs\?branch=main&per_page=10$", {"out": {"workflow_runs": runs}}],
                *PROD_ONLY,
                [r"deployments\(environments:\[\$e\].*-f e=production -F k=10", repo(deployments={"nodes": deploys})]]

    def test_summary_counts_issues_without_pull_requests_in_one_run(self):
        now = time.time() * 1000
        self.routes(self.summary_routes())
        out = self.run_forge("summary", *P, 600, 0)
        self.assertIsNone(out["error"])
        s = out["summary"]
        self.assertEqual((s["default_branch"], s["issues"], s["requests"], s["unread"]),
                         ("main", {"open": 7}, {"open": 2, "capped": False}, []))
        self.assertEqual((s["pipeline"]["id"], s["pipeline"]["name"], s["pipeline"]["source"]), (300, "Deploy", "push"),
                         "a pull request's run on the branch is skipped")
        self.assertEqual(s["deployment"], {"environment": "production", "sha": "d9", "ref": None,
                                           "at_ms": int((now - 60000) // 1000 * 1000),
                                           "url": f"{URL}/deployments/activity_log?environments_filter=production"})
        self.assertFalse(any("statuses" in c for c in self.calls()), "no per-deployment status calls")
        self.assertEqual(len(self.calls()), 5, "core, runs, two for the environment list, the deployment")

    def test_summary_says_it_cant_tell_from_a_full_page_with_no_answer(self):
        full = [run(400 + i, event="pull_request") for i in range(10)]
        failed = [{"commitOid": f"f{i}", "ref": None, "latestStatus": {"state": "FAILURE", "createdAt": iso(NOW)}}
                  for i in range(10)]
        self.routes(self.summary_routes(runs=full, deploys=failed))
        s = self.run_forge("summary", *P, 600, 0)["summary"]
        self.assertEqual((s["pipeline"], s["deployment"], s["unread"]), (None, None, ["pipeline", "deployment"]))
        # A short page with nothing: none.
        self.tmp.cleanup(); self.setUp()
        self.routes(self.summary_routes(runs=full[:3], deploys=failed[:3]))
        s = self.run_forge("summary", *P, 600, 0)["summary"]
        self.assertEqual((s["pipeline"], s["deployment"], s["unread"]), (None, None, []))

    def test_workflow_runs_and_jobs(self):
        self.routes([[r"actions/runs\?per_page=20", {"out": {"workflow_runs": [
            run(201, status="in_progress", conclusion=None, event="pull_request", pull_requests=[{"number": 12}]),
            run(202, conclusion="cancelled", event="schedule"),
            run(203, status="queued", conclusion=None, event="pull_request", head_branch="fork-branch")]}}],
            [r"actions/runs/201/jobs", {"out": {"jobs": [job(2, conclusion="failure"), job(1, status="in_progress", conclusion=None, completed_at=None)]}}]])
        a, b, c = self.run_forge("pipelines", *P, 60, 0)["pipelines"]
        self.assertEqual((a["ref"], a["status"], a["source"], a["iid"], a["name"]), ("#12", "running", "request", 101, "CI"))
        self.assertEqual((b["ref"], b["status"], b["source"]), ("main", "canceled", "schedule"))
        self.assertEqual((c["ref"], c["status"]), ("fork-branch", "pending"), "a fork's PR run names its branch")
        j1, j2 = self.run_forge("jobs", *P, 201, 60, 0)["jobs"]
        self.assertEqual((j1["id"], j1["status"], j1["duration"], j1["group"]), (1, "running", None, "CI"))
        self.assertEqual((j2["status"], j2["duration"], j2["allow_failure"]), ("failed", 90.0, False))

    def test_retry_reruns_failed_jobs_else_the_whole_run(self):
        self.routes([[r"-X POST repos/acme/shop/actions/runs/5/rerun-failed-jobs", {"out": ""}],
                     [r"runs/5$", {"out": run(5, conclusion="failure")}]])
        self.assertTrue(self.run_forge("pipeline-act", *P, 5, "retry")["ok"])
        self.routes([[r"-X POST .*runs/5/rerun$", {"out": ""}], [r"runs/5$", {"out": run(5, conclusion="success")}]])
        self.assertTrue(self.run_forge("pipeline-act", *P, 5, "retry")["ok"])
        self.assertTrue(self.calls()[-1].endswith("runs/5/rerun"), "nothing failed: the whole run")
        self.routes([[r"rerun", {"err": "gh: Must have admin rights (HTTP 403)"}], [r"runs/5$", {"out": run(5, conclusion="failure")}]])
        self.assertIn("admin", self.run_forge("pipeline-act", *P, 5, "retry")["error"])
        self.assertFalse(self.calls()[-1].endswith("runs/5/rerun"), "a refusal isn't a reason to rerun everything")
        self.routes([[r"-X POST .*runs/5/cancel$", {"out": ""}]])
        self.assertTrue(self.run_forge("pipeline-act", *P, 5, "cancel")["ok"])

    def test_runners_and_stuck_jobs(self):
        self.routes([
            [r"actions/runners\?", {"out": {"runners": [
                {"id": 1, "name": "box", "os": "Linux", "status": "online", "labels": [{"name": "self-hosted"}, {"name": "Linux"}, {"name": "X64"}]}]}}],
            [r"runs\?status=in_progress", {"out": {"workflow_runs": [run(301, status="in_progress", conclusion=None)]}}],
            [r"runs\?status=queued", {"out": {"workflow_runs": [run(301, status="in_progress", conclusion=None)]}}],
            [r"runs\?status=waiting", {"out": {"workflow_runs": []}}],
            [r"runs/301/jobs", {"out": {"jobs": [
                job(6, status="waiting", conclusion=None, labels=["self-hosted", "gpu"]),
                job(1, status="in_progress", conclusion=None, runner_id=1, runner_name="box", labels=["self-hosted", "linux"]),
                job(2, status="queued", conclusion=None, labels=["self-hosted", "gpu"]),
                job(3, status="queued", conclusion=None, labels=["ubuntu-latest"]),
                job(4, status="in_progress", conclusion=None, runner_id=99, runner_name="GitHub Actions 99"),
                job(5)]}}]])
        out = self.run_forge("runners", *P, 60, 0)
        self.assertIsNone(out["error"])
        [r] = out["runners"]
        self.assertEqual((r["tags"], r["platform"], r["arch"], r["running"], r["details"]),
                         (["self-hosted", "linux", "x64"], "Linux", "x64", [1], True))
        jobs = {j["id"]: j for j in out["jobs"]}
        self.assertNotIn(5, jobs, "finished jobs aren't listed")
        self.assertTrue(jobs[2]["stuck"], "needs a gpu runner nobody has")
        self.assertFalse(jobs[3]["stuck"], "GitHub's own runners take it")
        self.assertTrue(jobs[4]["elsewhere"])
        self.assertFalse(jobs[6]["stuck"], "waiting for an approval, not a runner")
        self.assertEqual(len(out["jobs"]), 5, "a run listed twice gives its jobs once")
        self.assertFalse(any(c.endswith("actions/runners/1") for c in self.calls()), "details came with the list")

    def test_runners_cant_be_paused(self):
        self.routes([[r"actions/runners\?", {"out": {"runners": [{"id": 1, "name": "mac", "status": "online", "labels": []}]}}],
                     [r"actions/runs\?", {"out": {"workflow_runs": []}}]])
        self.run_forge("runners", *P, 600, 0)
        n = len(self.calls())
        self.assertIn("can't pause", self.run_forge("runner-act", *P, 1, "pause")["error"])
        self.assertEqual(len(self.calls()), n, "nothing sent to GitHub")

    def test_runners_without_admin_rights_flag_nothing_stuck(self):
        self.routes([[r"actions/runners", {"err": "gh: Resource not accessible by integration (HTTP 403)"}],
                     [r"runs\?status=in_progress", {"out": {"workflow_runs": []}}],
                     [r"runs\?status=queued", {"out": {"workflow_runs": [run(1, status="queued", conclusion=None)]}}],
                     [r"runs\?status=waiting", {"out": {"workflow_runs": []}}],
                     [r"runs/1/jobs", {"out": {"jobs": [job(2, status="queued", conclusion=None, labels=["self-hosted"])]}}]])
        out = self.run_forge("runners", *P, 60, 0)
        self.assertIn("admins", out["error"])
        self.assertFalse(out["jobs"][0]["stuck"])

    def test_org_runners_we_cant_list_dont_make_jobs_stuck(self):
        self.routes([[r"actions/runners", {"out": {"runners": []}}],
                     [r"runs\?status=queued", {"out": {"workflow_runs": [run(1, status="queued", conclusion=None)]}}],
                     [r"runs\?status=", {"out": {"workflow_runs": []}}],
                     [r"runs/1/jobs", {"out": {"jobs": [job(2, status="queued", conclusion=None, labels=["self-hosted"])]}}]])
        out = self.run_forge("runners", *P, 60, 0)
        self.assertIsNone(out["error"])
        self.assertFalse(out["jobs"][0]["stuck"])

    # -- milestones --

    def test_milestones_count_issues_and_items_skip_prs(self):
        self.routes([[r"milestones\(states:OPEN", repo(milestones=conn([
            {"number": 3, "title": "v1", "dueOn": "2026-11-01T07:00:00Z", "url": f"{URL}/milestone/3",
             "open": {"totalCount": 2}, "closed": {"totalCount": 5}}]))],
            [r"milestones\?state=all", {"out": [{"number": 3, "title": "v1"}]}],
            [r"issues\?milestone=3", {"out": [
                {"id": 1, "number": 1, "title": "done", "state": "closed", "assignees": [], "html_url": "u1"},
                {"id": 2, "number": 2, "title": "a PR", "state": "open", "pull_request": {}, "assignees": [], "html_url": "u2"},
                {"id": 3, "number": 3, "title": "todo", "state": "open", "assignees": [{"login": "cy"}], "html_url": "u3"}]}]])
        [m] = self.run_forge("milestones", *P, 60, 0)["milestones"]
        self.assertEqual((m["id"], m["due"], m["open"], m["closed"], m["all"]), (3, "2026-11-01", 2, 5, 7))
        items = self.run_forge("milestone-items", *P, "v1", 60, 0)["items"]
        self.assertEqual([(i["iid"], i["state"]) for i in items], [(3, "opened"), (1, "closed")])
        self.assertEqual(items[0]["assignees"], ["cy"])

    # -- velocity --

    def test_velocity_searches_from_a_utc_time(self):
        self.routes([[r"is:pr is:merged", {"out": {"data": {"search": conn([
            {"number": 1, "mergedAt": iso(NOW - DAY), "createdAt": iso(NOW - 3 * DAY)}, {}])}}}],
            [r"is:issue is:closed", {"out": {"data": {"search": conn([{"number": 4, "closedAt": iso(NOW - 2 * DAY)}])}}}]])
        out = self.run_forge("velocity", *P, 900, 0, "12w", NOW, 0)
        self.assertIsNone(out["error"])
        rows = {r["key"]: r for r in out["rows"]}
        self.assertEqual((rows["merged"]["now"], rows["closed"]["now"], rows["cycle"]["now"]), (1, 1, 2 * DAY))
        self.assertRegex(self.calls()[0], r"merged:>=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")

    # -- milestone issues and issue notes --

    @staticmethod
    def mi(n, state="OPEN", prs=(), **kw):
        return {"number": n, "databaseId": 1000 + n, "title": f"Issue {n}", "state": state, "url": f"{URL}/issues/{n}",
                "updatedAt": iso(NOW - n * 60000), "closedAt": iso(NOW) if state == "CLOSED" else None,
                "labels": {"nodes": [{"name": "bug"}]}, "assignees": {"nodes": [{"login": "ann"}]},
                "comments": {"totalCount": 2}, "closedByPullRequestsReferences": {"nodes": list(prs)}, **kw}

    @staticmethod
    def cpr(n, r="acme/shop", **kw):
        return {"number": n, "title": f"PR {n}", "state": "MERGED", "isDraft": False, "headRefName": f"b{n}",
                "headRefOid": f"sha{n}", "url": f"{URL}/pull/{n}", "mergedAt": iso(NOW), "repository": {"nameWithOwner": r}, **kw}

    def milestone_route(self, title, nodes, pattern=r"milestone\(number", **extra):
        return [pattern, {"out": {"data": {"repository": {"milestone": {"title": title, "issues": {
            "totalCount": len(nodes), **conn(nodes)}}}}, **extra}}]

    def prime_milestones(self):
        self.routes([[r"milestones\(states:OPEN", repo(milestones=conn([{
            "number": 3, "title": "v1", "dueOn": None, "url": f"{URL}/milestone/3",
            "open": {"totalCount": 1}, "closed": {"totalCount": 1}}]))]])
        self.run_forge("milestones", *P, 600, 0)

    def test_milestone_issues_come_with_their_closing_prs(self):
        self.prime_milestones()
        self.routes([self.milestone_route("v1", [self.mi(1, "CLOSED", [self.cpr(5), self.cpr(6, r="other/repo")]), self.mi(2)])])
        out = self.run_forge("milestone-issues", *P, "v1", 600, 0)
        self.assertIsNone(out["error"])
        self.assertTrue(any("orderBy:{field:UPDATED_AT" in c and "-F m=3" in c for c in self.calls()))
        self.assertFalse(any("milestones?state=all" in c for c in self.calls()), "the cached list had the number")
        self.assertEqual([i["iid"] for i in out["issues"]], [2, 1], "open first")
        reqs = out["issues"][1]["requests"]
        self.assertEqual([(r["iid"], r["state"], r["via"]) for r in reqs], [(5, "merged", "closes")])
        self.assertEqual((reqs[0]["sha"], reqs[0]["merged_ms"]), ("sha5", NOW // 1000 * 1000))
        self.assertEqual((out["links"]["closes"], out["total"], out["partial"]), (True, 2, False))
        self.assertEqual((out["issues"][0]["labels"], out["issues"][0]["notes"]), (["bug"], 2))

    def test_milestone_issues_look_the_number_up_without_a_cached_list(self):
        self.routes([[r"milestones\?state=all", {"out": [{"number": 3, "title": "v1"}]}],
                     self.milestone_route("v1", [self.mi(1)])])
        self.assertEqual([i["iid"] for i in self.run_forge("milestone-issues", *P, "v1", 600, 0)["issues"]], [1])
        out = self.run_forge("milestone-issues", *P, "nope", 600, 0)
        self.assertEqual((out["issues"], out["total"], out["error"]), ([], 0, None))

    def test_milestone_issues_notice_a_renamed_milestone(self):
        self.prime_milestones()
        self.routes([[r"milestones\?state=all", {"out": [{"number": 3, "title": "v1.0"}]}], self.milestone_route("v1.0", [self.mi(1)])])
        out = self.run_forge("milestone-issues", *P, "v1", 600, 0)
        self.assertEqual((out["issues"], out["error"]), ([], None), "not another milestone's issues under the old name")
        self.routes([[r"milestones\?state=all", {"out": [{"number": 3, "title": "v1.0"}, {"number": 4, "title": "v1"}]}],
                     self.milestone_route("v1", [self.mi(1)], pattern=r"milestone\(number.* -F m=4"),
                     self.milestone_route("v1.0", [self.mi(9)])])
        out = self.run_forge("milestone-issues", *P, "v1", 600, 1)
        self.assertEqual([i["iid"] for i in out["issues"]], [1])

    def test_milestone_issues_skip_a_closing_pr_they_cant_see(self):
        self.prime_milestones()
        saml = {"message": "SAML", "type": "FORBIDDEN",
                "path": ["repository", "milestone", "issues", "nodes", 0, "closedByPullRequestsReferences", "nodes", 1]}
        # gh exits 1 when any part of a query failed.
        self.routes([[r"milestone\(number", {**self.milestone_route("v1", [self.mi(1, prs=[self.cpr(5), None])], errors=[saml])[1], "exit": 1}]])
        out = self.run_forge("milestone-issues", *P, "v1", 600, 0)
        self.assertIsNone(out["error"])
        self.assertEqual([r["iid"] for r in out["issues"][0]["requests"]], [5])

    # What `update` asks, and the REST number lookup once it has dropped the cached milestones.
    number_routes = [[r"-X (POST|DELETE|PATCH)", {"out": []}], [r"issue\(number:\$i\)", repo(issue=issue(1))],
                     [r"milestones\?state=all", {"out": [{"number": 3, "title": "v1"}]}]]

    def ms_page(self, nodes, total, cursor=None, after=None):
        """One page of milestone 3's issues; `after` is the cursor that asks for it."""
        pattern = r"milestone\(number" + (rf".* -f after={after}$" if after else r"(?!.* -f after=)")
        page = {"title": "v1", "issues": {"totalCount": total, **conn(nodes, more=cursor is not None, cursor=cursor)}}
        return [pattern, {"out": {"data": {"repository": {"milestone": page}}}}]

    def test_milestone_issues_walk_pages_and_stop(self):
        self.prime_milestones()
        self.page_routes = [self.ms_page([self.mi(1)], 3, cursor="c1"), self.ms_page([self.mi(2)], 3, cursor="c2", after="c1"),
                            self.ms_page([self.mi(3)], 3, after="c2")]
        self.routes(self.page_routes)
        out = self.run_forge("milestone-issues", *P, "v1", 600, 0)
        self.assertEqual((sorted(i["iid"] for i in out["issues"]), out["total"], out["partial"]), ([1, 2, 3], 3, False))
        # Out of time after the first page: what came back, partial.
        out = self.run_forge("milestone-issues", *P, "v1", 600, 1, HERDR_FORGE_BUDGET="0")
        self.assertEqual((sorted(i["iid"] for i in out["issues"]), out["partial"]), ([1, 2, 3], False),
                         "a shorter partial walk keeps the complete answer")
        self.routes(self.page_routes + self.number_routes)
        self.run_forge("update", *P, 1, json.dumps({"milestone": None}))  # drops the cached answer
        before = len(self.calls())
        out = self.run_forge("milestone-issues", *P, "v1", 600, 1, HERDR_FORGE_BUDGET="0")
        self.assertEqual(([i["iid"] for i in out["issues"]], out["total"], out["partial"]), ([1], 3, True))
        self.assertEqual(sum("milestone(number" in c for c in self.calls()[before:]), 1)
        # The page cap: five pages, then stop with pages left.
        self.routes([self.ms_page([self.mi(10)], 9, cursor="c1")]
                    + [self.ms_page([self.mi(10 + k)], 9, cursor=f"c{k + 1}", after=f"c{k}") for k in range(1, 6)]
                    + self.number_routes)
        before = len(self.calls())
        out = self.run_forge("milestone-issues", *P, "v1", 600, 1)
        self.assertEqual(sum("milestone(number" in c for c in self.calls()[before:]), 5)
        self.assertEqual((len(out["issues"]), out["partial"]), (5, True))

    def test_issue_notes_come_newest_first(self):
        # Oldest first, as GraphQL lists them; a deleted account's author is null.
        self.routes([[r"comments\(last", repo(issue={"comments": {"nodes": [
            {"databaseId": None, "author": None, "body": "ghost", "createdAt": iso(NOW - 120000)},
            {"databaseId": 1, "author": {"__typename": "User", "login": "di"}, "body": "old", "createdAt": iso(NOW - 60000)},
            {"databaseId": 2, "author": {"__typename": "Bot", "login": "eng"}, "body": "new\x1b[2J", "createdAt": iso(NOW)}]}})]])
        out = self.run_forge("issue-notes", *P, 7, 60, 0, 3)
        self.assertIsNone(out["error"])
        self.assertTrue(any("-F l=3" in c and "-F i=7" in c for c in self.calls()))
        self.assertEqual([(n["id"], n["author"], n["body"]) for n in out["notes"]],
                         [(2, "eng[bot]", "new[2J"), (1, "di", "old"), (None, None, "ghost")])
        self.assertFalse(out["partial"])

    def test_whoami_names_the_logged_in_account_like_note_authors(self):
        self.routes([[r"api --hostname github.com user$", {"out": {"id": 4, "login": "di", "name": "Di"}}],
                     [r"comments\(last", repo(issue={"comments": {"nodes": [
                         {"databaseId": 1, "author": {"__typename": "User", "login": "di"}, "body": "x", "createdAt": iso(NOW)}]}})]])
        out = self.run_forge("whoami", *P, 60, 0)
        self.assertEqual((out["user"], out["error"]), ("di", None))
        self.assertEqual(out["user"], self.run_forge("issue-notes", *P, 7, 60, 0, 3)["notes"][0]["author"])
        self.assertTrue(any(c == "api --hostname github.com user" for c in self.calls()))

    def test_issue_notes_of_a_missing_issue_are_empty(self):
        self.routes([[r"comments\(last", {"out": {"data": {"repository": {"issue": None}}, "errors": [
            {"type": "NOT_FOUND", "path": ["repository", "issue"], "message": "Could not resolve to an Issue with the number of 99."}]},
            "exit": 1}]])
        out = self.run_forge("issue-notes", *P, 99, 60, 0)
        self.assertEqual((out["notes"], out["error"]), ([], None))
        self.routes([[r"comments\(last", {"out": {"data": {"repository": {"issue": None}}, "errors": [{"message": "Something went wrong"}]},
                                          "exit": 1}]])
        self.assertEqual(self.run_forge("issue-notes", *P, 98, 60, 0)["error"], "Something went wrong", "an error without a path fails")

    # -- issues --

    def test_issues_sync_and_query_with_github_scoped_labels(self):
        self.sync_issues([issue(1, ["priority: high", "bug"]), issue(2, ["priority: low"], state="CLOSED", closedAt=iso(NOW))])
        out = self.run_forge("query", *P, json.dumps({"state": "all"}))
        self.assertEqual(out["sep"], ": ")
        self.assertEqual(out["counts"]["scope:priority"], {"high": 1, "low": 1})
        self.assertEqual(out["counts"]["labels"], {"bug": 1})
        rows = {r[0]: r for r in out["rows"]}
        self.assertEqual((rows[1][2], rows[1][3], rows[1][5]), ("opened", "high", 1))
        self.assertEqual(rows[2][2], "closed")
        meta = self.run_forge("meta", *P)
        self.assertEqual(meta["labels"][0]["color"], "#d73a4a")
        self.assertEqual(meta["milestones"], [{"id": 3, "title": "v1", "due": "2026-11-01"}])

    def test_show_lists_this_repos_linked_prs(self):
        self.sync_issues([issue(1)])
        p = lambda n, r="acme/shop", **kw: {"number": n, "title": f"PR {n}", "state": "MERGED", "isDraft": False,
                                             "headRefName": f"b{n}", "url": f"{URL}/pull/{n}", "repository": {"nameWithOwner": r}, **kw}
        self.routes([[r"issues/1/comments", {"out": [{"id": 1, "user": {"login": "di"}, "body": "hi\x1b[2J", "created_at": iso(NOW)}]}],
                     [r"timelineItems", repo(issue={
                         "closedByPullRequestsReferences": {"nodes": [p(5)]},
                         "timelineItems": {"nodes": [{"source": p(5)}, {"source": p(6, state="OPEN", isDraft=True)},
                                                     {"source": p(7, r="other/repo")}, {"source": {}}, {"subject": p(8, state="CLOSED")}]}})]])
        out = self.run_forge("show", *P, 1)
        self.assertIsNone(out["error"])
        self.assertEqual([(r["iid"], r["state"], r["draft"]) for r in out["requests"]],
                         [(5, "merged", False), (6, "opened", True), (8, "closed", False)])
        self.assertEqual(out["notes"], [{"id": 1, "author": "di", "body": "hi[2J", "at_ms": NOW // 1000 * 1000}])

    def test_query_my_issues_matches_github_logins_and_multiple_assignees(self):
        self.sync_issues([
            issue(1, ["bug"], author={"login": "Sam"}, assignees={"nodes": [{"login": "bo"}, {"login": "sam"}]}),
            issue(2, author={"login": "sam"}),
            issue(3, author={"login": "bo"}, assignees={"nodes": [{"login": "SAM"}]}),
            issue(4, author=None),
        ])
        query = lambda **o: self.run_forge("query", *P, json.dumps(o))
        self.assertEqual([r[0] for r in query(person="assigned", user="sam")["rows"]], [1, 3])
        self.assertEqual([r[0] for r in query(person="created", user="sam")["rows"]], [1, 2])
        self.assertEqual([r[0] for r in query(person="assigned", user="sam", picked={"labels": ["bug"]})["rows"]], [1])
        self.assertEqual(query(person="created", user="nobody")["total"], 0)
        self.assertEqual(len(query()["rows"]), 4)

    def test_update_translates_fields(self):
        self.sync_issues([issue(1, ["priority: low"])])
        self.routes([[r"-X (POST|DELETE|PATCH)", {"out": []}],
                     [r"issue\(number:\$i\)", repo(issue=issue(1, ["priority: high"], state="CLOSED"))]])
        out = self.run_forge("update", *P, 1, json.dumps({"add_labels": ["priority: high"], "remove_labels": ["priority: low"],
                                                          "milestone": None, "state": "closed"}))
        self.assertEqual((out["issue"]["state"], out["issue"]["labels"]), ("closed", ["priority: high"]))
        add, remove, patch = [c for c in self.calls() if " -X " in c]
        self.assertIn('{"labels": ["priority: high"]}', add)
        self.assertIn("-X DELETE repos/acme/shop/issues/1/labels/priority%3A%20low", remove)
        self.assertIn('{"milestone": null, "state": "closed"}', patch)

    def test_update_drops_milestone_issues(self):
        self.prime_milestones()
        self.routes([self.milestone_route("v1", [self.mi(1)])])
        self.run_forge("milestone-issues", *P, "v1", 600, 0)
        self.routes(self.number_routes + [self.milestone_route("v1", [self.mi(1), self.mi(2)])])
        self.run_forge("update", *P, 1, json.dumps({"milestone": None}))
        out = self.run_forge("milestone-issues", *P, "v1", 600, 0)
        self.assertEqual([i["iid"] for i in out["issues"]], [1, 2], "refetched, not the cached answer")

    def test_removing_a_label_thats_already_gone_is_fine(self):
        self.sync_issues([issue(1)])
        self.routes([[r"-X DELETE", {"err": "gh: Label does not exist (HTTP 404)"}],
                     [r"issue\(number:\$i\)", repo(issue=issue(1))]])
        self.assertNotIn("error", self.run_forge("update", *P, 1, json.dumps({"remove_labels": ["x"]})))

    def test_comment(self):
        self.sync_issues([issue(1)])
        self.routes([[r"-X POST .*repos/acme/shop/issues/1/comments", {"out": {}}],
                     [r"issue\(number:\$i\)", repo(issue=issue(1, comments={"totalCount": 3}))],
                     [r"issues/1/comments", {"out": []}],
                     [r"timelineItems", repo(issue={})]])
        out = self.run_forge("comment", *P, 1, "Looks good")
        self.assertEqual(out["issue"]["notes"], 3)
        self.assertTrue(any('<<< {"body": "Looks good"}' in c for c in self.calls()))

    # -- transport --

    def test_rate_limits_pause_the_host(self):
        self.routes([[r".", {"err": "gh: API rate limit exceeded for user ID 1. (HTTP 403)"}]])
        self.run_forge("pipelines", *P, 60, 0)
        n = len(self.calls())
        self.assertIn("rate-limited", self.run_forge("pipelines", "github", "github.com", "acme/other", 60, 0)["error"])
        self.assertEqual(len(self.calls()), n)

    def test_issue_429_isnt_a_rate_limit(self):
        self.routes([[r".", {"err": "gh: Could not resolve to an Issue with the number of 429."}]])
        self.run_forge("pipelines", *P, 60, 0)
        self.assertNotIn("rate-limited", self.run_forge("pipelines", *P, 60, 1)["error"])

    def test_graphql_rate_limit_pauses_the_host(self):
        self.routes([[r".", {"err": "gh: API rate limit already exceeded for user ID 1."}]])
        self.run_forge("requests", *P, 60, 0)
        self.assertIn("rate-limited", self.run_forge("requests", *P, 60, 1)["error"])

    def test_partial_graphql_answers_keep_what_came(self):
        # gh exits 1 when any field failed, with the data on stdout.
        self.sync_issues([issue(1)])
        p5 = {"number": 5, "title": "PR 5", "state": "OPEN", "isDraft": False, "headRefName": "b5",
              "url": f"{URL}/pull/5", "repository": {"nameWithOwner": "acme/shop"}}
        partial = {"data": {"repository": {"issue": {"closedByPullRequestsReferences": {"nodes": [p5]},
                                                     "timelineItems": {"nodes": [{"source": None}]}}}},
                   "errors": [{"type": "FORBIDDEN", "message": "Resource protected by organization SAML enforcement."}]}
        self.routes([[r"issues/1/comments", {"out": []}],
                     [r"timelineItems", {"out": json.dumps(partial), "exit": 1, "stderr": "gh: Resource protected by organization SAML enforcement."}]])
        out = self.run_forge("show", *P, 1)
        self.assertIsNone(out["error"])
        self.assertEqual([r["iid"] for r in out["requests"]], [5])

    def test_repos_are_owner_and_name(self):
        self.assertIn("owner/name", self.run_forge("requests", "github", "github.com", "a/b/c", 60, 0)["error"])

    def test_missing_gh_is_reported(self):
        # Restrict the module's actual search PATH, including its Homebrew fallbacks.
        # Changing the subprocess PATH alone cannot hide /opt/homebrew/bin/gh.
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("forge_missing_gh", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with patch.object(module, "HOME", self.home), patch.dict(module.ENV, {"PATH": self.home}):
            out = module.main(["requests", *P, "60", "0"])
        self.assertTrue(out.get("nocli"))
        self.assertIn("gh isn't installed", out["error"])


if __name__ == "__main__":
    unittest.main()
