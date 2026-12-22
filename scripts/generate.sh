#!/usr/bin/env bash
# Curate the pinned FinaticAPI artifact and regenerate finatic_server_python/openapi.
# Usage: scripts/generate.sh   (needs python3 and docker)
# One rule for every Finatic SDK: curate_spec.py (shared FinaticORG/.github sdk-tooling) keeps only operations whose
# x-sdk-audiences contains "sdk" and prunes components to what those operations
# reference, so credential-accepting models never reach the generator. The whole
# generated package is replaced (trailing whitespace normalised); nothing in
# finatic_server_python/openapi is hand-edited. scripts/decimalize_generated.py then makes the tree decimal-preserving
# (COV15-04: number -> Decimal, JSON parsed/written without a binary float).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PROFILE=server
IMAGE="openapitools/openapi-generator-cli:v7.18.0"
scripts/tooling.sh curate_spec --profile "$PROFILE" >/dev/null
SCRATCH="${TMPDIR:-/home/claw/work-tmp}"; [ -d "$SCRATCH" ] || SCRATCH=/tmp
TMP="$(mktemp -d "$SCRATCH/sdk-gen.XXXXXX")"; trap 'rm -rf -- "$TMP"' EXIT
docker run --rm -u "$(id -u):$(id -g)" -v "$ROOT/spec/curated:/spec:ro" -v "$TMP:/out" -v "$ROOT/scripts/templates:/work/scripts/templates:ro" -w /work "$IMAGE" generate \
  -g python --library asyncio -t scripts/templates/python \
  --additional-properties "packageName=finatic_server_python.openapi,projectName=finatic-server-python,packageVersion=0.1.0,generateSourceCodeOnly=true" \
  --global-property apiDocs=false,modelDocs=false,apiTests=false,modelTests=false \
  --inline-schema-name-mappings Notional=Notional2,Timeinforce=Timeinforce1 \
  -i "/spec/$PROFILE.json" -o /out --skip-validate-spec >"$TMP/generate.log" 2>&1 \
  || { tail -30 "$TMP/generate.log" >&2; exit 1; }
rm -rf -- finatic_server_python/openapi
mkdir -p finatic_server_python/openapi
cp -R "$TMP/finatic_server_python/openapi/." finatic_server_python/openapi/
touch finatic_server_python/openapi/py.typed
python3 - <<'PY'
import pathlib
for f in pathlib.Path("finatic_server_python/openapi").rglob("*.py"):
    lines = [l.rstrip(" \t") for l in f.read_text(encoding="utf-8").splitlines()]
    f.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
PY
python3 scripts/decimalize_generated.py
echo "regenerated finatic_server_python/openapi ($PROFILE profile) from FinaticAPI $(python3 -c 'import json;print(json.load(open("spec/finaticapi-v1.provenance.json"))["source_sha"][:12])')"
