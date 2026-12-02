# Release checklist

Apply this checklist to the exact commit and tag being published. Record results or links for that release.

| Check | Evidence to record |
| --- | --- |
| Source and provenance | Match the tracked file set to [release-files.txt](../release-files.txt). Review files and Git history for private configuration, credentials, firmware binaries and factory backups. Check the [license and notices](../THIRD_PARTY_NOTICES.md), [OLED provenance](../assets/oled/PROVENANCE.md), and [data credits](CREDITS.md). |
| Build and runtime contracts | Save both profile build results and the image, link, NVS and settings check results from the [test guide](TESTING.md). Record fixture browser tests and checks for auth, bounded controls and stale data. |
| Physical evidence | Record device revision, profile and exact candidate commit. Include sensors, OLED, touch, LED, sleep, persistence, update and recovery outcomes. Update the [hardware matrix](HARDWARE_COMPATIBILITY.md) and [stock route status](STOCK_INSTALLATION.md). |
| Reader-facing docs | Verify links, installation and recovery steps, the [changelog](../CHANGELOG.md), versioned screenshots and known limitations. Label experimental adapters and unverified hardware. |
| GitHub publication | Select the reviewed commit, tag the source and mark preview releases as pre-releases. Verify the release is visible and the source archives resolve. Include test evidence and limitations in the notes. |

GitHub source archives contain the files at the tag. The optional [source archive workflow](../.github/workflows/release-source.yml) checks the tracked file set and computes a ZIP and checksum within its job. Use [the roadmap](../ROADMAP.md#v10-stable-release-criteria) to evaluate a stable release.

## Protecting main

Block force pushes and deletion. Once the public CI workflow passes on a representative pull request, make its check required before merging. Record the first passing run before changing that rule.
