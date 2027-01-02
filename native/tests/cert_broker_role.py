"""Narrow native entry-point policy for the certified sibling on hosted x64."""
import re
from hashlib import sha256

def sha(data):
    return sha256(data).hexdigest()

LIN = 'host/linux.gya'
WINHOST = 'host/windows.gya'
# Each prefix includes the complete option dispatch, the sibling-only
# handoff and all its error paths through the start of ordinary parsing.
PROLOGUES = {
    LIN: ('label cli-more\n', 'fe8b71388f7771cad54078802eeb5fe0346d5e0b95c3ac02594ee568eb35ebc1'),
    WINHOST: ('label options\n', '7c0bd174fc56fbd998e740d4a54dfe439cc1f72b1c46493dac7822710f435c14'),
}
RUNNER = '2f586f591fbc1f9de7a1406d9a664635bef46496d238b1ac219ed6258b583f51'


def need(ok, name):
    if not ok:
        raise ValueError('Review the native broker ABI in '+name)


def broker_sites(name, data):
    if name not in PROLOGUES or 'cert:enter' not in data:
        return set()
    end, pin = PROLOGUES[name]
    head, found, tail = data.partition(end)
    need(found and sha(head.encode('utf-8')) == pin, name)
    # Forbid jumps into the approved region, shadow labels and substitutes
    # for the exact NUL-terminated basename. No target is derived from argv.
    suffix = re.findall(r'(?m)^.*\bcert:(?:enter|parent|found|append|no-gate|gate)\b.*$', tail)
    basename = (r'text cert:gate gyeol-cert\00' if name == LIN
                else r'wide cert:gate gyeol-cert.exe\00')
    need(suffix == [basename], name)
    lines = head.splitlines()
    def position(instruction):
        line = '  '+instruction
        need(lines.count(line) == 1, name)
        return lines.index(line)+1
    if name == LIN:
        need(re.findall(r'(?m)^(?:text|bytes|wide)\s+ic:self\b.*$', data)
             == [r'text ic:self /proc/self/exe\00'], name)
        # Linux x86-64 readlink and execve. The exact sequence checks the
        # readlink result, retains the actual directory, original argv and
        # envp, and refuses if the sibling cannot be executed.
        operations = set()
        for number in (89,59):
            i = position('imm rax '+str(number))
            need(lines[i] == '  syscall', name)
            operations.add((i+1,number))
        return operations
    # Pin the post-launch error paths and their exact failure templates.
    messages = re.findall(r'(?m)^.*\bcert:(?:abnormal|wait-error|wait-message|refuse|unavailable)\b.*$', tail)
    need(messages == [
        r'text cert:unavailable {"ok":false,"certified":false,"reason":"certifier_unavailable","mode":"policy"}\0a\00',
        r'text cert:wait-message {"ok":false,"certified":false,"reason":"certifier_wait_failed","mode":"policy"}\0a\00',
        r'text cert:abnormal-message {"ok":false,"certified":false,"reason":"certifier_abnormal_exit","mode":"policy","exitCode":%d}\0a\00',
    ], name)
    begin = 'frame win:run '
    need(data.count(begin) == 1, name)
    shared = data[data.index(begin):].split('end 1\n',1)[0]
    need(sha(shared.encode()) == RUNNER, name)
    # GetModuleFileNameW(NULL, ...), an untruncated path, a bounded append,
    # the unchanged UTF-16 command line and a distinct application argument.
    return {(position('invoke iat:GetModuleFileNameW'), 'module'),
            (position('call win:run'), 'sibling')}
