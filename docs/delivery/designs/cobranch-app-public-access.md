# Public access on cobranch.app

**Decision**: cobranch.app lets visitors read the organizations and repositories their Owners make public, since the owner, its administrator, allowed public access in the Back-office on 2026-12-06. Before that the owner scanned what would turn public, once, with Cobranch's own publication check, and made organization `cobranch` and repository `website` public. Nothing about going live is automated or repeated: no crawl runs, and no alert watches visitors' traffic (owner, 2026-11-30 and 2026-12-06). The kit in `platform/cobranch-app/scouting/` stays for a deeper scouting of a repository from outside, when someone wants one: an export of everything a visitor would read, two scanners over it and over the Git history, the publication check, and a crawl that asks for everything private with no credential. Cobranch's side is the product's ([public access](../../cobranch/designs/public-access.md)); this page is one installation's. Linear: [ENG-345](https://linear.app/arikkfir/issue/ENG-345).

## Why

cobranch.app has run private since 2026-11-01, and everything in it was written by people and agents who knew that: logs, issues, chats and history may hold what nobody meant to publish. Cobranch's publication check finds credential patterns and the values of the secrets an organization stores, but not a credential it never stored, nor one printed transformed, so outside scanners and a person cover the rest. The owner chose the publication check alone for going live, once, and keeps the rest for when a repository calls for it.

## Design

```mermaid
flowchart TD
  L["1. The list<br/>the owner names the organization and repository"] --> E
  E["2. Export, scout.py export<br/>every answer a visitor would read, as a member,<br/>and a mirror of every ref"] --> S
  E --> C
  S["3. Scan, scan.sh<br/>gitleaks and trufflehog over the history and the answers"] --> R
  C["3. Check, scout.py check<br/>Cobranch's publication check of the organization and the repository"] --> R
  R["4. A person reads<br/>issues, chats, reviews, logs that touched secrets, deliveries"] --> F
  F{"Anything found?"} -- "yes" --> X["5. Rotate where it was issued,<br/>then remove it, then scan again"] --> E
  F -- "no" --> P["6. Rehearse<br/>crawl with no credential, refused everywhere"]
  P --> W["7. Write-up, write-up.md<br/>the owner decides go or no-go"]
  W -- "go" --> G["The owner allows public access in the Back-office<br/>and makes the organization public"]
  G --> V["Preview the repository as a visitor<br/>export --preview, scanned"]
  V --> GR["The owner makes the repository public"]
```

### The kit

| File | What it does |
| --- | --- |
| `scout.py export ORG REPO OUT` | Walks every operation Cobranch's OpenAPI document marks `x-visitor`, at the version cobranch.app runs, filling each path with what the lists before it name, and saves each answer under `OUT/api`; mirrors every ref of the repository into `OUT/git`. With a member's token (`COBRANCH_TOKEN`, with `org.read`, `repo.read`, `issues.read`, `artifacts.read` and `secrets.manage`) it reads more than a visitor will: every artifact, every run's reasons, the stored secrets' names; it fails on any answer the token may not read. With `--preview` it reads through header `Cobranch-Preview` exactly what a visitor will, with the token of someone who may make the repository public, once the organization is public: Cobranch refuses a preview before (`preview.forbidden`) |
| `scan.sh OUT` | gitleaks and trufflehog, each in its image pinned by digest, with no network and the export read-only, over every ref of each mirror and over the saved answers, logs included; reports in `OUT/reports`. trufflehog verifies nothing: every finding is rotated whether or not it still works, and verifying would send each candidate to its issuer |
| `gitleaks.toml`, `trufflehog.yaml` | Each scanner's own rules, and Cobranch's tokens: `cbs_`, `cbk_`, `cbp_`, `cbr_`, `cba_` or `cbd_` and 49 base62 characters |
| `scout.py check ORG REPO` | Starts Cobranch's publication checks of the organization's own content and of the repository, waits for their scans, and lists where each finding is, never its value; it passes only when both are cleared, clean and current, as turning public requires. Takes a token with `org.manage` and `repo.manage`. The checks are the product's gate too: neither turns public until its newest check is clean and current |
| `scout.py crawl --org ORG…` | Lists every organization, repository and ID that each organization's token reads (`COBRANCH_TOKEN_<ORG>`), across every GET operation of the OpenAPI document, and asks for each with no credential, or as a signed-in non-member with `--visitor-token`; asks GraphQL for each organization and the Git server for each repository's refs with none. It fails on any answer but 401 or 404, except an operation marked `x-visitor` of what `--public` names, and on any ID of something private that a visitor's answer holds. What is public it reads per object: within a public organization, a public repository's, an issue of a public repository, an artifact of one with a public audience; the organization's lists of repositories, issues and artifacts hold only those for a visitor, so a private item's ID there is a finding |
| `write-up.md` | The template of the write-up the owner decides on |

Everything reads cobranch.app from outside: no step touches its cluster or its database, and only the checks' starts write anything. The export is a secret itself: it lives in a private directory off shared storage, never in project files or a bucket, and is deleted once the owner decides.

### Scouting a repository

Optional: going live needs only the publication check, which turning public waits for anyway. The whole scouting is for a repository whose history or logs someone wants searched by outside scanners and read by a person too.

