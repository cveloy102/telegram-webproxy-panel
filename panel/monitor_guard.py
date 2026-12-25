"""Add the private metric exception to older exit guards without flushing their rules."""
import subprocess

RULE = 'iifname "wg-cascade" ip saddr 10.78.254.1 ip daddr 10.78.254.2 udp dport 53918 accept'


def nft(*args, script=None):
    return subprocess.run(['nft', *args], input=script, text=True, capture_output=True, check=True).stdout


def install():
    tables = nft('list', 'tables').splitlines()
    changes = []
    for table, chain in [('relay_cascade_exit', 'input_guard'), ('relay_host_guard', 'input')]:
        if table == 'relay_host_guard' and 'table inet relay_host_guard' not in tables:
            continue
        current = nft('-nn', 'list', 'chain', 'inet', table, chain)
        if RULE not in current:
            changes.append(f'insert rule inet {table} {chain} {RULE}\n')
    if changes:
        nft('-f', '-', script=''.join(changes))


if __name__ == '__main__':
    install()
