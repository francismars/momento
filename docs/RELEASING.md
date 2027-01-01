# Release checklist

1. Update meetings/__init__.py, DesktopSetup.cs, README and CHANGELOG. Review the dependency inventory and run pip check and pip-audit in isolated environments. Document unresolved findings.
2. Review tracked files and history for private material. Check every file in the build allowlist. Inspect demo frames for identifying data.
3. Run the tests in [development](DEVELOPMENT.md). Dispatch the Windows workflow on main for clean portable setup checks. Track unavailable runners and incomplete hardware coverage explicitly. Mark any incompletely validated build as a prerelease.
4. From a clean checkout run `python build_desktop.py`. Use `--run-verification` where Windows allows the unsigned executable. Inspect the archive and confirm it includes license and notices. Test the installer on a disposable account before declaring a stable release.
5. Create an annotated tag such as `git tag -a v0.6.0 -m "Momento Desktop 0.6.0"`. Push main and the specific tag. Never move a published tag.
6. Attach the ZIP, installer, SHA256SUMS and synthetic demos to a draft release. Compare downloaded checksums with the local files, then publish. Keep prior releases available for rollback. Use a new patch version for fixes.

Run the manual Windows workflow on the candidate tag for clean setup. Check that the installer can find an existing Python installation. On a fresh disposable Windows account without Python, test declining and accepting WinGet separately. Verify a backup imports into a separate test profile before changing installations.

For candidates use a tag such as v1.0.0-rc.1. The build writes SHA256SUMS beside the files. If the installer is signed later, regenerate and verify the checksum manifest before distribution.
