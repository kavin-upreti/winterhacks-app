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
