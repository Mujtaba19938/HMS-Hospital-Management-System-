/* Light / dark theme toggle.
   With no saved choice the page follows the computer's setting. Pressing the button (or the /dark and
   /light commands) saves an explicit "light" or "dark" in the browser (localStorage). The saved value is
   applied by a tiny script in the page head, before the page is drawn, so there is no flash of the wrong
   colours. window.HMSTheme.set('dark' | 'light') is the one function that changes the theme; the change is
   animated as a circle spreading out from the toggle button. */
(function () {
  var root = document.documentElement;
  var KEY = 'hms-theme';

  function systemIsDark() {
    return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  }

  function currentTheme() {
    return root.getAttribute('data-theme') || (systemIsDark() ? 'dark' : 'light');
  }

  function describe(button) {
    var next = currentTheme() === 'dark' ? 'light' : 'dark';
    var label = 'Switch to ' + next + ' theme';
    button.setAttribute('aria-label', label);
    button.setAttribute('title', label);
  }

  function describeAll() {
    document.querySelectorAll('[data-theme-toggle]').forEach(describe);
  }

  function save(theme) {
    try { localStorage.setItem(KEY, theme); } catch (e) { /* private mode: the choice just lasts for this page */ }
  }

  function apply(theme) {
    root.setAttribute('data-theme', theme);
    save(theme);
    describeAll();
  }

  function reducedMotion() {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  /* The switch is drawn as a circle that grows out of the toggle button (or out of `origin`, an {x, y}
     point) until it covers the screen, uncovering the new theme. It uses the browser's View Transitions
     API; browsers without it, and people who ask for reduced motion, get the instant switch. */
  function set(theme, origin) {
    if (theme !== 'light' && theme !== 'dark') return;
    if (theme === currentTheme() || !document.startViewTransition || reducedMotion()) { apply(theme); return; }

    var point = origin;
    if (!point) {
      var button = document.querySelector('[data-theme-toggle]');
      var box = button ? button.getBoundingClientRect() : null;
      point = box && box.width ? { x: box.left + box.width / 2, y: box.top + box.height / 2 }
                               : { x: window.innerWidth / 2, y: window.innerHeight / 2 };
    }
    var radius = Math.hypot(Math.max(point.x, window.innerWidth - point.x), Math.max(point.y, window.innerHeight - point.y));

    root.classList.add('theme-switching');
    var transition = document.startViewTransition(function () { apply(theme); });
    transition.ready.then(function () {
      root.animate(
        { clipPath: ['circle(0px at ' + point.x + 'px ' + point.y + 'px)', 'circle(' + radius + 'px at ' + point.x + 'px ' + point.y + 'px)'] },
        { duration: 550, easing: 'cubic-bezier(0.4, 0, 0.2, 1)', pseudoElement: '::view-transition-new(root)' }
      );
    }).catch(function () { /* the switch still happened; only the animation was skipped */ });
    transition.finished.finally(function () { root.classList.remove('theme-switching'); });
  }

  window.HMSTheme = { set: set, current: currentTheme };

  describeAll();
  document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
    button.addEventListener('click', function (event) {
      var box = button.getBoundingClientRect();
      /* A keyboard press reports (0, 0), so start from the button's centre rather than the pointer. */
      var origin = event.clientX || event.clientY ? { x: event.clientX, y: event.clientY }
                                                  : { x: box.left + box.width / 2, y: box.top + box.height / 2 };
      set(currentTheme() === 'dark' ? 'light' : 'dark', origin);
    });
  });
})();
