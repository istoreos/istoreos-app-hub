# DSH for iStoreOS

One management page supports Standard Native, Standard Docker and Browser Enhanced
Docker. Fresh installations select Native. Existing Docker settings, data paths
and administrator keys are preserved.

## Runtime packages and images

- `dsh` owns management, registration and backend adapters. It has no Docker or
  language-runtime dependency.
- `dsh-native` installs the shared Node runtime, sandbox and Native dependencies.
  The software-center default selects this package.
- `dsh-docker` installs Docker dependencies when the container backend is wanted.
  Existing installed Docker dependencies are not removed during upgrade.

The shared adapter files stay with `dsh` to preserve installed legacy containers
across a package upgrade. Separating dependency packages does not copy adapters.

| Backend/profile | DSH | Distribution |
| --- | --- | --- |
| Native Standard | 0.2.2-rc.5 | verified `linkease/dsh-native-deps` data payload or local npm ci |
| Docker Standard | 0.2.2-rc.5 | derived `linkease/dsh`, based on the reviewed omdsh image |
| Docker Browser Enhanced | 0.2.3-alpha.2 | derived `linkease/dsh`, retaining runzhliu Chromium and Browser Use |

`tools/docker/upstream.json` pins the upstream bases. `dsh/files/docker-policy.json`
pins qualified LinkEase manifests per profile/architecture. Build inputs and
publisher are in `tools/docker/`; immutable candidate tags do not qualify an
image by themselves. Both amd64 and arm64 are required. The separate Browser
Worker architecture remains deferred.

## Shared access contract

All current backends open `/apps/dsh/` and use the same administrator-key form.
The one owning manifest declares an app-base proxy; the shared Apps entry
preserves paths, and the DSH gateway removes the mount without losing trailing
slashes. Static assets, plugin resources, RPC and WebSockets use the upstream
relative-path mechanisms. No DSH HTML or compiled frontend rewrite is needed.
The enhanced desktop plugin has two explicit adaptations: its state request and
noVNC URL resolve against the document base rather than the site root/another port.

The gateway validates Host, Origin, CSRF and session cookies. Forwarded public
origin/prefix is accepted only from loopback or the configured Docker bridge
peer. Mounted and direct logins have separate cookie names/scopes; multi-tab
forms reuse their signed nonce. Launch tokens stay inside the gateway/core
exchange and never enter browser URLs or application logs.

`public_url` optionally advertises an `/apps/dsh/` HTTP(S) URL to the Agent using
upstream `publicUrl`; it grants no trust and performs no routing. Leave it empty
when the device is reached through multiple addresses. Automatic trusted hosts
expand to device addresses and router hostname; custom DNS names must be explicit.

Both backends retain their authenticated direct root port for compatibility
with existing bookmarks and older management pages; the default entry is the
shared route. Chromium CDP and noVNC remain on container loopback, and noVNC assets and
WebSockets require the same gateway session as the workbench. The enhanced
profile retains a 1 GiB shared-memory area and needs several GiB of Docker disk.

A package-only upgrade never downloads an image. `entry.lua` keeps legacy
third-party Docker containers on their previous direct-port registration until
an explicit image upgrade succeeds, then reconciles the same manifest to the
shared route. Legacy Caddy support exists only for those installed deployments.

The administrator key remains `/etc/dsh/admin.key`, root-owned `0600`, and is
never stored in UCI or read back by LuCI. New containers receive a read-only key
mount rather than a plaintext key environment variable. The root supervisor
uses SETUID/SETGID/CHOWN for bootstrap and KILL to stop its child process groups;
gateway request handlers,
DSH and browsers run as UID 1000. The root filesystem is read-only and no Docker
socket is mounted. DSH uses workspace-write permission policy by default.

## Persistent state and replacement

Native, Standard Docker and Enhanced Docker keep separate settings/sessions:
Docker `data_path` mounts at `/home/node/.dsh`, enhanced uses its `-advanced`
sibling, and Native keeps its versioned release/data layout. Docker preserves the
upstream workspace mount (`/home/node` or `/workspace`). The selected host
workspace can be shared; switching adjusts its ownership without following child
symlinks. No automatic credential/session migration between backends is performed.

The common backend manager serializes switches, records durable recovery state,
and restores the previous configuration/service after failure. Docker replacement
pulls the pinned image, stops/renames the previous deployment, creates the
replacement and removes the old container only after its health gate. Failed
creation/health restores the previous container. Native additionally snapshots
its data/workspace with program rollback. Removal preserves user data and SDKs.

## Native installation and management

Configure Runtime Environments storage, then select Native, its data directory
and workspace in LuCI. Install/Upgrade prepares and starts Native. The status panel
and desktop launcher use the same authenticated `/apps/dsh/` entry. The Native
rollback button restores the previous program and its matching data/workspace
snapshot; newer data remains in the backup directory.

Native renders a root-owned Node child launcher from its inspected fixed SDK binding. Confined PTC workers execute that immutable SDK directly, without re-entering SDK management or requiring a writable SDK mount. Shared SDKs and the rest of the filesystem remain read-only in the sandbox.

Native runs as the exclusive unprivileged `dsh` user. Its official DSH Web core
listens only on loopback. A separate gateway checks the administrator key,
Host, Origin, CSRF and authenticated HTTP/WebSocket traffic. It exchanges the
core launch token internally. Login cookies are invalidated by a gateway
restart or key rotation. Same-device desktop iframes are supported. The public
port uses HTTP; configure firewall/TLS according to the intended network.

procd starts both processes, respawns failures and reaps the dedicated user's
remaining subprocesses on stop/restart. Prepared installations restart offline
without npm or a download. Neither Native installation source requires a Docker daemon.

Native preparation supports two explicit `native_install_source` values:

| Source | Preparation | Requirement |
| --- | --- | --- |
| `oci` (default) | Read the pinned `linkease/dsh-native-deps` manifest/config/layers through the configured registry mirror, verify every digest, read the exact payload member and reconstruct the candidate tree | Node SDK and GNU tar; no daemon or container is created |
| `npm-ci` | Install the same production lock on the device using the fixed shared Node SDK | Enough available memory for npm; no Docker calls in this preparation branch |

The registry defaults to the existing Docker mirror (including KSpeeder), or Docker Hub when none is configured. `native_registry` can select an explicit HTTPS registry/local HTTP mirror. The installed digest/size policy remains authoritative for every transport.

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

Milestone plans and device evidence are under `docs/plans/dsh-native-*`,
`docs/evidence/dsh-native-*` and `docs/evidence/dsh-unified-20261202/`.
The unified release publishes `linkease/dsh:0.2.2-rc.5-standard-r20261202-04`
and `linkease/dsh:0.2.3-alpha.2-advanced-r20261202-04`, each for Linux amd64/arm64.
The installed policy uses per-platform immutable digests, not tag lookup. `tools/build-test-packages.py` stages the owning
package recipes and exact maintainer hooks into candidate IPKs. Its lower-version
upgrade fixture is explicitly synthetic, not a claimed historical Native
release. These candidates are not formal SDK builds, APK releases or published
feed artifacts. The sandbox candidate is real pinned bubblewrap 0.13.1 built
by `tools/build-test-bubblewrap.sh`; the early M1 adapter is no longer used.
