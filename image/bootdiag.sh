#!/bin/bash
# Boot diagnostics snapshot. Writes to /data/diag (readable over SSH) and the
# writable FAT boot partition so it can be read from a Mac without a console.
# Runs late each boot via piccie-bootdiag.service and keeps the prior snapshot.
set +e

# User pi owns /data, so everything there is written as pi: root would follow a planted link.
runuser -u pi -- mkdir -p /data/diag 2>/dev/null
CURRENT=/data/diag/piccie-boot-diag.txt
PREVIOUS=/data/diag/piccie-boot-diag.previous.txt
COUNT_FILE=/data/diag/piccie-boot-count
if [ -f "${CURRENT}" ]; then
  mv -f "${CURRENT}" "${PREVIOUS}" 2>/dev/null
fi
COUNT="$(cat "${COUNT_FILE}" 2>/dev/null)"
case "${COUNT}" in *[!0-9]*|"") COUNT=0;; esac
COUNT=$((COUNT + 1))
runuser -u pi -- rm -f "${COUNT_FILE}" 2>/dev/null # older images wrote it as root
printf '%s\n' "${COUNT}" | runuser -u pi -- tee "${COUNT_FILE}" >/dev/null 2>&1
TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TMP="$(mktemp 2>/dev/null || echo /tmp/pbdiag.$$)"

{
  echo "=== piccie boot diag ${TS}; persistent boot ${COUNT} ==="
  echo "### uname"; uname -a
  echo "### default target"; systemctl get-default
  echo "### mounts (read-only root check)"
  echo "/      -> $(findmnt -no FSTYPE,OPTIONS / 2>&1)"
  echo "/boot/firmware -> $(findmnt -no FSTYPE,OPTIONS /boot/firmware 2>&1)"
  echo "/data  -> $(findmnt -no FSTYPE,OPTIONS /data 2>&1)"
  echo "### cmdline"; cat /proc/cmdline
  echo "### appliance markers"; ls -l /data/.provisioned /data/.datapart-done /data/.DEGRADED /run/piccie.root-readonly /run/piccie.root-writable 2>&1
  echo "### data growth"; systemctl status piccie-grow-data --no-pager -l 2>&1 | tail -20
  echo "### data growth log"; journalctl -u piccie-grow-data -b --no-pager 2>&1 | tail -40
  echo "### failed units"; systemctl --failed --no-pager
  echo "### reset evidence"
  vcgencmd get_throttled 2>&1
  for reason in /proc/device-tree/chosen/bootloader/reset_reason /sys/firmware/devicetree/base/chosen/bootloader/reset_reason; do
    [ -r "${reason}" ] && { printf '%s: ' "${reason}"; tr -d '\0' <"${reason}"; echo; }
  done
  echo
  echo "### lightdm enabled/active"; systemctl is-enabled lightdm 2>&1; systemctl is-active lightdm 2>&1
  echo "### lightdm log"; journalctl -u lightdm -b --no-pager 2>&1 | tail -40
  echo "### logind status"; systemctl status systemd-logind --no-pager -l 2>&1 | tail -30
  echo "### logind log"; journalctl -u systemd-logind -b --no-pager 2>&1 | tail -40
  echo "### sessions"; loginctl --no-pager 2>&1
  echo "### X/openbox/chromium procs"; pgrep -a Xorg 2>&1; pgrep -a openbox 2>&1; pgrep -a chromium 2>&1
  echo "### drm connectors"; for s in /sys/class/drm/card*-HDMI-A-*/status; do [ -e "$s" ] && echo "$s: $(cat "$s" 2>/dev/null)"; done 2>&1
  echo "### drm/edid/mode dmesg"; dmesg | grep -iE 'drm|vc4|edid|mode' | tail -25 2>&1
  echo
  echo "### network devices"; nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device 2>&1
  echo "### connections"; nmcli -t -f NAME,UUID,TYPE,DEVICE connection show 2>&1
  echo "### rfkill"; rfkill list 2>&1
  echo "### ip"; ip -brief addr 2>&1
  echo "### nm keyfile store"; ls -l /data/system-connections/ 2>&1
  echo
  echo "### setup marker"; [ -f /data/.provisioned ] && cat /data/.provisioned 2>&1
  echo "### engine status"; systemctl status piccie-engine --no-pager -l 2>&1 | tail -20
  echo "### engine log"; journalctl -u piccie-engine -b --no-pager 2>&1 | tail -40
  echo "### api"; curl -s -o /dev/null -w "api_http=%{http_code}\n" http://localhost:8080/api/status 2>&1
  echo
  echo "### slow boot"; systemd-analyze blame 2>&1 | head -25
  echo "### boot time"; systemd-analyze 2>&1
} > "${TMP}" 2>&1

# SSH-readable copy on /data (always).
runuser -u pi -- tee "${CURRENT}" <"${TMP}" >/dev/null 2>&1
# Mac-readable copy on the FAT partition, only when the engine is down (no SSH
# may be possible then). Writing the kernel's partition every boot risks it.
systemctl is-active --quiet piccie-engine ||
  cp -f "${TMP}" /boot/firmware/piccie-boot-diag.txt 2>/dev/null || true
rm -f "${TMP}" 2>/dev/null
sync
