#!/usr/bin/env bash
set -Eeuo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

nas_host="${NAS_HOST:-}"
nas_user="${NAS_USER:-root}"
nas_ssh_key="${NAS_SSH_KEY:-}"
nas_container="${NAS_CONTAINER:-dwnshelf}"
nas_port="${NAS_PORT:-8080}"
nas_data_path="${NAS_DATA_PATH:-/srv/dwnshelf/data}"
nas_library_path="${NAS_LIBRARY_PATH:-/srv/dwnshelf/library}"
nas_import_path="${NAS_IMPORT_PATH:-/srv/dwnshelf/imports}"
nas_cookie_path="${NAS_COOKIE_PATH:-/srv/dwnshelf/cookies.txt}"
deploy_id="$(date -u +%Y%m%d-%H%M%S)"
image_tag="dwnshelf:nas-${deploy_id}"
nas_target="${nas_user}@${nas_host}"
ssh_options=(-i "$nas_ssh_key" -o BatchMode=yes -o ConnectTimeout=10)
remote_build_dir=""

if [[ -z "$nas_host" ]]; then
  echo "NAS_HOST is required." >&2
  exit 1
fi
if [[ -z "$nas_ssh_key" || ! -f "$nas_ssh_key" ]]; then
  echo "SSH key not found: $nas_ssh_key" >&2
  exit 1
fi
if [[ ! "$nas_container" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]]; then
  echo "Unsafe NAS_CONTAINER value: $nas_container" >&2
  exit 1
fi

if [[ ! "$nas_host" =~ ^[a-zA-Z0-9][a-zA-Z0-9.:-]*$ || ! "$nas_user" =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ ]]; then
  echo "NAS_HOST or NAS_USER contains unsupported characters." >&2
  exit 1
