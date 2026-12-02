# DSH unified deployment qualification

Scope: Native Standard, Standard Docker, Browser Enhanced Docker; common Apps
entry and login, separate runtime dependencies and persistent settings.

| Milestone | Acceptance evidence | Result |
| --- | --- | --- |
| M1 | `native-gateway.json`, `native-browser.json`, actual-handler Node tests | Passed: root and mounted login, assets, CSRF/Host/Origin, multi-tab cookies, HTTP/WebSocket |
| M2 | Four `*-browser.json`, four `*-build.json`, two `*-browser-use.json`, `publication.json` | Passed: amd64/arm64 model, terminal file/resize, enhanced noVNC and real headed Playwright MCP |
| M3 | `registry-payload.json`, `package-upgrade.json`, `package-artifacts.json` | Passed: verified registry payload without Docker calls, no Docker in Native closure, installed candidate/source match, old manifest compatibility |
| M4 | `managed-docker-browser.json`, `native-restored-browser.json`, `final-state.json` | Passed: real shared Apps route, failed switch recovery, original Native restored and credentials/data retained |

Published multiarch images:

- `linkease/dsh:0.2.2-rc.5-standard-r20261202-04`
- `linkease/dsh:0.2.3-alpha.2-advanced-r20261202-04`

Policy and publication receipts record immutable per-platform and index digests.
All four final images share the recorded source context hash. Upstream licenses
and application source are retained by the base/derived images.

The real ARM device ran the candidate package upgrade from dsh 0.2.1-5 to
0.2.1-6, LuCI 1.1.0-1 to 1.1.0-2. Both dependency addons were installed. Native's
95-package dependency closure has zero Docker dependencies. An invalid Docker
profile intentionally failed; the previous Native service recovered automatically.
The qualified Enhanced image then ran through the real manager and `/apps/dsh/`,
using the user's existing administrator key. It was stopped/removed after testing.
Native remains enabled with its permanent KaiPlus managed credential. Direct-port
bookmarks continue to work. No user sessions/credentials were migrated across
backends. Docker replacement restores the previous container, not data snapshots;
Native retains its stronger program plus data snapshot rollback.

A real PTC workflow exposed SDK wrapper write checks inside a read-only sandbox.
The DSH-local fixed child launcher corrected this without changing shared SDKs or
widening sandbox access. ARM real model tools passed; an x86 OpenWrt KVM fixture
also verified nested/PATH Node execution and blocked writes outside the workspace.
This x86 helper probe used 4 GiB and retained releases; it is not a claim of a
fresh physical-device install or 2 GiB qualification.

Test-only provider files, fixture settings/sessions, containers, proxies and SSH
relays were removed. The owned KVM fixture was powered off. Builder release inputs
and receipts remain. The original Native data/workspace and private backup remain.

Limits:

- OpenWrt artifacts are real installed candidate IPKs generated from the owning
  recipes; no formal SDK/APK/feed publication is claimed.
- ARM runtime image pulls required a temporary anonymous loopback relay to Hub;
  image/config digests were independently checked before canonical retagging.
  Global Docker settings were not changed. The Native payload path was separately
  verified through the device's existing KSpeeder registry mirror.
- Extended managed-app testing exposed two existing non-DSH failures: KaiPlus and
  AgentFlow postinst swallow restart failures. Their source/test files match HEAD
  and are unchanged in this update. These are recorded in `test-summary.json`.
