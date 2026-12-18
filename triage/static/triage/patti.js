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
