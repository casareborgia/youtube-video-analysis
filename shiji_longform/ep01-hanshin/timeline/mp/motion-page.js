/* motion-page.js: the one rule every recipe page keeps, so the same page plays in a browser and records frame by frame.
   A recipe builds its GSAP timeline (paused) from window.DATA, then calls MotionPage.ready({...}).
   Live: the timeline plays (and loops). Capture (?capture=1): nothing plays by itself; the recorder moves the page to
   an exact time with CS.capture.seek(t) and takes a picture, so nothing is dropped. MIT, CONNECT AI LAB. */
(function () {
  'use strict';
  var q = new URLSearchParams(location.search);
  var capture = q.has('capture');
  var MP = (window.MotionPage = { capture: capture, problems: [], _seekers: [], _cfg: null });
  if (capture) document.documentElement.classList.add('mp-capture');

  // a deterministic random: the same seed gives the same "random" particles in every frame and every run
  MP.rand = function (seed) { var s = (seed >>> 0) || 1; return function () { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; };
  // draw something that is a pure function of time (canvas particles, a ticking clock): called on every seek and frame
  MP.onSeek = function (fn) { MP._seekers.push(fn); };
  // a problem is told once (a drawing step that fails on every frame does not fill the list)
  MP.problem = function (m) { if (MP.problems.length < 50 && MP.problems.indexOf(m) < 0) MP.problems.push(m); };
  // text: escape what comes from data before it goes into innerHTML
  MP.esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  // numbers in the user's own format: 128400 -> 128,400 ; keeps a prefix/suffix
  MP.fmt = function (n, d) { d = d || 0; return Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }); };
  // a counter that is a function of the timeline: tl.add(MP.count(el, 0, 128400, 1.6), 0.3)
  MP.count = function (el, from, to, dur, opts) {
    opts = opts || {}; var o = { v: from };
    return gsap.to(o, { v: to, duration: dur, ease: opts.ease || 'power3.out', onUpdate: function () { el.textContent = (opts.prefix || '') + MP.fmt(o.v, opts.decimals || 0) + (opts.suffix || ''); } });
  };

  // a fixed-size stage (a card, a banner, a sign) is scaled to fit the window when you look at it live
  // on a phone the 1080 px stage would widen the page before it is scaled: keep the page at the phone's width
  function pinViewport() {
    var m = document.querySelector('meta[name=viewport]');
    if (!m) { m = document.createElement('meta'); m.name = 'viewport'; m.content = 'width=device-width, initial-scale=1'; document.head.appendChild(m); }
    if (!/minimum-scale/.test(m.content)) m.content += ', minimum-scale=1';
  }
  function fit() {
    var st = document.querySelector('.mp-stage'); if (!st || capture) return;
    var vw = Math.min(innerWidth, document.documentElement.clientWidth || innerWidth), vh = innerHeight;
    var w = st.offsetWidth, h = st.offsetHeight, s = Math.min(vw / w, vh / h, 1) * 0.96;
    st.style.transform = 'translate(-50%, -50%) scale(' + s + ')';
  }

  function ease(x) { return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; }

  MP.ready = function (cfg) {
    // cfg: {timeline, loop=true, hold=1.2, scroll: {from, to, seconds} | null, stills: [{t, name}], size: [w, h], play: fn (a game)}
    var tl = cfg.timeline || gsap.timeline({ paused: true });
    tl.pause();
    var hold = cfg.hold == null ? 1.2 : cfg.hold;
    var introEnd = tl.duration();
    var scroll = cfg.scroll || null;
    var duration = scroll ? (scroll.to || introEnd + (scroll.seconds || 10)) + hold : introEnd + hold;
    MP._cfg = cfg; MP.timeline = tl; MP.duration = duration;

    function maxScroll() { return Math.max(0, document.documentElement.scrollHeight - innerHeight); }
    function seek(t) {
      t = Math.max(0, Math.min(duration, t));
      if (scroll) {
        var from = scroll.from == null ? introEnd : scroll.from, to = scroll.to || (from + (scroll.seconds || 10));
        tl.seek(Math.min(t, introEnd), false);
        var p = t <= from ? 0 : t >= to ? 1 : ease((t - from) / (to - from));
        window.scrollTo(0, Math.round(p * maxScroll()));
        if (window.ScrollTrigger) { ScrollTrigger.update(); }
      } else {
        tl.seek(Math.min(t, introEnd), false);
      }
      for (var i = 0; i < MP._seekers.length; i++) { try { MP._seekers[i](t); } catch (e) { MP.problem('a drawing step failed: ' + e.message); } }
    }
    MP.seek = seek;

    // the recorder's handle (the same contract the deck recorder uses)
    window.CS = window.CS || {};
    window.CS.problems = MP.problems;
    window.CS.capture = {
      prepare: function () { return { duration: duration, schedule: (cfg.stills || []).map(function (s, i) { return { kind: 'still', id: s.name || 'still_' + (i + 1), t: s.t }; }) }; },
      seek: function (t) { seek(t); return new Promise(function (r) { requestAnimationFrame(function () { requestAnimationFrame(function () { r(true); }); }); }); },
      goto: function (i) { var s = (cfg.stills || [])[i]; return window.CS.capture.seek(s ? s.t : duration * 0.9); },
    };

    if (capture) {
      if (window.ScrollTrigger) ScrollTrigger.config({ autoRefreshEvents: 'none' });
      seek(0);
      document.fonts.ready.then(function () { window.__cs_ready = true; window.__mp_ready = true; });
      return;
    }
    if (document.querySelector('.mp-stage')) pinViewport();
    fit(); addEventListener('resize', fit);
    // a game: live, the person plays it (cfg.play starts the real game); ?demo=1 or ?capture=1 plays the recorded demo
    if (cfg.play && !q.has('demo')) {
      window.__mp_ready = true;
      try { cfg.play(); } catch (e) { MP.problem('the game did not start: ' + e.message); }
      return;
    }
    if (scroll) {
      // a page: the intro plays once, then the reader scrolls
      tl.play(0);
      var tick = function () { for (var i = 0; i < MP._seekers.length; i++) MP._seekers[i](performance.now() / 1000); requestAnimationFrame(tick); };
      if (MP._seekers.length) requestAnimationFrame(tick);
    } else {
      var start = performance.now();
      var loop = cfg.loop !== false;
      var run = function () {
        var t = (performance.now() - start) / 1000;
        if (loop) t = t % duration; else t = Math.min(t, duration);
        seek(t); requestAnimationFrame(run);
      };
      requestAnimationFrame(run);
    }
    window.__mp_ready = true;
  };

  window.addEventListener('error', function (e) { MP.problem('page error: ' + (e.message || e)); });
})();
