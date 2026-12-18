// The "Listen to these steps" button: plays Polly's audio, tap again to pause.
// why: the browser's own audio player is small and fiddly, and showed nothing useful when Polly failed.
document.querySelectorAll("[data-listen]").forEach((button) => {
  const label = button.querySelector("[data-label]");
  const error = button.parentElement.querySelector("[data-listen-error]");
  const startText = label.textContent;
  let audio = null;

  button.hidden = false;

  const show = (text) => {
    label.textContent = text;
  };

  button.addEventListener("click", () => {
    if (!audio) {
      // why: only download the audio when someone asks for it (each clip costs a Polly call)
      audio = new Audio(button.dataset.listen);
      audio.addEventListener("ended", () => show(startText));
      audio.addEventListener("error", () => {
        show(startText);
        audio = null;
        if (error) error.hidden = false;
      });
    }
    if (audio.paused) {
      show("Loading…");
      audio.play().then(() => {
        show("Pause");
        if (error) error.hidden = true;
      }).catch(() => show(startText));
    } else {
      audio.pause();
      show(startText);
    }
  });
});

// The photo box: after a photo is picked, say so (the real file input is hidden).
document.querySelectorAll("[data-photo]").forEach((input) => {
  const name = input.closest("label").querySelector("[data-photo-name]");
  input.addEventListener("change", () => {
    name.textContent = input.files.length ? "Photo ready: tap Check photo" : "Take or choose a photo";
  });
});

// The home page demo: one example check that plays by itself, then starts again.
// why: a visitor sees the list narrowing and the advice appear before they tap anything.
document.querySelectorAll("[data-demo]").forEach((demo) => {
  const question = demo.querySelector("[data-demo-q]");
  const result = demo.querySelector("[data-demo-result]");
  const rows = Object.fromEntries([...demo.querySelectorAll("[data-demo-row]")].map((row) => [row.dataset.demoRow, row]));
  const buttons = Object.fromEntries([...demo.querySelectorAll("[data-demo-a]")].map((b) => [b.dataset.demoA, b]));
  // each step: the question shown, the answer "tapped", then the bar widths after that answer (0 = ruled out)
  const script = [
    { q: "Does any part of the burn look white, grey, black, or dark and leathery?", a: "no", bars: { small: 100, blister: 100, big: 70, deep: 0 } },
    { q: "Is the burn bigger than the palm of their hand?", a: "no", bars: { small: 100, blister: 100, big: 0, deep: 0 } },
    { q: "Are there any blisters? (bubbles on the skin with water inside)", a: "yes", bars: { small: 12, blister: 100, big: 0, deep: 0 } },
  ];
  const start = { small: 100, blister: 100, big: 100, deep: 100 };
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  let paused = false;
  demo.addEventListener("mouseenter", () => { paused = true; });
  demo.addEventListener("mouseleave", () => { paused = false; });
  const holdWhilePaused = async () => { while (paused) await wait(200); };

  const setBars = (bars) => {
    for (const [id, width] of Object.entries(bars)) {
      rows[id].querySelector("i").style.width = `${width}%`;
      rows[id].classList.toggle("gone", width === 0);
    }
  };

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    // why: no looping motion for people who asked for less; show where the example ends up
    question.textContent = script[script.length - 1].q;
    setBars(script[script.length - 1].bars);
    result.dataset.shown = "true";
    return;
  }

  const play = async () => {
    for (;;) {
      setBars(start);
      result.dataset.shown = "false";
      for (const step of script) {
        question.textContent = step.q;
        await wait(1900);
        await holdWhilePaused();
        buttons[step.a].classList.add("tapped");
        await wait(450);
        buttons[step.a].classList.remove("tapped");
        setBars(step.bars);
        await wait(900);
      }
      result.dataset.shown = "true";
      await wait(4200);
      await holdWhilePaused();
    }
  };
  play();
});

