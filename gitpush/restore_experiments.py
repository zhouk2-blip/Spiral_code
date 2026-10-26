#!/usr/bin/env python3
"""Restore original node archive bytes from publication.json, verifying SHA-256."""
from __future__ import annotations
import argparse
import contextlib
import gzip
import hashlib
import io
import json
import tempfile
from pathlib import Path


def safe_path(root, relative):
    path=(root/relative).resolve()
    if not path.is_relative_to(root.resolve()) or path==root.resolve():
        raise ValueError('unsafe archive path: '+relative)
    return path


class Parts(io.RawIOBase):
    def __init__(self, paths):
        self.paths=iter(paths);self.stream=None
    def readable(self):return True
    def readinto(self, buffer):
        while True:
            if self.stream is None:
                path=next(self.paths,None)
                if path is None:return 0
                self.stream=path.open('rb')
            count=self.stream.readinto(buffer)
            if count:return count
            self.stream.close();self.stream=None
    def close(self):
        if self.stream:self.stream.close()
        super().close()


def file_hash(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def restore(node, output, *, verify_only=False):
    node=node.resolve();output=output.resolve()
    if node==output or output.is_relative_to(node):
        raise ValueError('restore to a separate directory, not into the published archive')
    manifest=json.loads((node/'publication.json').read_text());checked=0
    for entry in manifest['files']:
        parts=[]
        for part in entry['stored']:
            path=safe_path(node,part['path'])
            if path.stat().st_size!=part['size'] or file_hash(path)!=part['sha256']:
                raise ValueError('published content hash mismatch: '+part['path'])
            parts.append(path)
        dest=safe_path(output,entry['path'])
        if dest.exists():
            if dest.stat().st_size!=entry['size'] or file_hash(dest)!=entry['sha256']:
                raise ValueError('refusing to overwrite different existing file: '+str(dest))
            checked+=1;continue
        if not verify_only:dest.parent.mkdir(parents=True,exist_ok=True)
        with io.BufferedReader(Parts(parts)) as joined:
            reader=gzip.GzipFile(fileobj=joined,mode='rb') if entry['encoding']=='gzip' else joined
            if entry['encoding'] not in {'gzip','identity'}:raise ValueError('unknown archive encoding')
            h=hashlib.sha256();size=0
            with contextlib.nullcontext() if verify_only else tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as handle:
                temporary=None if verify_only else Path(handle.name)
                try:
                    for block in iter(lambda:reader.read(1024*1024),b''):
                        h.update(block);size+=len(block)
                        if handle:handle.write(block)
                    if size!=entry['size'] or h.hexdigest()!=entry['sha256']:
                        raise ValueError('restored content hash mismatch: '+entry['path'])
                    if handle:handle.flush()
                    if temporary:temporary.replace(dest)
                finally:
                    if temporary:temporary.unlink(missing_ok=True)
            if reader is not joined:reader.close()
        checked+=1
    return {'verified_files':checked,'node_id':manifest['node_id'],'output':str(output),'verify_only':verify_only}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('node',type=Path);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--verify-only',action='store_true');args=parser.parse_args()
    print(json.dumps(restore(args.node,args.output,verify_only=args.verify_only),indent=2))


if __name__=='__main__':main()
