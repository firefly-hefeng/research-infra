"""Publish one Codex instruction file using Win32 directory handles and native DACLs."""
import ctypes
from ctypes import wintypes
from contextlib import ExitStack, contextmanager
import hashlib
import msvcrt
import os
import stat
import tempfile


kernel = ctypes.WinDLL('kernel32', use_last_error=True)
security = ctypes.WinDLL('advapi32', use_last_error=True)
HANDLE, DWORD, STRING, PTR = wintypes.HANDLE, wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_void_p


def api(library, name, result, *args):
    fn = getattr(library, name)
    fn.restype, fn.argtypes = result, list(args)
    return fn


open_handle = api(kernel, 'CreateFileW', HANDLE, STRING, DWORD, DWORD, PTR, DWORD, DWORD, HANDLE)
close = api(kernel, 'CloseHandle', wintypes.BOOL, HANDLE)
mutex = api(kernel, 'CreateMutexW', HANDLE, PTR, wintypes.BOOL, STRING)
wait = api(kernel, 'WaitForSingleObject', DWORD, HANDLE, DWORD)
release = api(kernel, 'ReleaseMutex', wintypes.BOOL, HANDLE)
replace = api(kernel, 'ReplaceFileW', wintypes.BOOL, STRING, STRING, STRING, DWORD, PTR, PTR)
get_security = api(security, 'GetKernelObjectSecurity', wintypes.BOOL, HANDLE, DWORD, PTR, DWORD, ctypes.POINTER(DWORD))
set_security = api(security, 'SetFileSecurityW', wintypes.BOOL, STRING, DWORD, PTR)
get_owner = api(security, 'GetSecurityDescriptorOwner', wintypes.BOOL, PTR, ctypes.POINTER(PTR),
                ctypes.POINTER(wintypes.BOOL))
same_sid = api(security, 'EqualSid', wintypes.BOOL, PTR, PTR)


def checked(value):
    if not value:
        raise ctypes.WinError(ctypes.get_last_error())
    return value


@contextmanager
def held_directory(path):
    if not path.is_absolute() or '..' in path.parts or path == path.parent:
        raise ValueError('explicit_absolute_directory_required')
    with ExitStack() as stack:
        # Pin each ancestor against renaming; inspect reparse points themselves.
        for item in (*reversed(path.parents), path):
            handle = open_handle(str(item), 0, 3, None, 3, 0x02200000, None)
            if handle == HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            stack.callback(close, handle)
            info = item.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or not stat.S_ISDIR(info.st_mode):
                raise ValueError('linked_or_nonregular_directory')
        info = path.stat()
        key = hashlib.sha256(('%s:%s' % (info.st_dev, info.st_ino)).encode()).hexdigest()
        lock = checked(mutex(None, False, 'Global\\SounexAgentRules-' + key))
        stack.callback(close, lock)
        waited = wait(lock, 30000)
        if waited not in (0, 0x80):  # WAIT_OBJECT_0, WAIT_ABANDONED
            raise ValueError('concurrent_change')
        stack.callback(release, lock)
        yield


def descriptor(handle):
    size = DWORD()
    flags = 1 | 4  # OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    get_security(handle, flags, None, 0, ctypes.byref(size))
    checked(size.value)
    value = ctypes.create_string_buffer(size.value)
    checked(get_security(handle, flags, value, size, ctypes.byref(size)))
    return value


def owner(desc):
    sid, defaulted = PTR(), wintypes.BOOL()
    checked(get_owner(desc, ctypes.byref(sid), ctypes.byref(defaulted)))
    return sid


def maintain(path, scope, template, apply, merge, check_names):
    target = path / 'AGENTS.md'
    with held_directory(path):
        check_names(path)
        try:
            original = target.lstat()
        except FileNotFoundError:
            original = None
        if original and (not stat.S_ISREG(original.st_mode) or original.st_nlink != 1 or
                         original.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('linked_or_nonregular_file')
        with ExitStack() as stack:
            if original:
                # Disallow external writers while merging and permit the native replacement operation.
                handle = open_handle(str(target), 0x80000000, 5, None, 3, 0x00200000, None)
                if handle == HANDLE(-1).value:
                    raise ctypes.WinError(ctypes.get_last_error())
                stream = stack.enter_context(os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), 'rb'))
                if not os.path.samestat(original, os.fstat(stream.fileno())):
                    raise ValueError('concurrent_change')
                original_descriptor = descriptor(handle)
                existing = stream.read()
            else:
                existing = b''
            desired = merge(existing, template, scope)
            status = 'unchanged' if original and desired == existing else ('updated' if original else 'created')
            result = dict(directory=str(path), scope=scope, status=status, applied=apply)
            if not apply or status == 'unchanged':
                return result
            fd, temporary = tempfile.mkstemp(prefix='.sounex-agents-', suffix='.tmp', dir=str(path))
            try:
                with os.fdopen(fd, 'wb') as output:
                    if original:
                        staged_descriptor = descriptor(msvcrt.get_osfhandle(output.fileno()))
                        if not same_sid(owner(original_descriptor), owner(staged_descriptor)):
                            raise ValueError('different_file_owner')
                        # Keep member text out of a more permissive inherited staging DACL.
                        checked(set_security(temporary, 0x80000004, original_descriptor))
                    output.write(desired)
                    output.flush()
                    os.fsync(output.fileno())
                check_names(path)
                if original:
                    current = target.lstat()
                    if (not os.path.samestat(original, current) or current.st_nlink != 1 or
                        current.st_mtime_ns != original.st_mtime_ns or current.st_size != original.st_size):
                        raise ValueError('concurrent_change')
                    # Zero flags makes a failed DACL/metadata merge an error. Also keeps alternate streams.
                    checked(replace(str(target), temporary, None, 0, None, None))
                else:
                    os.rename(temporary, target)  # Windows refuses to replace an existing name.
                return result
            finally:
                if os.path.lexists(temporary):
                    os.unlink(temporary)
