// Text made by this script, in Hindi when the page is in Hindi (the server translates everything else).
// why: the server's Hindi swap only sees the HTML it sends, not words JavaScript writes later.
const HINDI = document.documentElement.lang === "hi";
const HI = {
  "Loading…": "लोड हो रहा है…",
  "Pause": "रोकें",
  "Carry on": "फिर शुरू करें",
  "Myth": "मिथक",
  "Fact": "सच",
  "Next": "अगला",
  "See my score": "मेरा स्कोर देखें",
  "Photo ready: tap Check photo": "फ़ोटो तैयार है: फ़ोटो जांचें दबाएं",
  "Take or choose a photo": "फ़ोटो लें या चुनें",
  "You have everything on the list.": "आपके पास सूची की हर चीज़ है।",
  "Every one. You'd be a good person to have around in an emergency.": "सब सही! आपातकाल में आप जैसा कोई पास हो तो अच्छा है।",
  "Good going. The ones you missed are worth remembering.": "बढ़िया। जो छूट गए, उन्हें याद रखना अच्छा रहेगा।",
  "You'd make a good first-aider: you spot the signs that matter.": "आप अच्छे फ़र्स्ट-एडर बनेंगे: आप ज़रूरी लक्षण पहचान लेते हैं।",
  "Each wrong guess shows a sign worth knowing. Play again to get faster.": "हर गलत अंदाज़ा एक ज़रूरी लक्षण सिखाता है। और तेज़ होने के लिए फिर खेलें।",
  "Not this time. Here's what it was:": "इस बार नहीं। यह था:",
  "These catch out most people. Now you know the real first aid.": "इनमें ज़्यादातर लोग गलती करते हैं। अब आप सही प्राथमिक चिकित्सा जानते हैं।",
};
const t = (english) => (HINDI && HI[english]) || english;

