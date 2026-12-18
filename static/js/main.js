// Mobile menu toggle
(function () {
    var btn = document.getElementById('menu-btn');
    var bar = document.getElementById('sidebar');
    if (btn && bar) {
        btn.addEventListener('click', function () { bar.classList.toggle('open'); });
        document.addEventListener('click', function (e) {
            if (bar.classList.contains('open') && !bar.contains(e.target) && e.target !== btn) {
                bar.classList.remove('open');
            }
        });
    }

    // Ask before destructive actions: <form data-confirm="Are you sure?">
    document.querySelectorAll('form[data-confirm]').forEach(function (form) {
        form.addEventListener('submit', function (e) {
            if (!window.confirm(form.getAttribute('data-confirm'))) { e.preventDefault(); }
        });
    });

    // Delivery sheet: a missed delivery has zero litres
    document.querySelectorAll('select[data-missed-for]').forEach(function (sel) {
        var qty = document.getElementById(sel.getAttribute('data-missed-for'));
        sel.addEventListener('change', function () {
            if (sel.value === 'missed') { qty.dataset.prev = qty.value; qty.value = '0'; qty.readOnly = true; }
            else { qty.readOnly = false; if (qty.dataset.prev) { qty.value = qty.dataset.prev; } }
        });
        if (sel.value === 'missed') { qty.readOnly = true; }
    });
})();
