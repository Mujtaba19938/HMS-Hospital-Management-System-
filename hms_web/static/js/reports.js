/* The Reports page: the "Generate report" button opens the browser's print dialog (choose "Save as PDF" there).
   The page is already laid out for paper by reports.css; nothing else needs JavaScript. */
(function () {
  document.querySelectorAll('[data-print]').forEach(function (button) {
    button.addEventListener('click', function () { window.print(); });
  });
})();
