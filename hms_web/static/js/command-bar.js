/* The command bar at the bottom of the Overview.
   It matches what you type against a fixed list of commands (the list comes from the server as JSON).
   It is plain keyword matching, not AI. Press "/" anywhere to jump to it. */
(function () {
  var input = document.getElementById('command-input');
  var list = document.getElementById('command-list');
  var status = document.getElementById('command-status');
  var dataElement = document.getElementById('command-data');
  if (!input || !list || !dataElement) return;

  var commands = JSON.parse(dataElement.textContent);
  var reduceMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var matches = [];
  var active = -1;

  function normalise(text) { return text.toLowerCase().replace(/^\//, '').trim(); }

  // 100 = exactly that command, 80 = starts like it, 40 = every typed word appears somewhere, 0 = no match
  function score(command, query) {
    if (!query) return 1;
    var label = normalise(command.label);
    if (label === query) return 100;
    if (label.indexOf(query) === 0) return 80;
    var haystack = (command.description + ' ' + command.keywords + ' ' + label).toLowerCase();
    return query.split(/\s+/).every(function (word) { return haystack.indexOf(word) > -1; }) ? 40 : 0;
  }

  function announce(message) { status.textContent = ''; status.textContent = message; }

  function render() {
    list.innerHTML = '';
    matches.forEach(function (command, i) {
      var item = document.createElement('li');
      item.id = 'command-option-' + i;
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', i === active ? 'true' : 'false');
      var name = document.createElement('span');
      name.className = 'cmd';
      name.textContent = command.label;
      var text = document.createElement('span');
      text.className = 'muted';
      text.textContent = command.description;
      item.appendChild(name);
      item.appendChild(text);
      item.addEventListener('mousedown', function (event) { event.preventDefault(); run(command); });
      list.appendChild(item);
    });
    list.hidden = matches.length === 0;
    input.setAttribute('aria-expanded', matches.length ? 'true' : 'false');
    if (active >= 0) input.setAttribute('aria-activedescendant', 'command-option-' + active);
    else input.removeAttribute('aria-activedescendant');
  }

  function search() {
    var query = normalise(input.value);
    if (!query && input.value.indexOf('/') !== 0) {
      matches = [];
    } else {
      matches = commands
        .map(function (command) { return { command: command, score: score(command, query) }; })
        .filter(function (entry) { return entry.score > 0; })
        .sort(function (a, b) { return b.score - a.score; })
        .map(function (entry) { return entry.command; });
    }
    active = matches.length ? 0 : -1;
    render();
  }

  function highlight(element) {
    element.classList.add('is-highlighted');
    setTimeout(function () { element.classList.remove('is-highlighted'); }, 1800);
  }

  function run(command) {
    if (command.action === 'focus') {
      var target = document.getElementById(command.target);
      if (!target) { announce('That card is not on this page.'); return; }
      target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'center' });
      target.focus({ preventScroll: true });
      highlight(target);
      announce('Showing ' + command.description + '.');
    } else if (command.action === 'query') {
      announce('Showing ' + command.description + '.');
      if (window.HMSOverview) {
        window.HMSOverview.query(command.params);
      } else {
        var search = new URLSearchParams(window.location.search);
        Object.keys(command.params).forEach(function (name) {
          if (command.params[name]) search.set(name, command.params[name]); else search.delete(name);
        });
        window.location.search = search.toString();
      }
    } else if (command.action === 'customize' && window.HMSOverview) {
      window.HMSOverview.customize();
      announce('Customize is on. Use the arrows on a card to move it.');
    } else if (command.action === 'theme' && window.HMSTheme) {
      window.HMSTheme.set(command.value);
      announce(command.description + ' on.');
    }
    input.value = '';
    matches = [];
    active = -1;
    render();
  }

  input.addEventListener('input', search);
  input.addEventListener('focus', function () { if (input.value) search(); });
  input.addEventListener('blur', function () { setTimeout(function () { matches = []; render(); }, 120); });

  input.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowDown' && matches.length) {
      event.preventDefault();
      active = (active + 1) % matches.length;
      render();
    } else if (event.key === 'ArrowUp' && matches.length) {
      event.preventDefault();
      active = (active - 1 + matches.length) % matches.length;
      render();
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (matches.length) {
        run(matches[Math.max(active, 0)]);
      } else if (input.value.trim()) {
        announce('No command matches "' + input.value.trim() + '". Try /billing, /funnel or /7d.');
      }
    } else if (event.key === 'Escape') {
      input.value = '';
      matches = [];
      active = -1;
      render();
    }
  });

  // "/" from anywhere on the page (outside a text field) jumps to the command bar
  document.addEventListener('keydown', function (event) {
    var tag = (document.activeElement && document.activeElement.tagName || '').toLowerCase();
    if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey && tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
      event.preventDefault();
      input.focus();
      input.value = '/';
      search();
    }
  });
})();
