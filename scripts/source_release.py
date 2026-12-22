"""Export a reviewed, history-free source snapshot from the local Git commit."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
import subprocess
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
ART = "docs/images/preferences.png"
ART_HASH = "c0a96901de07a25f3c64d47b44d647a5f45588d204de8a2195525723169315cd"
# Both reviewed snapshots have the same files and modes. Windows Git
# exported 464 text files with CRLF in the public 0.5.0 source archive.
EXIF_TREES = {
    "86fef9f78fd1ebae39e27287b2f0cca864ff87b2",  # original LF tree
    "f1cb730cfc09382b84f4a9d703a08d68538a0f76",  # published CRLF tree
}
EXIF = "resources/exiftool"
DOCUMENTS = {
    ".gitignore", "README.md", "requirements.lock", "pyproject.toml",
    "docs/personalization.md", "docs/source-release.md", "docs/test-report-0.5.md", ART,
}
SCRIPTS = {
    "benchmark_2000.ps1", "benchmark_scan.py", "benchmark_learning.py", "frameflow-windows.spec",
    "frameflow.nsi", "installer.ps1", "package.ps1", "windows_resources.py", "source_release.py",
}
REQUIRED = DOCUMENTS | {"scripts/" + name for name in SCRIPTS}
SUSPECT = re.compile(
    r"(?i)(?:\bsk-[a-z0-9._-]{16,}|\bgh[pousr]_[a-z0-9_]{24,}|\bgithub_pat_[a-z0-9_]{20,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|[a-z]:[/\\]+users[/\\]+(?!public[/\\])|"
    r"[a-z]:[/\\]+dcim[/\\]|https?://[^/\s:@]+:[^/\s@]+@|"
    r"\b(?:api_key|password|access_token)\s*=\s*['\"][^'\"\n]{20,}['\"])"
)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def validate(path, data):
    name = PurePosixPath(path)
    if (name.is_absolute() or ".." in name.parts or "\\" in path or ":" in path
            or any(part.casefold() == ".git" for part in name.parts)):
        raise ValueError(f"Invalid source path: {path}")
    if path.startswith(EXIF + "/"):
        return  # Reviewed tree is pinned and checked separately, including its license.
    if path == ART:
        if sha256(data).hexdigest() != ART_HASH:
            raise ValueError("Review the new synthetic illustration before including it.")
        return
    code = (path.startswith(("src/frameflow/", "tests/")) and name.suffix == ".py")
    if not (path in REQUIRED or code or path == "src/frameflow/ui/assets/frameflow.svg"):
        raise ValueError(f"Unexpected source file: {path}")
    if b"\x00" in data or SUSPECT.search(data.decode("utf-8-sig")):
        raise ValueError(f"Possible secret, private path or binary in {path}. Review locally.")


def build():
    rev = git("rev-parse", "--verify", "HEAD").strip().decode()
    paths = [*sorted(REQUIRED), "src/frameflow", "tests", EXIF]
    if git("status", "--porcelain", "--untracked-files=all", "--", *paths):
        raise RuntimeError("Commit or review pending release-file changes first.")
    if git("rev-parse", f"{rev}:{EXIF}").strip().decode() not in EXIF_TREES:
        raise RuntimeError("Review the changed ExifTool tree before publishing it.")
    raw = git("archive", "--format=zip", rev, "--", *paths)
    with ZipFile(BytesIO(raw)) as archive:
        version = tomllib.loads(archive.read("pyproject.toml").decode())["project"]["version"]
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("Invalid version")
        if f'__version__ = "{version}"' not in archive.read("src/frameflow/__init__.py").decode():
            raise ValueError("Package version and runtime disagree")
        records = [z for z in archive.infolist() if not z.is_dir()]
        names = {z.filename for z in records}
        if not (REQUIRED | {"src/frameflow/__main__.py", EXIF + "/exiftool_files/LICENSE"}) <= names:
            raise RuntimeError("Missing documentation, runtime or license")
        if len({f.casefold() for f in names}) != len(records):
            raise ValueError("Conflicting destination names")
        # Repack without author details, commit comments, timestamps or local filesystem paths.
        result = BytesIO()
        with ZipFile(result, "w") as clean:
            for entry in sorted(records, key=lambda z: z.filename):
                if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Links are not allowed")
                data = archive.read(entry)
                validate(entry.filename, data)
                target = ZipInfo(f"FrameFlow-{version}/{entry.filename}")
                target.create_system = 3
                target.external_attr = 0o100644 << 16
                clean.writestr(target, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    package = ROOT / "dist" / version / f"FrameFlow-{version}-Source.zip"
    package.parent.mkdir(parents=True, exist_ok=True)
    blob = result.getvalue()
    package.write_bytes(blob)
    digest = sha256(blob).hexdigest()
    package.with_suffix(".zip.sha256").write_text(f"{digest}  {package.name}\n", encoding="ascii")
    print(f"Created {package.name}, {len(records)} files, {len(blob):,} bytes\nSHA-256 {digest}")


if __name__ == "__main__":
    build()
