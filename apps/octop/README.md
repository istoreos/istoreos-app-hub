# Octop for iStoreOS

Octop is a self-hosted multi-user AI assistant. This integration runs the complete
application in Docker and manages deployment through LuCI. The default `lite`
profile provides the core workbench; `full` includes browser, desktop, OCR and
local embedding prerequisites. Models are downloaded when explicitly selected.

The application retains its own setup wizard and account login. Its Web interface
runs at origin root on a dedicated port. The shared `/apps/octop/` entry launches
that port; it does not rewrite application assets or proxy its business streams.

Persistent storage consists of the selected data directory mounted at
`/data/.octop` and the selected workspace mounted at `/workspace`. Default Octop
workspaces also live inside its persistent data tree. To use the external mount,
select `/workspace` or a directory beneath it in Octop's workspace settings.
Full also maps a private desktop-home subdirectory within the same data tree to
/root, plus its panel subdirectory at /opt/octop-desktop/panel, because upstream
desktop helpers write those paths. Both remain owned by UID 1000. Full receives
read-only passwd/group files derived from its verified image with that non-root
identity added, so its session D-Bus can start. The process gains no privileges. Container removal and package
uninstall retain both host directories.

The image version is fixed to `1.0.3b8`. Each profile and architecture has a
verified image manifest and configuration digest in the runtime policy. Cached
images and mirrors must match that policy. Containers run as UID/GID 1000 with a
read-only root, dropped capabilities and no Docker socket; new dedicated host
directories are created for that identity. Existing directories are not
recursively reassigned.

Package ownership follows the repository's application registration contract:
the runtime owns the manifest and links, LuCI owns deployment controls, and
app-meta owns software-center metadata and the shared PNG icon.

Implementation and device acceptance are tracked in
[the milestone plan](../../docs/plans/octop-container.md). M0–M6 are verified on
x86_64 and aarch64 under the user-confirmed Docker integration acceptance scope,
including real model streaming, Agent workspace writes, device reboots and
account/data persistence. IM and extended upstream business matrices are outside
this round. Recovery fault injection and final real LuCI/taskd apply pass on both devices. This is a development candidate, not a
published package.

Dedicated bind mounts protect the host boundary. Native resource API ACLs pass
on both architectures; this shared instance does not promise OS-level isolation
between untrusted accounts. Upstream container mode does not support per-user
workspace-root policies. It does not require an upstream patch for ordinary
shared-instance deployment.

Full uses the same 1 GiB memory cap. Ordinary-page OCR and local vector inference
are tested sequentially; large or panoramic OCR images and concurrent enhanced
tasks can exhaust that budget. The initial panoramic OCR test caused measured
OOM kills. LuCI and diagnostics expose Docker's OOM flag. Do not infer that a
healthy service status means every previous task succeeded. Model weights live
in persistent storage; switching back to Lite retains them and disables absent
runtimes. See the evidence for exact tested inputs, limits and remaining work.

The icon is copied unchanged from upstream `dashboard/public/pwa-192.png` at
revision `3935f8438b3d9c0e7eb5c690516e52e3d97cd1fe`. Octop is MIT licensed.

Every container replacement stops the old writer and snapshots both persistent
trees before starting a candidate. Recovery points are root-private, adjacent to
the selected directories, and retained for investigation. They consume disk
space and are not automatically pruned. Failed candidates restore their matching
previous data and settings. Same-version rebuilds and profile switches are
verified; cross-version database migrations remain unverified. Formal IPK build,
package installation and publication are the separate M7 release stage.
