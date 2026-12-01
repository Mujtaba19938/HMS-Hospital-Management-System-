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
     API, or the fallback below where it is missing. People who ask for reduced motion get the instant switch. */
  function set(theme, origin) {
    if (theme !== 'light' && theme !== 'dark') return;
    if (theme === currentTheme() || reducedMotion()) { apply(theme); return; }

    var point = origin;
    if (!point) {
      var button = document.querySelector('[data-theme-toggle]');
      var box = button ? button.getBoundingClientRect() : null;
      point = box && box.width ? { x: box.left + box.width / 2, y: box.top + box.height / 2 }
                               : { x: window.innerWidth / 2, y: window.innerHeight / 2 };
    }
    var radius = Math.hypot(Math.max(point.x, window.innerWidth - point.x), Math.max(point.y, window.innerHeight - point.y));

    if (!document.startViewTransition) { circleFallback(theme, point, radius); return; }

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

  /* For browsers without View Transitions (Firefox before 144, older Safari): a circle in the new
     theme's background colour grows from the same point, the theme switches underneath it once it
     covers the screen, and then it fades away. */
  function circleFallback(theme, point, radius) {
    var previous = root.getAttribute('data-theme');
    root.setAttribute('data-theme', theme);                       /* read the new colour; nothing is drawn in between */
    var colour = getComputedStyle(document.body).backgroundColor;
    if (previous) root.setAttribute('data-theme', previous); else root.removeAttribute('data-theme');

    var cover = document.createElement('div');
    cover.setAttribute('aria-hidden', 'true');
    cover.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none;background:' + colour + ';'
      + 'clip-path:circle(0px at ' + point.x + 'px ' + point.y + 'px);'
      + 'transition:clip-path 450ms cubic-bezier(0.4,0,0.2,1), opacity 220ms ease;';
    document.body.appendChild(cover);
    cover.getBoundingClientRect();                                 /* start from the empty circle */
    cover.style.clipPath = 'circle(' + radius + 'px at ' + point.x + 'px ' + point.y + 'px)';

    var done = false;
    function finish() {
      if (done) return; done = true;
      apply(theme);
      cover.style.opacity = '0';
      setTimeout(function () { cover.remove(); }, 260);
    }
    cover.addEventListener('transitionend', finish, { once: true });
    setTimeout(finish, 600);                                       /* in case transitionend never fires */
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
