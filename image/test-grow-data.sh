#!/usr/bin/env bash
# Deterministic tests for piccie-grow-data's two-boot state machine. The fake
# block stack models kernel sysfs separately from the on-disk partition table,
# which is the safety property that requires the controlled reboot.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP_ROOT="$(mktemp -d)"
trap 'rm -rf "${TMP_ROOT}"' EXIT

PICCIE_GROW_DATA_MOUNT="${TMP_ROOT}/data"
PICCIE_GROW_DATA_SYS_BLOCK="${TMP_ROOT}/sys"
source "${REPO_ROOT}/image/piccie-grow-data.sh"

PASS_COUNT=0

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

assert_contains() {
  grep -Fq -- "$2" "$1" || fail "expected '$2' in $1"
}

assert_not_contains() {
  if grep -Fq -- "$2" "$1"; then
    fail "did not expect '$2' in $1"
  fi
}

assert_equals() {
  [[ "$1" == "$2" ]] || fail "expected '$2', got '$1'"
}

setup_fixture() {
  FIXTURE="${TMP_ROOT}/fixture-$RANDOM-$RANDOM"
  mkdir -p \
    "${FIXTURE}/sys/fakediskp4" \
    "${FIXTURE}/data"
  SYS_BLOCK="${FIXTURE}/sys"
  DATA_MOUNT="${FIXTURE}/data"
  TABLE_SIZE_FILE="${FIXTURE}/table-size"
  FS_BLOCKS_FILE="${FIXTURE}/fs-blocks"
  ACTIONS_FILE="${FIXTURE}/actions"
  SFDISK_INPUT_FILE="${FIXTURE}/sfdisk-input"
  OUTPUT_FILE="${FIXTURE}/output"
  MOUNT_STATE_FILE="${FIXTURE}/mount-state"
  EXTRA_PARTITION_FILE="${FIXTURE}/extra-partition"
  WRITE_STUCK_FILE="${FIXTURE}/write-stuck"
  RESIZE_STUCK_FILE="${FIXTURE}/resize-stuck"
  LABEL_FILE="${FIXTURE}/label"
  DEVICE_UNAVAILABLE_FILE="${FIXTURE}/device-unavailable"
  KERNEL_CMDLINE="${FIXTURE}/cmdline"
  PREEN_STATUS=0
  REPAIR_STATUS=0
  DEVICE_WAIT_SECONDS=60

  printf '4\n' >"${SYS_BLOCK}/fakediskp4/partition"
  printf '128\n' >"${SYS_BLOCK}/fakediskp4/start"
  printf '128\n' >"${SYS_BLOCK}/fakediskp4/size"
  printf '128\n' >"${TABLE_SIZE_FILE}"
  printf '16\n' >"${FS_BLOCKS_FILE}"
  printf 'unmounted\n' >"${MOUNT_STATE_FILE}"
  printf 'data\n' >"${LABEL_FILE}"
  : >"${KERNEL_CMDLINE}"
  : >"${ACTIONS_FILE}"
}

canonicalize_device() {
  printf '%s\n' "$1"
}

is_block_device() {
  return 0
}

mountpoint() {
  [[ "$(<"${MOUNT_STATE_FILE}")" != "unmounted" ]]
}

findmnt() {
  local arg
  for arg in "$@"; do
    if [[ "${arg}" == "--fstab" ]]; then
      [[ ! -e "${DEVICE_UNAVAILABLE_FILE}" ]] || return 1
      printf '/dev/fakediskp4\n'
      return
    fi
  done

  for arg in "$@"; do
    if [[ "${arg}" == "FSTYPE" ]]; then
      [[ "$(<"${MOUNT_STATE_FILE}")" == "tmpfs" ]] && printf 'tmpfs\n' || printf 'ext4\n'
      return
    fi
    if [[ "${arg}" == "SOURCE" ]]; then
      [[ "$(<"${MOUNT_STATE_FILE}")" == "tmpfs" ]] && printf 'tmpfs\n' || printf '/dev/fakediskp4\n'
      return
    fi
  done
  return 1
}

