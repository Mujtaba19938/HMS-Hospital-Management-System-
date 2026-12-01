/* The booking and reschedule forms: show the doctor's free times for the chosen date as buttons.
   Without JavaScript the time is typed as HH:MM and checked on the server, which is the real check either way. */
(function () {
  var form = document.querySelector('[data-slots-url]');
  if (!form) return;
  var doctor = form.querySelector('#id_doctor');
  var date = form.querySelector('#id_date');
  var slot = form.querySelector('#id_slot');
  var picker = document.getElementById('slot-picker');
  var fixedDoctor = form.getAttribute('data-doctor');
  var ignore = form.getAttribute('data-ignore');
  var request = null;

  function show(text) { picker.textContent = text; }

  function load() {
    var doctorId = doctor ? doctor.value : fixedDoctor;
    if (!doctorId || !date.value) { picker.innerHTML = ''; return; }
    var query = '?doctor=' + encodeURIComponent(doctorId) + '&date=' + encodeURIComponent(date.value) + (ignore ? '&ignore=' + encodeURIComponent(ignore) : '');
    if (request) request.abort();
    request = window.AbortController ? new AbortController() : null;
    fetch(form.getAttribute('data-slots-url') + query, { credentials: 'same-origin', signal: request ? request.signal : undefined })
      .then(function (response) { return response.json(); })
      .then(function (data) {
        picker.innerHTML = '';
        if (data.error) { show(data.error); return; }
        if (!data.slots.length) { show(data.reason); return; }
        var label = document.createElement('span');
        label.className = 'muted small';
        label.textContent = 'Free on ' + data.date + ': ';
        picker.appendChild(label);
        data.slots.forEach(function (time) {
          var button = document.createElement('button');
          button.type = 'button';
          button.className = 'slot-button' + (slot.value === time ? ' is-active' : '');
          button.textContent = time;
          button.setAttribute('aria-pressed', slot.value === time ? 'true' : 'false');
          button.addEventListener('click', function () {
            slot.value = time;
            picker.querySelectorAll('.slot-button').forEach(function (other) {
              other.classList.toggle('is-active', other === button);
              other.setAttribute('aria-pressed', other === button ? 'true' : 'false');
            });
          });
          picker.appendChild(button);
        });
      })
      .catch(function (error) { if (error.name !== 'AbortError') show(''); });
  }

  if (doctor) doctor.addEventListener('change', load);
  date.addEventListener('change', load);
  load();
})();
