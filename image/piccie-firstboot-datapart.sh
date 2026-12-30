#!/usr/bin/env bash
# First boot only: seed the directories the appliance needs after the early
# piccie-grow-data service has safely expanded and verified the unmounted
# partition/filesystem. /data is then mounted by systemd from fstab before this
# runs (ordered After=data-fallback.service + local-fs.target).
set -euo pipefail

# If /data failed to mount (card too small so p4 was truncated, or the USB/SD
# bridge dropped), data-fallback gave us a tmpfs. Do NOT seed onto RAM or write
# the done-marker there: that would mask the fault, and the marker would vanish
# at power-off anyway. Skip and retry next boot; the engine surfaces the degraded
# state on the admin screen so the operator sees it.
if [ -e /data/.DEGRADED ] || ! mountpoint -q /data; then
  echo "firstboot-datapart: /data is not a real mount (degraded/tmpfs); skipping seed, will retry next boot."
  exit 0
fi

# The /data partition's root dir is root-owned (mkfs default); the engine runs as
# pi and must create /data/events, piccie.db, etc. — so hand /data to pi.
chown pi:pi /data

install -d -m 700 -o root -g root /data/system-connections   # NM keyfiles stay root
# As pi, not root: root would follow a link that pi left here and give its target away.
# /data/app/current picks the running code: the image's own copy in /opt/piccie
# (piccie-restore-release links it) or a newer code-only release from deploy.sh.
runuser -u pi -- install -d -m 755 /data/diag /data/ssh /data/app /data/app/releases /data/app/incoming

# Raspberry Pi OS removes image-time SSH host keys so every installation gets a
# unique identity. Generate that identity on persistent /data because the
# appliance root is already read-only when ssh.service starts.
if [ ! -s /data/ssh/ssh_host_ed25519_key ] || [ ! -s /data/ssh/ssh_host_ed25519_key.pub ]; then
  rm -f /data/ssh/ssh_host_ed25519_key /data/ssh/ssh_host_ed25519_key.pub
  ssh-keygen -q -t ed25519 -N '' -f /data/ssh/ssh_host_ed25519_key
fi
chown root:root /data/ssh/ssh_host_ed25519_key /data/ssh/ssh_host_ed25519_key.pub
chmod 600 /data/ssh/ssh_host_ed25519_key
chmod 644 /data/ssh/ssh_host_ed25519_key.pub

touch /data/.datapart-done
sync
