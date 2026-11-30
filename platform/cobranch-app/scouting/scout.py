#!/usr/bin/env python3
"""Scouts what publishing an organization and a repository of cobranch.app makes public, and crawls it as a visitor.

Public access on cobranch.app (https://docs.dev.kfirs.com/delivery/designs/cobranch-app-public-access.md) asks, before
anything turns public, what a visitor would read, and after, that nobody reads more. Each command reads cobranch.app
from outside, through its REST and GraphQL APIs and its Git server, never its cluster or its database:

  export ORG REPO OUT   Saves every answer a visitor would read of ORG and REPO, walking the operations Cobranch's
                        OpenAPI document marks x-visitor, as a member reads them, or with --preview as a visitor will,
                        and mirrors REPO's Git history, for scan.sh. Takes COBRANCH_TOKEN: a member's, with org.read,
                        repo.read, issues.read, artifacts.read and secrets.manage, and fails on any answer it may not read; one
                        that may make REPO public for --preview, which Cobranch refuses until ORG is public.
  check ORG REPO        Runs Cobranch's own publication checks of ORG and REPO, and lists where they found something.
                        Takes COBRANCH_TOKEN with org.manage and repo.manage.
  crawl                 Lists every organization, repository and ID that members' tokens read (COBRANCH_TOKEN_<ORG>
                        for each --org), and asks for each with no credential over REST, GraphQL and Git, or over REST
                        as a signed-in non-member (--visitor-token): it fails on any answer but 401 or 404, except
                        what --public names or, with --public-as-marked, what members read as public, and on any ID
                        of something private that a visitor's answer holds. The cluster runs it every hour.

Only GET requests and the publication checks' POSTs: nothing else of cobranch.app changes. The cluster's crawl also
writes its findings' count to Cloud Monitoring (--metric). Python's standard library alone.
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = os.environ.get("COBRANCH_URL", "https://cobranch.app")
GIT_URL = os.environ.get("COBRANCH_GIT_URL", "https://git.cobranch.app")
SPEC_URL = "https://raw.githubusercontent.com/arikkfir-org/cobranch/{version}/api/openapi.yaml"
USER_AGENT = "cobranch-app-scouting"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# The field of a listed item that names it in a path parameter, where it isn't the parameter's own name or id.
ITEM_FIELDS = {"org": "slug", "repo": "slug", "branch": "name", "environment": "id", "version": "number",
               "user": "id", "key": "id", "agent": "slug", "label": "id", "principal": "id", "provider": "id"}
ISSUE_STATES = ["backlog", "todo", "in_progress", "in_review", "done", "canceled"]


class Client:
    """Client asks cobranch.app's REST API as one caller: a token, a preview, or nobody."""

    def __init__(self, token=None, preview=None, pace=0.0):
        self.token = token
        self.preview = preview
        self.pace = pace

    def get(self, path, query=None):
        """Get answers (status, headers, body bytes) for path below /api/v1, waiting out 429s."""
        url = BASE_URL + "/api/v1" + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
        return self.request("GET", url)

    def request(self, method, url, body=None, content_type=None):
        """Request answers (status, headers, body bytes), retrying a 429 after its Retry-After."""
        for _ in range(10):
            if self.pace:
                time.sleep(self.pace)
            req = urllib.request.Request(url, method=method, data=body, headers={"User-Agent": USER_AGENT})
            if self.token:
                req.add_header("Authorization", "Bearer " + self.token)
            if self.preview:
                req.add_header("Cobranch-Preview", self.preview)
            if content_type:
                req.add_header("Content-Type", content_type)
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return resp.status, resp.headers, resp.read()
            except urllib.error.HTTPError as err:
                if err.code == 429:
                    time.sleep(int(err.headers.get("Retry-After") or "5"))
                    continue
                return err.code, err.headers, err.read()
        raise RuntimeError(f"{method} {url}: still 429 after ten tries")

    def get_json(self, path, query=None):
        """Get_json answers path's JSON, following Link rel=next, or None when it isn't a 200."""
        pages = []
        status, headers, body = self.get(path, query)
        while status == 200:
            try:
                pages.append(json.loads(body))
            except ValueError:
                return None
            nxt = next_link(headers.get("Link"))
            if not nxt or len(pages) >= 50:
                break
            status, headers, body = self.request("GET", urllib.parse.urljoin(BASE_URL + "/api/v1" + path, nxt))
        return merge_pages(pages) if pages else None


