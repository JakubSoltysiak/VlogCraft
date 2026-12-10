# Windows setup and maintenance

Open `VlogCraft-Studio-…-Setup-x64.exe` with its matching MSI in the same folder. Setup shows the product, channel, build, installation folder, desktop shortcut choice and offline notices. Windows Installer registers one per-user product. Setup uses the system .NET Framework 4.8 Windows Forms runtime. The editor uses WebView2 when it launches. Setup itself can install, repair and remove the application offline before WebView2 is available.

The MSI remains the automation entry point and offers native Windows Installer UI when opened directly. Use Windows Installed Apps for standard removal. Setup uses the same component, feature, upgrade and product registrations. It offers repair when the exact registered build and matching payload are available. Update and repair preserve the desktop feature selected for the installation. Windows-owned dialogs, administrator prompts and SmartScreen use their normal Windows appearance.

Daily and Development install in separate fixed per-user folders, use different upgrade and component identities, and have separate editor preferences and shortcuts. Windows Installer owns the editor files, registration and shortcut entries. Project and media files, imported copies, project history and recovery, camera profiles and presets live outside those components and survive maintenance. Setup logs live in the per-user `VlogCraft\Maintenance\<channel>\logs` directory under Local AppData.

## In-app workflow

Open **Help → Updates and uninstall**. The panel shows the installed version, release build and source commit. **Check for updates** contacts the publisher configured in that build. Review the proposed build and notes, then use **Download update**. Studio verifies both artifacts and makes **Restart and update** available.

Close other project windows in the same channel and finish or cancel active exports, imports and analysis before starting installation. Studio saves the project and durably checkpoints the session before yielding to Setup. If an unapplied Inspector or grading draft is present, return to apply it or explicitly choose to discard it on exit. Downloading and cancelling downloads leave the editing session open.

**Uninstall** names the current product and channel and opens the removal confirmation. Setup waits for Studio's normal shutdown, revalidates the registered target and verifies removal of the product and its shortcuts. If no registered product matches the executable, as with a source or portable launch, the panel explains that Windows maintenance requires a matching installation.

Windows Installer performs the transaction and rollback. Setup reports real installer stages and uses a determinate bar when Windows Installer supplies a total; verification and other stages can be indeterminate. Closing a running Setup requests cancellation only while cancellable and keeps the window visible until the installer has reported an outcome. A restart request remains visible. Process exit and post-operation registration are checked independently. The editor can relaunch with the previous project under the current user; if Setup is elevated, use the normal Start menu entry after it finishes.

## Packaging and update policy

The small Setup executable carries the approved icon, notice resources, exact MSI identity and payload SHA-256. A smaller maintenance copy installed beside Studio can be staged outside the installer-owned files for in-app removal. The editor and Setup use channel-specific Windows file leases for the editing session and maintenance operation. The staged process validates the editor PID and acknowledges the handoff, waits for that exact process to exit and revalidates the product under the lease. Update payloads are released when Setup exits. The next maintenance operation reaps any closed staged executable.

Run the normal packaging command with the WiX, Python and FFmpeg prerequisites. Assign an increasing build number for each packaged release in the channel. The build number is the third MSI version field, so editor versions can stay at `3.6.0` across several eligible packages. Follow the established release ordering when the editor major/minor version changes. Use each build number once per channel and treat every issued artifact pair as immutable. The build records the exact ProductCode, source commit, executable digest and both artifact digests in `release/*-artifacts.json`.

An updater-capable version must first be installed with Setup or the MSI. The optional `--update-policy` packaging argument supplies the feed URL, publisher key ID and public RSA key. The verifier pins the publisher key, verifies the signed and expiring release document, and checks channel, product, architecture, build order and Windows compatibility. It retrieves both artifacts from the same origin and verifies their sizes and SHA-256 before handing off. Production feeds use HTTPS. Development also accepts a loopback IPv4 HTTP publisher for controlled qualification. Project or media files do not configure maintenance.

Generate and store the private signing key outside the source checkout. The policy uses the public key only. Keep the two matching artifacts and their receipt together. Prepare the public policy and signed metadata with the packaging tool using a locally installed OpenSSL. The `sign` command requires a clean committed build and verifies the exact artifacts before signing.

```powershell
python packaging/sign_update.py policy --channel development --key-id studio-dev --url https://updates.example.invalid/development/update.json --public-key <publisher-public.pem> --output <public-policy.json>
python packaging/build_windows.py --development-channel --build-number 2 --update-policy <public-policy.json>
python packaging/sign_update.py sign --receipt release/VlogCraft-Studio-Development-3.6.0-artifacts.json --policy <public-policy.json> --key <publisher-private.pem> --notes <release-notes.txt> --output <update.json>
```