lsblk() {
  local output="" arg
  while [[ "$#" -gt 0 ]]; do
    arg="$1"
    shift
    if [[ "${arg}" == "--output" ]]; then
      output="$1"
      shift
    fi
  done
  case "${output}" in
    KNAME) printf 'fakediskp4\n' ;;
    TYPE) printf 'part\n' ;;
    PKNAME) printf 'fakedisk\n' ;;
    *) return 1 ;;
  esac
}

blkid() {
  local field="" arg
  while [[ "$#" -gt 0 ]]; do
    arg="$1"
    shift
    if [[ "${arg}" == "-s" ]]; then
      field="$1"
      shift
    fi
  done
  case "${field}" in
    PTTYPE) printf 'dos\n' ;;
    TYPE) printf 'ext4\n' ;;
    LABEL) cat "${LABEL_FILE}" ;;
    *) return 1 ;;
  esac
}

blockdev() {
  [[ "$1" == "--getsize64" ]] || return 1
  printf '%s\n' "$((640 * 512))"
}

sfdisk() {
  local arg json=0 mutate=0
  for arg in "$@"; do
    [[ "${arg}" == "--json" ]] && json=1
    [[ "${arg}" == "-N" ]] && mutate=1
  done

  if [[ "${json}" -eq 1 ]]; then
    local extra=""
    if [[ -e "${EXTRA_PARTITION_FILE}" ]]; then
      extra=', {"node": "/dev/fakediskp5", "start": 620, "size": 20, "type": "83"}'
    fi
    printf '{"partitiontable":{"label":"dos","sectorsize":512,"partitions":['
    printf '{"node":"/dev/fakediskp1","start":1,"size":31,"type":"c"},'
    printf '{"node":"/dev/fakediskp2","start":32,"size":48,"type":"83"},'
    printf '{"node":"/dev/fakediskp3","start":80,"size":48,"type":"83"},'
    printf '{"node":"/dev/fakediskp4","start":128,"size":%s,"type":"83"}%s]}}\n' \
      "$(<"${TABLE_SIZE_FILE}")" "${extra}"
    return
  fi

  if [[ "${mutate}" -eq 1 ]]; then
    cat >"${SFDISK_INPUT_FILE}"
    printf 'sfdisk\n' >>"${ACTIONS_FILE}"
    if [[ ! -e "${WRITE_STUCK_FILE}" ]]; then
      printf '512\n' >"${TABLE_SIZE_FILE}"
    fi
    return
  fi
  return 1
}

sync() {
  :
}

tune2fs() {
  printf 'Block count:              %s\n' "$(<"${FS_BLOCKS_FILE}")"
  printf 'Block size:               4096\n'
}

e2fsck() {
  case "$*" in
    "-pf -E nodiscard /dev/fakediskp4")
      printf 'e2fsck\n' >>"${ACTIONS_FILE}"
      return "${PREEN_STATUS}"
      ;;
    "-fy -E nodiscard /dev/fakediskp4")
      printf 'repair\n' >>"${ACTIONS_FILE}"
      return "${REPAIR_STATUS}"
      ;;
    *) return 99 ;;
  esac
}

resize2fs() {
  printf 'resize2fs\n' >>"${ACTIONS_FILE}"
  if [[ ! -e "${RESIZE_STUCK_FILE}" ]]; then
    printf '64\n' >"${FS_BLOCKS_FILE}"
  fi
}

systemctl() {
  printf 'reboot\n' >>"${ACTIONS_FILE}"
}

test_partition_growth_requests_one_reboot() {
  setup_fixture
  main >"${OUTPUT_FILE}" 2>&1
  assert_equals "$(<"${TABLE_SIZE_FILE}")" "512"
  assert_equals "$(<"${FS_BLOCKS_FILE}")" "16"
  assert_equals "$(tr '\n' ' ' <"${ACTIONS_FILE}")" "sfdisk reboot "
  assert_equals "$(<"${SFDISK_INPUT_FILE}")" "start=128, size=+"
  assert_contains "${OUTPUT_FILE}" "partition table updated; rebooting once"
}

