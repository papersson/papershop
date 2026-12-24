// The question and fallback are ordinary HTML. Only reveal live controls after initialization.
(() => {
  const $ = (selector) => document.querySelector(selector);
  const items = [...document.querySelectorAll("#answers > li")].map((li) => ({
    label: li.querySelector("b").textContent.trim(),
    reply: li.querySelector("span").textContent.replace(/\n\s*/g, " ").trim(),
  }));
  const evidence = $("#evidence");
  const view = window.decisionView ?? {};
  const drafts = new Map();
  const panel = document.createElement("div");
  panel.hidden = true;
  panel.innerHTML = `<footer>
<div class="choice" id="options" role="radiogroup" aria-labelledby="question"></div>
<div class="actions">
<button type="button" id="edit" aria-expanded="false" aria-controls="reply">Edit reply</button>
<button type="button" id="copy"><svg aria-hidden="true" viewBox="0 0 20 20"><path d="M6 13H4.6A1.6 1.6 0 0 1 3 11.4V4.6A1.6 1.6 0 0 1 4.6 3h6.8A1.6 1.6 0 0 1 13 4.6V6"/><rect x="7" y="7" width="10" height="10" rx="1.7"/></svg><span>Copy reply</span></button>
</div></footer>
<textarea id="reply" rows="3" aria-label="Reply to copy" hidden></textarea>
<div role="status" id="notice"></div>`;
  $("#answers").after(panel);
  const reply = $("#reply"),
    copy = $("#copy"),
    edit = $("#edit"),
    options = $("#options");
  let revision = 0,
    timer,
    active = 0,
    key,
    initial;

  function reset() {
    revision++;
    clearTimeout(timer);
    $("#copy span").textContent = "Copy reply";
    $("#notice").textContent = "";
    copy.disabled = !reply.value.trim();
  }

  function update() {
    initial = view.reply
      ? view.reply(active, items[active].reply)
      : items[active].reply;
    key = JSON.stringify([active, initial]);
    reply.value = drafts.get(key) ?? initial;
    reset();
    if (reply.hidden)
      edit.textContent = drafts.has(key) ? "Edited reply" : "Edit reply";
  }

  function choose(index) {
    active = index;
    options
      .querySelectorAll("input")
      .forEach((el, i) => (el.checked = i === active));
    view.paint?.(active);
    update();
  }

  items.forEach(({ label }, index) => {
    const holder = document.createElement("label");
    holder.className = "pick";
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "decision-answer";
    radio.addEventListener("change", () => choose(index));
    holder.append(radio, label);
    options.append(holder);
  });

  function expand(open) {
    reply.hidden = !open;
    edit.setAttribute("aria-expanded", String(open));
    edit.textContent = open
      ? "Done"
      : drafts.has(key)
        ? "Edited reply"
        : "Edit reply";
    if (open) reply.focus();
    else edit.focus();
  }
  edit.onclick = () => expand(reply.hidden);
  reply.oninput = () => {
    if (reply.value === initial) drafts.delete(key);
    else drafts.set(key, reply.value);
    reset();
  };
  reply.onkeydown = (e) => {
    if (e.key === "Escape") expand(false);
  };
  copy.onclick = async () => {
    const version = ++revision;
    clearTimeout(timer);
    try {
      await navigator.clipboard.writeText(reply.value);
    } catch {
      if (version !== revision) return;
      expand(true);
      reply.select();
      $("#notice").textContent =
        "Reply selected. Use your device’s Copy command.";
      return;
    }
    if (version !== revision) return;
    $("#copy span").textContent = "Copied";
    $("#notice").textContent = "";
    timer = setTimeout(() => {
      $("#copy span").textContent = "Copy reply";
    }, 1500);
  };

  if (
    !getComputedStyle(document.documentElement)
      .getPropertyValue("--foreground")
      .trim()
  )
    document.documentElement.classList.add("standalone");
  view.bind?.({ choose, update });
  if (evidence) evidence.hidden = false;
  choose(0);
  panel.hidden = false;
  $("#answers").hidden = true;
})();
