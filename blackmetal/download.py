"""Downloading a release and putting it in place."""
import hashlib
import os
import shutil
import tarfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

from .catalog import USER_AGENT

CHUNK = 64 * 1024


class DownloadError(Exception):
    pass


class ChecksumError(DownloadError):
    """The file that arrived is not the file the catalogue announced."""


class UnsafeArchive(Exception):
    """An archive that writes outside its folder, or through a link."""


def _request(url, headers=None, timeout=30):
    return urlopen(Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})}), timeout=timeout)


def fetch(url, dest, sha256=None, progress=None, resume=True, timeout=30):
    """Download `url` to `dest` through a `.part` file, so an interrupted download continues.
    With `sha256` the file is checked before it is put in place. `progress(done, total)` is called
    as bytes arrive; total is 0 while unknown."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    offset = part.stat().st_size if resume and part.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    with _request(url, headers, timeout) as response:
        if offset and response.status != 206:  # the server ignored the range: start over
            offset = 0
        total = offset + int(response.headers.get("Content-Length") or 0)
        if progress:
            progress(offset, total)
        read = offset
        with open(part, "ab" if offset else "wb") as out:
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                out.write(block)
                read += len(block)
                if progress:
                    progress(read, total)
    # Read back whole: a resumed download only saw its own tail.
    if sha256 and file_sha256(part) != sha256.lower():
        part.unlink()
        raise ChecksumError(f"{dest.name}: checksum mismatch, download discarded")
    os.replace(part, dest)
    return dest


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _check(path, root):
    if not (path.resolve()).is_relative_to(root):
        raise UnsafeArchive(f"{path} is outside the install folder")
    return path


def _unzip(archive, dest):
    root = dest.resolve()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            path = dest / info.filename
            _check(path, root)
            mode = (info.external_attr >> 16) & 0xFFFF
            if (mode & 0o170000) == 0o120000:  # a link: not followed, not made
                continue
            if info.is_dir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            z.extract(info, dest)
            if mode & 0o777:
                path.chmod(mode & 0o777)


def _untar(archive, dest):
    root = dest.resolve()
    with tarfile.open(archive, "r:*") as t:
        for member in t.getmembers():
            _check(dest / member.name, root)
            if member.issym() or member.islnk():
                continue
        t.extractall(dest, filter="data")


def extract(archive, dest):
    """Unpack a zip or tar archive into `dest`. Nothing may land outside it."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    if tarfile.is_tarfile(archive):
        _untar(archive, dest)
    elif zipfile.is_zipfile(archive):
        _unzip(archive, dest)
    elif _is_program(archive):  # a single AppImage, .exe or .jar is the game
        shutil.copy2(archive, dest / Path(archive).name)
        if os.name != "nt":
            (dest / Path(archive).name).chmod(0o755)
    else:
        raise DownloadError(f"{Path(archive).name}: not a zip or tar archive")
    return dest


def _is_program(path):
    """ELF, Windows PE or a script with a shebang: something that can be started as it is."""
    with open(path, "rb") as f:
        head = f.read(4)
    return head[:4] == b"\x7fELF" or head[:2] in (b"MZ", b"#!") or head[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def _rm(path):
    path = Path(path)
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def install(archive, dest):
    """Replace what is in `dest` with the archive's contents, all at once or not at all.

    An archive holding a single folder is unpacked as that folder's contents, so a build zipped
    as `grid-1.19.0/` installs flat like one zipped from inside its folder. A single `.app` bundle
    is left whole: it only works as a bundle."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.with_name(dest.name + ".new")
    previous = dest.with_name(dest.name + ".old")
    _rm(staging)
    try:
        extract(archive, staging)
        _rm(staging / "__MACOSX")
        held = [p for p in staging.iterdir()]
        if len(held) == 1 and held[0].is_dir() and held[0].suffix != ".app":
            inner = held[0]
            lifted = staging.with_name(dest.name + ".lift")
            _rm(lifted)
            inner.rename(lifted)
            staging.rmdir()
            lifted.rename(staging)
        if dest.exists():
            _rm(previous)
            dest.rename(previous)
        staging.rename(dest)
    except BaseException:
        _rm(staging)
        raise
    _rm(previous)
    return dest
