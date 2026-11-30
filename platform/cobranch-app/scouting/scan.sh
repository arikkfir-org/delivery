#!/usr/bin/env bash
# Scans what scout.py exported (https://docs.dev.kfirs.com/delivery/designs/cobranch-app-public-access.md): gitleaks and
# trufflehog over every ref of each mirrored repository's history, and over every saved answer of the API, logs
# included. Each scanner runs in its pinned image, with no network and the export mounted read-only, and writes its
# report to OUT/reports. trufflehog verifies nothing: every finding is rotated whether or not it still works, and
# verifying would send each candidate to its issuer.
#
# Usage: scan.sh OUT
set -euo pipefail

out="$(cd "${1:?usage: scan.sh OUT}" && pwd)"
kit="$(cd "$(dirname "$0")" && pwd)"
gitleaks_image="docker.io/zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"
trufflehog_image="docker.io/trufflesecurity/trufflehog:3.100.1@sha256:9c7a8325d43a4af2960d3f21d61a08981d8a1bf0542e007efa2e47097e386452"
mkdir -p "${out}/reports"

run() {
  docker run --rm --network none --user "$(id -u):$(id -g)" \
    -v "${out}:/out:ro" -v "${out}/reports:/reports" -v "${kit}:/kit:ro" "$@"
}

# gitleaks (--exit-code 0) and trufflehog (without --fail) exit 0 whatever they find: anything else is a failed scan.
failures=0

for repository in "${out}"/git/*.git; do
  [ -d "${repository}" ] || continue
  name="$(basename "${repository}" .git)"
  run "${gitleaks_image}" git /out/git/"${name}".git --log-opts=--all --config /kit/gitleaks.toml --redact=80 \
    --report-format json --report-path "/reports/gitleaks-git-${name}.json" --exit-code 0 --no-banner \
    || failures=$((failures + 1))
  run "${trufflehog_image}" git "file:///out/git/${name}.git" --bare --json --no-update --no-verification \
    --config /kit/trufflehog.yaml --results=verified,unverified,unknown > "${out}/reports/trufflehog-git-${name}.json" \
    || failures=$((failures + 1))
done

if [ -d "${out}/api" ]; then
  run "${gitleaks_image}" dir /out/api --config /kit/gitleaks.toml --redact=80 --report-format json \
    --report-path /reports/gitleaks-api.json --exit-code 0 --no-banner || failures=$((failures + 1))
  run "${trufflehog_image}" filesystem /out/api --json --no-update --no-verification --config /kit/trufflehog.yaml \
    --results=verified,unverified,unknown > "${out}/reports/trufflehog-api.json" || failures=$((failures + 1))
fi

python3 - "${out}/reports" <<'PY'
import json, os, sys
reports = sys.argv[1]
for name in sorted(os.listdir(reports)):
    with open(os.path.join(reports, name), encoding="utf-8") as report:
        text = report.read().strip()
    if name.startswith("gitleaks"):
        count = len(json.loads(text or "[]"))
    else:
        count = sum(1 for line in text.splitlines() if line.startswith("{") and '"SourceMetadata"' in line)
    print(f"{count:6d} findings  {name}")
PY

if [ "${failures}" -gt 0 ]; then
  echo "${failures} scans failed" >&2
  exit 1
fi