Editing, local export, offline Setup and removal work without a publisher. Checking and downloading are explicit network actions. CI verifies the locally built artifacts and MSI lifecycle and does not publish a feed or release. Public binary distribution remains subject to signing, dependency provenance and corresponding-source requirements.

## Installed upgrade evidence

The original Development state on the qualification workstation was absent. The protected Daily product remained registered while the real PR #36 Development MSI was installed and upgraded to an updater-capable build 1 via the custom Setup. Windows Installer returned `0`. The build 1 pilot was packaged from a dirty integration checkout. Its MSI digest identifies the actual pilot independently of the source HEAD displayed by the editor.

Build 2 came from clean commit `8f4298e68987f7ee7e837657994bef709d861dbe`. The real installed build 1 discovered it through the signed loopback Development feed. Cancelling a download and rejecting a corrupt payload preserved the installed build. A second window could not start a competing update. Returning from the restart confirmation preserved an unfinished Inspector draft. Explicitly discarding that draft allowed the saved project to close, upgrade and reopen with identical project bytes. Setup exited `0` and the relaunched editor reported build 2 and **up to date** on a fresh check. Both test-owned Windows Job Objects closed with zero members awaiting cleanup and zero remaining processes. [Editor update review](images/windows-maintenance/editor-update-review.png), [Setup update](images/windows-maintenance/setup-update-progress.png), [verified completion](images/windows-maintenance/setup-update-complete.png).

Build 1 offline Repair restored an intentionally removed package-owned branding asset and preserved the product and shortcut state. Opening Setup without its companion MSI showed a recoverable error and preserved the registered installation. The setup windows were physically captured at 168 DPI (175%). The missing-payload path was also checked at a constrained 706 × 495 client size at the same scale. [Missing-payload result](images/windows-maintenance/setup-missing-payload.png).

The corrected Development build 3 came from clean commit `aa39cb61042397092be2e5d63262945568775ab4`. Its signed update from installed build 2 repeated the cancellation, damaged payload, concurrent window and pending draft checks successfully. Setup exited `0`, the installed product and executable matched the new package, the previous project reopened with identical saved bytes, and the staged files were reclaimed. [Build 3 update review](images/windows-maintenance/build3-editor-update.png), [Build 3 Setup](images/windows-maintenance/build3-setup-update.png), [Build 3 completion](images/windows-maintenance/build3-setup-complete.png).

| Build 3 identity | Value |
|---|---|
| Display and MSI version | `3.6.0`, build 3 / `3.6.3` |
| Windows Installer ProductCode | `{A00D6792-4EFA-4D46-A931-CD784B6F52B7}` |
| MSI SHA-256 | `41f6ae14d59981e3714c9b66c29853f6cae7acda551c0d250994be04031b4fa8` |
| Setup SHA-256 | `3e9fe1dde5488050eee90ebb0f657e2a3d379ce111e7894bd7bb51313e99bfda` |
| Installed editor SHA-256 | `d168571642f1da9a9bc878824279cb3194799a23d33078ae89332e30980a890a` |
| Installed maintenance host SHA-256 | `3103ca5c4285072c16152ae6cc11140478e47cb36eff80694329703c02f921bb` |

Development build 4 came from clean application commit `a0ad3b29890d2256d91fa0804d0d85193efb4981`. Its signed update from installed build 3 downloaded both artifacts, completed Windows Installer with exit `0`, verified the exact registered build, reopened the previous project with identical saved bytes, reported **up to date** on a fresh check and reclaimed the download stage. [Build 4 update review](images/windows-maintenance/build4-editor-update.png), [Build 4 progress](images/windows-maintenance/build4-setup-update.png), [Build 4 completion](images/windows-maintenance/build4-setup-complete.png).

A separate pre-upgrade snapshot of the installed camera and managed-grade fixtures matched all 17 files byte-for-byte after the upgrade. The camera document retained four asset IDs, three camera assignments, one bin and one smart collection. Its local profile and favourite files matched. The grading document retained two asset IDs and its version 3 managed grade. The comparison also covered project backups, recovery checkpoints, linked originals and imported copies. The grading test had removed its user preset before the snapshot. [Machine-readable Windows maintenance evidence](benchmarks/windows-maintenance.json).

| Build 4 identity | Value |
|---|---|
| Display and MSI version | `3.6.0`, build 4 / `3.6.4` |
| Windows Installer ProductCode | `{69076F55-46FD-49AE-AD99-E781AA8B577D}` |
| MSI SHA-256 | `f738760ef13ca35bd1dcc710630762e1ecf30b18d48bf5b3e92839c93f8a0862` |
| Setup SHA-256 | `9382f0a153b42abd22c30d8abeadfc31aa4d8cc079226f3eb81815b64a7244a3` |
| Installed editor SHA-256 | `c975c15cf728669fa9f4e35d1d4756dd77d127a1f1915cfeb998293301caab35` |
| Installed maintenance host SHA-256 | `4e91cbb91381f318fc9030da4017f4362ee6c01cf862a50052baca9cb3167b77` |

