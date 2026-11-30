#!/usr/bin/env python3
"""Scouts what publishing an organization and a repository of cobranch.app makes public, and crawls it as a visitor.

Public access on cobranch.app (https://docs.dev.kfirs.com/delivery/designs/cobranch-app-public-access.md) asks, before
anything turns public, what a visitor would read, and after, that nobody reads more. Each command reads cobranch.app
from outside, through its REST and GraphQL APIs and its Git server, never its cluster or its database:

  export ORG REPO OUT   Saves every answer a visitor would read of ORG and REPO, walking the operations Cobranch's
                        OpenAPI document marks x-visitor, as a member reads them, or with --preview as a visitor will,
                        and mirrors REPO's Git history, for scan.sh. Takes COBRANCH_TOKEN: a member's, with repo.read and
                        issues.read; one that may make REPO public for --preview, which Cobranch refuses until ORG is
                        public.
  check ORG REPO        Runs Cobranch's own publication checks of ORG and REPO, and lists where they found something.
                        Takes COBRANCH_TOKEN with org.manage and repo.manage.
  crawl                 Lists every organization, repository and ID that members' tokens read (COBRANCH_TOKEN_<ORG>
                        for each --org), and asks for each with no credential over REST, GraphQL and Git, or over REST
                        as a signed-in non-member (--visitor-token): it fails on any answer but 401 or 404, except
                        what --public names, and on any ID of something private that a visitor's answer holds.

Only GET requests and the publication checks' POSTs: nothing else changes. Python's standard library alone.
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
    mirror(args.org, args.repo, token, args.out)
    print(json.dumps({"answers": counts, "out": args.out}, sort_keys=True))
    return 0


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
    """Report_findings prints a check's counts and where each open finding is, never a value; true when clean."""
    found = report["check"]
    print(json.dumps({k: found.get(k) for k in ("id", "state", "reason", "clean", "findingCount", "openFindingCount",
                                                 "commitCount", "fileCount", "logCount", "skippedLogCount", "issueCount",
                                                 "commentCount", "searchedSecretCount", "unsearchedSecretCount",
                                                 "truncated")}, sort_keys=True), "<-", path)
    for finding in report.get("findings", []):
        where = {k: finding.get(k) for k in ("kind", "rule", "secretName", "object", "objectNumber", "objectID", "field",
                                             "path", "line", "commitSHA", "objectSHA", "occurrenceCount", "decision")}
        print("  ", json.dumps({k: v for k, v in where.items() if v not in (None, "")}, sort_keys=True))
    return found.get("state") == "done" and bool(found.get("clean"))


def crawl(args):
    """Crawl asks for everything members list with no credential, and fails on what a visitor shouldn't read."""
    operations = load_operations(fetch_spec(args.spec))
    visitor_templates = {t for t, visitor in operations if visitor}
    templates = [t for t, _ in operations if t.startswith("/orgs/{org}")]
    visitor_token = require_env(args.visitor_token) if args.visitor_token else None
    anonymous = Client(token=visitor_token, pace=args.pace)
    findings, statuses, private_ids, asked = [], {}, set(), []
    for org in args.org:
        walker = Walker(Client(token=require_env("COBRANCH_TOKEN_" + re.sub(r"\W", "_", org).upper())), templates, [org],
                        max_items=args.max_items, workers=args.workers)
        for template, paths in walker.walk().items():
            asked.extend((template, path, parent) for path, parent in paths)
        private_ids |= ids_outside(walker.answers, args.public)
        findings += crawl_git(org, walker, args.public) + crawl_graphql(org, args.public)

    def ask(entry):
        template, path, parent = entry
        status, _, body = anonymous.get(path, query_for(template, parent))
        return template, path, status, body

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for template, path, status, body in pool.map(ask, asked):
            statuses[status] = statuses.get(status, 0) + 1
            if args.save and status == 200:
                save(args.save, path, None, status, body)
            findings += judge(path, status, body, is_public(path, args.public) and template in visitor_templates,
                              private_ids)
    filled = {template for template, _, _ in asked}
    print(json.dumps({"asked": len(asked), "operations": len(templates), "operationsAsked": len(filled),
                      "statuses": statuses, "privateIDs": len(private_ids), "findings": len(findings)}, sort_keys=True))
    for template in sorted(set(templates) - filled):
        print("   not asked, nothing listed fills it:", template, file=sys.stderr)
    for finding in findings:
        print("  ", finding)
    return 1 if findings else 0