test_second_boot_grows_and_verifies_ext4() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  main >"${OUTPUT_FILE}" 2>&1
  assert_equals "$(<"${FS_BLOCKS_FILE}")" "64"
  assert_equals "$(tr '\n' ' ' <"${ACTIONS_FILE}")" "e2fsck resize2fs e2fsck "
  assert_contains "${OUTPUT_FILE}" "filesystem expansion verified"
}

test_full_device_is_idempotent() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  printf '64\n' >"${FS_BLOCKS_FILE}"
  main >"${OUTPUT_FILE}" 2>&1
  assert_equals "$(tr '\n' ' ' <"${ACTIONS_FILE}")" "e2fsck "
  assert_contains "${OUTPUT_FILE}" "already use the full device"
}

test_damage_preen_refuses_is_repaired() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  printf '64\n' >"${FS_BLOCKS_FILE}"
  PREEN_STATUS=4
  REPAIR_STATUS=1
  (main) >"${OUTPUT_FILE}" 2>&1 || fail "a repaired partition was still refused"
  assert_equals "$(tr '\n' ' ' <"${ACTIONS_FILE}")" "e2fsck repair "
}

test_unrepairable_partition_is_left_alone() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  PREEN_STATUS=4
  REPAIR_STATUS=4
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "an unrepairable partition was accepted"
  fi
  assert_equals "$(tr '\n' ' ' <"${ACTIONS_FILE}")" "e2fsck repair "
  # systemd then skips data.mount, so nothing else writes to it either.
  assert_contains "${REPO_ROOT}/image/pigen/fstab" "x-systemd.requires=piccie-grow-data.service"
}

# Runs data-fallback's real command with /data and the mount tools faked.
run_fallback() { # mounted|unmounted|readonly
  local command
  setup_fixture
  mkdir "${FIXTURE}/bin"
  printf '#!/bin/sh\n[ %s != unmounted ]\n' "$1" >"${FIXTURE}/bin/mountpoint"
  printf '#!/bin/sh\necho "$*" >>"%s"\n' "${ACTIONS_FILE}" >"${FIXTURE}/bin/mount"
  printf '#!/bin/sh\n[ %s != readonly ]\n' "$1" >"${FIXTURE}/bin/sync"
  chmod +x "${FIXTURE}/bin/"*
  command="$(sed -n "s|^ExecStart=/bin/sh -c '\(.*\)'\$|\1|p" "${REPO_ROOT}/image/data-fallback.service")"
  [[ -n "${command}" ]] || fail "data-fallback has no command to test"
  PATH="${FIXTURE}/bin:${PATH}" /bin/sh -c "${command//\/data/${DATA_MOUNT}}"
}

test_fallback_uses_ram_only_without_usable_data() {
  local state
  run_fallback mounted
  [[ ! -s "${ACTIONS_FILE}" && -z "$(ls -A "${DATA_MOUNT}")" ]] || fail "fallback touched a healthy /data"
  for state in unmounted readonly; do
    run_fallback "${state}" || fail "the booth would not start with ${state} /data"
    assert_contains "${ACTIONS_FILE}" "-t tmpfs"
    [[ -e "${DATA_MOUNT}/.DEGRADED" && -L "${DATA_MOUNT}/app/current" ]] \
      || fail "${state} /data does not lead to the Storage fault screen"
  done
}

test_qemu_smoke_skips_emulated_fsck() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  printf '64\n' >"${FS_BLOCKS_FILE}"
  printf 'console=ttyAMA0 piccie.qemu=1 root=/dev/fakediskp2\n' >"${KERNEL_CMDLINE}"
  main >"${OUTPUT_FILE}" 2>&1
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "QEMU idempotency check unexpectedly ran filesystem tools"
  assert_contains "${OUTPUT_FILE}" "QEMU smoke mode: skipping e2fsck"
  assert_contains "${OUTPUT_FILE}" "already use the full device"
}

