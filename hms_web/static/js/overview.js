/* The Overview's controls: change the period / comparison / detail without reloading the page, and
   customize the layout (move, remove, add cards; the choice is saved per person on the server).

   Plain links and a plain form do the same thing without JavaScript (they reload the page), so this file
   only makes them smoother. */
(function () {
  var root = document.querySelector('[data-overview]');
  if (!root) return;

  var layoutUrl = root.getAttribute('data-layout-url');
  var resetUrl = root.getAttribute('data-reset-url');
  var widgetUrl = root.getAttribute('data-widget-url');       // contains the word KEY where a card name goes
  var csrf = root.getAttribute('data-csrf');
  var catalogue = JSON.parse(document.getElementById('widget-catalogue').textContent);
  var byKey = {};
  catalogue.forEach(function (item) { byKey[item.key] = item; });
  var status = document.getElementById('layout-status');
  var customizing = false;

  function main() { return document.getElementById('main'); }
  function grid() { return root.querySelector('[data-grid]'); }
  function say(message) { status.textContent = ''; status.textContent = message; }

  function cards() { return Array.prototype.slice.call(grid().querySelectorAll(':scope > .widget[data-widget]')); }
  function keys() { return cards().map(function (card) { return card.getAttribute('data-widget'); }); }

  /* ------------------------------------------------------------ period / compare / detail, in place */

  function currentSearch() { return window.location.search || ''; }

  function mergeQuery(params) {
    var search = new URLSearchParams(currentSearch());
    Object.keys(params).forEach(function (name) {
      if (params[name] === '' || params[name] === null) search.delete(name); else search.set(name, params[name]);
    });
    var text = search.toString();
    return text ? '?' + text : '';
  }

  var controller = null;

  function refresh(search, push) {
    if (controller) controller.abort();
    controller = window.AbortController ? new AbortController() : null;
    root.classList.add('is-busy');
    grid().setAttribute('aria-busy', 'true');
    var url = window.location.pathname + search;

    return fetch(url, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' }, signal: controller ? controller.signal : undefined })
      .then(function (response) {
        if (!response.ok) throw new Error('The page could not be refreshed (' + response.status + ').');
        return response.text();
      })
      .then(function (html) {
        var next = new DOMParser().parseFromString(html, 'text/html').querySelector('[data-overview]');
        if (!next) throw new Error('The page could not be refreshed.');
        if (window.HMSDashboard) window.HMSDashboard.teardown(grid());
        ['toolbar', 'notices'].forEach(function (name) {
          var from = next.querySelector('[data-region="' + name + '"]');
          var to = root.querySelector('[data-region="' + name + '"]');
          if (from && to) to.innerHTML = from.innerHTML;
        });
        grid().innerHTML = next.querySelector('[data-grid]').innerHTML;
        if (window.HMSDashboard) window.HMSDashboard.init(grid());
        if (push) window.history.pushState({}, '', url);
        wireToolbar();
        buildAddMenu();
        say('Updated: ' + (root.querySelector('.period-text strong') || {}).textContent + '.');
      })
      .catch(function (error) {
        if (error.name === 'AbortError') return;
        window.location.href = url;          // fall back to an ordinary page load
      })
      .then(function () {
        root.classList.remove('is-busy');
        grid().setAttribute('aria-busy', 'false');
      });
  }

  window.addEventListener('popstate', function () { refresh(currentSearch(), false); });

  function queryFromLink(link) {
    var text = link.getAttribute('data-query') || link.getAttribute('href') || '';
    return text.charAt(0) === '?' ? text : '?' + text.split('?')[1];
  }

  /* Toolbar parts are replaced with every refresh, so their handlers are attached again each time. */
  function wireToolbar() {
    var region = root.querySelector('[data-region="toolbar"]');

    region.querySelectorAll('a[data-query]').forEach(function (link) {
      link.addEventListener('click', function (event) {
        if (event.metaKey || event.ctrlKey || event.shiftKey) return;
        event.preventDefault();
        refresh(queryFromLink(link), true);
      });
    });

    var form = region.querySelector('[data-period-form]');
    var select = region.querySelector('[data-compare-select]');
    var custom = region.querySelector('[data-compare-custom]');
    function syncCustom() {
      var on = select.value === 'custom';
      custom.hidden = !on;
      custom.querySelectorAll('input').forEach(function (input) { input.disabled = !on; });
    }
    select.addEventListener('change', syncCustom);
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = new FormData(form);
      var params = {};
      data.forEach(function (value, name) { params[name] = value; });
      var search = new URLSearchParams();
      Object.keys(params).forEach(function (name) { if (params[name]) search.set(name, params[name]); });
      if (params.compare === 'previous') search.delete('compare');
      refresh('?' + search.toString(), true);
    });

    var customize = region.querySelector('[data-customize]');
    customize.addEventListener('click', function () { setCustomizing(!customizing); });
    customize.setAttribute('aria-pressed', customizing ? 'true' : 'false');
    customize.textContent = customizing ? 'Done' : 'Customize';

    var toggle = region.querySelector('[data-add-toggle]');
    toggle.addEventListener('click', function () {
      var menu = document.getElementById('add-menu');
      var open = menu.hidden;
      menu.hidden = !open;
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) { var first = menu.querySelector('button'); if (first) first.focus(); }
    });

    region.querySelector('[data-reset-layout]').addEventListener('click', resetLayout);
  }

  /* ---------------------------------------------------------------------------- customize */

  function setCustomizing(on) {
    customizing = on;
    main().classList.toggle('is-customizing', on);
    root.querySelector('[data-customize-hint]').hidden = !on;
    var button = root.querySelector('[data-customize]');
    button.setAttribute('aria-pressed', on ? 'true' : 'false');
    button.textContent = on ? 'Done' : 'Customize';
    say(on ? 'Customize on. Use the arrows on a card to move it.' : 'Customize off.');
  }

  function post(url, body) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: JSON.stringify(body || {})
    }).then(function (response) {
      return response.json().then(function (data) {
        if (!response.ok) throw new Error(data.error || 'That could not be saved.');
        return data;
      });
    });
  }

  function showEmpty() { grid().querySelector('[data-empty-grid]').hidden = cards().length > 0; }

  function save(message) {
    showEmpty();
    var reset = root.querySelector('[data-reset-layout]');
    if (reset) reset.hidden = false;
    return post(layoutUrl, { widgets: keys() })
      .then(function () { say(message); })
      .catch(function (error) { say(error.message + ' Your change is only on this page until it is saved.'); });
  }

  function titleOf(card) { return (byKey[card.getAttribute('data-widget')] || {}).title || 'card'; }

  grid().addEventListener('click', function (event) {
    var button = event.target.closest('.tool-btn');
    if (!button) return;
    var card = button.closest('.widget');
    var action = button.getAttribute('data-action');
    var all = cards();
    var index = all.indexOf(card);
    if (action === 'earlier' && index > 0) {
      card.parentNode.insertBefore(card, all[index - 1]);
      save(titleOf(card) + ' moved earlier.');
    } else if (action === 'later' && index < all.length - 1) {
      card.parentNode.insertBefore(all[index + 1], card);
      save(titleOf(card) + ' moved later.');
    } else if (action === 'remove') {
      var neighbour = all[index + 1] || all[index - 1];
      if (window.HMSDashboard) window.HMSDashboard.teardown(card);
      var name = titleOf(card);
      card.remove();
      buildAddMenu();
      save(name + ' removed. It is in Add widget if you want it back.');
      if (neighbour) neighbour.focus();
    }
    if (action !== 'remove') button.focus();
  });

  function resetLayout() {
    post(resetUrl, {}).then(function () { return refresh(currentSearch(), false); }).then(function () { say('Layout reset to the default.'); })
      .catch(function (error) { say(error.message); });
  }

  /* ---------------------------------------------------------------------------- add widget */

  function buildAddMenu() {
    var menu = document.getElementById('add-menu');
    if (!menu) return;
    var shown = keys();
    var hidden = catalogue.filter(function (item) { return shown.indexOf(item.key) === -1; });
    menu.innerHTML = '';
    if (!hidden.length) {
      var note = document.createElement('p');
      note.className = 'add-empty';
      note.textContent = 'Every card is already on the page.';
      menu.appendChild(note);
      return;
    }
    var list = document.createElement('ul');
    hidden.forEach(function (item) {
      var row = document.createElement('li');
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'add-item';
      button.innerHTML = '<strong></strong><span></span>';
      button.firstChild.textContent = item.title;
      button.lastChild.textContent = item.description;
      button.addEventListener('click', function () { addCard(item); });
      row.appendChild(button);
      list.appendChild(row);
    });
    menu.appendChild(list);
  }

  function closeMenu() {
    var menu = document.getElementById('add-menu');
    var toggle = root.querySelector('[data-add-toggle]');
    if (menu) menu.hidden = true;
    if (toggle) toggle.setAttribute('aria-expanded', 'false');
  }

  function addCard(item) {
    closeMenu();
    fetch(widgetUrl.replace('KEY', item.key) + currentSearch(), { credentials: 'same-origin' })
      .then(function (response) {
        if (!response.ok) throw new Error('That card could not be loaded.');
        return response.text();
      })
      .then(function (html) {
        var holder = document.createElement('div');
        holder.innerHTML = html.trim();
        var card = holder.firstElementChild;
        grid().insertBefore(card, grid().querySelector('[data-empty-grid]'));
        if (window.HMSDashboard) window.HMSDashboard.init(card.parentNode);
        buildAddMenu();
        save(item.title + ' added.');
        card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        card.focus({ preventScroll: true });
      })
      .catch(function (error) { say(error.message); });
  }

  document.addEventListener('click', function (event) {
    if (!event.target.closest('.add-widget')) closeMenu();
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      closeMenu();
      var panel = document.getElementById('period-panel');
      if (panel && panel.open) { panel.open = false; panel.querySelector('summary').focus(); }
    }
  });

  /* Commands from the command bar */
  window.HMSOverview = {
    query: function (params) { refresh(mergeQuery(params), true); },
    customize: function () { setCustomizing(true); }
  };

  wireToolbar();
  buildAddMenu();
})();