fi
if [[ ! "$nas_port" =~ ^[0-9]{1,5}$ ]] || (( 10#$nas_port < 1 || 10#$nas_port > 65535 )); then
  echo "NAS_PORT must be between 1 and 65535." >&2
  exit 1
fi
for mount_path in "$nas_data_path" "$nas_library_path" "$nas_import_path" "$nas_cookie_path"; do
  if [[ "$mount_path" != /* || "$mount_path" == *:* || "$mount_path" == *$'\n'* || "$mount_path" == *$'\r'* ]]; then
    echo "NAS mount paths must be absolute and contain no colons or newlines." >&2
    exit 1
  fi
done

# A deployment must be traceable to a reviewed revision, including untracked files.
git rev-parse --is-inside-work-tree >/dev/null
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  echo "Deployment stopped: the checkout has uncommitted changes. Review and commit them before deploying." >&2
  exit 1
fi
reviewed_revision="$(git rev-parse HEAD)"
echo "Running local verification…"
task check
if [[ "$(git rev-parse HEAD)" != "$reviewed_revision" || -n "$(git status --porcelain --untracked-files=all)" ]]; then
  echo "Deployment stopped: the checkout changed during verification." >&2
  exit 1
fi

# ssh joins arguments into remote shell code; quote every argument before sending.
remote_command() { printf '%q ' "$@"; }

cleanup_build_dir() {
  if [[ -n "$remote_build_dir" ]]; then
    ssh "${ssh_options[@]}" "$nas_target" \
      "rm -rf -- '$remote_build_dir'" >/dev/null 2>&1 || true
  fi
}
trap cleanup_build_dir EXIT

echo "Checking NAS connection…"
ssh "${ssh_options[@]}" "$nas_target" "$(remote_command bash -s -- "$nas_container" "$nas_data_path" "$nas_library_path" "$nas_import_path" "$nas_cookie_path")" <<'REMOTE_PREFLIGHT'
set -Eeuo pipefail
check_mount_sources() {
  for source in "${@:2}"; do
    if [[ ! -e "$source" ]]; then
      echo "Deployment stopped: a configured host mount source is missing." >&2
      return 1
    fi
  done
}
check_mount_sources "$@"

# Use the running application's Python; the NAS host need not install Python.
# Docker reports host paths, so compare those strings without resolving them
# inside the container. The shell checks their existence on the actual host.
preflight_script="$(cat <<'PY_PREFLIGHT'
import json
import posixpath
import sys
container, *paths = sys.argv[1:]
config = json.load(sys.stdin)[0]
environment = dict(value.split("=", 1) for value in config["Config"].get("Env", []) if "=" in value)
canonical_paths = {
    "DWNSHELF_DATA_DIR": "/data",
    "DWNSHELF_DATABASE": "/data/dwnshelf.sqlite3",
    "DWNSHELF_LIBRARY_DIR": "/library",
    "DWNSHELF_YTDL_SUB_CONFIG_ROOT": "/imports",
    "DWNSHELF_COOKIE_FILE": "/cookies/cookie.txt",
}
for name, expected_path in canonical_paths.items():
    if environment.get(name) and environment[name] != expected_path:
        sys.exit(f"Deployment stopped: {name} uses an unsupported path; configure an explicit migration first.")
expected = dict(zip(("/data", "/library", "/imports", "/cookies/cookie.txt"), paths))
mounts = {item["Destination"]: item for item in config["Mounts"]}
if set(mounts) != set(expected):
    sys.exit("Deployment stopped: current container mounts differ from the supported storage layout.")
for destination, source in expected.items():
    if mounts[destination]["Type"] != "bind" or posixpath.normpath(mounts[destination]["Source"]) != posixpath.normpath(source):
        sys.exit(f"Deployment stopped: configured mount for {destination} differs from the current container.")
if len(config.get("NetworkSettings", {}).get("Networks", {})) > 1:
    sys.exit("Deployment stopped: multiple networks require an explicit deployment configuration.")
bindings = config["HostConfig"].get("PortBindings") or {}
if set(bindings) != {"8080/tcp"} or len(bindings["8080/tcp"]) != 1:
    sys.exit("Deployment stopped: current port bindings differ from the supported layout.")
if not config["State"]["Running"]:
    sys.exit("Deployment stopped: the current container must be running.")
PY_PREFLIGHT
)"
docker inspect "$1" | docker exec -i "$1" python -c "$preflight_script" "$@"
check_mount_sources "$@"
REMOTE_PREFLIGHT

remote_build_dir="$(
  ssh "${ssh_options[@]}" "$nas_target" "mktemp -d /tmp/dwnshelf-deploy.XXXXXX"
)"
if [[ ! "$remote_build_dir" =~ ^/tmp/dwnshelf-deploy\.[a-zA-Z0-9]+$ ]]; then
  echo "NAS returned an unexpected temporary build path: $remote_build_dir" >&2
  remote_build_dir=""
  exit 1
fi

echo "Uploading the small application build context (media is never copied)…"
git archive --format=tar "$reviewed_revision" -- \
  .dockerignore Dockerfile pyproject.toml dwnshelf \
  | ssh "${ssh_options[@]}" "$nas_target" "tar -C '$remote_build_dir' -xf -"

echo "Building $image_tag on the NAS…"
ssh "${ssh_options[@]}" "$nas_target" \
  "docker build -t '$image_tag' '$remote_build_dir'"

echo "Backing up SQLite and replacing ${nas_container}…"
ssh "${ssh_options[@]}" "$nas_target" "$(remote_command bash -s -- \
  "$nas_container" "$image_tag" "$deploy_id" "$nas_port" \
  "$nas_data_path" "$nas_library_path" "$nas_import_path" "$nas_cookie_path")" <<'REMOTE_DEPLOY'
set -Eeuo pipefail

container="$1"
image="$2"
deploy_id="$3"
port="$4"
data_path="$5"
library_path="$6"
import_path="$7"
cookie_path="$8"
rollback_container="${container}-rollback-${deploy_id}"
replacement_started=false
previous_stopped=false
backup_ready=false
preserved_env_file=""
previous_image="$(docker inspect "$container" --format '{{.Image}}')"
previous_user="$(docker inspect "$container" --format '{{.Config.User}}')"
previous_network="$(docker inspect "$container" --format '{{.HostConfig.NetworkMode}}')"
previous_bind="$(docker inspect "$container" --format '{{(index (index .HostConfig.PortBindings "8080/tcp") 0).HostIp}}')"
[[ "$previous_bind" != *:* ]] || previous_bind="[$previous_bind]"
port_binding="${previous_bind:+${previous_bind}:}${port}:8080"

copy_database() {
  docker run --rm --network none --user "$previous_user" --entrypoint python \
    -v "${data_path}:/data" "$previous_image" -c 'import sqlite3, sys; source=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro", uri=True); target=sqlite3.connect(sys.argv[2]); source.backup(target); target.close(); source.close()' "$1" "$2"
}

cleanup_preserved_env() {
  if [[ -n "$preserved_env_file" ]]; then
    rm -f -- "$preserved_env_file"
  fi
}
trap cleanup_preserved_env EXIT

restore_previous() {
  exit_code=$?
  trap - ERR
  if [[ "$replacement_started" == true ]]; then
    docker logs --tail 100 "$container" >&2 || true
    if ! docker rm -f "$container" >/dev/null 2>&1; then
      # A failed run can also fail before creating anything. Confirm absence
      # against a responsive daemon before deciding whether rollback is safe.
      if ! remaining_containers="$(docker ps -a --format '{{.Names}}')" ||
        [[ $'\n'"$remaining_containers"$'\n' == *$'\n'"$container"$'\n'* ]]; then
        echo "Replacement removal failed; database restore and restart stopped to avoid concurrent writes." >&2
        exit "$exit_code"
      fi
    fi
  fi
  if [[ "$backup_ready" == true ]]; then
    if ! copy_database "/data/dwnshelf-pre-deploy-${deploy_id}.sqlite3" /data/dwnshelf.sqlite3; then
      echo "Database restore failed; the previous container remains stopped. Restore the backup before restarting." >&2
      exit "$exit_code"
    fi
  fi
  if docker inspect "$rollback_container" >/dev/null 2>&1; then
    docker rename "$rollback_container" "$container"
  fi
  if [[ "$previous_stopped" == true ]]; then
    if docker start "$container" >/dev/null; then
      echo "Deployment failed; restored the previous container and database." >&2
    else
      echo "Deployment failed and the previous container could not restart. The backup is retained." >&2
    fi
  fi
  exit "$exit_code"
}
trap restore_previous ERR

# Preserve custom product settings, including OIDC secrets, entirely on the NAS.
# Storage/runtime keys are supplied explicitly below; excluding them here avoids
# accumulating duplicate environment entries across repeated deployments.
preserved_env_file="$(mktemp /tmp/dwnshelf-env.XXXXXX)"
chmod 600 "$preserved_env_file"
docker inspect "$container" --format '{{range .Config.Env}}{{println .}}{{end}}' \
  | while IFS= read -r env_line; do
      env_key="${env_line%%=*}"
      case "$env_key" in
        DWNSHELF_DATA_DIR | DWNSHELF_DATABASE | DWNSHELF_LIBRARY_DIR | \
          DWNSHELF_YTDL_SUB_CONFIG_ROOT | DWNSHELF_COOKIE_FILE | \
          DWNSHELF_SCAN_ON_START)
          ;;
        DWNSHELF_* | TZ | FORWARDED_ALLOW_IPS)
          printf '%s\n' "$env_line"
          ;;
      esac
    done >"$preserved_env_file"

docker stop "$container" >/dev/null
previous_stopped=true
copy_database /data/dwnshelf.sqlite3 "/data/dwnshelf-pre-deploy-${deploy_id}.sqlite3"
backup_ready=true
echo "SQLite backup: ${data_path}/dwnshelf-pre-deploy-${deploy_id}.sqlite3"
docker rename "$container" "$rollback_container"

# docker run may create the container before failing to start it.
replacement_started=true
docker run -d \
  --name "$container" \
  --restart unless-stopped \
  --user "$previous_user" \
  --network "$previous_network" \
  --security-opt no-new-privileges \
  --cap-drop ALL \
  --env-file "$preserved_env_file" \
  -p "$port_binding" \
  -e DWNSHELF_DATA_DIR=/data \
  -e DWNSHELF_DATABASE=/data/dwnshelf.sqlite3 \
  -e DWNSHELF_LIBRARY_DIR=/library \
  -e DWNSHELF_YTDL_SUB_CONFIG_ROOT=/imports \
  -e DWNSHELF_COOKIE_FILE=/cookies/cookie.txt \
  -e DWNSHELF_SCAN_ON_START=false \
  -v "${data_path}:/data" \
  -v "${library_path}:/library" \
  -v "${import_path}:/imports:ro" \
  -v "${cookie_path}:/cookies/cookie.txt:ro" \
  "$image" >/dev/null

for _ in {1..20}; do
  health="$(docker inspect "$container" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}')"
  if [[ "$health" == healthy ]]; then
    trap - ERR
    echo "Deployment healthy. Rollback container retained as: $rollback_container"
    exit 0
  fi
  if [[ "$health" == unhealthy || "$health" == exited || "$health" == dead ]]; then
    break
  fi
  sleep 3
done

echo "Replacement did not become healthy." >&2
false
REMOTE_DEPLOY

echo "Deployed successfully: http://${nas_host}:${nas_port}"
