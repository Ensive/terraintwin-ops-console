#!/usr/bin/env bash
# Run as root in the provider's recovery console, independently of application releases.
set -euo pipefail
export LC_ALL=C
umask 077
dropin=/etc/ssh/sshd_config.d/00-terraintwin.conf

restore() {
  local backup=$1
  [[ $backup =~ ^/var/backups/terraintwin-access\.[[:alnum:]]+$ && -f $backup/status && -d $backup/ufw ]] ||
    { echo "Expected a TerrainTwin access backup under /var/backups." >&2; return 2; }
  if grep -qx 'Status: inactive' "$backup/status"; then ufw --force disable; fi
  cp -a "$backup/ufw/." /etc/ufw/
  if [[ -f $backup/sshd.conf ]]; then
    install -m 0644 "$backup/sshd.conf" "$dropin"
  else
    rm -f "$dropin"
  fi
  if grep -qx 'Status: active' "$backup/status"; then ufw --force enable; ufw reload; fi
  sshd -t
  systemctl reload ssh
  echo "Restored firewall and SSH settings from $backup"
}

if [[ ${1:-} == --restore && $# == 2 && $EUID == 0 ]]; then
  restore "$2"
  exit
fi
if [[ $# != 1 ]]; then echo "Usage: bash lock-host.sh OPERATOR_IPV4_CIDR" >&2; exit 2; fi
cidr=$(python3 - "$1" <<'PY'
import ipaddress
import sys
try:
    network = ipaddress.IPv4Network(sys.argv[1], strict=True)
    if "/" not in sys.argv[1] or network.prefixlen == 0:
        raise ValueError("specify a bounded operator network such as 203.0.113.8/32")
except ValueError as exc:
    sys.exit(f"Invalid operator prefix: {exc}")
print(network)
PY
)
if [[ $EUID != 0 ]]; then echo "Use a root session in the recovery console." >&2; exit 2; fi
exec 9>/run/lock/terraintwin-host-access
flock -n 9 || { echo "Another access change is in progress." >&2; exit 1; }
sshd -t
getent passwd terrain >/dev/null
test -s /home/terrain/.ssh/authorized_keys
grep -Eq '^IPV6=yes$' /etc/default/ufw || { echo "Enable UFW IPv6 support first." >&2; exit 1; }
backup=$(mktemp -d /var/backups/terraintwin-access.XXXXXXXX)
cp -a /etc/ufw "$backup/ufw"
ufw status | head -n 1 > "$backup/status"
grep -Eq '^Status: (active|inactive)$' "$backup/status"
if [[ -f $dropin ]]; then cp -a "$dropin" "$backup/sshd.conf"; fi
# Use a small, replaceable block before user rules. It restricts NEW SSH sessions
# even on a host with an earlier blanket OpenSSH allowance. Existing sessions stay up.
python3 - "$backup" "$cidr" <<'PY'
from pathlib import Path
import sys
backup, cidr = Path(sys.argv[1]), sys.argv[2]
start, end = "# BEGIN TerrainTwin SSH\n", "# END TerrainTwin SSH\n"
for filename, chain in [("before.rules","ufw-before-input"), ("before6.rules","ufw6-before-input")]:
    data = (backup / "ufw" / filename).read_text()
    if data.count(start) != data.count(end) or data.count(start) > 1:
        sys.exit(f"Ambiguous managed block in {filename}")
    if start in data:
        a, b = data.index(start), data.index(end)
        if b < a:
            sys.exit(f"Invalid managed block in {filename}")
        data = data[:a] + data[b + len(end):]
    filter_start = data.index("*filter\n")
    rule_start = data.index("\n-A ", filter_start) + 1
    if rule_start > data.index("COMMIT", filter_start) or f":{chain} " not in data[filter_start:rule_start]:
        sys.exit(f"Unrecognized UFW filter in {filename}")
    prefix = f"-A {chain} -p tcp --dport 22 -m conntrack --ctstate NEW"
    allow = f"{prefix} -s {cidr} -j ACCEPT\n" if filename == "before.rules" else ""
    managed = start + allow + f"{prefix} -j DROP\n" + end
    (backup / filename).write_text(data[:rule_start] + managed + data[rule_start:])
PY
iptables-restore --test < "$backup/before.rules"
ip6tables-restore --test < "$backup/before6.rules"
echo "Recovery command: bash $0 --restore $backup"
failed() {
  local result=$?
  trap - EXIT HUP INT TERM
  if (( result != 0 )); then restore "$backup"; fi
  exit "$result"
}
trap failed EXIT
trap 'exit 1' HUP INT TERM
for file in before.rules before6.rules; do install -m 0640 "$backup/$file" "/etc/ufw/$file"; done
install -d -m 0755 /etc/ssh/sshd_config.d
printf '%s\n' 'PermitRootLogin no' 'PasswordAuthentication no' 'KbdInteractiveAuthentication no' > "$dropin"
sshd -t
effective=$(sshd -T -C "user=root,addr=${cidr%/*},host=localhost")
for setting in 'permitrootlogin no' 'passwordauthentication no' 'kbdinteractiveauthentication no'; do
  grep -Fxq "$setting" <<< "$effective"
done
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
ufw reload
systemctl reload ssh
echo "Open a fresh SSH connection as terrain from $cidr and verify HTTPS."
echo "After both succeed, type CONFIRM here within 180 seconds to keep these settings."
read -r -t 180 confirmation && [[ $confirmation == CONFIRM ]] || exit 1
echo "Access confirmed. Previous settings are in $backup"