Development build 5 came from clean application commit `a05f4e04cc1ae0afd28311abb9913bce12d4a7df`. The real installed build 4 discovered this authenticated build, downloaded both packages, completed the upgrade, reopened its retained project and reported **up to date** on a fresh check. Windows Installer returned `0` and the staged files were reclaimed. [Build 5 update review](images/windows-maintenance/build5-editor-update.png), [Build 5 progress](images/windows-maintenance/build5-setup-update.png), [Build 5 completion](images/windows-maintenance/build5-setup-complete.png).

All 23 files from the grade, camera and combined studies matched their pre-upgrade bytes. The retained files included the combined study’s saved creative preset, three project documents, two backups, three recovery checkpoints, four linked originals, two import copies, four editor preference files and four camera profile or favourite files. [Installed update and retention receipts](benchmarks/windows-maintenance.json).

| Build 5 identity | Value |
|---|---|
| Display and MSI version | `3.6.0`, build 5 / `3.6.5` |
| Windows Installer ProductCode | `{F35532CD-B203-4AD3-A449-4FC3CDE4BDE7}` |
| MSI SHA-256 | `5f9dc6ff4acfa7643c4dfb77c98c31f031afa5c58e8a3690ca695819aa427e2d` |
| Setup SHA-256 | `b0f62a579cd6419eeb98f0fdcb5c7513b7603fbf57927792016c8b00738b4dfc` |
| Installed editor SHA-256 | `d309d34a4ed9b9ceb506b21db4a8d2c930619cbbbf9e02a4aa813d7a0c78bf2d` |
| Installed maintenance host SHA-256 | `db18a55b02515e636a87bc40cd06fb3e5d67138aa2676247f7cc832973dd433a` |

## Installed removal, repair and reinstallation

The Build 5 editor blocked removal while a disposable import was open and while a second Development project window was open. After those owners closed, the in-app command opened the staged Setup confirmation. Windows Installer exited `0` and the specified Development product, editor and shortcuts were absent. All 23 retained files matched their pre-removal bytes. Daily's product, executable and links matched at each maintenance boundary. [Editor confirmation](images/windows-maintenance/build5-editor-uninstall-confirmation.png), [Setup confirmation](images/windows-maintenance/build5-setup-uninstall-confirmation.png), [removal handoff](images/windows-maintenance/build5-setup-uninstall-progress.png), [verified removal](images/windows-maintenance/build5-setup-uninstall-complete.png).

The actual Setup welcome cancelled with Escape and exit `1602` while the channel was clean. The paired package then installed with exit `0` and launched Studio. Deselecting the desktop shortcut retained the Start menu entry and left the desktop link absent. Byte-identical copies of the three retained studies reopened in the installed application. The original combined study also reopened through its ordinary editor workflow and matched its two decoded Reference pictures, six source identities, three camera assignments, grade and saved preset. [Clean installation completion](images/windows-maintenance/build5-reinstall-completion.png).

Build 5 offline Repair restored an intentionally removed package-owned asset. Missing installer media produced an actionable error and preserved the existing product. Clicking Cancel during Windows Installer's file-copy action returned `1602` and verified the prior installation state. The earlier Setup detected Build 5 and offered no update or repair with its older package. Standard registered removal through `msiexec /x` returned `0` and removed only the exact Build 5 Development product. [Missing-payload recovery](images/windows-maintenance/build5-missing-payload.png), [cancelled repair](images/windows-maintenance/build5-cancelled-repair.png).

## Display and accessibility evidence

The actual distributable was exercised on the workstation's 168 DPI display (175%), with full and constrained window captures. Separate per-process probes sent 125% and 200% layout messages on that same monitor and tested the theme's system-color branch. All three probes verified keyboard Tab order, named checkbox and button roles through native accessibility objects, and Escape cancellation. External UI Automation exposed the action names with generic pane roles in this environment. The owner’s display and contrast settings stayed unchanged. Screen-reader behavior, a physical high-contrast session and movement between differently scaled displays remain open. Owner visual acceptance remains open.

## Workstation restoration

The verified PR #36 Development MSI was reinstalled for the matched controls. After those controls completed, Windows Installer removed its exact registered product with exit `0`. Development registration, program files and both shortcuts returned to their original absent state. Its captured preferences matched, and the pre-existing Development project stayed in its retained folder.

The protected Daily product registration and version, executable SHA-256, Start menu link bytes, absent desktop link and pre-existing preference bytes matched the original snapshot. The final check found zero test-owned Development or staged maintenance processes, zero staging directories and zero visible terminal windows. The test-owned staged executable was reclaimed. Installer logs remain outside the application folder. [Final restoration receipt](benchmarks/windows-maintenance.json).