def is_public(path, public_scopes):
    """Is_public reports whether path reads an organization or a repository that --public names: ORG names an
    organization, ORG/REPO a repository and its organization."""
    match = re.match(r"^/orgs/([^/?]+)(?:/repos/([^/?]+))?", path)
    if not match:
        return False
    org, repo = match.group(1), match.group(2)
    for scope in public_scopes:
        scope_org, _, scope_repo = scope.partition("/")
        if org == scope_org and (repo is None or repo == scope_repo):
            return True
    return False


def ids_outside(answers, public_scopes):
    """Ids_outside collects the IDs that members' answers about anything private hold, minus those public ones hold."""
    private, public = set(), set()
    for key, document in answers.items():
        found = set(UUID.findall(json.dumps(document))) if document is not None else set()
        (public if is_public(key.split("?", 1)[0], public_scopes) else private).update(found)
    return private - public


def judge(path, status, body, public, private_ids):
    """Judge names what is wrong with a visitor's answer: one that isn't 401 or 404 where nothing is public, a private ID
    in a public one."""
    if not public:
        return [] if status in (401, 404) else [f"{status} {path}: a visitor reads what is private"]
    if status in (200, 304, 401, 404):
        leaked = sorted(i for i in UUID.findall(body.decode("utf-8", "replace")) if i in private_ids)
        return [f"{status} {path}: holds private IDs {leaked[:5]}"] if leaked else []
    return [f"{status} {path}: unexpected answer to a visitor"]


def crawl_git(org, walker, public_scopes):
    """Crawl_git lists each repository's refs with no credential: refused unless it is public."""
    findings = []
    for path, _, _ in walker.instances.get("/orgs/{org}/repos/{repo}", []):
        repo = path.rsplit("/", 1)[-1]
        result = subprocess.run(["git", "-c", "credential.helper=", "ls-remote", f"{GIT_URL}/{org}/{repo}.git"],
                                capture_output=True, text=True, env=git_env(None), check=False)
        public = is_public(f"/orgs/{org}/repos/{repo}", public_scopes)
        refused = "could not read Username" in result.stderr or "Authentication failed" in result.stderr
        if not public and (result.returncode == 0 or not refused):
            findings.append(f"git ls-remote {org}/{repo}: exit {result.returncode}, not refused: {result.stderr.strip()[:200]}")
    return findings


def crawl_graphql(org, public_scopes):
    """Crawl_graphql asks GraphQL for the organization with no credential: null unless it is public."""
    query = json.dumps({"query": "query($slug: String!) { organization(slug: $slug) { id slug } }",
                        "variables": {"slug": org}}).encode()
    status, _, body = Client().request("POST", BASE_URL + "/graphql", query, "application/json")
    answer = json.loads(body) if status == 200 else {}
    organization = (answer.get("data") or {}).get("organization")
    if organization is not None and not is_public(f"/orgs/{org}", public_scopes):
        return [f"graphql organization({org}): a visitor reads it"]
    return [] if status in (200, 401) else [f"graphql organization({org}): answered {status}"]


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
    crawling.add_argument("--save", help="a directory for the visitors' 200 answers, for scan.sh")
    crawling.add_argument("--max-items", type=int, default=1000, help="items of each list to ask for")
    crawling.add_argument("--pace", type=float, default=0.05, help="seconds each worker waits between requests")
    crawling.add_argument("--workers", type=int, default=4, help="requests at once")
    crawling.add_argument("--visitor-token", help="ask as a signed-in non-member: the variable holding their token")
    args = parser.parse_args()
    return {"export": export, "check": check, "crawl": crawl}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
