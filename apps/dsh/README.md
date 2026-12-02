# DSH for iStoreOS

This application runs Standard DeepSeek Harness directly on iStoreOS, or uses
the existing Standard and Browser Enhanced Docker profiles. Fresh installations
select Native; upgrades of existing Docker configurations keep Docker, their
selected profile and storage paths. The workbench uses a dedicated port. The
`/apps/dsh/` route is only a request-host-aware launcher; it never proxies or
rewrites DSH HTML, assets, manifests, APIs or WebSockets.

## Runtime profiles

The configuration stores a stable profile ID instead of an arbitrary image
name. The runtime owns the mapping from profile to reviewed image, ports and
security settings.

| Profile | Status | Image | Capabilities |
| --- | --- | --- | --- |
| `standard` | supported | `ghcr.io/omdsh-dev/dsh-container:0.2.1-rc.2` pinned by manifest digest | DSH Web, tools, sessions and plugins |
| `advanced` | experimental | `ghcr.io/runzhliu/deepseek-harness:0.2.3-alpha.2-r1` pinned per architecture | Visible Chromium/noVNC, Playwright Browser Use and human takeover |

`advanced` allocates a 1 GiB `/dev/shm`, a 512 MiB temporary filesystem and a
separate protected gateway. Its compressed image is about 1.08 GiB and expands
to several GiB in Docker storage. `standard` remains the default Docker profile.
The split Docker Browser Worker architecture is deferred.

## Access and authentication

- The selected profile publishes one configured port on all host interfaces,
  matching the usual iStoreOS Docker-plugin convention. Firewall and interface
  access remain user policy.
- A fixed administrator key is mandatory for both profiles. The runtime generates
  an initial key at `/etc/dsh/admin.key`, owned by root with mode `0600`.
- LuCI can replace the key without reading it back. Restart recreates the
  container so port and key changes take effect transactionally.
- Browser enhanced keeps DSH `3080`, noVNC `6080` and Chromium CDP `9222`
  inside a dedicated Docker network. Only its same-origin gateway is published.
  The gateway asks DSH to validate the authority-bound browser session before
  forwarding any `/novnc-*` asset or WebSocket.
- Browser enhanced has no upstream administrator-key option, so its gateway adds
  fixed-key authentication. Sign in as `dsh`; after successful gateway authentication,
  the gateway exchanges the current per-process launch token internally and never
  exposes it in the browser URL, UCI, status output or test logs.
- The dedicated port currently uses plain HTTP, so the key and session are not
  encrypted on the network. Interface exposure remains a user firewall/TLS policy.
- On router boot, the `dsh` init service waits for Docker and refreshes only the
  enhanced gateway so it receives the new DSH process token; the core data and
  workspace containers are not reset by this refresh.
- `/apps/dsh/` returns a temporary redirect to
  `http://<current-request-host>:<configured-port>/`. Both profiles then display
  their administrator-key authentication flow.
- The administrator key is not stored in UCI, shown in status output or copied into test logs.
- `extra_trusted_hosts=*` is the default iStoreOS automatic mode. It expands to
  the device's current IPv4 addresses and router hostname; the raw wildcard is
  not passed to DSH because the upstream relay accepts only exact authorities.
  Replace `*` with exact comma-separated names when using custom DNS.

Because DSH stays at origin root, upstream paths such as `/auth-bootstrap.js`,
`/manifest.webmanifest`, `/api/...` and WebSockets work unchanged. There is no
patched `index.html` or compatibility bind mount.

## Container boundaries

- The container is non-root, read-only, drops all capabilities, enables
  `no-new-privileges` and does not receive the Docker socket.
- DSH runs in `danger-full-access` mode inside the container. Host access is
  limited to the two selected bind mounts.
- Standard's container relay and the enhanced gateway perform their respective
  DSH browser-session exchanges only after administrator-key authentication.

## Persistent data

The selected base paths produce three persistent host directories:

- `data_path` -> `/home/node/.dsh` in standard: credentials, settings, sessions and plugins;
- `${data_path}-advanced` -> `/home/node/.dsh` in browser enhanced: isolated
  advanced state so an alpha upgrade cannot make standard rollback unsafe;
- `workspace_path` -> `/home/node` in standard or `/workspace` in browser
  enhanced: files the Agent may read and modify, intentionally shared.

Docker uses UID/GID 1000. The common backend manager changes the selected
workspace ownership to 1000 for Docker or the dedicated `dsh` user for Native.
Select a dedicated workspace: switching intentionally changes its ownership.
Symlinks are not followed during this adjustment. Native and both Docker
profiles keep separate settings/session directories; no automatic settings or
credential migration is performed. Removing the deployment retains user data.

## Replacement and rollback

Install, repair, restart and upgrade use the same transaction:

1. validate the profile, port, administrator key and storage paths;
2. pull the pinned image reference;
3. stop and rename the current core and optional gateway containers;
4. disconnect rollback containers from the private enhanced network;
5. create the authenticated replacement with persistent mounts;
6. verify DSH, Chromium, noVNC, CDP and the public authentication boundary;
7. remove the old deployment only after the replacement is healthy.

If creation or health checking fails, the replacement is removed and the
previous container is restored and started.

