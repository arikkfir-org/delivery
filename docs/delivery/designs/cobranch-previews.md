# Cobranch's previews

**Decision**: every open pull request that a member of [arikkfir-org/cobranch](https://github.com/arikkfir-org/cobranch) opens gets a Cobranch of its own, a preview, and no fork's pull request does: namespace `cobranch-pr-<number>`, at `https://pr-<number>.cobranch.dev.kfirs.com`, behind the hub's sign-in and Middleware `admins`, and its Git server at `https://pr-<number>.git.cobranch.dev.kfirs.com`, public as [cobranch.app](cobranch-app.md)'s is. Argo CD installs Cobranch's chart from the pull request's head commit, with that commit's images and its demo data (`seed.enabled`), on node pool `ci`; every push starts it from scratch, on a database emptied, migrated and seeded again ([ENG-239](https://linear.app/arikkfir/issue/ENG-239)); closing or merging the pull request deletes it, database and all. A preview is a real environment, for real testing: it runs the chart's replicas, resources and database volume, and cobranch.app's values, but for what differs from cobranch.app, listed below, each with the owner's reason ([ENG-236](https://linear.app/arikkfir/issue/ENG-236)). A pull request's code decides what runs in its namespace, so an AppProject admits only the kinds a preview needs and admission policies hold what each may say. Linear: [ENG-208](https://linear.app/arikkfir/issue/ENG-208). Cobranch's side, the seeds and the preview pipeline, is the [Helm chart design](https://claude.ai/artifact/LyMHXgSoNQNgHtHNfEjvA8#previews)'s.

## Why

A reviewer of a Cobranch pull request had to build both images and install the chart to try it. A preview shows the change within minutes of a push, seeded, with nothing to register or set up. Fin's pull requests have had this since its [environments](../../fin/designs/environments.md); Cobranch's follow the same shape, with the differences below.

## Design

```mermaid
flowchart LR
  subgraph cobranchrepo["arikkfir-org/cobranch, a pull request"]
    Chart["chart/cobranch at the head commit"]
    Preview["pipeline preview: cobranch, cobranch-console and<br/>cobranch-back-office, tagged with the commit's short SHA"]
  end
  subgraph delivery["delivery"]
    Set["ApplicationSet cobranch-pull-requests<br/>(platform/cobranch/manifests)"]
    Extras["platform/cobranch/pull-request: Namespace, quota,<br/>password, secrets key, HTTPRoutes, Middleware admins, NetworkPolicies"]
    Commit["platform/cobranch/pull-request-commit:<br/>Job cobranch-recreate-database"]
    Project["AppProject cobranch-pull-requests<br/>and policies cobranch-*"]
    GW["Gateway and Certificate<br/>traefik/cobranch-pull-requests"]
    GitGW["Gateway and Certificate<br/>traefik/cobranch-git, listener previews"]
  end
  Preview -- "pushes as ci-cobranch-preview" --> Reg[("Artifact Registry<br/>cobranch-previews")]
  Set -- "an Application per pull request" --> App["Application cobranch-pr-&lt;number&gt;"]
  App -- "source 1: Helm values" --> Chart
  App -- "source 2: kustomize" --> Extras
  App -- "source 3: kustomize, named after the head commit" --> Commit
  App --> NS["namespace cobranch-pr-&lt;number&gt; on pool ci:<br/>Console, Back-office, servers, Git server, push worker,<br/>mirror worker, migrate Job and seeds, seed Job, maintenance CronJob, PostgreSQL"]
  Reg -- "pulled by the nodes" --> NS
  Project -. "admits and holds" .-> NS
  GW --> NS
  GitGW -- "Git server only" --> NS
```

What `infra` provides, repository `cobranch-previews`, `ci-cobranch-preview`'s grant on it and the record `*.cobranch.dev`, is documented in its pages: [Artifact Registry](../../infra/terraform/gcp.md#artifact-registry), [IAM](../../infra/terraform/gcp.md#iam) and [DNS](../../infra/terraform/gcp.md#dns).

### A push to a pull request

```mermaid
sequenceDiagram
  autonumber
  participant Dev as Author
  participant GH as GitHub
  participant P as cobranch pipeline preview
  participant AS as ApplicationSet cobranch-pull-requests
  participant A as Application cobranch-pr-n
  participant K as namespace cobranch-pr-n
  Dev->>GH: push to a branch with an open pull request
  GH->>P: pull_request synchronize (Octomaton)
  P->>P: build the images, push :sha7 to cobranch-previews
  AS->>GH: list open pull requests, keep those members opened (every minute, Argo CD's GitHub App)
  AS->>A: head SHA changed: new revision and tag
  A->>K: wave -1: Namespace, quota, password, Middleware
  A->>K: wave 0: PostgreSQL, and Job cobranch-recreate-database-sha7 (waits for its image): drops and creates the database
  A->>K: wave 1: migrate Job: schema, then seeds, on the empty database
  A->>K: wave 2: servers, Console and Back-office, ready once the schema is theirs
  A->>K: PostSync: seed Job pushes the demo history to acme/website
  Dev->>K: https://pr-n.cobranch.dev.kfirs.com (sign-in, admins)
  Dev->>K: git clone https://pr-n.git.cobranch.dev.kfirs.com/... (a personal token, no sign-in)
```

A sync can start before pipeline `preview` has pushed the commit's images: Job `cobranch-recreate-database-<sha7>` and the migrate Job wait for theirs within 1800 seconds each (the Job's own deadline, and the migrate Job's `migrate.activeDeadlineSeconds`), and the servers and the Console wait for the migrate Job. Until the images exist, the preview serves the last push, on its database. A newer push ends that wait at once ([below](#a-newer-push)). Once the sync is healthy, the chart's seed Job (a Helm `post-install,post-upgrade` hook, which Argo CD runs as PostSync) pushes a history to `acme/website` as the demo owner, through the Git server, which the empty database lacks ([code browsing](../../cobranch/designs/code-browsing.md#configuration)).

### Every push starts from scratch

**Decision**: each new head commit of a pull request gets an empty database. Job `cobranch-recreate-database`, from delivery's `platform/cobranch/pull-request-commit`, which the ApplicationSet names after the head commit (`cobranch-recreate-database-<sha7>`), drops database `cobranch` and creates it again, in wave 0, once the commit's image exists and PostgreSQL answers. Git's objects are in that database, as Cobranch keeps them by default, so they go with it; the migrate Job then migrates and seeds it, and the seed Job pushes the demo history (owner, 2026-11-01, [ENG-239](https://linear.app/arikkfir/issue/ENG-239)).

```mermaid
flowchart LR
  Push["push: head commit sha7"] --> AS["ApplicationSet: names the Job<br/>cobranch-recreate-database-sha7<br/>and its image cobranch:sha7"]
  AS --> W0
  subgraph W0["wave 0"]
    Img["init: the head commit's image<br/>(waits for pipeline preview)"] --> Ready["waits for PostgreSQL"]
    Ready --> Drop["DROP DATABASE cobranch WITH (FORCE)<br/>CREATE DATABASE cobranch"]
  end
  W0 --> W1["wave 1: migrate Job, named by a hash of its spec,<br/>which names the same sha7: schema, then seeds"]
  W1 --> W2["wave 2: the commit's servers, Console and Back-office,<br/>new pods with empty scratch directories"]
  W2 --> PS["PostSync: seed Job pushes acme/website's history"]
  Old["the last push's Job"] -. "pruned by this sync" .-> Gone(("gone"))
```

| What | At a new head commit |
| --- | --- |
| Database `cobranch`: every table, Git's refs and objects (large objects), sessions, personal tokens, whatever a reviewer made | ❌ Dropped and created empty, then migrated and seeded |
| Server, Console and Back-office pods, and their scratch directories | ❌ Replaced: their images are the new commit's |
| PostgreSQL's server, volume and generated password; the secrets key; the namespace, routes and quota | ✅ Kept: none holds data of the last push |

The Job runs once per head commit and never on another sync of it: a retry, a self-heal or a sync that delivery's `main` starts finds the Job of that name and leaves it, and Argo CD ignores its spec, which can't change, so an edit to it reaches an open preview with its next push. The migrate Job's pod annotation `kfirs.com/database-recreated-by` names the same Job, so its name, a hash of its spec, changes whenever the database is emptied, and an emptied database is always migrated again: the first sync after this Job came emptied every preview then open, whose migrate Jobs had already run. NetworkPolicy `cobranch-recreate-database` admits the Job to PostgreSQL, beside the chart's own policy. The Job names what the chart makes from its values: Service `cobranch-postgresql` (release `cobranch`), and the database and user `cobranch`, which the ApplicationSet pins in `postgresql.auth` at the chart's defaults, so that a chart whose defaults change leaves both in step; a change to either is made in both places. The Job is a third source of its own, rather than a part of `platform/cobranch/pull-request`, so that an Application renders it only with the name and image the ApplicationSet gives it: an Application that `main` reached before its ApplicationSet did would otherwise run it, unnamed, on an image that never comes.

### A newer push

**Decision**: a push ends any sync of its pull request's preview that is still pinned to an older commit, and the next sync takes the new head commit at once ([ENG-245](https://linear.app/arikkfir/issue/ENG-245)). Argo CD pins a sync to the commit it started at and starts no other while it runs, and a newer push supersedes the older commit's build in pipeline `preview`, so that commit's images never come: until now the sync waited for them, in Job `cobranch-recreate-database-<sha7>`, for the Job's whole deadline of 1800 seconds, and the preview reached the new commit half an hour late. A build that fails leaves its commit the same way. Mutating admission policy `cobranch-superseded-syncs` (in `platform/cobranch/manifests`) marks such a sync `Terminating`, as Argo CD's own terminate does.

```mermaid
sequenceDiagram
  autonumber
  participant P as pipeline preview
  participant AS as ApplicationSet
  participant API as Kubernetes API, policy cobranch-superseded-syncs
  participant C as Argo CD's application controller
  participant K as namespace cobranch-pr-n
  Note over C,K: a sync pinned to commit A waits in wave 0: Job cobranch-recreate-database-A waits for image A
  P->>P: push B supersedes A's build: image A never comes
  AS->>API: Application cobranch-pr-n: head commit B (within a minute)
  API->>API: a sync is Running, pinned to A, and the head is B: phase Terminating
  C->>C: ends the sync: Failed, "Operation terminated", no retries
  C->>API: automated sync to B, which the last sync never tried
  C->>K: prunes Job cobranch-recreate-database-A, and in wave 0 Job cobranch-recreate-database-B waits for image B
```

The policy matches every update of an Application of AppProject `cobranch-pull-requests` in namespace `argocd`, whoever makes it, and changes it only when its sync is `Running` and pinned (the first revision of the sync's result, the commit Argo CD resumes it at) to a commit other than the head commit its first source names: the ApplicationSet's update that moves the head, and every later write of the controller while that sync still runs, so a write that raced the move can't put the sync back to `Running`. The controller then ends the sync as it ends one terminated from Argo CD's UI: it deletes the sync's running hooks, leaves every other object as it is, and marks the sync failed, which it doesn't retry. Its automated sync then starts the new head commit's, which it hasn't tried, and that sync prunes the old commit's Job. A sync of the head commit, a finished sync and every other Application go through untouched.

### When the pull request closes

```mermaid
stateDiagram-v2
  [*] --> Open: a member opens a pull request
  Open --> Open: a push, new head, new images, empty database, sync
  Open --> Gone: closed or merged
  Gone --> [*]: resources finalizer deletes everything, namespace, volume and database included
```

The generator stops listing a closed pull request, the ApplicationSet deletes its Application, and the resources finalizer deletes what it made, the Namespace with it. A reopened pull request starts again from an empty database.

### What holds a preview

```mermaid
flowchart TB
  subgraph code["What a pull request's chart may render"]
    K1["Deployments, StatefulSet, Job, CronJob, Services,<br/>ServiceAccount, budgets, NetworkPolicy,<br/>the job controller's ClusterRoles and ClusterRoleBinding"]
  end
  subgraph hub["What delivery adds"]
    K2["Namespace, ResourceQuota, Passwords and ExternalSecrets,<br/>HTTPRoutes, Middleware admins, NetworkPolicies, Job"]
  end
  code --> Proj{"AppProject cobranch-pull-requests:<br/>those kinds, namespaces cobranch-pr-* only,<br/>cluster RBAC named cobranch-pr-* only"}
  hub --> Proj
  Proj --> Pol{"Admission policies, matched by namespace name"}
  Pol --> P1["cobranch-namespaces: restricted, labelled<br/>kfirs.com/cobranch-pull-request only"]
  Pol --> P2["cobranch-http-routes: own host, own Gateway,<br/>admins first, then a rewrite at most;<br/>on traefik/cobranch-git, own Git host,<br/>Service cobranch-git-server only"]
  Pol --> P3["cobranch-middlewares: the admins ForwardAuth only"]
  Pol --> P4["cobranch-external-secrets: generators only"]
  Pol --> P5["cobranch-cluster-ip-services"]
  Pol --> P6["cobranch-node-pool: tolerates ci only, no nodeName"]
  Pol --> P7["cobranch-disruption-budgets: never block a drain"]
  Pol --> P8["cobranch-cron-jobs: one job at a time, each within an hour"]
  Pol --> P9["cobranch-cluster-roles, cobranch-job-controllers:<br/>the job controller's RBAC, its job namespaces only"]
```

| Holds | How |
| --- | --- |
| No cloud role | No grant in `infra` names a `cobranch-pr-*` namespace, and no Workload Identity pool trusts one. Git's packs live in the preview's own PostgreSQL, Cobranch's default |
| No Secret but its own | AppProject admits no Secret; the database's password and the secrets key come from Password generators; ClusterSecretStore `gcp-secret-manager` refuses namespaces labelled `kfirs.com/cobranch-pull-request`, and policy `cobranch-external-secrets` admits only generators |
| No reach beyond its host | Services are ClusterIP. A route attaches either to `traefik/cobranch-pull-requests`, with the namespace's own host, its rules sending to the namespace's Services behind `admins`, or to listener `previews` of `traefik/cobranch-git`, with the namespace's own Git host, its rules sending only to Service `cobranch-git-server` on port 80, unfiltered; NetworkPolicy `cobranch` admits only Traefik to the servers, the Git server, the Console and the Back-office, `cobranch-git-internal` only the REST and GraphQL servers to the Git server's internal port, `cobranch-seed` only the chart's seed Job to the Auth server, the REST server and the Git server, `cobranch-jobs` only the preview's own job namespaces, labelled `cobranch.dev/installation: cobranch-pr-<number>-cobranch`, to the REST, GraphQL and Git servers ([Cobranch's jobs](cobranch-jobs.md)), `cobranch-recreate-database` only Job `cobranch-recreate-database` to PostgreSQL, the chart's own only the servers, the push worker, the mirror worker and the Job to PostgreSQL |
| Admins only | On `traefik/cobranch-pull-requests`, every rule asks Middleware `admins` first, which reads the hub's session cookie, then may only rewrite the URL: Traefik runs filters in order, so a redirect or mirror before `admins` would answer any hub user. Cookies pass through to the pods, Cobranch's own session cookie and the hub's (domain `.kfirs.com`) alike: a pull request's code can read the hub's, which is why only the owner's and Dependabot's pull requests get a preview (owner, 2026-10-30). The one exception is the Git route on `traefik/cobranch-git`, which Git clients reach without the hub's sign-in: it has no filter, and the Git server signs every request in with a personal token itself (owner, 2026-11-01) |
| Sign-in without a provider | `urls.auth` deploys the chart's Auth server at `/auth`, with no identity provider: neither Keycloak nor Google takes a wildcard host in a redirect URI, and a preview reads no secret. People sign in as the seeded users (`seed.enabled`), which the sign-in page offers ([ENG-197](https://linear.app/arikkfir/issue/ENG-197)); [cobranch.app](cobranch-app.md) signs in through Google. `auth.admins` lists the seeded administrator, Ada Admin (`ada@cobranch.example`), so signing in as her opens the Back-office at `/back-office` ([ENG-219](https://linear.app/arikkfir/issue/ENG-219)) |
| No room beyond its share | ResourceQuota `cobranch`: 3 CPUs and 4Gi requested, 20Gi of memory limits, 36 pods, one volume of up to 16Gi: the chart's replicas and resources while every Deployment surges one pod and the Jobs run, with room to spare, so it holds back only a chart that asks for more than its defaults |
| No other pool | Policy `cobranch-node-pool`: pods tolerate only `kfirs.com/pool=ci` and name no node; budgets let every pod go, so a preview never keeps a CI node up |
| No cluster-wide reach | The job controller's ClusterRoles and ClusterRoleBinding are admitted by name, `cobranch-pr-<number>-…`, and held by policy `cobranch-cluster-roles`; the controller creates only the preview's job namespaces, `cobranch-pr-<number>-jobs-<organization>`, and binds itself only there, as policy `cobranch-job-controllers` holds. Those namespaces are labelled and placed as the preview's own ([Cobranch's jobs on the hub](cobranch-jobs.md)) |
| No runaway schedule | Policy `cobranch-cron-jobs`: a CronJob (the chart's maintenance) runs one job at a time, each ending within an hour, so a tightened schedule can't pile pods onto the pool |

## What differs from cobranch.app

Everything else is [cobranch.app](cobranch-app.md)'s: the chart's replicas and resources, PostgreSQL's image, pinned in this repository, maintenance, secrets key and generated database password, Git's packs in PostgreSQL, and the same network admission. A value cobranch.app gains goes to the previews in the same pull request. Until 2026-11-02 the previews followed [Cobranch's demo](cobranch.md), which cobranch.app replaced ([ENG-232](https://linear.app/arikkfir/issue/ENG-232)).

| What | cobranch.app | A preview | Why |
| --- | --- | --- | --- |
| The code | `main`'s newest chart, which pipeline `main` publishes once the commit's images are in Artifact Registry repository `cobranch` | The chart at the pull request's head commit, in Git, images from `cobranch-previews`, which pipeline `preview` pushes from any branch | What a preview is for; images built from any branch stay out of the repository every installation pulls from (owner, 2026-10-30, [ENG-208](https://linear.app/arikkfir/issue/ENG-208)) |
| The migrate Job's deadline | The chart's 10 minutes: the images are there before it syncs | 30 minutes, for the head commit's images, which pipeline `preview` may still be building when the sync starts; a newer push ends the wait ([above](#a-newer-push)) | A preview's chart is the head commit's, which nothing publishes after its images ([ENG-248](https://linear.app/arikkfir/issue/ENG-248)) |
| Hosts | `cobranch.app`, `git.cobranch.app` | `pr-<number>.cobranch.dev.kfirs.com`, `pr-<number>.git.cobranch.dev.kfirs.com` | One each, on the hub's domain (owner, 2026-10-30) |
| The gate | None: public, on Gateway `traefik/cobranch-app`, the chart's own routes | The hub's sign-in and Middleware `admins`, delivery's routes on `traefik/cobranch-pull-requests`; the Git host public | A preview signs anyone in as its seeded users, its administrator included, and runs a pull request's code |
| Sign-in | Google, which anyone signs up with; the owner administers | The seeded users, with demo data (`seed.enabled`) and no identity provider; Ada Admin administers | No identity provider takes a wildcard host in a redirect URI, and a reviewer starts from demo data (owner, 2026-10-30) |
| Database volume | 50Gi, for everyone's accounts and Git data | The chart's 8Gi | A preview holds one pull request's seeded data, and its quota allows one volume of 16Gi |
| Node pool | `system`, and `ci` for its jobs | `ci` | It scales from zero beside cobranch's CI and costs nothing new (owner, 2026-10-30); jobs run their repositories' code ([Cobranch's jobs on the hub](cobranch-jobs.md)) |
| Data across pushes | Kept: every merge upgrades cobranch.app in place | Emptied at every push: a Job named after the head commit drops and creates the database, and the migrate Job migrates and seeds it again ([above](#every-push-starts-from-scratch)) | What one push left behind can break or hide what the next one does, so testing on it can't be trusted (owner, 2026-11-01, [ENG-239](https://linear.app/arikkfir/issue/ENG-239)) |
| PostgreSQL and the cluster autoscaler | `safe-to-evict: "false"`: the autoscaler never removes its node ([cobranch.app](cobranch-app.md#decisions)) | Evictable, as every pod of a preview | A preview never keeps a CI node up, and its data is seeded again at every push, so a move costs a reviewer a few minutes and nobody their data |
| Guards | AppProject `cobranch-app` and policies `cobranch-app-http-routes` and `cobranch-app-cluster-ip-services`, and for its jobs `cobranch-cluster-roles`, `cobranch-job-controllers`, `cobranch-namespaces` and `cobranch-node-pool` ([Cobranch's jobs on the hub](cobranch-jobs.md)) | ResourceQuota `cobranch` and policies `cobranch-*` ([above](#what-holds-a-preview)) | They share pool `ci` with every repository's CI; sized and written to admit what the chart's defaults run, so they change nothing a preview does while its chart stays within them |

A preview made before this table held keeps the 1Gi database volume it started with until its pull request closes: a StatefulSet's volume claim templates can't change, so the ApplicationSet ignores them on a preview that exists ([below](#decisions)).

## Decisions

| Decision | Why | Rejected |
| --- | --- | --- |
| Node pool `ci` | cobranch's pull requests' code already runs there, in CI; it scales from zero and costs nothing new (owner, 2026-10-30) | `system`, beside Argo CD, Traefik and Keycloak; `fin`, Fin's own; a fourth pool to pay for |
| Repository `cobranch-previews` and ServiceAccount `ci-cobranch-preview`, from any branch | `cobranch` is public and its pull requests' CI runs Dependabot's code: it must not be able to replace Fin's preview images in `previews`, nor `cobranch`'s `main` and release tags | `previews`, shared with Fin; `ci-cobranch-release`, `main` and `v*` only |
| Host `pr-<number>.cobranch.dev.kfirs.com` | Cobranch's hosts on the hub are temporary: its own installation has a domain of its own, `cobranch.app`, out of reach of any cookie a preview sets. The demo, at `cobranch.dev.kfirs.com` until 2026-11-02, took the `__Host-` cookie prefix, which no preview could set for it (owner, 2026-10-30) | `pr-<number>.cobranch-previews.dev.kfirs.com`, off the demo's domain |
| Cookies reach a preview's pods | Cobranch signs people in with a cookie of its own, and Traefik's header filter can't drop one cookie and keep another; the hub's cookie is readable by code the owner or Dependabot wrote, which already runs in CI (owner, 2026-10-30) | Removing `Cookie` on every rule, as previews did until Cobranch's sign-in ([ENG-197](https://linear.app/arikkfir/issue/ENG-197)); a provider per preview |
| Label `kfirs.com/cobranch-pull-request` | Fin's `kfirs.com/pull-request` also admits a namespace to NATS, which takes no credentials, and to Fin's Gateway | Reusing Fin's label |
| The route, Middleware, quota, password and secrets key from delivery, as a second source, and the Job that empties the database as a third | A pull request's code then decides no host, Gateway or gate; the chart stays the product, with nothing of the hub in it | The chart's own HTTPRoute (`httpRoute.enabled`) |
| Pull requests that `cobranch`'s members open: its owner, whose sessions open them as the owner, and Dependabot | `cobranch` is public: GitHub lists forks' pull requests among `cobranch`'s and serves their head commits from `cobranch`, and Argo CD's generator drops the repository a pull request comes from, so a fork's chart could run anything on pool `ci`. Its post-selector on the author keeps every member's pull request automatic and every stranger's out; a new collaborator is added to it (owner, 2026-10-30) | A label `preview` that members add by hand; matching `cobranch`'s branch list, which still previews a fork named like a `cobranch` branch at its commit |
| A public Git host for every preview, Dependabot's included | A reviewer tries a pull request's Git changes with a real Git client, which can't pass the hub's sign-in. The Git server there is the pull request's own code, so anyone can reach what it serves, as the owner accepted (owner, 2026-11-01) | The owner's pull requests only; no Git in previews; listeners on `traefik/public`, which need `kfirs.com/public-ingress` on the namespace, which [policy `cobranch-namespaces`](#what-holds-a-preview) refuses |
| The chart's replicas, resources and database volume | "Preview should be treated as real environments, they are meant for real testing, and if they are configured as lightweight or not as real envs are configured, I can't trust the testing I do on them" (owner, 2026-11-01). Against one replica each, five open previews ask pool `ci` for about 1.6 CPUs and 2Gi more, a fifth of one of its nodes | One replica of every workload and a 1Gi volume, as previews ran until [ENG-236](https://linear.app/arikkfir/issue/ENG-236), which hid what only a second replica or a fuller database shows |
| A preview keeps the database volume it started with | A StatefulSet's volume claim templates can't change, so a chart or a value that sizes the volume otherwise would fail every sync of the previews already open; the ApplicationSet ignores them on a StatefulSet that exists (`RespectIgnoreDifferences`), and a new preview gets the chart's | Recreating every open preview by hand; syncs that fail until their pull requests close |
| A Job named after the head commit drops and creates the database, once the commit's image exists | Argo CD runs a Job of a new name once and leaves it on every later sync, as it does the chart's migrate Job, so a new head commit, and nothing else, empties the database; PostgreSQL keeps its volume, so nothing is left behind and nothing waits for a volume; waiting for the image keeps the last push serving while pipeline `preview` builds, and keeps it when the build fails. No change to the chart: the Job is the hub's, beside the routes | An Application, and a namespace, per head commit: the old preview's deletion races the new one's sync, and two namespaces share a host meanwhile; a database volume per head commit, which the chart can't name and a StatefulSet can't change; an `emptyDir` or ephemeral volume, which a drain or a restart empties too, unlike cobranch.app's; a PreSync hook, which Argo CD runs on every sync, retries and self-heals included |
| A newer push ends a sync still pinned to an older commit, through mutating admission policy `cobranch-superseded-syncs` | Argo CD pins a sync to the commit it started at, starts no other while it runs, and has no setting to drop one whose commit has moved on; marking it `Terminating` is how Argo CD's own terminate works, the policy needs no workload, credentials or write access of its own, and it ends a sync whose build failed as well as one whose build was superseded. Run against Argo CD 3.5.5's controller, the sync ended 0.1 seconds after the head moved and the new commit's started 3 seconds later | A shorter deadline on the Job: a slow build would then fail the head commit's sync, which can't run again, since its Job can't; Argo CD's `controller.sync.timeout.seconds`: every Application's syncs, and one it ends at the head commit isn't tried again; building every commit in pipeline `preview` instead of superseding the older one's build: it builds and deploys each commit in turn, and a failed build still stalls; a CronJob that terminates them: it needs write access to Applications, which is write access to what Argo CD deploys; the Job asking GitHub for the head commit: unauthenticated requests share the cluster's address and rate limit, and a token would sit in a namespace that runs a pull request's code |
| Pull requests only, no merge queue entries | A preview is for a reviewer; Cobranch's CI tests the chart on kind for every merge group | Fin's per-entry environments, which its end-to-end suite needs |

## Security and failure modes

- A preview runs a pull request's code on pool `ci`, beside other repositories' CI runs, as cobranch's CI already does there. Only a pull request that `cobranch`'s owner or Dependabot opens gets one: a fork's pull request runs nothing here, as Octomaton runs nothing for it in CI. A collaborator who isn't in the ApplicationSet's list gets no previews until added.
- A preview's Git server faces the internet, and it runs the pull request's code, which could serve anything there: only the owner's and Dependabot's pull requests get a preview, and the route reaches no other workload.
- A pull request whose chart predates cobranch's `seed.enabled` value, its `maintenance` values, `urls.auth` and `authServer`, `urls.admin`, `urls.backOffice`, `images.backOffice`, `adminServer` and `backOffice`, `secretsKey`, `urls.git`, `gitServer` and `pushWorker`, `controller` and `jobs`, or `mirrorWorker`, fails to render: the chart's values schema refuses unknown keys. So does one whose chart predates Git's packs in the database ([cobranch#38](https://github.com/arikkfir-org/cobranch/pull/38)), which required `blob.url`. Rebasing it on `main` fixes it; until then its Application shows the error and runs nothing.
- A preview's pods receive the hub's session cookie, so a pull request's code could act as its visitor on the hub's tools until the session ends: the ApplicationSet previews only pull requests the owner or Dependabot opens. A preview can set a cookie for `cobranch.dev.kfirs.com`, which no Cobranch serves since the demo went; `cobranch.app` is on a domain of its own.
- A commit whose migrate Job fails keeps failing on every retry (the Job is named by a hash of its spec); the next push recovers.
- A commit whose images never come leaves Job `cobranch-recreate-database-<sha7>` waiting until its deadline, then failed: the preview keeps the last push's servers and database, and the next push recovers at once, ending that wait ([a newer push](#a-newer-push)). Deleting that Job by hand makes Argo CD create it again, which empties the database without migrating it again; the next push recovers.
- Policy `cobranch-superseded-syncs` ignores its own errors (`failurePolicy: Ignore`): it guards nothing, and if it fails, a sync pinned to an older commit waits for its deadline, as before. A sync it ends is in no history, which Argo CD keeps of successful syncs only: it shows as an event of the Application, a sync operation failed with "Operation terminated", and as its last operation only until the next sync starts, seconds later. It reads Argo CD's Application as Argo CD 3.5 writes it (`status.operationState.syncResult.revisions`, `spec.sources`): an Argo CD that moves either makes it match nothing, and the wait comes back.
- Whatever a reviewer made in a preview (organizations, repositories, pushes, sessions, personal tokens) lasts until the pull request's next push.
- Argo CD's GitHub App lists the pull requests: the owner installs it on `cobranch` as well as `fin`. Without it the ApplicationSet lists nothing and no preview appears.

## Rollout

1. `infra`: repository `cobranch-previews`, its grants and the record `*.cobranch.dev`, applied on merge.
2. `delivery`: this design, ServiceAccount `ci-cobranch-preview`, the secret store's condition, the Gateway and Certificate, AppProject, policies and ApplicationSet. The owner adds `cobranch` to Argo CD's GitHub App installation.
3. `cobranch`: `db/seeds/`, `seed.enabled` and pipeline `preview`. Its own pull request is the first preview that renders; the others open before it fail to render until rebased on it.
4. `infra`: records `git.cobranch.dev` and `*.git.cobranch.dev` ([infra#103](https://github.com/arikkfir-org/infra/pull/103)); cobranch: the Git server and the push worker ([cobranch#29](https://github.com/arikkfir-org/cobranch/pull/29)); then `delivery`: Gateway `traefik/cobranch-git`, each preview's Git route and values, and the Git routes in policy `cobranch-http-routes` ([delivery#102](https://github.com/arikkfir-org/delivery/pull/102)). Pull requests opened before cobranch's Git server fail to render until rebased on it.
5. `delivery`: the chart's replicas, resources and database volume, the quota that fits them, and the table of what still differs from the demo ([ENG-236](https://linear.app/arikkfir/issue/ENG-236)). Open previews take them on their next sync; one made before keeps its 1Gi volume.
6. cobranch: Git's packs in PostgreSQL by default ([cobranch#38](https://github.com/arikkfir-org/cobranch/pull/38)); then `delivery`: the previews on that default, with the chart's two Git servers, and PostgreSQL's image pinned as the demo's ([ENG-237](https://linear.app/arikkfir/issue/ENG-237)). Open previews take them on their next sync; one whose chart predates cobranch#38 fails to render until rebased on it.
7. `delivery`: Job `cobranch-recreate-database` (`platform/cobranch/pull-request-commit`), its NetworkPolicy, and the ApplicationSet's third source and the migrate Job's annotation ([ENG-239](https://linear.app/arikkfir/issue/ENG-239)). Every open preview takes it on its next sync, which empties its database, migrates and seeds it once; every push after that starts from scratch.
8. `delivery`: the demo goes, and the previews follow cobranch.app's values instead ([ENG-232](https://linear.app/arikkfir/issue/ENG-232)); `cobranch-environment` keeps the previews and listener `previews` of `traefik/cobranch-git`.
9. `delivery`: mutating admission policy `cobranch-superseded-syncs` ([ENG-245](https://linear.app/arikkfir/issue/ENG-245)). A sync already waiting for a superseded commit's images when it lands ends at the controller's next write to its Application, within a few minutes; no manual step.
10. cobranch: the chart's `controller` and `jobs` values; then `delivery`: the job controller's RBAC in AppProject `cobranch-pull-requests`, policies `cobranch-cluster-roles` and `cobranch-job-controllers`, the job namespaces in `cobranch-namespaces` and `cobranch-node-pool`, and the `controller` and `jobs` values; then cobranch: the controller ([Cobranch's jobs on the hub](cobranch-jobs.md#rollout), [ENG-214](https://linear.app/arikkfir/issue/ENG-214)).
