"""Prepare a self-contained Mac candidate when the *old* updater staged a worktree."""
import ctypes
import os
from pathlib import Path
import re
import subprocess
import tempfile

from scripts.macos import source_check
from scripts.source_checkout import OFFICIAL


def isolate_staged_checkout(root, app, executable, revision):
    pointer = root / '.git'
    if not re.fullmatch(r'\.Stella-update-[0-9a-f]{32}\.app', app.name) or not pointer.is_file():
        return
    error = source_check.CheckoutProblem('无法独立保存候选源码版本', '已停止准备，原应用未更改。')
    metadata = source_check.managed_metadata(root)
    original = pointer.lstat()
    def check_candidate():
        if (not metadata or os.path.lexists(root / '.venv') or os.path.lexists(app)
                or pointer.is_symlink() or not os.path.samestat(original, pointer.lstat())
                or pointer.read_bytes() != b'gitdir: ' + os.fsencode(metadata) + b'\n'
                or source_check.managed_metadata(root) != metadata
                or source_check.checkout(root, recover=False)[1] != revision):
            raise error

    check_candidate()
    # Only a fresh candidate of the old update transaction is eligible. Never
    # replace a user's checkout, move source files or modify the shared cache.
    with tempfile.TemporaryDirectory(prefix='.stella-candidate-', dir=root.parent) as folder:
        staged = Path(folder) / '.git'
        def git(*args):
            subprocess.run([executable, '-C', folder, '-c', 'core.hooksPath=/dev/null', *args],
                           check=True, timeout=600, env=source_check.git_environment(),
                           stdin=subprocess.DEVNULL, capture_output=True)
        git('init', '--template=', '-q')
        git('fetch', '--update-shallow', '--no-tags', str(metadata.parent.parent), revision)
        git('read-tree', revision)
        git('update-ref', '--no-deref', 'HEAD', revision)
        git('remote', 'add', 'origin', OFFICIAL)
        git('fsck', '--full', '--no-dangling')
        if source_check.read_checkout(root, staged, False)[1] != revision:
            raise error
        (staged / 'stella-source-candidate').write_text(revision + '\n', encoding='ascii')
        check_candidate()
        # Darwin RENAME_SWAP exchanges the staged directory and the fresh
        # worktree pointer without leaving a window in which .git is missing.
        swap = ctypes.CDLL(None, use_errno=True).renamex_np
        if swap(os.fsencode(staged), os.fsencode(pointer), 0x2) != 0:
            raise error
        staged.rename(pointer / 'stella-original-pointer')
        if source_check.checkout(root, recover=False)[1] != revision:
            raise error