def next_link(link_header):
    """Next_link is the URL of a Link header's rel="next", or None."""
    for part in (link_header or "").split(","):
        match = re.match(r'\s*<([^>]+)>\s*;.*rel="?next"?', part)
        if match:
            return match.group(1)
    return None


def merge_pages(pages):
    """Merge_pages joins a list's pages: each array field holds every page's items."""
    merged = pages[0]
    for page in pages[1:]:
        if isinstance(merged, dict) and isinstance(page, dict):
            for key, value in page.items():
                if isinstance(value, list) and isinstance(merged.get(key), list):
                    merged[key] = merged[key] + value
    return merged


def load_operations(spec_text):
    """Load_operations lists the GET operations of an OpenAPI document as (path template, marked x-visitor)."""
    operations, path, method = [], None, None
    for line in spec_text.splitlines():
        if line.startswith("components:"):
            break
        match = re.match(r"^  (/\S*):\s*$", line)
        if match:
            path, method = match.group(1), None
            continue
        match = re.match(r"^    (get|put|post|patch|delete|head|options):\s*$", line)
        if match and path:
            method = match.group(1)
            if method == "get":
                operations.append([path, False])
            continue
        if path and method == "get" and re.match(r"^      x-visitor:\s*true\s*$", line):
            operations[-1][1] = True
    return [tuple(op) for op in operations]


def fetch_spec(path_or_none):
    """Fetch_spec reads the OpenAPI document of the version cobranch.app runs, or the file given."""
    if path_or_none:
        with open(path_or_none, encoding="utf-8") as spec:
            return spec.read()
    status, _, body = Client().get("/version")
    if status != 200:
        raise RuntimeError(f"GET /version answered {status}")
    version = json.loads(body)["version"]
    with urllib.request.urlopen(SPEC_URL.format(version=version), timeout=60) as resp:
        return resp.read().decode("utf-8")


def items_of(document, collection):
    """Items_of finds the listed items in an answer: the array named after collection, else its first array."""
    if isinstance(document, list):
        return document
    if not isinstance(document, dict):
        return []
    if isinstance(document.get(collection), list):
        return document[collection]
    for value in document.values():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return value
    return []


def item_value(item, param):
    """Item_value is the value of a listed item that fills path parameter param, or None."""
    for field in (ITEM_FIELDS.get(param), param, "id", "number", "slug", "name"):
        if field and isinstance(item, dict) and item.get(field) not in (None, ""):
            return str(item[field])
    return None


def query_for(template, parent_document):
    """Query_for is what an operation's required query parameters take, from its parent's answer where it can."""
    if template.endswith("/updates"):
        cursor = parent_document.get("updatesCursor") if isinstance(parent_document, dict) else None
        return {"updatesCursor": cursor or "0"}
    if template.endswith(("/blob", "/blame", "/raw")):
        return {"path": "README.md"}
    if template in ("/roles", "/permissions"):
        return {"scope": "organization"}
    if template.endswith("/mirror-connection"):
        return {"url": "https://example.invalid/repository.git"}
    return None


# Lists whose items fill a parameter where no list sits at the parameter's own place in the path.
LISTERS = {
    "/orgs/{org}/repos/{repo}/deliveries/{number}": ("/orgs/{org}/repos/{repo}/environments/{environment}/deliveries", "deliveries"),
    "/orgs/{org}/repos/{repo}/reviews/{review}": ("/orgs/{org}/repos/{repo}/commits/{sha}/reviews", "reviews"),
}


def list_query(lister, issue_query):
    """List_query widens the lists that show only some by default: issues, every state of them."""
    if lister == "/orgs/{org}/issues":
        return dict(issue_query or {}, state=ISSUE_STATES, limit="100")
    return None


def fill_template(template, values):
    """Fill_template puts values into template's parameters, escaped, or answers None when one has none."""
    try:
        return re.sub(r"{(\w+)}", lambda m: urllib.parse.quote(values[m.group(1)], safe=""), template)
    except KeyError:
        return None


