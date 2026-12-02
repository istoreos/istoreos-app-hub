# DSH unified deployment

Scope: project-local test deployment and publication of LinkEase Docker images.
No split Browser Worker, no automatic migration of credentials or sessions.

## Contract

- One management page and `/apps/dsh/` route for Native, Standard Docker and
  Browser Enhanced Docker. The administrator key login is shared implementation.
- The shared entry preserves the public path; the DSH gateway strips its prefix
  without losing resource trailing slashes. DSH keeps its upstream root routes.
  The application trusts forwarded origin/prefix only from configured proxy peers.
- Root-port access remains testable during rollout. Separate cookie scope/name
  prevents an old direct-port login from shadowing the mounted login.
- Common management is independent of Native/Docker runtime dependencies.
  Existing installed backends, data, administrator key and workspaces survive upgrade.
- Native prebuilt dependencies remain distributed through Docker Hub, with a
  registry download path that does not require a running Docker daemon.
- Images derive from reviewed immutable upstream bases and retain their licenses.
  Both Linux amd64 and arm64 are published under `linkease` with immutable release
  tags and recorded digests. No `latest` deployment references.

## Deployment responsibilities

Business recipes, gateway, image build/publish/verify logic and test evidence live
in this repository. SSH connection resources are separate from test-instance
paths/configuration; credentials stay on the builder/router and never enter build
contexts or reports. j2 is a builder, the ARM router is a test deployment, and
Docker Hub artifacts are releases. No ops-fleet production rollout is in scope.

## Milestones and acceptance

1. M1: shared root/mount routing, login, cookies, API and streams. Validate real
   HTTP/WebSocket handlers, hostile forwarded headers, missing CSRF, multiple
   login tabs and authenticated assets. Existing Native login regression passes.
2. M2: derived Standard/Enhanced images and two architectures. Same login and
   path contract; internal launch tokens stay internal; Chromium/CDP/noVNC stay
   protected. Preserve upstream browser automation rather than creating a worker.
3. M3: separate dependency packages, common management and registry payload
   transport. Native dependency closure has no Docker daemon requirement;
   existing Docker upgrades and backend transaction rollback remain valid.
4. M4: real browser login, model, files, terminal and plugin resources in all
   profiles; enhanced browser/noVNC/Browser Use; public image readback by digest;
   test-package upgrade and rollback. Leave the user's Native instance healthy
   with its permanent KaiPlus credential intact.

For each milestone: implement, self-check, optimize at most three times when a
gate fails. Record actual evidence and any unpassed gate; do not claim release
qualification from static source checks or a homepage-only test.

## Execution task trees

- M1: gateway factory → direct/mounted identity and cookies → trusted proxy
  headers and trailing slash preservation → HTTP/WebSocket security regression.
- M2: immutable upstream recipes → shared gateway/core capture → protected
  enhanced browser integration → native amd64/arm64 browser gates → publication.
- M3: common/Native/Docker dependency split → daemon-free verified OCI transport
  → single-manifest legacy reconciliation → real package upgrade and closure audit.
- M4: real model/file/PTY workflow → enhanced noVNC and headed Browser Use →
  failed-switch recovery → managed Apps deployment → Native restoration →
  credential cleanup, source matching and evidence.

Completion evidence and the limits of qualification are indexed in
`../evidence/dsh-unified-20261202/README.md`. Release publication is complete for
Docker Hub images; OpenWrt candidates have been installed on the ARM test device,
not published to a package feed.