test_one_ext4_block_short_is_grown() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  printf '63\n' >"${FS_BLOCKS_FILE}"
  main >"${OUTPUT_FILE}" 2>&1
  assert_equals "$(<"${FS_BLOCKS_FILE}")" "64"
  assert_contains "${ACTIONS_FILE}" "resize2fs"
}

test_wrong_partition_number_fails_without_changes() {
  setup_fixture
  printf '2\n' >"${SYS_BLOCK}/fakediskp4/partition"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "wrong partition number unexpectedly succeeded"
  fi
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "wrong partition number changed state"
  assert_contains "${OUTPUT_FILE}" "expected the dedicated p4"
}

test_missing_data_device_times_out_without_changes() {
  setup_fixture
  touch "${DEVICE_UNAVAILABLE_FILE}"
  DEVICE_WAIT_SECONDS=0
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "missing data device was accepted"
  fi
  assert_contains "${OUTPUT_FILE}" "timed out waiting for ${DATA_MOUNT} block device"
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "missing device caused a mutating action"
}

test_nonfinal_partition_fails_without_changes() {
  setup_fixture
  touch "${EXTRA_PARTITION_FILE}"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "non-final p4 unexpectedly succeeded"
  fi
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "non-final p4 changed state"
  assert_contains "${OUTPUT_FILE}" "expected exactly boot, two system slots, and data"
}

test_unexpected_filesystem_label_fails_without_changes() {
  setup_fixture
  printf 'other\n' >"${LABEL_FILE}"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "unexpected label succeeded"
  fi
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "unexpected label changed state"
  assert_contains "${OUTPUT_FILE}" "expected data filesystem label"
}

test_tmpfs_mount_is_untouched() {
  setup_fixture
  printf 'tmpfs\n' >"${MOUNT_STATE_FILE}"
  main >"${OUTPUT_FILE}" 2>&1
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "tmpfs mode changed state"
  assert_contains "${OUTPUT_FILE}" "tmpfs fallback; refusing to resize"
}

test_real_mount_fails_without_changes() {
  setup_fixture
  printf 'ext4\n' >"${MOUNT_STATE_FILE}"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "mounted filesystem unexpectedly succeeded"
  fi
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "mounted filesystem changed state"
  assert_contains "${OUTPUT_FILE}" "already mounted; offline growth must run before data.mount"
}

test_stale_kernel_geometry_fails_without_changes() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "stale kernel geometry unexpectedly succeeded"
  fi
  [[ ! -s "${ACTIONS_FILE}" ]] || fail "stale kernel geometry changed state"
  assert_contains "${OUTPUT_FILE}" "kernel and on-disk geometry disagree"
}

test_partition_write_must_verify_before_reboot() {
  setup_fixture
  touch "${WRITE_STUCK_FILE}"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "unverified partition write unexpectedly succeeded"
  fi
  assert_equals "$(tr '\n' ' ' <"${ACTIONS_FILE}")" "sfdisk "
  assert_contains "${OUTPUT_FILE}" "partition-table verification failed"
  assert_not_contains "${ACTIONS_FILE}" "reboot"
}

test_filesystem_resize_must_verify() {
  setup_fixture
  printf '512\n' >"${TABLE_SIZE_FILE}"
  printf '512\n' >"${SYS_BLOCK}/fakediskp4/size"
  touch "${RESIZE_STUCK_FILE}"
  if (main) >"${OUTPUT_FILE}" 2>&1; then
    fail "unverified filesystem resize unexpectedly succeeded"
  fi
  assert_contains "${OUTPUT_FILE}" "ext4 verification failed"
  assert_not_contains "${ACTIONS_FILE}" "reboot"
}