class Walker:
    """Walker fills the operations' path templates with what a client lists, each list asked for once."""

    def __init__(self, client, templates, orgs, repos=None, max_items=1000, issue_query=None, workers=4):
        self.client = client
        self.workers = workers
        self.templates = set(templates)
        self.orgs = orgs
        self.repos = repos
        self.max_items = max_items
        self.issue_query = issue_query
        self.answers = {}
        self.instances = {}

    def answer(self, path, query=None):
        """Answer is the JSON of path, asked once."""
        key = path + "?" + urllib.parse.urlencode(query or {}, doseq=True)
        if key not in self.answers:
            self.answers[key] = self.client.get_json(path, query)
        return self.answers[key]

    def walk(self):
        """Walk fills every template: {template: [(path, its lister's answer, the parameters' values)]}."""
        for template in sorted(self.templates):
            self.instances_of(template)
        return {t: [(path, parent) for path, parent, _ in self.instances[t]] for t in self.templates}

    def instances_of(self, template):
        """Instances_of fills one template, and first the template that lists its last parameter."""
        if template in self.instances:
            return self.instances[template]
        self.instances[template] = []
        params = re.findall(r"{(\w+)}", template)
        if not params:
            self.instances[template] = [(template, None, {})]
        elif params == ["org"]:
            self.instances[template] = [(fill_template(template, {"org": org}), None, {"org": org}) for org in self.orgs]
        else:
            self.instances[template] = self.fill(template, params[-1])
        return self.instances[template]

    def lister_of(self, template, param):
        """Lister_of is the GET template that lists param's values for template, the list's name, and whether it
        is the list at the parameter's own place, which alone may name its list otherwise."""
        if template in LISTERS:
            return LISTERS[template] + (True,)
        prefix = template[: template.index("{" + param + "}") - 1]
        collection = prefix.rsplit("/", 1)[-1]
        exact = prefix in self.templates or prefix == "/orgs"
        while prefix and prefix not in self.templates:
            prefix = prefix.rsplit("/", 1)[0]
        return prefix or None, collection, exact

    def fill(self, template, param):
        """Fill lists template's paths, one per value its lister lists for its last parameter."""
        lister, collection, exact = self.lister_of(template, param)
        if lister is None:
            return []
        filled = []
        listers = self.instances_of(lister)
        query = list_query(lister, self.issue_query)
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.workers) as pool:
            list(pool.map(lambda instance: self.answer(instance[0], query), listers))
        for lister_path, _, bound in listers:
            document = self.answer(lister_path, query)
            for value in self.values(param, collection, document, exact)[: self.max_items]:
                values = dict(bound, **{param: value})
                path = fill_template(template, values)
                if path:
                    filled.append((path, document, values))
        return filled

    def values(self, param, collection, document, exact):
        """Values are what fills param, from a lister's answer, held to the repositories asked for."""
        if isinstance(document, dict) and not isinstance(document.get(collection), list) and not exact:
            return []
        values = [v for v in (item_value(i, param) for i in items_of(document, collection)) if v]
        if param == "repo" and self.repos is not None:
            return [v for v in values if v in self.repos]
        return values


def save(out, path, query, status, body, section="api"):
    """Save writes an answer under out/section, one directory per path, so the scanners name where they found it."""
    name = path.strip("/") + ("/" + urllib.parse.quote(urllib.parse.urlencode(query or {}, doseq=True), safe="") if query else "")
    directory = os.path.join(out, section, name)
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, f"answer-{status}.txt"), "wb") as answer:
        answer.write(body)


def mirror(org, repo, token, out):
    """Mirror clones every ref of repo's Git history, with token as the password, into out/git."""
    target = os.path.join(out, "git", repo + ".git")
    if os.path.isdir(target):
        subprocess.run(["git", "-C", target, "remote", "update", "--prune"], check=True, env=git_env(token))
        return
    os.makedirs(os.path.dirname(target), exist_ok=True)
    subprocess.run(["git", "clone", "--quiet", "--mirror", f"{GIT_URL}/{org}/{repo}.git", target], check=True, env=git_env(token))


