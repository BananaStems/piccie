// The number in the corner of the live picture; the last three also light the screen's edges. One countdown runs at a time.
let timer = null;
let abort = null;

export function stopCountdown() {
  clearTimeout(timer);
  const number = document.getElementById("countdown");
  if (number) number.textContent = "";
  abort?.(new DOMException("Countdown aborted", "AbortError"));
  abort = null;
}

// Resolves with the photo onShutter takes at zero; rejects if it fails or the countdown is stopped first.
export function startCountdown(seconds, onShutter) {
  stopCountdown();
  return new Promise((resolve, reject) => {
    abort = reject;
    const step = (left) => {
      // A new element each second, so its CSS animation plays again.
      document.getElementById("countdown").innerHTML = left ? `<b>${left}</b>${left <= 3 ? `<i style="--glow: ${1 - left / 5}"></i>` : ""}` : "";
      if (left) {
        timer = setTimeout(() => step(left - 1), 1000);
        return;
      }
      abort = null;
      onShutter().then(resolve, reject);
    };
    step(seconds);
  });
}