1. **The list.** The owner names the organization and the repository. The organization's own content, its slug and name, turns public with it; its other repositories stay private.
2. **Export**, as a member: `COBRANCH_TOKEN=… scout.py export ORG REPO OUT`.
3. **Scan and check**: `scan.sh OUT`, and `COBRANCH_TOKEN=… scout.py check ORG REPO` with a token that may manage both.
4. **Read.** The owner reads every issue and comment, every branch chat and review, the logs of runs that read secrets, every delivery's and environment's messages and URLs, and the current tree's values files and kustomizations. Commit emails and names in the history and the chats are listed for the owner: publishing them is a choice, not a leak.
5. **Fix, in this order.** Rotate the credential where it is issued and replace its value in Cobranch: from then on the leaked value is dead. Then remove the content: delete the run or its log, edit or delete the comment or issue, rewrite the history and compact the repository; Cobranch serves visitors only what live branches and tags reach, so a rewritten history's old commits stay private. Then scan again from step 2: a fix is done when the scan no longer finds it. Each finding the check holds is marked fixed or dismissed there.
6. **Rehearse**, before the repository turns public: `scout.py crawl --org ORG`, with `--public` naming what is already public (`--public cobranch --public cobranch/website`), which must find nothing else. cobranch.app allows public access, so the preview as a visitor is there for an organization at once, and for a repository once its organization is public: `scout.py export --preview ORG REPO OUT2`, scanned with `scan.sh OUT2`.
7. **Write up** with `write-up.md`, and the owner decides.

### Going live

How organization `cobranch` and repository `website` turned public on 2026-12-06, and how the next one does.

| Step | Who | What they see |
| --- | --- | --- |
| Scan, once | An Owner, on the organization's and the repository's Settings · Publication pages | Both publication checks clean |
| Allow public access | The owner, in the Back-office's settings | `GET /api/v1/installation` answers `{"publicAccess": "allowed"}` to a signed-in caller; nothing is public yet |
| Make the organization public | An Owner of it, from its Settings | A signed-out browser opens the organization with no repositories |
| Make the repository public | An Owner, from the repository's Settings | A signed-out browser opens the repository; `git clone https://git.cobranch.app/ORG/REPO.git` works with no credential |
| Roll back | The owner, in the Back-office | Forbidding public access makes every visitor's read answer 404 on the next request; Anonymous's grants stay, so allowing it again restores exactly what was public |

Nothing runs afterwards. What holds visitors is the product's: each REST and GraphQL replica keeps an address to 300 requests and 30 costly reads a minute ([hosting cobranch.app](cobranch-app.md#public-access)).

## Decisions

| Decision | Why | Rejected |
| --- | --- | --- |
| The switch is the Back-office's setting, which the owner flips | The product keeps it there, beside sign-up and self-serve organizations, so forbidding it works on the next request, with no review, CI or sync between a surprise and its end ([hosting cobranch.app](cobranch-app.md#public-access)) | A chart value set here: forbidding it would wait for a merge and a sync |
| The export walks the OpenAPI document's `x-visitor` operations | What a visitor reads is exactly what those operations answer; an operation Cobranch opens to visitors later is exported and crawled without a change here | A list of operations kept here, which falls behind the product |
| From outside, read-only, with members' tokens | The same reads a visitor's would be, through the same code; no session holds the cluster's or the database's credentials | Querying the database, which would read what the API never serves and miss what it does |
| Both gitleaks and trufflehog, and the product's check | Each finds what the others miss: the check knows the organization's stored secrets' values, the scanners know hundreds of issuers' formats | One scanner alone |
| The repository's preview between the organization's turn and the repository's | Cobranch previews a repository only once its organization is public. The member's export reads more than a visitor will, so its scan already covers every secret; the preview shows the policies hand a visitor what was scouted and no more | A preview before anything is allowed, which Cobranch refuses |
| trufflehog without verification | Every finding is rotated anyway; verifying sends each candidate secret to its issuer | Verified findings only, which would leave a dead-looking but live credential |
| The crawl fails on anything but 401 or 404 | A visitor's read of something private is a leak whatever its status; a 400 or a 500 shows an operation the crawl couldn't reach the gate of, which a person looks at | Counting only 200s |

## Security and failure modes

- **The export holds secrets.** It is kept off shared storage, in a private directory of whoever runs it, and deleted after the decision. The reports redact gitleaks' matches; trufflehog's hold them, beside the export.
- **The tokens.** A member's token reads every private row of its organization; the session keys that runs use live in Secret Manager ([Claude Code's cluster and docs access](../../tooling/designs/claude-code-cluster-access.md)). No step writes with them but the checks' starts.
- **A secret printed transformed, or never stored.** The patterns may miss it: the residual risk that the person's reading covers.
- **The crawl's own requests.** Once something is public, its answers draw on the crawler's address's allowance; it waits out each 429's `Retry-After`.
- **Git over HTTPS isn't rate limited yet** ([ENG-346](https://linear.app/arikkfir/issue/ENG-346)): a visitor's clones of a public repository are bounded only by the Git server's capacity.

## Rollout

1. `delivery`: visitors' addresses as Traefik saw them, `visitors.trustedProxyCount: 1` ([delivery#130](https://github.com/arikkfir-org/delivery/pull/130)).
2. This page and the kit ([delivery#131](https://github.com/arikkfir-org/delivery/pull/131)).
3. `infra` alerted on visitors refused and requests surging ([infra#121](https://github.com/arikkfir-org/infra/pull/121)); the owner never asked for the alerts, and [infra#124](https://github.com/arikkfir-org/infra/pull/124) removes them.
4. On 2026-12-06 the owner ran the publication checks of organization `cobranch` and repository `website`, both clean, allowed public access in the Back-office, and made both public.

## Open questions

None. Scanning pushes to public repositories before they are accepted is the product's next step ([ENG-338](https://linear.app/arikkfir/issue/ENG-338)).
