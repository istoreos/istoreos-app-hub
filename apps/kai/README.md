# KAI packages

KAI uses the official OpenCode release managed by the independent `opencode`
package. This directory does not build or publish an OpenCode executable.

| Package | Responsibility |
| --- | --- |
| `kai` | Go gateway, init script, and official provider launcher |
| `kai-runtime-tools` | pinned architecture-specific `rg` binary |
| `kai-agent` | immutable OpenCode configuration, agents, and home prompts; no skills payload |
| public `kai-skills` channel | managed iStoreOS skills installed in the Classic KAI OpenCode user profile |
| `opencode` | official OpenCode executable and provider contract |

`kai` depends on all three runtime packages and requires the provider contract
introduced by `opencode >= 2.4.1-5` on opkg or `>= 2.4.1-r5` on APK. `/etc/init.d/kai` verifies that contract,
prepares an isolated persistent root profile, and starts its engine on loopback
port 8196 through `/usr/libexec/opencode-runtime provider-exec`. The gateway
listens on the configured KAI port (8197 by default).

The classic KAI tab is owned by `luci-app-kaiplus`. Its install/update helper
installs or upgrades `kai`, `opencode`, `kai-runtime-tools`, and `kai-agent`,
then invokes `/usr/libexec/kai-skills-classic` to install or upgrade the public
`istoreos/on-device` collection. Service startup is offline and requires the
managed ownership state to be healthy.
The independent OpenCode UI keeps its own service, user identity, and data
directory.

Release archives are pinned by version and SHA-256. `kai-runtime-tools` must
contain only `rg.x86_64` and `rg.aarch64`; OpenCode binaries never belong in a
KAI release. Run these focused checks after recipe changes:

```sh
apps/kai/tests/test-local-agent-contract.sh
apps/kai/tests/test-agent-bundle-staging.sh /path/to/kai-agent-bundle.tar.gz EXPECTED_INSTRUCTIONS_COMMIT
apps/kai/tests/test-runtime-tools-staging.sh
python3 apps/kai/tests/test_kai_desktop_plugin_contract.py
```
