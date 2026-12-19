"""Private, offline recovery and verification for the two exact correction files."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tarfile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

NAME = 'v64-0.1.0-rc.2-sources.1.tar'
TAR_SHA = '851ce564d208a5199b149a37252e5d094ec515d8866a22f198315e87173c541e'
INDEX_SHA = 'e71056e1bc5cfdd68a0b119395356fc082fd3a3bef57b70163d508b0e291c192'
ZIP_SHA = 'cad72fb6002d05c47090f343c3fc2185552977a6da94554adea117956f3d3a8b'
FILES = {
    NAME: (863825920, TAR_SHA),
    'SHA256SUMS': (95, '3700aed46a19f6985dd710c5993206e2f81f07b9a6869142a691360211e95336'),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inspect(path):
    # Called only after verifying the exact tar. Do not extract or execute its contents.
    with tarfile.open(path, 'r:') as archive:
        index = archive.extractfile('SHA256SUMS').read()
        require(hashlib.sha256(index).hexdigest() == INDEX_SHA, 'Wrong internal index')
        pins = {line[66:]:line[:64] for line in index.decode().splitlines()}
        require(len(pins) == 1177 and not any(k.startswith('runtime/') for k in pins),
                'Unexpected inventory')
        seen = {}
        for entry in archive:
            if entry.name == 'SHA256SUMS':
                continue
            require(entry.name not in seen and entry.name in pins, 'Unexpected member')
            if entry.islnk():
                actual = seen.get(entry.linkname)
            else:
                require(entry.isfile(), 'Unexpected member type')
                actual = hashlib.file_digest(archive.extractfile(entry), 'sha256').hexdigest()
            require(actual == pins[entry.name], 'Bad member '+entry.name)
            seen[entry.name] = actual
        require(seen == pins, 'Incomplete source archive')


def verify(root):
    require(root.is_dir() and not root.is_symlink(), 'Expected real directory')
    require({p.name for p in root.iterdir()} == set(FILES), 'Expected exactly two files')
    for name,(size,pin) in FILES.items():
        file = root/name
        require(not file.is_symlink() and file.is_file() and file.stat().st_size == size,
                'Unexpected file or size '+name)
        require(sha(file) == pin, 'Wrong digest '+name)
    require((root/'SHA256SUMS').read_bytes() == f'{TAR_SHA}  {NAME}\n'.encode(), 'Bad pin')
    inspect(root/NAME)


def backup(root, target):
    verify(root)
    with target.open('xb') as stream:
        target.chmod(0o600)
        with ZipFile(stream, 'w') as archive:
            for name in FILES:
                entry = ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = 0o100600 << 16
                with archive.open(entry,'w') as out, (root/name).open('rb') as src:
                    shutil.copyfileobj(src,out,1024*1024)
    require(sha(target) == ZIP_SHA, 'Wrong backup digest')
    print('Private recovery ZIP SHA-256', sha(target))


def restore(source, target):
    require(not source.is_symlink() and source.is_file(), 'Invalid backup path')
    require(sha(source) == ZIP_SHA, 'Wrong backup digest')
    target.mkdir(mode=0o700)
    try:
        with ZipFile(source) as archive:
            require(archive.namelist() == list(FILES), 'Unexpected recovery entries')
            for item in archive.infolist():
                require(item.file_size == FILES[item.filename][0] and
                        item.compress_type == ZIP_STORED and item.external_attr >> 16 == 0o100600,
                        'Unexpected recovery metadata')
                with archive.open(item) as src, (target/item.filename).open('xb') as out:
                    shutil.copyfileobj(src,out,1024*1024)
        verify(target)
    except BaseException:
        shutil.rmtree(target)
        raise
    print('Restored and verified both files and 1,177 source entries')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for op in (backup, restore, verify):
        command = commands.add_parser(op.__name__)
        command.set_defaults(op=op)
        command.add_argument('source', type=Path)
        if op != verify:
            command.add_argument('target', type=Path)
    args = parser.parse_args()
    if args.op == verify:
        verify(args.source)
    else:
        args.op(args.source, args.target)