def git_env(token):
    """Git_env lets git sign in with token through an askpass that reads it from the environment, never argv."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if token:
        askpass = os.path.join(os.path.dirname(os.path.abspath(__file__)), "askpass.sh")
        env.update(GIT_ASKPASS=askpass, COBRANCH_GIT_PASSWORD=token)
    else:
        env.pop("GIT_ASKPASS", None)
    return env


def export(args):
    """Export saves every answer a visitor would read of an organization and a repository, and mirrors its history."""
    token = require_env("COBRANCH_TOKEN")
    operations = load_operations(fetch_spec(args.spec))
    client = Client(token=token, preview=f"{args.org}/{args.repo}" if args.preview else None)
    status, _, body = client.get(f"/orgs/{args.org}/repos/{args.repo}")
    if status != 200:
        # A preview is refused until the organization is public, and an organization's until the installation allows
        # public access: the problem says which.
        raise SystemExit(f"{args.org}/{args.repo}: {status} {body.decode(errors='replace')[:300]}")
    repository = json.loads(body)
    # Code comes from the Git mirror, whole; long polls answer nothing new.
    templates = [t for t, visitor in operations if visitor and not t.endswith(("/updates", "/blob", "/blame", "/raw"))]
    walker = Walker(client, templates, [args.org], repos={args.repo}, issue_query={"repository": repository["id"]})
    counts = {}
    for template, paths in sorted(walker.walk().items()):
        for path, _ in paths:
            query = list_query(template, walker.issue_query)
            status, _, body = client.get(path, query)
            save(args.out, path, query, status, body)
            counts[status] = counts.get(status, 0) + 1
    # The stored secrets, by name and scope, never their values: the write-up lists what each opens.
    for path in (f"/orgs/{args.org}/secrets", f"/orgs/{args.org}/repos/{args.repo}/secrets"):
        status, _, body = Client(token=token).get(path)
        save(args.out, path, None, status, body, section="secrets")
        counts[status] = counts.get(status, 0) + 1
    mirror(args.org, args.repo, token, args.out)
    print(json.dumps({"answers": counts, "out": args.out}, sort_keys=True))
    # 401 or 403 is an answer the token may not read, so the export holds less than a visitor will: the organization
    # and its lists take org.view, which a token holds with org.read, artifacts take artifacts.read and the secrets
    # lists secrets.manage, beside repo.read and issues.read.
    refused = counts.get(401, 0) + counts.get(403, 0)
    if refused:
        print(f"{refused} answers refused the token: give it what it lacks and export again", file=sys.stderr)
    return 1 if refused else 0


def check(args):
    """Check runs the publication checks of an organization's own content and of a repository, and lists findings."""
    client = Client(token=require_env("COBRANCH_TOKEN"))
    org_path = f"/orgs/{args.org}/publication-checks"
    repo_path = f"/orgs/{args.org}/repos/{args.repo}/publication-checks"
    clean = True
    for path in (org_path, repo_path):
        status, _, body = client.request("POST", BASE_URL + "/api/v1" + path, b"{}", "application/json")
        if status not in (200, 201, 202):
            raise RuntimeError(f"POST {path} answered {status}: {body[:300]!r}")
        check_id = json.loads(body)["id"]
        report = wait_for(client, f"{path}/{check_id}", args.timeout)
        clean = report_findings(path, report) and clean
    return 0 if clean else 1


def wait_for(client, path, timeout):
    """Wait_for asks for a publication check until its scan ends, and answers its report."""
    deadline = time.time() + timeout
    while True:
        report = client.get_json(path)
        if report is None:
            raise RuntimeError(f"GET {path} failed")
        if report["check"]["state"] in ("done", "failed") or time.time() > deadline:
            return report
        time.sleep(5)


def report_findings(path, report):
    """Report_findings prints a check's counts and where each open finding is, never a value; true when cleared: clean
    and current, which turning public requires."""
    found = report["check"]
    print(json.dumps({k: found.get(k) for k in ("id", "state", "reason", "clean", "stale", "cleared", "findingCount",
                                                 "openFindingCount",
                                                 "commitCount", "fileCount", "logCount", "skippedLogCount", "issueCount",
                                                 "commentCount", "searchedSecretCount", "unsearchedSecretCount",
                                                 "truncated")}, sort_keys=True), "<-", path)
    for finding in report.get("findings", []):
        where = {k: finding.get(k) for k in ("kind", "rule", "secretName", "object", "objectNumber", "objectID", "field",
                                             "path", "line", "commitSHA", "objectSHA", "occurrenceCount", "decision")}
        print("  ", json.dumps({k: v for k, v in where.items() if v not in (None, "")}, sort_keys=True))
    return found.get("state") == "done" and bool(found.get("cleared"))