test_systemd_ordering_keeps_growth_offline() {
  local grow_unit="${REPO_ROOT}/image/piccie-grow-data.service"
  local fallback_unit="${REPO_ROOT}/image/data-fallback.service"
  local seed_unit="${REPO_ROOT}/image/piccie-firstboot-datapart.service"
  local engine_unit="${REPO_ROOT}/image/piccie-engine.service"
  local qemu_runner="${REPO_ROOT}/image/run-qemu.sh"
  local fstab="${REPO_ROOT}/image/pigen/fstab"

  assert_contains "${grow_unit}" "Before=local-fs-pre.target data.mount"
  assert_contains "${grow_unit}" "Wants=systemd-udevd.service systemd-udev-trigger.service"
  assert_contains "${grow_unit}" "After=systemd-udevd.service systemd-udev-trigger.service"
  assert_not_contains "${grow_unit}" "systemd-udev-settle.service"
  assert_contains "${grow_unit}" "WantedBy=sysinit.target"
  assert_contains "${fstab}" "x-systemd.before=NetworkManager.service  0  0"
  assert_contains "${fallback_unit}" "After=piccie-grow-data.service local-fs.target data.mount"
  assert_contains "${seed_unit}" "Requires=data-fallback.service"
  assert_contains "${engine_unit}" "Requires=data-fallback.service"
  assert_contains "${engine_unit}" "Wants=systemd-timesyncd.service"
  assert_contains "${qemu_runner}" 'root=${ROOT_DEV} ro rootwait'
  assert_not_contains "${qemu_runner}" 'root=${ROOT_DEV} rw rootwait'
  assert_contains "${qemu_runner}" 'cp -c "${IMG}" "${QEMU_IMG}"'
  assert_contains "${qemu_runner}" 'format=raw,if=sd'
  assert_contains "${qemu_runner}" 'systemd.log_target=kmsg'
  assert_contains "${qemu_runner}" 'systemd.journald.forward_to_console=1'
  # Raspberry Pi OS sets kernel.printk=3 at sysctl time; without these the serial
  # log goes quiet mid-boot and the smoke test can never see a successful boot.
  assert_contains "${qemu_runner}" 'ignore_loglevel'
  assert_contains "${qemu_runner}" 'systemd.journald.forward_to_kmsg=1'
  assert_contains "${qemu_runner}" 'systemd.journald.max_level_kmsg=info'
  assert_contains "${REPO_ROOT}/image/smoke-qemu.sh" 'reboot: Restarting system'
}

test_root_is_readonly_without_runtime_boot_mutation() {
  local setup="${REPO_ROOT}/image/setup-appliance.sh"
  local service="${REPO_ROOT}/image/piccie-lockdown.service"
  local script="${REPO_ROOT}/image/piccie-lockdown.sh"
  local cmdline="${REPO_ROOT}/image/pigen/cmdline.txt"
  local fstab="${REPO_ROOT}/image/pigen/fstab"
  local final_stage="${REPO_ROOT}/image/pi-gen/stage2-piccie/01-piccie/00-run.sh"

  assert_contains "${setup}" "piccie-lockdown data-fallback"
  assert_contains "${service}" "WantedBy=local-fs.target"
  assert_contains "${service}" "RequiresMountsFor=/boot/firmware"
  assert_contains "${script}" "piccie-no-readonly"
  assert_contains "${script}" "remount,rw"
  assert_contains "${script}" "remount,ro"
  assert_contains "${setup}" "systemctl mask systemd-remount-fs.service"
  assert_contains "${cmdline}" "rootfstype=ext4 ro "
  # A root line would tie the system to one slot.
  assert_not_contains "${fstab}" "ROOTDEV"
  assert_contains "${final_stage}" "piccie-src/image/pigen/cmdline.txt"
  assert_contains "${final_stage}" "piccie-src/image/pigen/fstab"
  assert_not_contains "${script}" "raspi-config nonint"
  assert_not_contains "${script}" "overlayroot="
  assert_not_contains "${script}" "systemctl reboot"
  assert_not_contains "${setup}" "piccie-lockdown.path"
}

