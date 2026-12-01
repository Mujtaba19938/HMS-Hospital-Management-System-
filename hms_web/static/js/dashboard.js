/* Overview card interactions: the funnel tooltip, the rotating insights and the activity chart's Visits / Money switch.
   Everything on the page works without this file (the numbers are all written in the HTML); this only adds the
   hover highlight, the slide show and the switch.

   The Overview replaces cards in place when the period changes, so this file is written as init(root) and
   teardown(root): overview.js calls teardown before it removes cards and init after it adds new ones. */
(function () {
  var reduceMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  function initFunnels(root) {
    root.querySelectorAll('.funnel').forEach(function (funnel) {
      var columns = Array.prototype.slice.call(funnel.querySelectorAll('.funnel-col'));
      var tooltip = funnel.querySelector('.funnel-tooltip');
      var card = funnel.closest('[data-widget="funnel"]');
      if (!columns.length || !tooltip || !card) return;

      var home = columns.filter(function (col) { return col.getAttribute('data-key') === card.getAttribute('data-focus'); })[0] || columns[0];
      var current = home;

      function place(col) {
        var box = funnel.getBoundingClientRect();
        var bar = col.querySelector('.funnel-bar').getBoundingClientRect();
        var half = tooltip.offsetWidth / 2;
        var left = bar.left - box.left + bar.width / 2;
        tooltip.style.left = Math.max(half, Math.min(box.width - half, left)) + 'px';
        tooltip.style.top = Math.max(tooltip.offsetHeight + 4, bar.top - box.top - 8) + 'px';
      }

      function activate(col) {
        current = col;
        columns.forEach(function (other) { other.classList.toggle('is-active', other === col); });
        tooltip.textContent = col.getAttribute('data-tooltip');
        tooltip.hidden = false;
        place(col);
      }

      /* At rest the biggest-drop column stays highlighted (the line under the chart names it) and the
         tooltip is hidden; it only shows while a column is hovered or reached with the keyboard. */
      function rest() {
        current = home;
        columns.forEach(function (other) { other.classList.toggle('is-active', other === home); });
        tooltip.hidden = true;
      }

      // A mouse click also focuses the column, so only keyboard focus (:focus-visible) keeps the tooltip open.
      function keyboardFocusInside() {
        try { return !!funnel.querySelector(':focus-visible'); } catch (e) { return false; }
      }

      columns.forEach(function (col) {
        col.addEventListener('mouseenter', function () { activate(col); });
        col.addEventListener('focus', function () { activate(col); });
        col.addEventListener('click', function () { activate(col); });
      });
      funnel.addEventListener('mouseleave', function () { if (!keyboardFocusInside()) rest(); });
      funnel.addEventListener('focusout', function (event) { if (!funnel.contains(event.relatedTarget)) rest(); });
      funnel.addEventListener('keydown', function (event) { if (event.key === 'Escape') rest(); });
      funnel._replace = function () { if (!tooltip.hidden) place(current); };   // called when the window is resized

      rest();
    });
  }

  function initInsights(root) {
    root.querySelectorAll('.widget-insights').forEach(function (card) {
      var slides = Array.prototype.slice.call(card.querySelectorAll('.insight-slide'));
      var steps = Array.prototype.slice.call(card.querySelectorAll('.insight-step'));
      if (slides.length < 2) return;
      var index = 0;
      var timer = null;

      function show(next) {
        index = next;
        slides.forEach(function (slide, i) { slide.hidden = i !== next; slide.classList.toggle('is-current', i === next); });
        steps.forEach(function (step, i) {
          step.classList.toggle('is-current', i === next);
          if (i === next) step.setAttribute('aria-current', 'true'); else step.removeAttribute('aria-current');
        });
      }

      function stop() { if (timer) { clearInterval(timer); timer = null; } }
      function start() {
        stop();
        if (!reduceMotion) timer = setInterval(function () { show((index + 1) % slides.length); }, 8000);
      }

      steps.forEach(function (step) {
        step.addEventListener('click', function () { show(Number(step.getAttribute('data-index'))); start(); });
      });
      // Pause while someone is reading or using the card
      card.addEventListener('mouseenter', stop);
      card.addEventListener('focusin', stop);
      card.addEventListener('mouseleave', start);
      card.addEventListener('focusout', start);
      card._stopSlides = stop;
      start();
    });
  }

  function initTrend(root) {
    root.querySelectorAll('.widget-trend').forEach(function (card) {
      var buttons = Array.prototype.slice.call(card.querySelectorAll('[data-metric]'));
      var panels = Array.prototype.slice.call(card.querySelectorAll('[data-panel]'));
      buttons.forEach(function (button) {
        button.addEventListener('click', function () {
          var key = button.getAttribute('data-metric');
          buttons.forEach(function (other) {
            var on = other === button;
            other.classList.toggle('is-active', on);
            other.setAttribute('aria-pressed', on ? 'true' : 'false');
          });
          panels.forEach(function (panel) { panel.hidden = panel.getAttribute('data-panel') !== key; });
        });
      });
    });
  }

  function init(root) {
    root = root || document;
    initFunnels(root);
    initInsights(root);
    initTrend(root);
  }

  // Stop the timers of cards that are about to be thrown away
  function teardown(root) {
    (root || document).querySelectorAll('.widget-insights').forEach(function (card) { if (card._stopSlides) card._stopSlides(); });
  }

  window.addEventListener('resize', function () {
    document.querySelectorAll('.funnel').forEach(function (funnel) { if (funnel._replace) funnel._replace(); });
  });

  window.HMSDashboard = { init: init, teardown: teardown };
  init(document);
})();
