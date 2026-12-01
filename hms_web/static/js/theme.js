/* Light / dark theme toggle.
   With no saved choice the page follows the computer's setting. Pressing the button (or the /dark and
   /light commands) saves an explicit "light" or "dark" in the browser (localStorage). The saved value is
   applied by a tiny script in the page head, before the page is drawn, so there is no flash of the wrong
   colours. window.HMSTheme.set('dark' | 'light') is the one function that changes the theme. */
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

  function set(theme) {
    if (theme !== 'light' && theme !== 'dark') return;
    root.setAttribute('data-theme', theme);
    save(theme);
    describeAll();
  }

  window.HMSTheme = { set: set, current: currentTheme };

  describeAll();
  document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
    button.addEventListener('click', function () {
      set(currentTheme() === 'dark' ? 'light' : 'dark');
    });
  });
})();