def crawl(args):
    """Crawl asks for everything members list with no credential, and fails on what a visitor shouldn't read."""
    operations = load_operations(fetch_spec(args.spec))
    visitor_templates = {t for t, visitor in operations if visitor}
    templates = [t for t, _ in operations if t.startswith("/orgs/{org}")]
    visitor_token = require_env(args.visitor_token) if args.visitor_token else None
    anonymous = Client(token=visitor_token, pace=args.pace)
    findings, statuses, private_ids, public_ids, asked = [], {}, set(), set(), []
    visibility = Visibility(args.public)
    for org in args.org:
        walker = Walker(Client(token=require_env("COBRANCH_TOKEN_" + re.sub(r"\W", "_", org).upper())), templates, [org],
                        max_items=args.max_items, workers=args.workers)
        for template, paths in walker.walk().items():
            asked.extend((template, path, parent) for path, parent in paths)
        if walker.answer(f"/orgs/{org}") is None:  # also a public organization's own ID, which is in no list
            # A key that no longer reads its organization (expired, revoked) lists nothing, and a crawl that asks
            # nothing would report clean: it is a finding.
            findings.append(f"{org}: its key reads nothing of it, so nothing was asked: renew the key")
        if args.public_as_marked:
            visibility.scopes |= set(marked_public(walker, org))
        visibility.learn(org, walker.answers)
        private, public = ids_split(walker, visibility, visitor_templates)
        private_ids, public_ids = private_ids | private, public_ids | public
        findings += crawl_git(org, walker, visibility) + crawl_graphql(org, visibility)

    private_ids -= public_ids

    def ask(entry):
        template, path, parent = entry
        status, _, body = anonymous.get(path, query_for(template, parent))
        return template, path, status, body

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for template, path, status, body in pool.map(ask, asked):
            statuses[status] = statuses.get(status, 0) + 1
            if args.save and status == 200:
                save(args.save, path, None, status, body)
            findings += judge(path, status, body, template in visitor_templates and visibility.visible(path), private_ids)
    filled = {template for template, _, _ in asked}
    print(json.dumps({"asked": len(asked), "operations": len(templates), "operationsAsked": len(filled),
                      "statuses": statuses, "privateIDs": len(private_ids), "public": sorted(visibility.scopes),
                      "findings": len(findings)}, sort_keys=True))
    for template in sorted(set(templates) - filled):
        print("   not asked, nothing listed fills it:", template)
    for finding in findings:
        print("  ", finding)
    if args.metric:
        write_metric(args.metric, len(findings))
    return 1 if findings else 0


