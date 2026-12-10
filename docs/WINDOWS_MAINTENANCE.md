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
