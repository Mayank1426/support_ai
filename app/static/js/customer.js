/**
 * SupportDesk AI - Customer Portal Interactions
 * Handles ticket table filtering and Create Ticket form validation + loading state.
 */
(function () {
  'use strict';

  function initCustomerTableFilters() {
    const table = document.getElementById('customerTicketsTable');
    if (!table) return;

    const searchInput = document.getElementById('customerTicketSearch');
    const categorySelect = document.getElementById('customerCategoryFilter');
    const prioritySelect = document.getElementById('customerPriorityFilter');
    const statusSelect = document.getElementById('customerStatusFilter');
    const emptyState = document.getElementById('customerNoFilterResults');
    const rows = Array.from(table.querySelectorAll('tbody tr[data-search]'));

    function applyFilters() {
      const query = searchInput ? searchInput.value.trim().toLowerCase() : '';
      const cat = categorySelect ? categorySelect.value : 'all';
      const prio = prioritySelect ? prioritySelect.value : 'all';
      const stat = statusSelect ? statusSelect.value : 'all';

      let visibleCount = 0;
      rows.forEach(function (row) {
        const matchSearch = (row.getAttribute('data-search') || '').includes(query);
        const matchCat = cat === 'all' || row.getAttribute('data-category') === cat;
        const matchPrio = prio === 'all' || row.getAttribute('data-priority') === prio;
        const matchStat = stat === 'all' || row.getAttribute('data-status') === stat;

        const visible = matchSearch && matchCat && matchPrio && matchStat;
        row.style.display = visible ? '' : 'none';
        if (visible) visibleCount += 1;
      });

      if (emptyState) {
        emptyState.style.display = visibleCount === 0 && rows.length > 0 ? 'block' : 'none';
      }
    }

    [searchInput, categorySelect, prioritySelect, statusSelect].forEach(function (el) {
      if (!el) return;
      el.addEventListener(el.tagName === 'INPUT' ? 'input' : 'change', applyFilters);
    });
  }

  function initCreateTicketForm() {
    const form = document.getElementById('createTicketForm');
    if (!form) return;

    const subjectEl = document.getElementById('ticketSubject');
    const subjectErr = document.getElementById('ticketSubjectError');
    const categoryEl = document.getElementById('ticketCategory');
    const categoryErr = document.getElementById('ticketCategoryError');
    const descEl = document.getElementById('ticketDescription');
    const descErr = document.getElementById('ticketDescriptionError');
    const charCount = document.getElementById('descriptionCharCount');
    const submitBtn = document.getElementById('submitTicketBtn');

    if (descEl && charCount) {
      descEl.addEventListener('input', function () {
        charCount.textContent = descEl.value.length + ' / 2000';
      });
    }

    form.addEventListener('submit', function (e) {
      let valid = true;

      if (subjectEl.value.trim().length < 5) {
        window.SupportDeskUI.setFieldError(subjectEl, subjectErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(subjectEl, subjectErr, false);
      }

      if (!categoryEl.value) {
        window.SupportDeskUI.setFieldError(categoryEl, categoryErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(categoryEl, categoryErr, false);
      }

      if (descEl.value.trim().length < 15) {
        window.SupportDeskUI.setFieldError(descEl, descErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(descEl, descErr, false);
      }

      if (!valid) {
        e.preventDefault();
        window.SupportDeskUI.showToast('Please fix the highlighted ticket fields.', 'error');
        return;
      }

      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Submitting Ticket...';
      }
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initCustomerTableFilters();
    initCreateTicketForm();
  });
})();
