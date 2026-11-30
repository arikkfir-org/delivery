# Scouting `<org>/<repo>` for publishing on cobranch.app

<!--
The write-up of one scouting run, which the owner decides go or no-go on (stage 7 of
https://docs.dev.kfirs.com/delivery/designs/cobranch-app-public-access.md). Copy it next to the export, fill every
section, and keep it with the export until the decision: it names where secrets were, never their values. Once the
owner decides, delete the export and keep this, without the exports' paths, in the Linear issue that published the
repository.
-->

**Decision**: go / no-go, by the owner, on `<date>`.

| Scouted | Value |
| --- | --- |
| Organization, repository | `<org>`, `<repo>` |
| cobranch.app version | `<short SHA from /api/v1/version>` |
| Export | `<date, time>`, `scout.py export` as a member (`<token's principal>`), and `--preview` as a visitor |
| Tools | gitleaks `8.30.1`, trufflehog `3.100.1` (`scan.sh`), Cobranch's publication check, `scout.py crawl` |
| Refs and commits | `<n>` refs, `<n>` commits, `<n>` archived branches |
| Answers exported | `<n>` (`<n>` runs, `<n>` logs, `<n>` issues, `<n>` chat threads, `<n>` reviews, `<n>` deliveries, `<n>` artifacts) |

## What the tools found

| Tool | Over | Findings | Open after fixing |
| --- | --- | --- | --- |
| Publication check, organization | Its own content | | |
| Publication check, repository | Every ref, row and log a visitor reads | | |
| gitleaks | Git history, every ref | | |
| gitleaks | The API's answers, logs included | | |
| trufflehog | Git history, every ref | | |
| trufflehog | The API's answers, logs included | | |
| gitleaks, trufflehog | The preview's answers, once the organization is public | | |

## Each finding

<!-- One row per distinct secret, however many places hold it. "Where" names the commit and path, the run and its
container, the issue or the comment: never the value. A false positive says why it is one. -->

| # | What it is, what it opens | Where | Rotated (when, by whom) | Removed (how) | Scanned clean again |
| --- | --- | --- | --- | --- | --- |
| 1 | | | | | |

## The organization's and the repository's secrets

<!-- Every stored secret, from `export`'s secrets lists, with what it opens: the check searched for their values. -->

| Secret | Scope | Opens | Found anywhere |
| --- | --- | --- | --- |
| | | | |

## What a person read

| What | How many | Read by | Notes |
| --- | --- | --- | --- |
| Issues and their comments | | | |
| Branch chats and reviews | | | |
| Logs of runs that read secrets | | | |
| Deliveries and environments: messages, URLs, targets, namespaces | | | |
| The current tree's values files and kustomizations | | | |
| Artifacts the owner marks public | | | |

## Personal data

<!-- Commit authors' and committers' emails and names, names in issues and chats: publishing them is a choice. -->

| Kind | Who | Decision |
| --- | --- | --- |
| | | |

## Rehearsal

With public access still forbidden, before the decision.

- Crawl with no credential (`scout.py crawl --org <org>`, no `--public`): `<asked>` asked, statuses `<…>`, findings `<none, or each>`.
- Agents' tasks, private conversations, rendered manifests, members, API keys, secrets, mirrors, spend and settings answer 401 or 404: `<yes, or what didn't>`.

## Going live

Filled as the owner goes live, after a go.

- Organization public, then crawl `scout.py crawl --org <org> --public <org>`: `<findings>`.
- Preview of the repository as a visitor (`scout.py export --preview`, possible once the organization is public), scanned: `<findings>`.
- Repository public, then crawl `scout.py crawl --org <org> --public <org>/<repo>`: `<asked>` asked, statuses `<…>`, findings `<none, or each>`.
- Public access forbidden for a moment in the Back-office: every visitor's read answered 404 on the next request: `<yes, or what didn't>`.

## Open risks

<!-- What no tool or person covered, such as a secret printed transformed, and why it is acceptable or not. -->