class Visibility:
    """Visibility answers what a visitor may read, from the organizations and repositories named public (ORG names an
    organization, ORG/REPO a repository and its organization) and what members' answers say of each organization's
    issues and artifacts: an issue is public with its repository, an artifact with its repository and its public
    audience. The organization's own lists are public with it, but hold only what is public to a visitor."""

    def __init__(self, scopes):
        self.scopes = set(scopes)
        self.issue_repos = {}
        self.artifacts = {}

    def learn(self, org, answers):
        """Learn notes the repository of each issue and the repository and public audience of each artifact that
        members' answers of org list."""
        for key, document in answers.items():
            path = key.split("?", 1)[0]
            if re.fullmatch(rf"/orgs/{re.escape(org)}/issues(/\d+)?", path):
                for issue in items_of(document, "issues") if path.endswith("/issues") else [document]:
                    if isinstance(issue, dict) and issue.get("number") is not None:
                        self.issue_repos[(org, str(issue["number"]))] = (issue.get("repository") or {}).get("slug")
            if re.fullmatch(rf"/orgs/{re.escape(org)}/artifacts(/[^/]+)?", path):
                for artifact in items_of(document, "artifacts") if path.endswith("/artifacts") else [document]:
                    if isinstance(artifact, dict) and artifact.get("id"):
                        self.artifacts[(org, artifact["id"])] = (artifact.get("publicAccess"),
                                                                 (artifact.get("repository") or {}).get("slug"))

    def org_public(self, org):
        """Org_public reports whether org is named public, itself or through one of its repositories."""
        return any(scope.partition("/")[0] == org for scope in self.scopes)

    def repo_public(self, org, repo):
        """Repo_public reports whether org's repository repo is named public."""
        return repo is not None and f"{org}/{repo}" in self.scopes

    def visible(self, path):
        """Visible reports whether path reads something public: within a public organization, a public repository's,
        a public repository's issue, or an artifact of a public repository with a public audience, or the
        organization itself and its lists. Whether a visitor may ask for it at all is the operation's x-visitor."""
        match = re.match(r"^/orgs/([^/?]+)(/[^?]*)?", path)
        if not match or not self.org_public(match.group(1)):
            return False
        org, rest = match.group(1), match.group(2) or ""
        repo = re.match(r"^/repos/([^/]+)", rest)
        if repo:
            return self.repo_public(org, repo.group(1))
        issue = re.match(r"^/issues/(\d+)", rest)
        if issue:
            return self.repo_public(org, self.issue_repos.get((org, issue.group(1))))
        artifact = re.match(r"^/artifacts/([^/]+)", rest)
        if artifact:
            public_access, repo_slug = self.artifacts.get((org, artifact.group(1)), (None, None))
            return public_access == "view" and self.repo_public(org, repo_slug)
        return True

    def readable_ids(self, path, document):
        """Readable_ids are the IDs a visitor may read in a member's answer of a public path: all of them, but of the
        organization itself only its own, since its settings (membershipRoleID) are left out for a visitor, and of its
        lists of repositories, issues and artifacts, which hold private items for a member, only the public items'."""
        if re.fullmatch(r"/orgs/[^/]+", path):
            return {document["id"]} if isinstance(document, dict) and document.get("id") else set()
        match = re.fullmatch(r"/orgs/([^/]+)/(repos|issues|artifacts)", path)
        if not match:
            return set(UUID.findall(json.dumps(document)))
        org, collection = match.groups()
        field = {"repos": "slug", "issues": "number", "artifacts": "id"}[collection]
        readable = set()
        for item in items_of(document, "repositories" if collection == "repos" else collection):
            if isinstance(item, dict) and self.visible(f"/orgs/{org}/{collection}/{item.get(field)}"):
                readable |= set(UUID.findall(json.dumps(item)))
        return readable


def marked_public(walker, org):
    """Marked_public names what members read as public in org: ORG once the organization is, and ORG/REPO for each of
    its public repositories. A repository is public only in a public organization, and nothing is while the
    installation forbids public access, though they stay marked: judge then expects a visitor's 401 or 404 of them."""
    installation = walker.client.get_json("/installation")
    if not isinstance(installation, dict) or installation.get("publicAccess") != "allowed":
        return []  # an organization stays marked public while the installation forbids it, and must answer 404
    organization = walker.answer(f"/orgs/{org}")
    if not isinstance(organization, dict) or organization.get("visibility") != "public":
        return []
    repositories = items_of(walker.answer(f"/orgs/{org}/repos"), "repositories")
    return [org] + [f"{org}/{r['slug']}" for r in repositories if isinstance(r, dict) and r.get("visibility") == "public"]


def ids_split(walker, visibility, visitor_templates):
    """Ids_split collects the IDs that members' answers hold, and those of them a visitor may read: the IDs in the
    answers of x-visitor operations that read something public. An ID is private only if no organization's answers
    make it public: one person's ID is in a private repository of one organization and a public one of another."""
    template_of = {path: template for template, instances in walker.instances.items() for path, _, _ in instances}
    private, public = set(), set()
    for key, document in walker.answers.items():
        if document is None:
            continue
        path = key.split("?", 1)[0]
        private |= set(UUID.findall(json.dumps(document)))
        if template_of.get(path) in visitor_templates and visibility.visible(path):
            public |= visibility.readable_ids(path, document)
    return private, public


def judge(path, status, body, public, private_ids):
    """Judge names what is wrong with a visitor's answer: one that isn't 401 or 404 where nothing is public, a private ID
    in a public one."""
    if not public:
        return [] if status in (401, 404) else [f"{status} {path}: a visitor reads what is private"]
    if status in (200, 304, 401, 404):
        leaked = sorted(i for i in UUID.findall(body.decode("utf-8", "replace")) if i in private_ids)
        return [f"{status} {path}: holds private IDs {leaked[:5]}"] if leaked else []
    return [f"{status} {path}: unexpected answer to a visitor"]


