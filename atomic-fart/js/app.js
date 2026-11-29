// Atomic Fart — eight noises synthesized with the Web Audio API.
// No samples, no network, no accounts.

(function () {
  "use strict";

  const VARIANTS = [
    {
      id: "squeak",
      name: "Squeaky Mouse",
      blurb: "high and personally offended",
      word: "eee!",
      play: playSqueak,
    },
    {
      id: "rip",
      name: "Canvas Rip",
      blurb: "a short tear",
      word: "rrrip",
      play: playRip,
    },
    {
      id: "wet",
      name: "Wet Squish",
      blurb: "bubbles, then a gurgle",
      word: "splort",
      play: playWet,
    },
    {
      id: "drone",
      name: "Long Drone",
      blurb: "it sits down and stays",
      word: "brrrrr",
      play: playDrone,
    },
    {
      id: "toot",
      name: "Tiny Toot",
      blurb: "blink and you missed it",
      word: "toot",
      play: playToot,
    },
    {
      id: "boom",
      name: "Atomic Boom",
      blurb: "a small mushroom cloud",
      word: "boom",
      play: playBoom,
    },
    {
      id: "motor",
      name: "Motorboat",
      blurb: "steady lip percussion",
      word: "pbpbpb",
      play: playMotor,
    },
    {
      id: "raspberry",
      name: "Raspberry",
      blurb: "the full tongue salute",
      word: "thbbb",
      play: playRaspberry,
    },
  ];

  const SWIPE_PX = 42;

  const stage = document.getElementById("stage");
  const fartBtn = document.getElementById("fart");
  const prevBtn = document.getElementById("prev");
  const nextBtn = document.getElementById("next");
  const nameEl = document.getElementById("variant-name");
  const blurbEl = document.getElementById("variant-blurb");
  const countEl = document.getElementById("variant-count");
  const dotsEl = document.getElementById("dots");
  const puffLayer = document.getElementById("puffs");
  const hintEl = document.getElementById("hint");

  let index = 0;
  let live = null;
  let noiseSeed = 1000;
  let squishToken = 0;
  let pressCount = 0;
  let gesture = null;

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function rand() {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function nextSeed() {
    noiseSeed = (noiseSeed + 0x9e3779b9) >>> 0;
    return noiseSeed || 1;
  }

  function noise(ctx, seconds, seed, kind) {
    const rand = mulberry32(seed || 1);
    const length = Math.max(1, Math.ceil(ctx.sampleRate * seconds));
    const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    if (kind === "brown") {
      let last = 0;
      for (let i = 0; i < length; i++) {
        const white = rand() * 2 - 1;
        last = (last + 0.02 * white) / 1.02;
        data[i] = last;
      }
    } else {
      for (let i = 0; i < length; i++) data[i] = rand() * 2 - 1;
    }
    let peak = 0.0001;
    for (let i = 0; i < length; i++) peak = Math.max(peak, Math.abs(data[i]));
    const scale = 0.98 / peak;
    for (let i = 0; i < length; i++) data[i] *= scale;
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    return src;
  }

  function envPeak(param, time, peak, attack, hold, release) {
    const level = Math.max(peak, 0.0002);
    const a = Math.max(attack, 0.004);
    const h = Math.max(hold, 0);
    const r = Math.max(release, 0.004);
    param.setValueAtTime(0.0001, time);
    param.exponentialRampToValueAtTime(level, time + a);
    // A ramp to the same value is what actually holds. A second exponential
    // would start decaying immediately and swallow the sustain.
    if (h >= 0.001) param.linearRampToValueAtTime(level, time + a + h);
    param.exponentialRampToValueAtTime(0.0001, time + a + h + r);
  }

  function pulseGain(param, start, pulses, high, low) {
    let cursor = start;
    param.setValueAtTime(0.0001, start);
    for (let i = 0; i < pulses.length; i++) {
      const offset = pulses[i][0];
      const attack = pulses[i][1];
      const decay = pulses[i][2];
      const up = start + offset + attack;
      const down = up + decay;
      if (up <= cursor + 0.001 || down <= up + 0.001) continue;
      param.exponentialRampToValueAtTime(high, up);
      param.exponentialRampToValueAtTime(Math.max(low, 0.0001), down);
      cursor = down;
    }
    return cursor;
  }

  function playSqueak(ctx, dest, t) {
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(1100, t);
    osc.frequency.exponentialRampToValueAtTime(3100, t + 0.08);
    osc.frequency.exponentialRampToValueAtTime(1700, t + 0.18);
    const gain = ctx.createGain();
    envPeak(gain.gain, t, 0.4, 0.008, 0.1, 0.08);
    osc.connect(gain).connect(dest);
    osc.start(t);
    osc.stop(t + 0.22);

    const over = ctx.createOscillator();
    over.type = "triangle";
    over.frequency.setValueAtTime(2200, t);
    over.frequency.exponentialRampToValueAtTime(3900, t + 0.1);
    const overGain = ctx.createGain();
    envPeak(overGain.gain, t, 0.07, 0.01, 0, 0.1);
    over.connect(overGain).connect(dest);
    over.start(t);
    over.stop(t + 0.16);
  }

  function playRip(ctx, dest, t, seed) {
    const src = noise(ctx, 0.42, seed, "white");
    const filter = ctx.createBiquadFilter();
    filter.type = "highpass";
    filter.frequency.value = 1400;
    filter.Q.value = 0.7;
    const gain = ctx.createGain();
    pulseGain(gain.gain, t, [
      [0.0, 0.01, 0.03],
      [0.06, 0.008, 0.025],
      [0.11, 0.008, 0.03],
      [0.17, 0.01, 0.04],
      [0.24, 0.008, 0.03],
      [0.31, 0.01, 0.05],
    ], 0.55, 0.02);
    src.connect(filter).connect(gain).connect(dest);
    src.start(t);
    src.stop(t + 0.42);
  }

  function playWet(ctx, dest, t) {
    const bubbles = [
      [0.0, 320],
      [0.09, 540],
      [0.16, 280],
      [0.24, 760],
      [0.34, 410],
      [0.43, 240],
      [0.53, 680],
      [0.62, 360],
    ];
    for (let i = 0; i < bubbles.length; i++) {
      const offset = bubbles[i][0];
      const freq = bubbles[i][1];
      const when = t + offset;
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, when);
      osc.frequency.exponentialRampToValueAtTime(freq * 1.65, when + 0.045);
      const gain = ctx.createGain();
      envPeak(gain.gain, when, 0.36, 0.006, 0, 0.05);
      osc.connect(gain).connect(dest);
      osc.start(when);
      osc.stop(when + 0.08);
    }
    const gurgle = ctx.createOscillator();
    gurgle.type = "sine";
    gurgle.frequency.setValueAtTime(210, t);
    gurgle.frequency.linearRampToValueAtTime(340, t + 0.22);
    gurgle.frequency.linearRampToValueAtTime(180, t + 0.48);
    const gurgleGain = ctx.createGain();
    envPeak(gurgleGain.gain, t, 0.16, 0.03, 0.22, 0.18);
    gurgle.connect(gurgleGain).connect(dest);
    gurgle.start(t);
    gurgle.stop(t + 0.5);
  }

  function playDrone(ctx, dest, t, seed) {
    const osc = ctx.createOscillator();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(46, t);
    osc.frequency.linearRampToValueAtTime(58, t + 1.15);
    osc.frequency.linearRampToValueAtTime(41, t + 2.1);
    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.Q.value = 4.5;
    filter.frequency.setValueAtTime(150, t);
    filter.frequency.linearRampToValueAtTime(360, t + 0.85);
    filter.frequency.linearRampToValueAtTime(140, t + 2.05);
    const gain = ctx.createGain();
    envPeak(gain.gain, t, 0.24, 0.08, 1.45, 0.5);
    osc.connect(filter).connect(gain).connect(dest);
    osc.start(t);
    osc.stop(t + 2.22);

    const bed = noise(ctx, 2.2, seed + 17, "brown");
    const bedGain = ctx.createGain();
    bedGain.gain.value = 0.045;
    bed.connect(bedGain).connect(gain);
    bed.start(t);
    bed.stop(t + 2.2);
  }

  function playToot(ctx, dest, t) {
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(494, t);
    const gain = ctx.createGain();
    envPeak(gain.gain, t, 0.42, 0.006, 0.04, 0.07);
    osc.connect(gain).connect(dest);
    osc.start(t);
    osc.stop(t + 0.15);
  }

  function playBoom(ctx, dest, t, seed) {
    const body = ctx.createOscillator();
    body.type = "sine";
    body.frequency.setValueAtTime(170, t);
    body.frequency.exponentialRampToValueAtTime(32, t + 0.62);
    const bodyGain = ctx.createGain();
    envPeak(bodyGain.gain, t, 0.46, 0.008, 0.12, 0.7);
    body.connect(bodyGain).connect(dest);
    body.start(t);
    body.stop(t + 1.1);

    const sub = ctx.createOscillator();
    sub.type = "sine";
    sub.frequency.setValueAtTime(82, t);
    sub.frequency.exponentialRampToValueAtTime(24, t + 0.7);
    const subGain = ctx.createGain();
    envPeak(subGain.gain, t, 0.28, 0.01, 0.2, 0.75);
    sub.connect(subGain).connect(dest);
    sub.start(t);
    sub.stop(t + 1.15);

    const crack = noise(ctx, 0.48, seed, "white");
    const lowpass = ctx.createBiquadFilter();
    lowpass.type = "lowpass";
    lowpass.frequency.setValueAtTime(2000, t);
    lowpass.frequency.exponentialRampToValueAtTime(120, t + 0.36);
    const crackGain = ctx.createGain();
    envPeak(crackGain.gain, t, 0.32, 0.004, 0, 0.22);
    crack.connect(lowpass).connect(crackGain).connect(dest);
    crack.start(t);
    crack.stop(t + 0.46);
  }

  function playMotor(ctx, dest, t, seed) {
    const src = noise(ctx, 1.08, seed, "brown");
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = 480;
    filter.Q.value = 1.5;
    const flap = ctx.createGain();
    const pulses = [];
    for (let i = 0; i < 16; i++) pulses.push([0.02 + i * 0.06, 0.012, 0.028]);
    const end = pulseGain(flap.gain, t, pulses, 0.85, 0.04);
    if (end < t + 1.02) {
      flap.gain.exponentialRampToValueAtTime(0.0001, t + 1.05);
    }
    const makeup = ctx.createGain();
    makeup.gain.value = 2.2;
    src.connect(filter).connect(flap).connect(makeup).connect(dest);
    src.start(t);
    src.stop(t + 1.08);

    const buzz = ctx.createOscillator();
    buzz.type = "square";
    buzz.frequency.value = 55;
    const buzzGain = ctx.createGain();
    buzzGain.gain.value = 0.04;
    buzz.connect(buzzGain).connect(flap);
    buzz.start(t);
    buzz.stop(t + 1.05);
  }

  function playRaspberry(ctx, dest, t, seed) {
    const src = noise(ctx, 0.74, seed, "white");
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.Q.value = 0.85;
    filter.frequency.setValueAtTime(680, t);
    for (let i = 0; i < 12; i++) {
      const when = t + 0.045 + i * 0.05;
      filter.frequency.linearRampToValueAtTime(i % 2 === 0 ? 1550 : 480, when);
    }
    const gain = ctx.createGain();
    envPeak(gain.gain, t, 0.55, 0.02, 0.4, 0.2);
    src.connect(filter).connect(gain).connect(dest);
    src.start(t);
    src.stop(t + 0.74);

    const buzz = ctx.createOscillator();
    buzz.type = "sawtooth";
    buzz.frequency.setValueAtTime(148, t);
    buzz.frequency.exponentialRampToValueAtTime(76, t + 0.66);
    const buzzGain = ctx.createGain();
    buzzGain.gain.value = 0.055;
    const lowpass = ctx.createBiquadFilter();
    lowpass.type = "lowpass";
    lowpass.frequency.value = 400;
    buzz.connect(lowpass).connect(buzzGain).connect(dest);
    buzz.start(t);
    buzz.stop(t + 0.7);
  }

  function ensureAudio() {
    if (live) {
      if (live.state === "suspended") live.resume();
      return live;
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    live = new AudioCtx();
    const master = live.createGain();
    master.gain.value = 0.85;
    const compressor = live.createDynamicsCompressor();
    compressor.threshold.value = -16;
    compressor.knee.value = 20;
    compressor.ratio.value = 4;
    compressor.attack.value = 0.004;
    compressor.release.value = 0.22;
    const analyser = live.createAnalyser();
    analyser.fftSize = 2048;
    master.connect(compressor);
    compressor.connect(analyser);
    analyser.connect(live.destination);
    live._master = master;
    live._analyser = analyser;
    if (live.state === "suspended") live.resume();
    return live;
  }

  function level() {
    if (!live || !live._analyser) return 0;
    const buf = new Float32Array(live._analyser.fftSize);
    live._analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    return Math.sqrt(sum / buf.length);
  }

  function bandEnergy(data, sampleRate, freq) {
    const omega = (2 * Math.PI * freq) / sampleRate;
    const coeff = 2 * Math.cos(omega);
    let s0 = 0;
    let s1 = 0;
    let s2 = 0;
    const n = data.length;
    for (let i = 0; i < n; i++) {
      s0 = data[i] + coeff * s1 - s2;
      s2 = s1;
      s1 = s0;
    }
    const power = s1 * s1 + s2 * s2 - coeff * s1 * s2;
    return Math.sqrt(Math.max(power, 0)) / n;
  }

  function profileOf(rendered, sampleRate) {
    const data = rendered.getChannelData(0);
    let sum = 0;
    let peak = 0;
    let first = -1;
    let last = 0;
    let crossings = 0;
    for (let i = 0; i < data.length; i++) {
      const sample = data[i];
      sum += sample * sample;
      const mag = Math.abs(sample);
      if (mag > peak) peak = mag;
      if (mag > 0.02) {
        if (first < 0) first = i;
        last = i;
      }
      if (i > 0) {
        const prev = data[i - 1];
        if ((prev <= 0 && sample > 0) || (prev >= 0 && sample < 0)) crossings += 1;
      }
    }
    const rms = Math.sqrt(sum / data.length);
    const dur = first < 0 ? 0 : (last - first) / sampleRate;
    const activeSeconds = Math.max(dur, 1 / sampleRate);
    const hop = Math.max(1, Math.floor(sampleRate / 200));
    let bursts = 0;
    let armed = true;
    for (let i = 0; i < data.length; i += hop) {
      const end = Math.min(data.length, i + hop);
      let acc = 0;
      for (let j = i; j < end; j++) acc += data[j] * data[j];
      const windowRms = Math.sqrt(acc / (end - i));
      if (armed && windowRms > 0.06) {
        bursts += 1;
        armed = false;
      } else if (windowRms < 0.025) {
        armed = true;
      }
    }
    const bands = [40, 80, 160, 320, 640, 1200, 2400, 4000];
    const mags = bands.map((freq) => bandEnergy(data, sampleRate, freq));
    const magSum = mags.reduce((acc, value) => acc + value, 0) || 1;
    const centroid = bands.reduce((acc, freq, i) => acc + freq * mags[i], 0) / magSum;
    return {
      rms: round(rms),
      peak: round(peak),
      dur: round(dur),
      zcr: Math.round(crossings / activeSeconds),
      centroid: Math.round(centroid),
      bursts: bursts,
    };
  }

  function round(value) {
    return Math.round(value * 1000) / 1000;
  }

  function renderProfile(variantIndex) {
    const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    const rate = 44100;
    const seconds = 2.5;
    const ctx = new Offline(1, Math.floor(rate * seconds), rate);
    const dest = ctx.createGain();
    dest.connect(ctx.destination);
    VARIANTS[variantIndex].play(ctx, dest, 0.01, 12345);
    return ctx.startRendering().then((buffer) => {
      const profile = profileOf(buffer, ctx.sampleRate);
      profile.id = VARIANTS[variantIndex].id;
      profile.name = VARIANTS[variantIndex].name;
      return profile;
    });
  }

  function currentVariant() {
    return VARIANTS[index];
  }

  function paint(pop) {
    const variant = currentVariant();
    document.body.dataset.variant = variant.id;
    nameEl.textContent = variant.name;
    blurbEl.textContent = variant.blurb;
    countEl.textContent = (index + 1) + " of " + VARIANTS.length;
    fartBtn.setAttribute("aria-label", "Play " + variant.name);
    const dots = dotsEl.children;
    for (let i = 0; i < dots.length; i++) {
      dots[i].classList.toggle("is-on", i === index);
    }
    if (pop) {
      nameEl.classList.remove("pop");
      void nameEl.offsetWidth;
      nameEl.classList.add("pop");
    }
  }

  function select(nextIndex) {
    const total = VARIANTS.length;
    index = ((nextIndex % total) + total) % total;
    paint(true);
  }

  function burst(variant) {
    for (const oldWord of puffLayer.querySelectorAll(".ono")) oldWord.remove();
    while (puffLayer.children.length > 24) puffLayer.firstChild.remove();
    const count = variant.id === "boom" ? 6 : 4;
    for (let i = 0; i < count; i++) {
      const puff = document.createElement("span");
      puff.className = "puff";
      const size = 24 + Math.random() * 32;
      puff.style.setProperty("--size", size.toFixed(0) + "px");
      puff.style.setProperty("--x", ((Math.random() - 0.5) * 150).toFixed(0) + "px");
      puff.style.setProperty("--rot", ((Math.random() - 0.5) * 36).toFixed(0) + "deg");
      puff.style.setProperty("--delay", (i * 32) + "ms");
      puffLayer.appendChild(puff);
      window.setTimeout(() => puff.remove(), 800);
    }
    const word = document.createElement("span");
    word.className = "ono";
    word.textContent = variant.word;
    puffLayer.appendChild(word);
    window.setTimeout(() => word.remove(), 800);
    if (variant.id === "boom") {
      const ring = document.createElement("span");
      ring.className = "ring";
      puffLayer.appendChild(ring);
      window.setTimeout(() => ring.remove(), 620);
    }
  }

  function squish() {
    const token = ++squishToken;
    fartBtn.classList.remove("is-down", "is-squish");
    void fartBtn.offsetWidth;
    fartBtn.classList.add("is-squish");
    window.setTimeout(() => {
      if (token === squishToken) fartBtn.classList.remove("is-squish");
    }, 380);
  }

  function trigger() {
    const variant = currentVariant();
    pressCount += 1;
    document.body.dataset.pressCount = String(pressCount);
    document.body.dataset.lastPlayed = variant.id;
    squish();
    burst(variant);
    if (hintEl.dataset.played !== "yes") {
      hintEl.dataset.played = "yes";
      hintEl.textContent = "Swipe or tap the arrows for another.";
    }
    if (navigator.vibrate) {
      navigator.vibrate(variant.id === "boom" ? 30 : 12);
    }
    try {
      const ctx = ensureAudio();
      variant.play(ctx, ctx._master, ctx.currentTime + 0.02, nextSeed());
      document.body.dataset.audioError = "";
    } catch (err) {
      document.body.dataset.audioError = err && err.message ? err.message : String(err);
    }
  }

  function buildDots() {
    dotsEl.replaceChildren();
    for (let i = 0; i < VARIANTS.length; i++) {
      const dot = document.createElement("span");
      dot.className = "dot";
      dotsEl.appendChild(dot);
    }
  }

  buildDots();
  paint(false);

  prevBtn.addEventListener("click", () => select(index - 1));
  nextBtn.addEventListener("click", () => select(index + 1));

  fartBtn.addEventListener("click", (event) => {
    if (event.detail === 0) trigger();
  });

  fartBtn.addEventListener("contextmenu", (event) => event.preventDefault());

  stage.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    const onFart = Boolean(event.target.closest("#fart"));
    const onNav = Boolean(event.target.closest(".nav"));
    gesture = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      onFart: onFart,
      onNav: onNav,
    };
    if (onFart) fartBtn.classList.add("is-down");
  });

  stage.addEventListener("pointerup", (event) => {
    if (!gesture || event.pointerId !== gesture.id) return;
    const dx = event.clientX - gesture.x;
    const dy = event.clientY - gesture.y;
    const started = gesture;
    gesture = null;
    fartBtn.classList.remove("is-down");
    const swipe = !started.onNav && Math.abs(dx) >= SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.15;
    if (swipe) {
      select(index + (dx < 0 ? 1 : -1));
      return;
    }
    if (started.onFart && Math.hypot(dx, dy) < SWIPE_PX) trigger();
  });

  stage.addEventListener("pointercancel", () => {
    gesture = null;
    fartBtn.classList.remove("is-down");
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "ArrowRight") {
      select(index + 1);
      event.preventDefault();
    } else if (event.key === "ArrowLeft") {
      select(index - 1);
      event.preventDefault();
    } else if ((event.key === " " || event.key === "Enter") && event.target === document.body) {
      trigger();
      event.preventDefault();
    }
  });

  window.atomicFart = {
    names: function () { return VARIANTS.map((variant) => variant.name); },
    current: function () {
      const variant = currentVariant();
      return {
        index: index,
        id: variant.id,
        name: variant.name,
        total: VARIANTS.length,
        lastPlayed: document.body.dataset.lastPlayed || "",
        pressCount: pressCount,
      };
    },
    audioState: function () { return live ? live.state : "unstarted"; },
    clock: function () { return live ? live.currentTime : 0; },
    level: level,
    renderProfile: renderProfile,
  };
})();
