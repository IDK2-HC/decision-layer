#!/usr/bin/env bash
# Smoke-test an installed wheel in a user environment with just Python and Docker.
set -euo pipefail

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
wheel=$(cd -- "$(dirname -- "${1:?provide the candidate wheel}")" && pwd -P)/$(basename -- "$1")
docker_socket=${DL_WHEEL_QA_DOCKER_SOCKET:-/var/run/docker.sock}
fixture=$(mktemp -d /tmp/dl-wheel-qa.XXXXXX)
fixture=$(cd -- "$fixture" && pwd -P)
trap 'rm -rf -- "$fixture"' EXIT
cp "$wheel" "$repo/scripts/smoke_demo.py" "$repo/scripts/smoke_mcp.py" "$fixture/"
cat > "$fixture/Dockerfile" <<'DOCKER'
FROM docker:29-cli AS client
FROM python:3.11-slim-bookworm
COPY --from=client /usr/local/bin/docker /usr/local/bin/docker
COPY --from=client /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
DOCKER

tag="decision-layer-wheel-qa:${fixture##*.}"
docker build --tag "$tag" "$fixture"
socket_group=$(docker run --rm \
  --mount "type=bind,source=$docker_socket,target=/var/run/docker.sock" \
  "$tag" stat -c %g /var/run/docker.sock)
docker run --rm --network host --user "$(id -u):$(id -g)" --group-add "$socket_group" \
  --env HOME=/tmp \
  --mount "type=bind,source=$docker_socket,target=/var/run/docker.sock" \
  --mount "type=bind,source=$fixture,target=$fixture" \
  --env DL_WHEEL_QA_HOST=127.0.0.1 --env DL_WHEEL_QA_WORKSPACE="$fixture" \
  --workdir "$fixture" "$tag" sh -ec '
    ! command -v git
    ! command -v node
    ! command -v npm
    test -z "${DL_ISOLATION_SOCKET:-}"
    mkdir blank
    cd blank
    python -m venv /tmp/wheel-install
    /tmp/wheel-install/bin/pip install --disable-pip-version-check ../*.whl
    /tmp/wheel-install/bin/python ../smoke_demo.py
  '