def crawl_git(org, walker, visibility):
    """Crawl_git asks the Git server for each repository's refs with no credential, as git clone's first request
    does: 401 or 404 unless the repository is public."""
    findings, client = [], Client()
    for path, _, _ in walker.instances.get("/orgs/{org}/repos/{repo}", []):
        repo = path.rsplit("/", 1)[-1]
        status, _, _ = client.request("GET", f"{GIT_URL}/{org}/{repo}.git/info/refs?service=git-upload-pack")
        allowed = (200, 401, 404) if visibility.repo_public(org, repo) else (401, 404)
        if status not in allowed:
            findings.append(f"{status} git {org}/{repo}: a visitor lists its refs" if status == 200
                            else f"{status} git {org}/{repo}: unexpected answer to a visitor")
    return findings


def crawl_graphql(org, visibility):
    """Crawl_graphql asks GraphQL for the organization with no credential: null unless it is public."""
    query = json.dumps({"query": "query($slug: String!) { organization(slug: $slug) { id slug } }",
                        "variables": {"slug": org}}).encode()
    status, _, body = Client().request("POST", BASE_URL + "/graphql", query, "application/json")
    answer = json.loads(body) if status == 200 else {}
    organization = (answer.get("data") or {}).get("organization")
    if organization is not None and not visibility.org_public(org):
        return [f"graphql organization({org}): a visitor reads it"]
    return [] if status in (200, 401) else [f"graphql organization({org}): answered {status}"]


def write_metric(metric_type, value):
    """Write_metric records value as the newest point of Cloud Monitoring's metric metric_type, for the project the
    pod runs in, as its Kubernetes ServiceAccount through Workload Identity: the cluster's crawl reports each run's
    findings so that an alert fires on any, and on a run that never reports."""
    def metadata(path):
        req = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/" + path,
                                     headers={"Metadata-Flavor": "Google"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read().decode()

    project = metadata("project/project-id")
    token = json.loads(metadata("instance/service-accounts/default/token"))["access_token"]
    series = {"timeSeries": [{
        "metric": {"type": metric_type},
        "resource": {"type": "global", "labels": {"project_id": project}},
        "points": [{"interval": {"endTime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                    "value": {"int64Value": str(value)}}],
    }]}
    req = urllib.request.Request(f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries",
                                 data=json.dumps(series).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30):
        pass


def require_env(name):
    """Require_env is an environment variable's value, which must be set."""
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set")
    return value


def main():
    """Main runs the command the arguments name."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--spec", help="the OpenAPI document to read, instead of the version cobranch.app runs")
    commands = parser.add_subparsers(dest="command", required=True)
    exporting = commands.add_parser("export")
    exporting.add_argument("org")
    exporting.add_argument("repo")
    exporting.add_argument("out", help="a private directory off shared storage: the export is a secret itself")
    exporting.add_argument("--preview", action="store_true", help="read as a visitor will, through Cobranch-Preview, once ORG is public")
    checking = commands.add_parser("check")
    checking.add_argument("org")
    checking.add_argument("repo")
    checking.add_argument("--timeout", type=int, default=1800, help="seconds to wait for each check")
    crawling = commands.add_parser("crawl")
    crawling.add_argument("--org", action="append", required=True, help="an organization whose token lists its IDs")
    crawling.add_argument("--public", action="append", default=[], help="ORG or ORG/REPO, which visitors may read")
    crawling.add_argument("--public-as-marked", action="store_true",
                          help="also take as public what members read as public, as the cluster's crawl does")
    crawling.add_argument("--metric", help="a Cloud Monitoring metric type to write the findings' count to, from GKE")
    crawling.add_argument("--save", help="a directory for the visitors' 200 answers, for scan.sh")
    crawling.add_argument("--max-items", type=int, default=1000, help="items of each list to ask for")
    crawling.add_argument("--pace", type=float, default=0.05, help="seconds each worker waits between requests")
    crawling.add_argument("--workers", type=int, default=4, help="requests at once")
    crawling.add_argument("--visitor-token", help="ask as a signed-in non-member: the variable holding their token")
    args = parser.parse_args()
    return {"export": export, "check": check, "crawl": crawl}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