test_safe_shutdown_uses_narrow_privileged_helper() {
  local setup="${REPO_ROOT}/image/setup-appliance.sh"
  local helper="${REPO_ROOT}/image/piccie-shutdown"
  local sudoers="${REPO_ROOT}/image/files/piccie-shutdown-sudoers"
  local poweroff_service="${REPO_ROOT}/image/piccie-poweroff.service"
  local poweroff_timer="${REPO_ROOT}/image/piccie-poweroff.timer"

  assert_contains "${setup}" "install -m 755 \"\${INSTALL_DIR}/image/piccie-shutdown\" /usr/local/sbin/piccie-shutdown"
  assert_contains "${setup}" "visudo -cf /etc/sudoers.d/piccie-shutdown"
  assert_contains "${helper}" "sync"
  assert_contains "${helper}" "start \"\${UNIT}.timer\""
  assert_contains "${helper}" "is-active --quiet \"\${UNIT}.timer\""
  assert_contains "${poweroff_service}" "/usr/bin/systemctl --no-block poweroff"
  assert_contains "${poweroff_timer}" "OnActiveSec=3s"
  assert_contains "${sudoers}" "NOPASSWD: /usr/local/sbin/piccie-shutdown"
  assert_not_contains "${sudoers}" "/usr/bin/systemctl"
}

test_recovery_and_release_contracts_are_baked_into_image() {
  local setup="${REPO_ROOT}/image/setup-appliance.sh"
  local smoke="${REPO_ROOT}/image/smoke-qemu.sh"
  local bootdiag="${REPO_ROOT}/image/bootdiag.sh"
  local updater_sudoers="${REPO_ROOT}/image/files/piccie-restart-engine-sudoers"

  assert_contains "${setup}" "piccie-clock-sync"
  assert_contains "${setup}" "piccie-restart-engine"
  assert_contains "${setup}" "piccie-poweroff.timer"
  assert_contains "${smoke}" "Application startup complete"
  assert_contains "${smoke}" "PICCIE_QEMU_NETWORK=0"
  assert_contains "${bootdiag}" "piccie-boot-diag.previous.txt"
  assert_contains "${bootdiag}" "piccie-boot-count"
  assert_contains "${updater_sudoers}" "NOPASSWD: /usr/local/sbin/piccie-restart-engine"
  assert_not_contains "${updater_sudoers}" "piccie-update"
}

run_test() {
  local name="$1"
  "$name"
  PASS_COUNT=$((PASS_COUNT + 1))
  echo "ok ${PASS_COUNT} - ${name#test_}"
}

run_test test_partition_growth_requests_one_reboot
run_test test_second_boot_grows_and_verifies_ext4
run_test test_full_device_is_idempotent
run_test test_damage_preen_refuses_is_repaired
run_test test_unrepairable_partition_is_left_alone
run_test test_fallback_uses_ram_only_without_usable_data
run_test test_qemu_smoke_skips_emulated_fsck
run_test test_one_ext4_block_short_is_grown
run_test test_missing_data_device_times_out_without_changes
run_test test_wrong_partition_number_fails_without_changes
run_test test_nonfinal_partition_fails_without_changes
run_test test_unexpected_filesystem_label_fails_without_changes
run_test test_tmpfs_mount_is_untouched
run_test test_real_mount_fails_without_changes
run_test test_stale_kernel_geometry_fails_without_changes
run_test test_partition_write_must_verify_before_reboot
run_test test_filesystem_resize_must_verify
run_test test_systemd_ordering_keeps_growth_offline
run_test test_root_is_readonly_without_runtime_boot_mutation
run_test test_safe_shutdown_uses_narrow_privileged_helper
run_test test_recovery_and_release_contracts_are_baked_into_image

echo "PASS: ${PASS_COUNT} piccie-grow-data tests"
