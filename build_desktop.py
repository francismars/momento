"""Build the allowlisted source archive and per-user Windows bootstrapper."""
from pathlib import Path
import hashlib
import os
import subprocess
import zipfile
import tempfile
import sys

ROOT = Path(__file__).resolve().parent
MODULES = """__init__ __main__ app audio benchmark brand catalog checks edits export history
intelligence live_mind modes moments notes ocr prepare screen session settings speakers store
updates design guidance companion explore memory inference semantic captions context vault vad insights profiles review voices enrich thumbs timeline transcribe windows workspace""".split()
FILES = ["Start-Momento.cmd", "docs/media/review-rc.png", "docs/CANDIDATE.md", "meetings/Reader.qml", "meetings/SignalStrip.qml", "docs/media/captions-06.png", "docs/media/library-06.png", "CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md",
         "docs/ARCHITECTURE.md", "docs/BENCHMARKS.md", "docs/PRIVACY.md", "docs/DEVELOPMENT.md",
         "docs/RELEASING.md", "docs/ROADMAP.md", "docs/HISTORY.md", "docs/AI-MODELS.md", "LICENSE", "NOTICE.md", "Momento-Meetings.cmd", "Setup-Desktop.cmd", "README.md", "requirements-meetings.txt",
         "tests_meetings.py", "tests_desktop.py", "tests_ui.py", "brand/momento.ico",
         "brand/momento-icon.png", "brand/momento-lockup.jpg", "brand/tray-recording.png",
         "brand/tray-idle.png"] + [f"meetings/{name}.py" for name in MODULES]


def build():
    os.chdir(ROOT)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    package = dist / "Momento-Desktop.zip"
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            z.write(name, name)
    with zipfile.ZipFile(package) as z, tempfile.TemporaryDirectory() as tmp:
        if set(z.namelist()) != set(FILES) or z.testzip():
            raise ValueError("Invalid archive")
        z.extractall(tmp)
        env = dict(os.environ, MOMENTO_DATA=tmp, HF_HUB_OFFLINE="1")
        subprocess.run([sys.executable, "-m", "unittest", "tests_meetings", "tests_desktop", "tests_ui"],
                       check=True, cwd=tmp, env=env)
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    setup = dist / "Momento-Setup.exe"
    subprocess.run([str(compiler), "/nologo", "/target:winexe", "/win32icon:brand/momento.ico",
                    "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
                    "/resource:" + str(package) + ",desktop.zip", "/out:" + str(setup), "DesktopSetup.cs"], check=True)
    if package.read_bytes() not in setup.read_bytes():
        raise ValueError("Installer payload does not match the tested archive.")
    (dist/"SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n"
        for file in (package,setup)),encoding="ascii")
    print("Verified embedded bytes and extracted release", setup, package)
    if "--run-verification" in sys.argv:
        subprocess.run([str(setup), "--verify"], check=True)


if __name__ == "__main__":
    build()
