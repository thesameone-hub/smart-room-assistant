# Installing from factory firmware

A first installation from Qingping firmware into Smart Room Assistant is still being qualified. The current update guide is for monitors that already run compatible ESPHome firmware. If you have a stock monitor, check the [hardware matrix](HARDWARE_COMPATIBILITY.md) and try the [browser demo](../README.md#try-the-dashboard-demo-no-device-needed) while the stock route is tested.

## Candidate routes and evidence

| Route | Evidence and limits | Recommendation |
|---|---|---|
| Reference maintained base procedure | `nemethhh` install document, blob `d77950c4a6de161d1c7ccd45b5fe6b510054bc55`, says its 4.8.5/panel-B OTA test began on patched stock; untouched-stock transfer untried there. It points to BLE tooling or a private-access configuration route | Link as background with these caveats; not a turnkey qualified consumer route or instruction to run its unsafe/unreviewed examples blindly |
| External maintained installer | `ivaschru/anything-to-esphome` README, blob `5622a6ff141cdde22b4300aa1f98e0eb86c840dd`, reports experimental complete browser installation on Lite HW0001/stock4.5.8; separately tracks other variants | Smallest candidate: user follows upstream for exactly its supported profile, then migrates to Smart Room Assistant. Cross-project migration/partitions/panel/NVS/OTA credentials still need qualification. This is not evidence for stock4.8.5 |
| Permission for provisioner material | Can obtain a compatible grant for actually reused code/docs | Ask only with maintainer authorization; no contact made. Permission does not resolve unknown token origin or technical compatibility |
| Separate AGPL tooling | Distribute/modify applicable tool under its actual AGPL terms with notices, license, modification/source/build information and applicable network source offer obligations | Feasible packaging option after lineage review, separate process/repo and no unresolved default token. Separation is not a device for evading derivative-work obligations; never relabel copied code MIT |
| Independent implementation | Facts/specification-driven code with documented provenance and validated local token handling | Bounded future alternative; do not equate protocol constants with copied expression or declare a formal clean-room process without basis |
| Existing compatible ESPHome | Native authenticated OTA already documented and reported in project | Supported developer-preview update route after exact new build validation; does not make untouched stock supported |

Sources: [base procedure](https://github.com/nemethhh/esphome-qingping-cgdn1/blob/main/docs/install.md), [maintained installer](https://github.com/ivaschru/anything-to-esphome). Link rather than redistribute its firmware templates/code. An installer may temporarily need HA/browser capabilities even though the resulting standalone runtime must not require HA. Firefox lacks the browser Web Bluetooth route described by that upstream; do not prescribe it as a Windows-browser-independent solution.

## Qualification checklist, executed only under separate hardware authorization

Freeze upstream installer version and exact supported model/stock/hardware/panel; check its current release notes. Establish original partition/bootloader and flash/NVS protections, credential ownership and supported native OTA migration; verify our image is compatible with its boot assumptions. Do not cross-flash a coprocessor variant or assume 4.5.8 evidence extends to 4.8.5. Confirm no auto-update mechanism will replace the migrated project unexpectedly.

Demonstrate initial installation and project migration on the claimed profile with private local credentials, protected stock data, exact image checks and explicit recovery limitations. Confirm actual sensors/display/touch, boot/API and rollback behavior, separately from code/build tests. No copied proprietary artwork/token enters our distribution. Publish only sanitized compatibility outcomes, never factory backups, device identities or personalized images.

Until this completes: **developer preview**, useful Standalone/Connected/experimental Infrastructure source and existing-ESPHome update path. Consumer-ready status requires at least one supported stock-owner route; it need not support every stock version. Do not make upstream permission or a new in-house installer a blocker when a qualified external route suffices.

Later local BLE work must remove embedded defaults and fallback broker passwords, accept private token input without command-line/log disclosure, and fail before Bluetooth initialization if absent/invalid. Do not invent random-token compatibility or rotate a real device in preparation.