## Native installation and management

Configure Runtime Environments storage, then select Native, its data directory
and workspace in LuCI. Install/Upgrade prepares and starts Native. The status panel
and desktop launcher use the same authenticated dedicated port. The Native
rollback button restores the previous program and its matching data/workspace
snapshot; newer data remains in the backup directory.

Native runs as the exclusive unprivileged `dsh` user. Its official DSH Web core
listens only on loopback. A separate gateway checks the administrator key,
Host, Origin, CSRF and authenticated HTTP/WebSocket traffic. It exchanges the
core launch token internally. Login cookies are invalidated by a gateway
restart or key rotation. Same-device desktop iframes are supported. The public
port uses HTTP; configure firewall/TLS according to the intended network.

procd starts both processes, respawns failures and reaps the dedicated user's
remaining subprocesses on stop/restart. Prepared installations restart offline
without npm or a Docker download. Docker is required only for the `oci`
preparation source; it does not host the running Native application.

Native preparation supports two explicit `native_install_source` values:

| Source | Preparation | Requirement |
| --- | --- | --- |
| `oci` (default) | Pull the pinned `linkease/dsh-native-deps` payload through the device's existing Docker mirror, copy its archive from a never-started carrier, verify and reconstruct the candidate tree | Docker is available during preparation; kspeeder can accelerate the normal pull |
| `npm-ci` | Install the same production lock on the device using the fixed shared Node SDK | Enough available memory for npm; no Docker calls in this preparation branch |

Both paths use DSH `0.2.2-rc.5`, Node `24.22.1`, npm `11.19.1` and pnpm
`10.15.1`. Shared Node/glibc is managed by mise-runtime; it is not copied from
the builder into the dependency payload. OCI does not fall back to local npm.
The installer does not run dependency lifecycle scripts in either path.

Prepare shared Runtime Environments storage first, then configure a dedicated
application directory on a mounted persistent disk, outside the SDK storage:

```sh
uci set 'dsh.@main[0].native_base_dir=/mnt/DISK/Configs/DSHNative'
uci set 'dsh.@main[0].native_install_source=oci' # or npm-ci
uci set 'dsh.@main[0].target_backend=native'
uci commit dsh
/usr/libexec/istorec/dsh.sh install
```

Use the common `/usr/libexec/istorec/dsh.sh` manager for `install`, `upgrade`,
`restart`, `rollback`, `recover`, `stop` and `rm`. `switch native` and
`switch docker` select a backend explicitly. `backend` records the active
backend and `target_backend` the requested one. A global lock and durable
transaction journal serialize changes; failed or interrupted switches restore
the old configuration and running service. Recovery never deliberately starts
both backends on the same port. Candidate
health checks use a disposable HOME/workspace. After preparation, the manager
stops the old service, snapshots data/workspace and switches version pointers.
An activated health failure restores the old program and corresponding data.
Removal unlinks the active/previous release pointers and preserves user data,
shared SDKs and retained release files. A package version upgrade stops and
resumes a previously running deployment; an explicit remove/reinstall follows
the removal behavior instead.

An empty `workspace_path` uses `<native_base_dir>/workspace`. An explicit
workspace must be on the same mounted filesystem as Native data, with protected
parents and no nested mounts. Native data, its workspace, shared SDK storage
and Docker settings directories must not overlap. This permits atomic snapshot
restoration without exposing Docker credentials to the Agent workspace.

Preparation budgets the candidate/cache allowance plus backup and restored
copies of the existing user data. Storage must be empty or already marked as
managed DSH Native storage, with no nested mounts; data/workspace replacement
uses same-filesystem renames. Snapshots record sizes, completion and SHA256,
preserve sparse files, and incomplete archives are reclaimed before recovery
restarts the old service. Old experimental snapshots without this verified size
contract are rejected rather than restored.

The payload contains the complete production dependency tree with relative
links and no builder HOME, model credentials or user sessions. Its device-local
runtime binding is generated separately. At service start, `current` is resolved
to its real release directory and the pnpm entry is refreshed. Device acceptance
renames the installed release before running native modules, PTY, Web assets,
WebSocket and a real model's shell/file operations, without another npm install.

Maintainer build inputs and publisher are in `tools/native-payload/`. The
accepted build ran directly on `root@j2.hk` in
`/projects/dsh-native-distribution/r20261202-01`; npm work is serial by target
architecture and buildx only wraps/pushes the completed archives. Each new build
requires a new directory/tag. Archive digests, image config IDs and sizes are
recorded in `dsh/files/native/payload-policy.json`; devices pull immutable image
digests. Package the updated policy with the installer, rather than resolving a
mutable tag during installation.

## Qualification artifacts

Milestone plans and device evidence are under `docs/plans/dsh-native-*` and
`docs/evidence/dsh-native-*`. `tools/build-test-packages.py` stages the owning
package recipes and exact maintainer hooks into candidate IPKs. Its lower-version
upgrade fixture is explicitly synthetic, not a claimed historical Native
release. These candidates are not formal SDK builds, APK releases or published
feed artifacts. The sandbox candidate is real pinned bubblewrap 0.13.1 built
by `tools/build-test-bubblewrap.sh`; the early M1 adapter is no longer used.