// Phone menu: the nav links fold behind one "Menu" button on narrow screens.
// why: five links don't fit across a phone; without JavaScript the button stays hidden and the links simply wrap.
document.querySelectorAll(".menu-btn").forEach((button) => {
  const nav = document.getElementById(button.getAttribute("aria-controls"));
  button.hidden = false;
  button.addEventListener("click", () => {
    const open = button.getAttribute("aria-expanded") !== "true";
    button.setAttribute("aria-expanded", String(open));
    nav.classList.toggle("open", open);
  });
});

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
      show(t("Loading…"));
      audio.play().then(() => {
        show(t("Pause"));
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
    name.textContent = t(input.files.length ? "Photo ready: tap Check photo" : "Take or choose a photo");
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
    { q: "Does any part of the burn look white, grey, black, or dark and leathery?", a: "no", bars: { small: 80, blister: 65, big: 45, deep: 0 } },
    { q: "Is the burn bigger than the palm of their hand?", a: "no", bars: { small: 85, blister: 75, big: 0, deep: 0 } },
    { q: "Are there any blisters? (bubbles on the skin with water inside)", a: "yes", bars: { small: 12, blister: 100, big: 0, deep: 0 } },
  ];
  // why: uneven from the start, so the bars read as "how likely" (all at 100% looked like a broken chart)
  const start = { small: 70, blister: 55, big: 40, deep: 30 };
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
    pause.textContent = t("Pause");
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
      pause.textContent = t("Carry on");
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

// Myth or fact: 10 shuffled cards a round, pick Myth or Fact, then see the real answer and its source.
document.querySelectorAll("[data-myth-game]").forEach((game) => {
  const ROUND = 10;
  const cards = [...game.querySelectorAll("[data-myth]")];
  const bar = game.querySelector("[data-myth-bar]");
  const score = game.querySelector("[data-myth-score]");
  const end = game.querySelector("[data-myth-end]");
  const chips = [...game.querySelectorAll("[data-topic]")].filter((el) => el.tagName === "BUTTON");
  let round = [];
  let at = 0;
  let right = 0;
  let topic = "";

  const side = game.querySelector("[data-myth-side]");
  const dots = game.querySelector("[data-dots]");
  bar.hidden = false;
  side.hidden = false;
  game.classList.add("playing");

  const paintDots = () => {
    [...dots.children].forEach((dot, i) => dot.classList.toggle("now", i === at));
  };

  const shuffle = (list) => {
    const copy = [...list];
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  };

  const showScore = () => {
    score.textContent = HINDI
      ? `कार्ड ${Math.min(at + 1, round.length)} / ${round.length} · ${right} सही`
      : `Card ${Math.min(at + 1, round.length)} of ${round.length} · ${right} right`;
  };

  const reset = (card) => {
    card.classList.remove("right", "wrong");
    card.querySelector("[data-myth-answer]").open = false;
    card.querySelector("[data-myth-pick]").hidden = false;
    card.querySelector("[data-myth-next]").hidden = true;
    const verdict = card.querySelector("[data-verdict]");
    verdict.textContent = t(card.dataset.answer === "myth" ? "Myth" : "Fact");
  };

  const show = () => {
    cards.forEach((card) => { card.hidden = true; });
    if (at >= round.length) {
      paintDots();
      end.hidden = false;
      score.textContent = "";
      game.querySelector("[data-myth-final]").textContent = HINDI ? `${round.length} में से ${right} सही` : `You got ${right} of ${round.length} right`;
      game.querySelector("[data-myth-final-note]").textContent = t(
        right === round.length ? "Every one. You'd be a good person to have around in an emergency."
        : right >= round.length / 2 ? "Good going. The ones you missed are worth remembering."
        : "These catch out most people. Now you know the real first aid.");
      return;
    }
    end.hidden = true;
    paintDots();
    const card = round[at];
    reset(card);
    card.hidden = false;
    // why: the button that was pressed is now hidden; move focus to the new puzzle instead of losing it
    if (at > 0 || document.activeElement?.closest("[data-guess-game]")) card.querySelector("h2").focus();
    showScore();
  };

  const start = () => {
    const pool = cards.filter((card) => !topic || card.dataset.topic === topic);
    round = shuffle(pool).slice(0, ROUND);
    at = 0;
    right = 0;
    dots.replaceChildren(...round.map((_, i) => {
      const dot = document.createElement("li");
      dot.setAttribute("aria-label", `Card ${i + 1}`);
      return dot;
    }));
    show();
  };

  cards.forEach((card) => {
    card.querySelectorAll("[data-guess]").forEach((button) => {
      button.addEventListener("click", () => {
        const correct = button.dataset.guess === card.dataset.answer;
        if (correct) right += 1;
        card.classList.add(correct ? "right" : "wrong");
        dots.children[at].classList.add(correct ? "right" : "wrong");
        dots.children[at].setAttribute("aria-label", `Card ${at + 1}: ${correct ? "right" : "missed"}`);
        const verdict = card.querySelector("[data-verdict]");
        verdict.textContent = HINDI
          ? `${correct ? "सही" : "नहीं"}: यह ${t(card.dataset.answer === "myth" ? "Myth" : "Fact")} है`
          : `${correct ? "Right" : "Not quite"}: it's a ${card.dataset.answer}`;
        card.querySelector("[data-myth-pick]").hidden = true;
        card.querySelector("[data-myth-answer]").open = true;
        const next = card.querySelector("[data-myth-next]");
        next.textContent = t(at + 1 >= round.length ? "See my score" : "Next");
        next.hidden = false;
        next.focus();
        showScore();
      });
    });
    card.querySelector("[data-myth-next]").addEventListener("click", () => {
      at += 1;
      show();
    });
  });

  chips.forEach((chip) => {
    chip.addEventListener("click", () => {
      topic = chip.dataset.topic;
      chips.forEach((c) => c.setAttribute("aria-pressed", c === chip ? "true" : "false"));
      start();
    });
  });
  game.querySelector("[data-myth-again]").addEventListener("click", start);
  start();
});

// The home kit checklist: ticks are kept in this browser only (localStorage), never sent anywhere.
(() => {
  const boxes = [...document.querySelectorAll("[data-kit]")];
  if (!boxes.length) return;
  const KEY = "patti-kit";
  const count = document.querySelector("[data-kit-count]");
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { saved = {}; }
  const update = () => {
    const have = boxes.filter((box) => box.checked).length;
    if (count) {
      count.hidden = false;
      count.textContent = have === boxes.length ? t("You have everything on the list.")
        : HINDI ? `${boxes.length} में से ${have} चीज़ें आपके पास हैं।` : `You have ${have} of ${boxes.length} things.`;
    }
  };
  boxes.forEach((box) => {
    box.checked = Boolean(saved[box.dataset.kit]);
    box.addEventListener("change", () => {
      saved[box.dataset.kit] = box.checked;
      try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch { /* private mode: ticks just aren't remembered */ }
      update();
    });
  });
  update();
})();

// Guess the injury: show clues one by one; fewer clues used = more points (max + 1 - clues shown).
(() => {
  const game = document.querySelector("[data-guess-game]");
  if (!game) return;
  const cards = [...game.querySelectorAll("[data-puzzle]")];
  const ROUNDS = Number(game.dataset.rounds);
  const score = game.querySelector("[data-guess-score]");
  const end = game.querySelector("[data-guess-end]");
  let round = [];
  let at = 0;
  let points = 0;
  game.hidden = false;
  if (!cards.length) return;  // the template shows a "no puzzles" note instead

  const shown = (card) => card.querySelectorAll(".clues li:not([hidden])").length;
  // why: a follow-up clue can bring its parent along, so a puzzle may have one clue more than max; never score below 1
  const worth = (card) => Math.max(1, Number(game.dataset.max) + 1 - shown(card));

  const reset = (card) => {
    card.classList.remove("right", "wrong", "done");
    [...card.querySelectorAll(".clues li")].forEach((li, i) => { li.hidden = i > 0; });
    const more = card.querySelector("[data-more]");
    if (more) more.hidden = false;
    card.querySelectorAll("[data-pick]").forEach((b) => { b.disabled = false; b.classList.remove("picked", "is-answer"); });
    card.querySelector("[data-reveal]").hidden = true;
  };

  const show = () => {
    cards.forEach((card) => { card.hidden = true; });
    if (at >= round.length) {
      end.hidden = false;
      score.textContent = "";
      const best = round.length * Number(game.dataset.max);
      game.querySelector("[data-guess-final]").textContent = HINDI ? `${best} में से ${points} अंक` : `${points} of ${best} points`;
      game.querySelector("[data-guess-final]").focus();
      game.querySelector("[data-guess-note]").textContent = t(points >= best * 0.7
        ? "You'd make a good first-aider: you spot the signs that matter."
        : "Each wrong guess shows a sign worth knowing. Play again to get faster.");
      return;
    }
    end.hidden = true;
    const card = round[at];
    reset(card);
    card.hidden = false;
    // why: the button that was pressed is now hidden; move focus to the new puzzle instead of losing it
    if (at > 0 || document.activeElement?.closest("[data-guess-game]")) card.querySelector("h2").focus();
    score.textContent = HINDI ? `पहेली ${at + 1} / ${round.length} · ${points} अंक` : `Puzzle ${at + 1} of ${round.length} · ${points} points`;
  };

  const start = () => {
    round = [...cards].sort(() => Math.random() - 0.5).slice(0, ROUNDS);
    at = 0;
    points = 0;
    show();
  };

  cards.forEach((card) => {
    const more = card.querySelector("[data-more]");
    if (more) more.addEventListener("click", () => {
      const next = card.querySelector(".clues li[hidden]");
      if (next) next.hidden = false;
      if (!card.querySelector(".clues li[hidden]")) {
        more.hidden = true;
        card.querySelector("[data-pick]").focus();
      }
    });
    card.querySelectorAll("[data-pick]").forEach((button) => button.addEventListener("click", () => {
      if (card.classList.contains("done")) return;
      const correct = button.dataset.pick === card.dataset.answer;
      const gained = correct ? worth(card) : 0;
      points += gained;
      card.classList.add("done", correct ? "right" : "wrong");
      button.classList.add("picked");
      card.querySelector(`[data-pick="${card.dataset.answer}"]`).classList.add("is-answer");
      card.querySelectorAll("[data-pick]").forEach((b) => { b.disabled = true; });
      // why: after a guess, show every clue, so a wrong guesser sees what pointed to the answer
      card.querySelectorAll(".clues li").forEach((li) => { li.hidden = false; });
      if (more) more.hidden = true;
      card.querySelector("[data-verdict]").textContent = correct
        ? (HINDI ? `सही! +${gained} अंक` : `Right! +${gained} points`)
        : t("Not this time. Here's what it was:");
      card.querySelector("[data-reveal]").hidden = false;
      const next = card.querySelector("[data-next]");
      next.textContent = t(at + 1 >= round.length ? "See my score" : "Next");
      next.focus();
    }));
    card.querySelector("[data-next]").addEventListener("click", () => { at += 1; show(); });
  });
  game.querySelector("[data-guess-again]").addEventListener("click", start);
  start();
})();

// Where does it hurt: tapping a body part presses the button with the same place, so the form works the same either way.
document.querySelectorAll("[data-body-map]").forEach((map) => {
  const form = document.querySelector("[data-where-form]");
  const name = map.querySelector(".body-map-name");
  if (!form) return;
  map.hidden = false; // why: without this script the picture can't do anything, so it stays hidden
  const buttonFor = (part) => form.querySelector(`button[name="place"][value="${part.dataset.place}"]`);
  map.querySelectorAll(".part").forEach((part) => {
    const button = buttonFor(part);
    if (!button) return;
    part.classList.add("live"); // why: only parts that work look tappable
    // why: on a computer the name shows on hover, so a near-miss on a small part (eye vs head) is easy to spot
    part.addEventListener("pointerenter", () => { name.textContent = button.textContent; });
    part.addEventListener("pointerleave", () => { if (!part.classList.contains("on")) name.textContent = ""; });
    part.addEventListener("click", (event) => {
      event.stopPropagation();
      map.querySelectorAll(".part.on").forEach((other) => other.classList.remove("on"));
      part.classList.add("on");
      name.textContent = button.textContent;
      button.click();
    });
  });
});
