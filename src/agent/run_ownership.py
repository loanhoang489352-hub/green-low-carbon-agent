"""Local process-lifetime lease proofs; no age/PID guesses or business replay."""
from contextlib import contextmanager
import errno
import hashlib
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
from threading import Lock


_SCHEMA = '''CREATE TABLE IF NOT EXISTS agent_run_owners (
 owner_epoch TEXT PRIMARY KEY, protocol_version INTEGER NOT NULL,
 host_key TEXT NOT NULL, lease_key TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);'''
_leases = {}
_guard = Lock()
_MAX_LEASES = 128


def _identity(epoch):
    if not isinstance(epoch, str) or re.fullmatch('[a-f0-9]{32}', epoch) is None:
        return None
    return hashlib.sha256(epoch.encode('ascii')).hexdigest()


def _host():
    return hashlib.sha256(socket.gethostname().encode('utf-8')).hexdigest()


def _directory():
    return Path(tempfile.gettempdir()) / 'green-agent-run-owners-v1'


def _header(key):
    return ('GREEN_AGENT_OWNER_V1 ' + key + '\n').encode('ascii')


def _lock(fd, *, release=False):
    os.lseek(fd, 0, os.SEEK_SET)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(fd, msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


def _plain_directory(path):
    return (not path.is_symlink() and path.is_dir()
            and os.path.normcase(str(path.absolute())) == os.path.normcase(str(path.resolve())))


def register_owner(conn, epoch):
    """Persist proof protocol only after holding a non-inheritable process lease."""
    key = _identity(epoch)
    if key is None:
        return  # Legacy custom epochs deliberately have no exit proof.
    directory = _directory()
    cache_key = (str(directory.absolute()), key)
    with _guard:
        if cache_key not in _leases:
            if len(_leases) >= _MAX_LEASES:
                raise OSError('owner lease capacity unavailable')
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not _plain_directory(directory):
                raise OSError('owner lease directory unavailable')
            path = directory / (key + '.lease')
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, 'O_BINARY', 0), 0o600)
            try:
                os.set_inheritable(fd, False)
                os.write(fd, _header(key))
                os.fsync(fd)
                _lock(fd)
            except BaseException:
                os.close(fd)
                raise
            _leases[cache_key] = fd  # Never release while this process can run callbacks.
        held = os.fstat(_leases[cache_key])
        current = (directory / (key + '.lease')).lstat()
        if (not _plain_directory(directory) or not stat.S_ISREG(current.st_mode)
                or (held.st_ino, held.st_dev) != (current.st_ino, current.st_dev)):
            raise OSError('owner lease no longer available')
    conn.executescript(_SCHEMA)
    conn.execute('INSERT INTO agent_run_owners(owner_epoch,protocol_version,host_key,lease_key) VALUES(?,1,?,?) ON CONFLICT(owner_epoch) DO NOTHING',
                 (epoch, _host(), key))
    row = conn.execute('SELECT protocol_version,host_key,lease_key FROM agent_run_owners WHERE owner_epoch=?', (epoch,)).fetchone()
    if tuple(row) != (1, _host(), key):
        raise OSError('owner lease registration unavailable')
    conn.commit()


@contextmanager
def owner_state(conn, epoch):
    """Read proof while retaining an acquired dead-owner fence until caller exits."""
    key, fd, locked = _identity(epoch), None, False
    state = 'unknown'
    try:
        if key is not None and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_run_owners'").fetchone():
            row = conn.execute('SELECT protocol_version,host_key,lease_key FROM agent_run_owners WHERE owner_epoch=?', (epoch,)).fetchone()
            directory = _directory()
            if row is not None and tuple(row) == (1, _host(), key) and _plain_directory(directory):
                path = directory / (key + '.lease')
                before = path.lstat()
                if stat.S_ISREG(before.st_mode) and not path.is_symlink():
                    # No O_CREAT, truncate, byte write, schema or registry mutation.
                    fd = os.open(path, os.O_RDWR | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
                    opened = os.fstat(fd)
                    if (opened.st_ino, opened.st_dev) == (before.st_ino, before.st_dev):
                        try:
                            _lock(fd)
                            locked = True
                        except OSError as error:
                            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                                state = 'held'
                        if locked and os.read(fd, 256) == _header(key):
                            state = 'exited'
    except (OSError, ValueError):
        state = 'unknown'
    try:
        yield state
    finally:
        if fd is not None:
            if locked:
                try:
                    _lock(fd, release=True)
                except OSError:
                    pass
            os.close(fd)


def interruption_summary(conn, run_id=None):
    """Public fixed-field progress only; original labels and results stay private."""
    result = {'reason': 'owner_exited', 'saved_steps': 0, 'last_saved_stage': None,
              'state_commits': 0, 'resume_mode': 'new_explicit_turn', 'business_replayed': False,
              'retained_evidence': 'journal_metadata_and_existing_committed_artifacts',
              'progress_query_limit': 1024}
    if run_id is None:
        return result
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('agent_run_steps','agent_state_commits')")}
    if 'agent_run_steps' in tables:
        rows = conn.execute('SELECT category FROM agent_run_steps WHERE run_id=? ORDER BY step_index DESC LIMIT 1024', (run_id,)).fetchall()
        result['saved_steps'] = len(rows)
        allowed = {'profile','memory','intent','plan','review','energy_planning','travel_planning','llm','tool','rag','done','react','location','recommendations','template','skill','command'}
        result['last_saved_stage'] = rows[0][0] if rows and rows[0][0] in allowed else None
    if 'agent_state_commits' in tables:
        result['state_commits'] = len(conn.execute('SELECT 1 FROM agent_state_commits WHERE run_id=? LIMIT 1024', (run_id,)).fetchall())
    return result
