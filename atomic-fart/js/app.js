// Atomic Fart — nine noises synthesized with the Web Audio API.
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
      id: "uturn",
      name: "U-Turn",
      blurb: "down, around, and back",
      word: "nyooorp",
      play: playUTurn,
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

  function glide(param, t, points) {
    param.setValueAtTime(Math.max(points[0][1], 30), t + points[0][0]);
    for (let i = 1; i < points.length; i++) {
      const when = t + points[i][0];
      if (when <= t + points[i - 1][0] + 0.004) continue;
      param.exponentialRampToValueAtTime(Math.max(points[i][1], 30), when);
    }
  }

  function makeFlutter(ctx, t, stop, rate, depth, base) {
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(base, t);
    const lfo = ctx.createOscillator();
    lfo.type = "square";
    lfo.frequency.setValueAtTime(rate, t);
    const depthNode = ctx.createGain();
    depthNode.gain.setValueAtTime(depth, t);
    lfo.connect(depthNode).connect(gain.gain);
    lfo.start(t);
    lfo.stop(stop);
    return gain;
  }

  // Resonant noise plus a flap. That is the fart, as opposed to a beep.
  function braap(ctx, dest, t, seed, spec) {
    const dur = spec.dur;
    const stop = t + dur;
    const src = noise(ctx, dur + 0.08, seed || 1, spec.noise || "brown");
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.Q.value = spec.q == null ? 8 : spec.q;
    glide(filter.frequency, t, spec.curve);
    const makeup = ctx.createGain();
    makeup.gain.value = spec.makeup == null ? 3.6 : spec.makeup;
    const flutter = makeFlutter(
      ctx,
      t,
      stop + 0.06,
      spec.flutter || 16,
      spec.depth == null ? 0.32 : spec.depth,
      spec.base == null ? 0.46 : spec.base
    );
    const amp = ctx.createGain();
    const attack = spec.attack == null ? 0.012 : spec.attack;
    const release = spec.release == null ? 0.09 : spec.release;
    envPeak(amp.gain, t, spec.gain == null ? 0.72 : spec.gain, attack, Math.max(dur - attack - release, 0.01), release);
    src.connect(filter).connect(makeup).connect(flutter).connect(amp).connect(dest);
    src.start(t);
    src.stop(stop + 0.03);

    const toneGainAmount = spec.toneGain == null ? 0.1 : spec.toneGain;
    if (toneGainAmount > 0) {
      const osc = ctx.createOscillator();
      osc.type = spec.wave || "sawtooth";
      const ratio = spec.toneRatio == null ? 0.48 : spec.toneRatio;
      glide(osc.frequency, t, spec.curve.map((point) => [point[0], Math.max(35, point[1] * ratio)]));
      const toneGain = ctx.createGain();
      toneGain.gain.value = toneGainAmount;
      const lowpass = ctx.createBiquadFilter();
      lowpass.type = "lowpass";
      lowpass.frequency.value = spec.toneCut == null ? 650 : spec.toneCut;
      osc.connect(lowpass).connect(toneGain).connect(flutter);
      osc.start(t);
      osc.stop(stop);
    }
  }

  function playSqueak(ctx, dest, t, seed) {
    braap(ctx, dest, t, seed, {
      dur: 0.3,
      q: 4.5,
      flutter: 36,
      depth: 0.2,
      base: 0.5,
      gain: 0.55,
      noise: "white",
      makeup: 2.8,
      curve: [[0, 880], [0.12, 1960], [0.26, 1320]],
      toneGain: 0.05,
      toneRatio: 0.72,
      toneCut: 2400,
      wave: "triangle",
    });
  }

  function playRip(ctx, dest, t, seed) {
    const rips = [
      [0.0, 1500, 860],
      [0.13, 1240, 700],
      [0.26, 980, 560],
      [0.4, 800, 440],
    ];
    for (let i = 0; i < rips.length; i++) {
      braap(ctx, dest, t + rips[i][0], seed + i * 19, {
        dur: 0.12,
        q: 7,
        flutter: 30,
        depth: 0.16,
        base: 0.55,
        gain: 0.5,
        noise: "white",
        attack: 0.006,
        release: 0.035,
        curve: [[0, rips[i][1]], [0.09, rips[i][2]]],
        toneGain: 0.07,
      });
    }
  }

  function playWet(ctx, dest, t, seed) {
    braap(ctx, dest, t, seed, {
      dur: 0.74,
      q: 4.2,
      flutter: 7.5,
      depth: 0.3,
      base: 0.4,
      gain: 0.5,
      noise: "brown",
      curve: [[0, 340], [0.32, 210], [0.62, 300]],
      toneGain: 0.14,
      toneRatio: 0.62,
    });
    const bubbles = [[0.04, 230], [0.16, 300], [0.3, 180], [0.46, 270], [0.6, 210]];
    for (let i = 0; i < bubbles.length; i++) {
      const when = t + bubbles[i][0];
      const freq = bubbles[i][1];
      const osc = ctx.createOscillator();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, when);
      osc.frequency.exponentialRampToValueAtTime(freq * 1.5, when + 0.04);
      const gain = ctx.createGain();
      envPeak(gain.gain, when, 0.2, 0.005, 0, 0.045);
      osc.connect(gain).connect(dest);
      osc.start(when);
      osc.stop(when + 0.07);
    }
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

  function playUTurn(ctx, dest, t, seed) {
    braap(ctx, dest, t, seed, {
      dur: 1.42,
      q: 9,
      flutter: 6,
      depth: 0.36,
      base: 0.4,
      gain: 0.82,
      makeup: 4.2,
      noise: "brown",
      attack: 0.03,
      release: 0.16,
      curve: [[0, 250], [0.62, 52], [1.22, 230]],
      toneGain: 0.16,
      toneRatio: 0.55,
    });
  }

  function playToot(ctx, dest, t, seed) {
    braap(ctx, dest, t, seed, {
      dur: 0.15,
      q: 12,
      flutter: 18,
      depth: 0.14,
      base: 0.58,
      gain: 0.48,
      attack: 0.006,
      release: 0.04,
      curve: [[0, 780], [0.1, 520]],
      toneGain: 0.08,
    });
  }

  function playBoom(ctx, dest, t, seed) {
    const body = ctx.createOscillator();
    body.type = "sine";
    body.frequency.setValueAtTime(150, t);
    body.frequency.exponentialRampToValueAtTime(30, t + 0.55);
    const bodyGain = ctx.createGain();
    envPeak(bodyGain.gain, t, 0.34, 0.006, 0.05, 0.28);
    body.connect(bodyGain).connect(dest);
    body.start(t);
    body.stop(t + 0.75);

    const sub = ctx.createOscillator();
    sub.type = "sine";
    sub.frequency.setValueAtTime(74, t);
    sub.frequency.exponentialRampToValueAtTime(24, t + 0.6);
    const subGain = ctx.createGain();
    envPeak(subGain.gain, t, 0.22, 0.008, 0.04, 0.24);
    sub.connect(subGain).connect(dest);
    sub.start(t);
    sub.stop(t + 0.72);

    braap(ctx, dest, t, seed, {
      dur: 0.42,
      q: 6,
      flutter: 14,
      depth: 0.26,
      base: 0.42,
      gain: 0.46,
      attack: 0.004,
      release: 0.1,
      curve: [[0, 220], [0.16, 70], [0.34, 46]],
      toneGain: 0.06,
      toneRatio: 0.4,
    });
  }

  function playMotor(ctx, dest, t, seed) {
    const src = noise(ctx, 1.08, seed, "brown");
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = 210;
    filter.Q.value = 6;
    const flap = ctx.createGain();
    const pulses = [];
    for (let i = 0; i < 16; i++) pulses.push([0.02 + i * 0.06, 0.012, 0.028]);
    const end = pulseGain(flap.gain, t, pulses, 0.85, 0.04);
    if (end < t + 1.02) {
      flap.gain.exponentialRampToValueAtTime(0.0001, t + 1.05);
    }
    const makeup = ctx.createGain();
    makeup.gain.value = 3.1;
    src.connect(filter).connect(flap).connect(makeup).connect(dest);
    src.start(t);
    src.stop(t + 1.08);

    const buzz = ctx.createOscillator();
    buzz.type = "sawtooth";
    buzz.frequency.value = 72;
    const buzzGain = ctx.createGain();
    buzzGain.gain.value = 0.07;
    buzz.connect(buzzGain).connect(flap);
    buzz.start(t);
    buzz.stop(t + 1.05);
  }

  function playRaspberry(ctx, dest, t, seed) {
    braap(ctx, dest, t, seed, {
      dur: 0.82,
      q: 5,
      flutter: 19,
      depth: 0.4,
      base: 0.28,
      gain: 0.74,
      makeup: 4.4,
      noise: "white",
      curve: [[0, 520], [0.68, 140]],
      toneGain: 0.09,
      toneRatio: 0.42,
    });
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
