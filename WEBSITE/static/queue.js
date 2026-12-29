function poll(update, delay = 2000) {
    async function tick() {
        try { await update(); }
        finally { setTimeout(tick, delay); }
    }
    tick();
}

document.querySelectorAll("[data-confirm]").forEach(form => {
    form.addEventListener("submit", event => {
        if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
});

function enableAudio(existing) {
    const Audio = window.AudioContext || window.webkitAudioContext;
    let context = existing;
    try {
        context ||= Audio ? new Audio() : null;
        if (context && context.state !== "running") context.resume().catch(() => {});
    } catch {
        // The device may still support vibration.
    }
    return context;
}

function setupTicket(ticket, audio = null, wantsAlert = false) {
    const status = document.querySelector("#ticket-status");
    const sound = document.querySelector("#sound");
    const note = document.querySelector("#ticket-note");
    const states = {waiting: "Menunggu", called: "Giliran anda", done: "Selesai"};
    let current;
    let notified = false;
    let expired = false;
    const tones = new Set();
    const canVibrate = typeof navigator.vibrate === "function";

    function stopAlert() {
        for (const tone of tones) tone.stop();
        tones.clear();
        if (canVibrate) navigator.vibrate(0);
    }

    function buzzer() {
        if (!wantsAlert || expired || notified || current !== "called") return;
        const canPlaySound = audio?.state === "running";
        if (!canPlaySound && !canVibrate) return;
        notified = true;
        const pulses = 8;
        const pulseMs = 460;
        const pauseMs = 260;
        const pattern = [];
        const firstBeat = canPlaySound ? audio.currentTime : 0;

        for (let beat = 0; beat < pulses; beat++) {
            if (beat > 0) pattern.push(pauseMs);
            pattern.push(pulseMs);
            if (!canPlaySound) continue;

            const start = firstBeat + beat * (pulseMs + pauseMs) / 1000;
            const end = start + pulseMs / 1000;
            const tone = audio.createOscillator();
            const volume = audio.createGain();
            tone.type = "triangle";
            tone.frequency.value = 880;
            volume.gain.setValueAtTime(0.24, start);
            volume.gain.exponentialRampToValueAtTime(0.001, end);
            tone.connect(volume).connect(audio.destination);
            tones.add(tone);
            tone.onended = () => {
                tones.delete(tone);
                tone.disconnect();
                volume.disconnect();
            };
            tone.start(start);
            tone.stop(end);
        }

        if (canVibrate) navigator.vibrate(pattern);
    }

    function updateAlert() {
        const active = !expired && wantsAlert && (audio?.state === "running" || canVibrate);
        sound.setAttribute("aria-pressed", String(active));
        sound.textContent = active ? "Matikan notifikasi giliran" : "Hidupkan notifikasi giliran";
        if (active) buzzer();
    }

    function watchAudio() {
        audio?.addEventListener("statechange", updateAlert);
    }

    sound.addEventListener("click", () => {
        const active = wantsAlert && (audio?.state === "running" || canVibrate);
        wantsAlert = !active;
        if (wantsAlert) {
            const previous = audio;
            audio = enableAudio(audio);
            if (audio !== previous) watchAudio();
        } else {
            stopAlert();
        }
        updateAlert();
    });

    watchAudio();
    updateAlert();

    poll(async () => {
        try {
            const response = await fetch(ticket.dataset.ticket);
            if (response.status === 404) {
                if (!expired) stopAlert();
                expired = true;
                current = undefined;
                wantsAlert = false;
                updateAlert();
                status.textContent = "Tiket tidak aktif";
                status.removeAttribute("data-status");
                document.querySelector("#chairs").textContent = "—";
                document.querySelector("#estimate").textContent = "—";
                sound.disabled = true;
                note.textContent = "Sila ambil tiket baharu.";
                return;
            }
            if (!response.ok) throw new Error();
            const data = await response.json();
            current = data.status;
            status.textContent = states[current];
            status.dataset.status = current;
            document.querySelector("#chairs").textContent = data.chairs ?? "—";
            document.querySelector("#estimate").textContent = data.minutes + " min";
            note.textContent = "Paparan dikemas kini secara automatik.";
            buzzer();
        } catch {
            note.textContent = "Sambungan terganggu. Sedang cuba semula.";
        }
    });
}

const initialTicket = document.querySelector("[data-ticket]");
if (initialTicket) setupTicket(initialTicket);

const registration = document.querySelector("[data-registration]");
if (registration) {
    const submit = registration.querySelector("button[type=submit]");
    const notice = document.querySelector("#registration-notice");
    let audio;
    let submitting = false;
    registration.addEventListener("submit", async event => {
        event.preventDefault();
        if (submitting) return;
        submitting = true;
        audio = enableAudio(audio);
        submit.disabled = true;
        notice.hidden = true;
        let ticketUrl;
        try {
            const response = await fetch(registration.action, {
                method: "POST",
                body: new URLSearchParams(new FormData(registration)),
            });
            const url = new URL(response.url);
            if (response.redirected && url.origin === location.origin && url.pathname.startsWith("/display/")) {
                ticketUrl = url.href;
            }
            const page = new DOMParser().parseFromString(await response.text(), "text/html");
            const ticket = page.querySelector("[data-ticket]");
            if (!response.ok || !ticketUrl || !ticket) {
                notice.textContent = page.querySelector(".notice")?.textContent || "Pendaftaran gagal. Semak maklumat dan cuba lagi.";
                notice.hidden = false;
                if (ticketUrl) location.assign(ticketUrl);
                return;
            }
            history.pushState(null, "", ticketUrl);
            document.title = page.title;
            const main = page.querySelector("main");
            registration.closest("main").replaceWith(main);
            setupTicket(ticket, audio, true);
            const heading = main.querySelector("h1");
            heading.tabIndex = -1;
            heading.focus();
            window.addEventListener("popstate", () => location.reload(), {once: true});
        } catch {
            if (ticketUrl) location.assign(ticketUrl);
            else {
                notice.textContent = "Sambungan terganggu. Semak sambungan sebelum cuba lagi.";
                notice.hidden = false;
            }
        } finally {
            submitting = false;
            submit.disabled = false;
        }
    });
}

const board = document.querySelector("[data-board]");
if (board) {
    const clock = document.querySelector("#clock");
    function showTime() { clock.textContent = new Date().toLocaleTimeString("ms-MY"); }
    showTime();
    setInterval(showTime, 1000);
    poll(async () => {
        try {
            const response = await fetch(board.dataset.board);
            if (!response.ok) return;
            const data = await response.json();
            for (const code of ["A", "B", "C"]) {
                const field = document.querySelector("#call-" + code);
                const number = data[code] ?? "–––";
                if (field.textContent !== number) field.textContent = number;
            }
        } catch { /* The next poll retries automatically. */ }
    });
}

const camera = document.querySelector("[data-camera]");
if (camera) {
    const feed = document.querySelector("#camera-feed");
    const placeholder = document.querySelector("#camera-placeholder");
    const message = document.querySelector("#camera-message");
    feed.addEventListener("error", () => {
        feed.removeAttribute("src");
        feed.hidden = true;
        placeholder.hidden = false;
    });
    poll(async () => {
        try {
            const response = await fetch(camera.dataset.camera);
            if (response.redirected) {
                window.location.assign(response.url);
                return;
            }
            if (!response.ok) throw new Error();
            const data = await response.json();
            message.textContent = data.message;
            document.querySelector("#camera-count").textContent = data.chairs ?? "—";
            const ready = data.running && data.chairs !== null;
            if (ready && !feed.hasAttribute("src")) feed.src = camera.dataset.feed;
            if (!ready) feed.removeAttribute("src");
            feed.hidden = !ready;
            placeholder.hidden = ready;
        } catch {
            message.textContent = "Sambungan terganggu. Sedang cuba semula.";
        }
    });
}