// First-aid timer: "keep it under cool water for 20 minutes" with a countdown.
// why: counted from the start time, not by ticking, so it stays right even when the phone slows the tab down.
document.querySelectorAll("[data-timer]").forEach((box) => {
  const total = Number(box.dataset.seconds);
  const startButton = box.querySelector("[data-timer-start]");
  const run = box.querySelector("[data-timer-run]");
  const time = box.querySelector("[data-timer-time]");
  const bar = box.querySelector("[data-timer-bar]");
  const pause = box.querySelector("[data-timer-pause]");
  const stop = box.querySelector("[data-timer-stop]");
  const done = box.querySelector("[data-timer-done]");
  box.hidden = false;

  let endsAt = 0;
  let leftWhenPaused = 0;
  let tick = null;
  let wakeLock = null;
  let sound = null;

  const show = (secondsLeft) => {
    const s = Math.max(0, Math.ceil(secondsLeft));
    time.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    bar.style.width = `${((total - s) / total) * 100}%`;
  };

  // why: keep the screen on while it runs, so the phone doesn't lock with wet hands under a tap
  const keepAwake = async (on) => {
    try {
      if (on && "wakeLock" in navigator) wakeLock = await navigator.wakeLock.request("screen");
      else if (!on && wakeLock) { await wakeLock.release(); wakeLock = null; }
    } catch { wakeLock = null; }
  };

  const beep = () => {
    if (!sound) return;
    [0, 0.5, 1].forEach((delay) => {
      const tone = sound.createOscillator();
      const volume = sound.createGain();
      tone.frequency.value = 880;
      volume.gain.setValueAtTime(0.2, sound.currentTime + delay);
      volume.gain.exponentialRampToValueAtTime(0.001, sound.currentTime + delay + 0.35);
      tone.connect(volume).connect(sound.destination);
      tone.start(sound.currentTime + delay);
      tone.stop(sound.currentTime + delay + 0.4);
    });
  };

  const finish = () => {
    clearInterval(tick);
    tick = null;
    show(0);
    keepAwake(false);
    run.hidden = true;
    startButton.hidden = false;
    done.textContent = box.dataset.done;
    done.hidden = false;
    beep();
    if (navigator.vibrate) navigator.vibrate([300, 150, 300, 150, 300]);
  };

  const go = (secondsLeft) => {
    endsAt = Date.now() + secondsLeft * 1000;
    show(secondsLeft);
    clearInterval(tick);
    tick = setInterval(() => {
      const left = (endsAt - Date.now()) / 1000;
      if (left <= 0) finish(); else show(left);
    }, 250);
    pause.textContent = "Pause";
    keepAwake(true);
  };

  startButton.addEventListener("click", () => {
    // why: browsers only allow sound that a tap started, so the beep's audio is set up here
    try { sound = sound || new AudioContext(); } catch { sound = null; }
    done.hidden = true;
    startButton.hidden = true;
    run.hidden = false;
    go(total);
  });

  pause.addEventListener("click", () => {
    if (tick) {
      leftWhenPaused = (endsAt - Date.now()) / 1000;
      clearInterval(tick);
      tick = null;
      pause.textContent = "Carry on";
      keepAwake(false);
    } else {
      go(leftWhenPaused);
    }
  });

  stop.addEventListener("click", () => {
    clearInterval(tick);
    tick = null;
    keepAwake(false);
    run.hidden = true;
    startButton.hidden = false;
  });

  // why: a wake lock is dropped when the tab is hidden; ask again when they come back
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && tick) keepAwake(true);
  });
});

// The summary page: show the check's time in the person's own time zone, and a print button.
document.querySelectorAll("[data-now]").forEach((slot) => {
  const now = new Date();
  slot.dateTime = now.toISOString();
  slot.textContent = now.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
});
document.querySelectorAll("[data-print]").forEach((button) => {
  button.hidden = false;
  button.addEventListener("click", () => window.print());
});
