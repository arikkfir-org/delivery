# Hosting cobranch.app

**Decision**: `https://cobranch.app` is Cobranch's hosted service: anyone signs up with Google, creates organizations and repositories, and clones, fetches and pushes at `https://git.cobranch.app`. The hub runs it in namespace `cobranch-app` from Cobranch's `main`, through the chart that `main` publishes for a commit once its images are pushed: every merge upgrades it in place, the migrate Job first, and its database volume keeps the data, Git repositories included, across every sync. It is public, on Traefik's public entry point through a Gateway of its own, with no hub sign-in in front: Cobranch signs everyone in itself, and its Back-office answers only the installation's administrator. It uses no bucket, and nothing backs it up yet (owner, 2026-11-01). It replaced the demo at `cobranch.dev.kfirs.com`, which the owner took down once `cobranch.app` answered and their first push to it worked (2026-11-02); previews stay ([Cobranch's previews](cobranch-previews.md)). Linear: [ENG-232](https://linear.app/arikkfir/issue/ENG-232). Its Google Cloud side is infra's ([cobranch.app in GCP](../../infra/designs/cobranch-app.md)).

## Why

The owner asked for Cobranch's own hosted service once Git hosting was live: `cobranch.app` open for sign-up, deploying Cobranch's `main` and keeping its data through upgrades, beside `cobranch.dev`'s static site ([Cobranch's site](cobranch-site.md), now [Cobranch's website](cobranch-website.md)), with no demo left. The demo couldn't become it: it sat behind the hub's sign-in, and its users signed in through the hub's Keycloak, which admits only the people it declares.

## Design

```mermaid
flowchart LR
  User["Browser"] -- "https://cobranch.app" --> GW
  Git["git clone, fetch, push<br/>a personal token as password"] -- "https://git.cobranch.app" --> GW
  GW["Gateway traefik/cobranch-app<br/>public entry point (9443)<br/>listeners app and git<br/>certificate cobranch-app"]
  subgraph ns["namespace cobranch-app"]
    R["the chart's HTTPRoutes<br/>/ Console, /api REST, /graphql GraphQL,<br/>/auth Auth, /admin Admin, /back-office Back-office;<br/>git.cobranch.app Git server"]
    W["Console, Back-office, REST, GraphQL,<br/>Auth, Admin and Git servers, push worker,<br/>mirror worker, migrate Job, maintenance CronJob"]
    PG[("PostgreSQL, 50Gi volume<br/>accounts and Git data")]
  end
  GW --> R --> W
  W --> PG
  W -- "Auth server" --> Google["Google sign-in<br/>OAuth client of project arikkfir"]
```

### A merge to cobranch's main

```mermaid
sequenceDiagram
  participant G as cobranch's main
  participant P as pipeline main
  participant R as Artifact Registry
  participant A as Argo CD
  participant K as namespace cobranch-app
  G->>P: push, the newest waiting one
  P->>R: images, tagged with the commit's short SHA
  P->>R: then the chart, 0.0.0-main.n.g and the short SHA
  Note over A,K: meanwhile Synced and Healthy on the previous chart
  A->>R: lists the charts, about every three minutes
  R-->>A: a higher version
  A->>K: wave 0: PostgreSQL, its pod and volume kept
  A->>K: wave 1: migrate Job, its image already there
  K-->>A: the schema is the commit's
  A->>K: wave 2: servers, Console and Back-office roll out by surging
  Note over K: the old pods serve until the new ones are ready
```

Argo CD follows `main`'s charts, not its head in Git. Pipeline `main` publishes a commit's chart only once it has pushed the commit's images, at `0.0.0-main.<n>.g<short SHA>`, where `n` counts `main`'s commits up to it, with the short SHA as its app version, which the images' tags default to ([the Cobranch repository](../../cobranch/designs/repository.md)). Application `cobranch-app` installs the highest of them (`>=0.0.0-main.0, <0.0.0`, which only `main`'s charts match), so it stays Synced and Healthy on the previous chart until the merge's images are there, and its migrate Job never waits for an image. A push that a newer one overtakes while it waits is never built, so it publishes no chart and never rolls out: the newer one does. Until 2026-11-02 it followed `main` in Git, as the demo had ([hosting Cobranch's demo](cobranch.md#a-merge-to-cobranchs-main)): each merge's migrate Job waited 6 to 12 minutes for its images, and one whose build was overtaken held cobranch.app on the old version for the Job's 30-minute deadline ([ENG-248](https://linear.app/arikkfir/issue/ENG-248)). Nothing is recreated: the StatefulSet's volume outlives every sync, and a migration that fails leaves the old version running.

### Sign-in

```mermaid
sequenceDiagram
  participant B as Browser
  participant Au as Auth server, cobranch.app/auth
  participant Go as Google
  B->>Au: Sign in with Google
  Au->>Go: authorize, PKCE and nonce, redirect https://cobranch.app/auth/callback
  Go-->>B: consent screen of project arikkfir's app
  B->>Au: callback with code
  Au->>Go: exchange the code
  Au->>Au: new identity: sign up under the Back-office's policy (anyone until changed),<br/>the owner's email becomes Installation admin
  Au-->>B: cookie __Host-cobranch-session
```

### The hub's side

| Cobranch asks for | The hub provides |
| --- | --- |
| The chart, installed with its values | Application `cobranch-app`, project `cobranch-app`: `oci://me-west1-docker.pkg.dev/arikkfir/cobranch/charts/cobranch` at `>=0.0.0-main.0, <0.0.0`, `main`'s newest chart, release `cobranch`, Helm's tests skipped, automated sync with prune and self-heal, ten retries, each from `main`'s newest chart; wave 1, after the Gateway |
| Its images | `me-west1-docker.pkg.dev/arikkfir/cobranch`, tagged with the chart's app version: its commit's short SHA |
| `urls.*` | `https://cobranch.app` for the Console, `/api`, `/graphql`, `/auth`, `/admin` and `/back-office` beside it, and `https://git.cobranch.app` for the Git server. One host for everything but Git, so the session cookie is `__Host-cobranch-session` |
| `httpRoute` | On: the chart's own routes, one per workload, each stripping its URL's path, with `parentRefs` Gateway `traefik/cobranch-app`. AppProject `cobranch-app` admits HTTPRoutes, and the Gateway admits them from this namespace only |
| `auth.providers` | `google` (preset `google`), the client the owner made by hand ([manual steps](../../infra/designs/cobranch-app.md#manual-steps)); its secret is Secret `cobranch-google`, key `client-secret`, from ExternalSecret `cobranch-google` on `cobranch-app-google-client-secret`. Reloader restarts the Auth server when it changes |
| `auth.signUp`, `organizations.selfServe` | Left to the Back-office: anyone signs up and creates organizations until the administrator changes either there, with no deploy |
| `auth.admins` | The owner's email: the installation's administrator, who runs it from `https://cobranch.app/back-office` |
| `blob.url` | Unset: Cobranch keeps Git data in its PostgreSQL by default ([ENG-237](https://linear.app/arikkfir/issue/ENG-237)). No installation of ours uses a bucket (owner, 2026-11-01) |
| `postgresql.auth.existingSecret`, `secretsKey` | Secrets `cobranch-postgresql-password` and `cobranch-secrets-key`, made once in the cluster by ESO `Password` generators (`refreshPolicy: CreatedOnce`) |
| `postgresql.image` | `docker.io/library/postgres:18.6-alpine`, set here rather than taken from the chart ([decisions](#decisions)) |
| `postgresql.storage.size` | 50Gi, for everyone's Git data as well as their accounts. A StatefulSet's volume claim template can't change after its first sync: growing the volume later means editing its claim by hand, which the default storage class allows |
| `postgresql.podAnnotations` | `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`: the cluster autoscaler never removes the node PostgreSQL runs on ([decisions](#decisions)) |
| Placement and size | Every pod on node pool `system` ([node pools](node-pools.md)), with the chart's requests and memory limits and no CPU limit ([resource requests](resource-requests.md)): Git's packing for a push takes only idle CPU beyond its request, and every neighbour keeps the CPU it requests |
| Admission | Policy `cobranch-app-http-routes`: an HTTPRoute in namespace `cobranch-app` attaches to Gateway `traefik/cobranch-app` only, never to `traefik/protected` or `traefik/public`, which take routes for any `*.kfirs.com` host. Policy `cobranch-app-cluster-ip-services`: its Services are of type `ClusterIP`, with no external IPs |
| Jobs | The chart's job controller on pool `system`, its ClusterRoles and ClusterRoleBinding admitted by name, `cobranch-app-…`; the organizations' jobs in namespaces `cobranch-app-jobs-<organization>` on pool `ci`. Policies `cobranch-cluster-roles`, `cobranch-job-controllers`, `cobranch-namespaces` and `cobranch-node-pool` hold them, with `jobs.admissionPoliciesEnabled` off ([Cobranch's jobs on the hub](cobranch-jobs.md)) |
| `delivery.clusters.allowedCIDRs` | `10.30.0.1/32`, the hub's API server at its in-cluster address, the one private address a target's kubeconfig may name: organization `cobranch` delivers its website there, as an account of namespace `cobranch-website` ([Cobranch's website](cobranch-website.md)), and organization `kfirs` the family's, as an account of `kfirs-website`, and its previews, as an account that changes namespaces `kfirs-website-preview-<branch>` alone ([the family's website](kfirs-website.md)). `delivery.inCluster.enabled` stays off |
| `visitors.*` | `trustedProxyCount: 1`: Traefik is the one proxy in front of the REST and GraphQL servers, and it sees the caller's own address, since the passthrough load balancer before it keeps it (`externalTrafficPolicy: Local`), so the servers count a visitor's requests by the address Traefik appends to `X-Forwarded-For` ([public access](#public-access)). At the chart's 0 they would read Traefik's, and every visitor would share one allowance. `requestsPerMinute` and `costlyReadsPerMinute` keep the chart's 300 and 30 a minute, per address and replica |
| Mirrors | The chart's mirror worker on pool `system`, with the chart's sizes: it pushes repositories to the remotes they mirror to, over HTTPS and SSH, at public addresses only, since `mirrorWorker.allowedCIDRs` stays empty ([Cobranch's remote mirrors](../../cobranch/designs/remote-mirrors.md)). Nothing reaches its pods but the metrics' collectors |
| Network admission | NetworkPolicy `cobranch`: only namespace `traefik`, on 8080, to the Console's, the Back-office's and the servers' pods. NetworkPolicy `cobranch-git-internal`: only the REST and GraphQL servers' pods, on 8081, to the Git server's, for their internal call that reads trees and files. NetworkPolicy `cobranch-metrics`: only namespace `gmp-system`, on 9464, to the servers', the push worker's and the mirror worker's pods ([monitoring](#monitoring)). NetworkPolicy `cobranch-jobs`: only the job namespaces labelled `cobranch.dev/installation: cobranch-app-cobranch`, on 8080, to the REST, GraphQL and Git servers' pods, for runs' API calls and checkouts ([Cobranch's jobs](cobranch-jobs.md)). The chart's own admits only the servers, the push worker, the mirror worker, the migrate Job and the maintenance CronJob to PostgreSQL |
| `telemetry.metrics` | `exporter: prometheus`: every server, the push worker and the mirror worker serve their metrics at `/metrics` on port `metrics`, 9464 ([monitoring](#monitoring)) |

### Public access

```mermaid
flowchart LR
  V["Visitor: no credential,<br/>or signed in with no role there"] -- "https://cobranch.app/api, /graphql" --> LB["passthrough load balancer<br/>externalTrafficPolicy: Local<br/>keeps the caller's address"]
  LB --> T["Traefik<br/>appends it to X-Forwarded-For"]
  T --> S["REST and GraphQL servers<br/>visitors.trustedProxyCount: 1<br/>300 requests, 30 costly reads<br/>a minute, per address and replica"]
  S --> Q{"Back-office:<br/>public access"}
  Q -- "forbidden" --> N["401 or 404 for every read"]
  Q -- "allowed, since 2026-12-06" --> P["public organizations and<br/>repositories, read only"]
```

Cobranch lets an Owner make an organization and its repositories public, readable by anyone, where the installation allows public access ([public access](../../cobranch/designs/public-access.md)). On cobranch.app the owner allowed it on 2026-12-06 and made organization `cobranch` and its repository `website` public; every other read by a caller with no role there answers 401 or 404. The administrator allows it in the Back-office, and forbids it again there at once, with no deploy, as sign-up and self-serve organizations are set; Anonymous's grants stay while it is forbidden, so allowing it again restores exactly what was public. Before that, the owner scanned what would turn public, once, with Cobranch's publication check ([public access on cobranch.app](cobranch-app-public-access.md), [ENG-345](https://linear.app/arikkfir/issue/ENG-345)).

This repository sets only how the servers read a visitor's address: Traefik is the one proxy in front of them, and appends the caller's own address to `X-Forwarded-For`, which the servers read as `visitors.trustedProxyCount: 1` says. Traefik trusts no forwarded headers from outside, so a caller can't name an address of its choosing. Each REST and GraphQL replica holds an address to the chart's 300 requests and 30 costly reads a minute in memory; Git's clones and fetches aren't counted yet ([ENG-346](https://linear.app/arikkfir/issue/ENG-346)).

### Monitoring

```mermaid
flowchart LR
  subgraph ns["namespace cobranch-app"]
    S["REST, GraphQL, Auth, Admin and Git servers,<br/>push worker, mirror worker:<br/>/metrics on port metrics (9464)"]
    PM["PodMonitoring cobranch<br/>every 30 s"]
  end
  C["Managed Service for Prometheus<br/>collectors, namespace gmp-system"] -- "scrape, admitted by<br/>NetworkPolicy cobranch-metrics" --> S
  PM -. "selects" .-> S
  C --> CM[("Cloud Monitoring<br/>project arikkfir")]
  G["Grafana, dashboard Cobranch<br/>folder Hub, PromQL"] --> CM
  A["infra's alert policies<br/>email the owner"] --> CM
```

Cobranch exports its metrics through OpenTelemetry to whatever an operator runs ([Cobranch's monitoring](../../cobranch/designs/monitoring.md)); the hub takes them in Prometheus's format, since its cluster already runs Managed Service for Prometheus, which the GKE cluster turns on ([the cluster](../../infra/terraform/gcp.md)). PodMonitoring `cobranch` selects the release's pods and scrapes port `metrics`, which only the servers, the push worker and the mirror worker declare, so the Console, the Back-office, PostgreSQL and the Jobs aren't scraped. The collectors write each series to Cloud Monitoring with the pod's `namespace`, `pod` and `container`, beside the workload's own `service_name`.

| Shows | Dashboard `Cobranch` (Grafana, folder Hub), each from PromQL over namespace `cobranch-app` |
| --- | --- |
| Console | Page view time, 95th percentile, by page and navigation; Git reads per view; views per minute |
| APIs | Route time, 95th percentile, by server and route; the share of 5xx answers by server; requests per minute; GraphQL root field time |
| Git server | Throwaway repository build time and disk, 95th percentile, by operation; repositories per minute; the pack cache's hit rate; its usage per pod against its limit |

The alerts on the ones that matter, and the email they send, are `infra`'s: alert policies in Cloud Monitoring, which keep working while Grafana is down ([cobranch.app in GCP](../../infra/designs/cobranch-app.md)).

What `infra` provides, the records `cobranch.app` and `git.cobranch.app`, cert-manager's grant on zone `cobranch-app` and the secret's container, is in its pages ([cobranch.app in GCP](../../infra/designs/cobranch-app.md)). ClusterIssuers `letsencrypt` and `letsencrypt-staging` solve `cobranch.app`'s challenges in zone `cobranch-app`.

## Decisions

| Decision | Why | Rejected |
| --- | --- | --- |
| Start empty, in a namespace of its own | The demo's users are the hub's Keycloak identities: Cobranch refuses a new sign-up whose verified email another identity holds, so they couldn't sign in with Google; a public service starts without test data. A new namespace lets `cobranch.app` answer before the demo goes, all in Git | The demo turned into `cobranch.app` in place, keeping its data and the hub's provider |
| Sign-in with Google, directly, with a client in project `arikkfir` | Cobranch's `google` preset needs only a client; anyone with a Google account signs up. The client sits beside the hub's own Google client, under the project's existing consent screen (owner, 2026-11-01) | A Keycloak realm brokering Google: sign-in would pass through `id.kfirs.com`, and the client is still made by hand. A Google Cloud project of its own, whose consent screen would name Cobranch |
| Public, with no hub gate | The hub's gate covers `kfirs.com` only, and a hosted service is for anyone. The Admin API checks every caller's permissions, so the public Back-office answers only the administrator | The Back-office behind the hub's sign-in: on another domain, the session cookie couldn't be `__Host-`, and the chart's URLs must share a parent domain |
| A Gateway of its own | Listeners on `traefik/public` admit by label, which would let this namespace's routes answer for any `*.kfirs.com` name | Listeners on `traefik/public`, with `kfirs.com/public-ingress` on the namespace |
| The chart's routes | As any operator installs Cobranch; with no Middleware to add, the hub's own routes would repeat the chart's | The demo's own HTTPRoutes |
| Git at `git.cobranch.app`, HTTPS only | The Console owns every path of the apex; SSH needs a TCP entry point and an address of its own, which can come later | Git under `/git`; SSH from day one |
| `main`'s newest chart, not `main`'s head in Git | Pipeline `main` publishes a chart only once its images are pushed, so no rollout waits for them, and a build that a newer push overtook holds none; cobranch.app stays Synced and Healthy until there is a commit to roll out ([ENG-248](https://linear.app/arikkfir/issue/ENG-248)) | `main` in Git, with the migrate Job waiting for its images, which held each rollout for 6 to 12 minutes, and for 30 when a build was overtaken; ending a sync when `main` moves on, as the previews do ([a newer push](cobranch-previews.md#a-newer-push)), which still starts before the images exist; Argo CD Image Updater, which moves the images but not the chart that goes with them |
| PostgreSQL's image pinned here | A new major can't start on the old one's data, so moving to it is a dump and restore done on purpose, in a change of this repository | Following the chart's image, which a merge to Cobranch's `main` can move to a new major under live data |
| Git data in PostgreSQL, no bucket | Cobranch's default; a bucket stays a supported option of the product, which no installation of ours is to use (owner, 2026-11-01) | Bucket `arikkfir-cobranch-app`, which infra made first and removed before anything used it |
| PostgreSQL off the autoscaler's scale-down | Its one replica is all of cobranch.app's state. A move took three minutes, in which every request that needed it failed, and the cluster's profile consolidates the system pool often ([root cause](../root-causes/2026-11-02-cobranch-app-down-while-its-database-moves.md)). The node it runs on stays, which the pool's minimum of one node keeps anyway | A replicated PostgreSQL that fails over, which would cover upgrades too but needs an operator, for later; the `balanced` profile, which only makes consolidation rarer, for the whole cluster ([node autoscaling](../../infra/designs/node-autoscaling.md)); a budget of `minAvailable: 1`, which blocks GKE's upgrades too ([disruption budgets](disruption-budgets.md#decisions)) |
| No backups yet | The owner's call at launch (2026-11-01) | A nightly `pg_dump` to a bucket the dump could only add to; Backup for GKE |
| Metrics scraped by Managed Service for Prometheus | The cluster runs its collectors already; Cloud Monitoring keeps the series, Grafana reads them with the role it has, and nothing new runs or needs a grant ([ENG-235](https://linear.app/arikkfir/issue/ENG-235)) | Cobranch pushing OTLP to the Telemetry API, which needs an OpenTelemetry Collector to authenticate, or a role on every server's ServiceAccount; a Prometheus of our own |
| Public access allowed in the Back-office, not in this repository | Forbidding it again must work at once, without a review, CI and a sync, and the product keeps the setting there, as it keeps sign-up and self-serve organizations | A chart value that pins the setting, so that a pull request here allows and forbids it: forbidding it would wait for a merge and a sync |
| The dashboard in Git, read only | A change to it is reviewed like any other; Grafana re-reads the mounted files without a restart | Dashboards made in Grafana's UI, kept only in its database |

## Security and failure modes

- **The metrics endpoint.** It answers anyone who reaches port 9464, and holds only Cobranch's metrics, nothing about users; NetworkPolicy `cobranch-metrics` admits only the collectors. A scrape that fails leaves gaps in the dashboard; once `infra`'s alert policies land (rollout step 7), one emails the owner when no server has been scraped for 15 minutes, and until then nothing does.

- **Anyone signs up.** Cobranch has no quotas yet: a user can create repositories and push up to the Git server's 2 GiB a push. The administrator can set sign-up to invitations or domains, or turn off self-serve organizations, in the Back-office at once. What a user creates stays private until its Owner makes it public, which the Back-office allows since 2026-12-06; only organization `cobranch` and repository `website` are public ([public access](#public-access)).
- **The public Back-office and Admin API.** The Admin API denies by default; only `auth.admins` holds Installation admin, through a verified Google email.
- **A merge reaches the cluster unreviewed by this repository.** AppProject `cobranch-app` admits only namespace `cobranch-app` and the chart's kinds, HTTPRoutes included, with no Secret and no cluster-scoped object but the job controller's ClusterRoles and ClusterRoleBinding, by name, which policy `cobranch-cluster-roles` holds ([Cobranch's jobs on the hub](cobranch-jobs.md)). Policy `cobranch-app-http-routes` holds the routes to Gateway `traefik/cobranch-app`, whose listeners answer only for `cobranch.app` and `git.cobranch.app`, and policy `cobranch-app-cluster-ip-services` keeps every Service inside the cluster, so nothing reaches the pods but through that Gateway. The namespace enforces the restricted Pod Security Standard.
- **Pipeline `main` fails.** A commit whose images or chart fail to publish gets no chart, so cobranch.app stays on the previous one, Synced and Healthy, until a later merge's build publishes; only the failed check on the commit says so. While Argo CD can't read the registry, cobranch.app keeps running what it has, and its Application shows the error.
- **The client's secret.** Bumping it in the Google Cloud console and adding a version of `cobranch-app-google-client-secret` rotates it; External Secrets syncs it within its refresh interval, and Reloader restarts the Auth server.
- **Losing the database.** Its volume, a zonal persistent disk replicated within its zone, holds everyone's data, Git repositories included, and nothing backs it up yet: losing it loses them all. Deleting namespace `cobranch-app`, or cascade-deleting Application `cobranch-app-environment`, deletes it.
- **Moving the database.** PostgreSQL runs one replica, so cobranch.app is down whenever it moves: about three minutes, while its volume detaches, reattaches on another node, and PostgreSQL starts. The cluster autoscaler never moves it (`safe-to-evict: "false"`). GKE's node upgrades, in the cluster's maintenance window, and its repairs still drain the node, as its budget allows.
- **A full volume.** Pushes, and then every write, fail once the 50Gi fill; Cobranch has no quotas yet. Growing the volume is the owner's, by editing its claim.
- **The password and secrets key.** Deleting either Secret makes a new one, which the database refuses, or which no longer opens the client secrets that the Back-office sealed.

## Rollout

1. `infra`: the records, cert-manager's grant and the secret's container ([infra#105](https://github.com/arikkfir-org/infra/pull/105)), applied by pipeline `apply` on merge; [infra#106](https://github.com/arikkfir-org/infra/pull/106) removes the two buckets it also made.
2. Cobranch: Git data in PostgreSQL by default, with `blob.url` optional ([ENG-237](https://linear.app/arikkfir/issue/ENG-237)), on Cobranch's `main`.
3. The owner makes the Google client and adds its secret ([manual steps](../../infra/designs/cobranch-app.md#manual-steps)).
4. This repository: `cobranch-app-environment` and its manifests, the ClusterIssuers' solver for `cobranch.app`, and the link from `cobranch.dev`. Open `https://cobranch.app`, sign up with Google, and push to a new repository at `https://git.cobranch.app`.
5. This repository and `infra`: the demo goes once the owner's first push to `cobranch.app` works (owner, 2026-11-02): `cobranch-environment` keeps only the previews and their Git listener ([delivery#112](https://github.com/arikkfir-org/delivery/pull/112)), and `infra` then removes the demo's records, Keycloak client and bucket ([hosting Cobranch's demo](cobranch.md#rollout)).
6. This repository: PostgreSQL kept off the cluster autoscaler's scale-down after it took cobranch.app down for three minutes ([ENG-243](https://linear.app/arikkfir/issue/ENG-243), [root cause](../root-causes/2026-11-02-cobranch-app-down-while-its-database-moves.md)). Merging restarts PostgreSQL once, for the new annotation: a StatefulSet deletes its pod before making the new one, which the scheduler may place on another system node. On the same node it is back in seconds; on another, it takes the full move of about three minutes.
7. Monitoring ([ENG-235](https://linear.app/arikkfir/issue/ENG-235)): Cobranch's metrics on its `main` ([cobranch#44](https://github.com/arikkfir-org/cobranch/pull/44)), then this repository's scrape, network admission and dashboard, which needs the chart's `telemetry.metrics`, and `infra`'s alert policies.
8. `main`'s charts ([ENG-248](https://linear.app/arikkfir/issue/ENG-248)): Cobranch's pipeline `main` publishes them, and PostgreSQL's pod drops the labels that change with every chart ([cobranch#64](https://github.com/arikkfir-org/cobranch/pull/64)), which restarts PostgreSQL once on cobranch.app. Once `main` has published its first chart, this repository moves Application `cobranch-app` onto them; the switch rolls out the newest chart's commit, with no wait for images.
9. This repository: the job controller's RBAC in AppProject `cobranch-app`, the policies that hold it and its job namespaces, and the `controller` and `jobs` values, once Cobranch's chart knows them ([Cobranch's jobs on the hub](cobranch-jobs.md)).
10. Mirrors ([ENG-327](https://linear.app/arikkfir/issue/ENG-327)): Cobranch's chart takes `mirrorWorker` values first, this repository then places the worker here and in the previews, and the chart's workload follows, so that its pods never wait for a node.
11. Public access ([ENG-345](https://linear.app/arikkfir/issue/ENG-345)): once cobranch.app runs a chart that knows `visitors.*`, which refuses values it doesn't know, the servers read a visitor's address as Traefik saw it (`visitors.trustedProxyCount: 1`); then the owner scanned organization `cobranch` and repository `website` once with Cobranch's publication check, allowed public access in the Back-office and made both public, on 2026-12-06 ([public access on cobranch.app](cobranch-app-public-access.md)).
