const TAP_COUNT = 5;
const TAP_WINDOW_MS = 2000;

let taps = [];

export function initCornerTap(onTrigger) {
  const zone = document.getElementById("corner-tap-zone");
  zone.addEventListener("pointerdown", (e) => {
    const now = Date.now();
    taps = taps.filter((t) => now - t < TAP_WINDOW_MS);
    taps.push(now);
    if (taps.length >= TAP_COUNT) {
      taps = [];
      onTrigger();
    }
  });
}

export async function runProtectedCornerExit({
  isParty,
  requestUnlock,
  deactivateParty,
  exitParty,
}) {
  if (!isParty) return false;
  if (!(await requestUnlock())) return false;
  await deactivateParty();
  await exitParty();
  return true;
}
