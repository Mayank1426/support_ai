/**
 * SupportDesk AI - Agent Portal Interactions
 * Handles ticket filtering, SLA remaining-time sorting, reply editor loading, and Premium approval controls.
 */
(function () {
  'use strict';

  function initAgentQueue() {
    const table = document.getElementById('agentTicketsTable');
    if (!table) return;

    const tbody = table.querySelector('tbody');
    const searchInput = document.getElementById('agentTicketSearch');
    const catSelect = document.getElementById('agentCategoryFilter');
    const prioSelect = document.getElementById('agentPriorityFilter');
    const statSelect = document.getElementById('agentStatusFilter');
    const slaSortSelect = document.getElementById('agentSlaSort');
    const emptyState = document.getElementById('agentNoFilterResults');

    function filterAndSort() {
      const rows = Array.from(tbody.querySelectorAll('tr[data-search]'));
      const query = searchInput ? searchInput.value.trim().toLowerCase() : '';
      const cat = catSelect ? catSelect.value : 'all';
      const prio = prioSelect ? prioSelect.value : 'all';
      const stat = statSelect ? statSelect.value : 'all';
      const sortOrder = slaSortSelect ? slaSortSelect.value : 'asc';

      // Sort by SLA remaining minutes
      rows.sort(function (a, b) {
        const aMin = parseInt(a.getAttribute('data-sla-minutes') || '0', 10);
        const bMin = parseInt(b.getAttribute('data-sla-minutes') || '0', 10);
        return sortOrder === 'asc' ? aMin - bMin : bMin - aMin;
      });

      let visibleCount = 0;
      rows.forEach(function (row) {
        tbody.appendChild(row);
        const matchSearch = (row.getAttribute('data-search') || '').includes(query);
        const matchCat = cat === 'all' || row.getAttribute('data-category') === cat;
        const matchPrio = prio === 'all' || row.getAttribute('data-priority') === prio;
        const matchStat = stat === 'all' || row.getAttribute('data-status') === stat;

        const visible = matchSearch && matchCat && matchPrio && matchStat;
        row.style.display = visible ? '' : 'none';
        if (visible) visibleCount += 1;
      });

      if (emptyState) {
        emptyState.style.display = visibleCount === 0 ? 'block' : 'none';
      }
    }

    [searchInput, catSelect, prioSelect, statSelect, slaSortSelect].forEach(function (el) {
      if (!el) return;
      el.addEventListener(el.tagName === 'INPUT' ? 'input' : 'change', filterAndSort);
    });

    filterAndSort();
  }

  function initAgentReplyWorkspace() {
    const copyBtn = document.getElementById('copySuggestionToEditorBtn');
    const copyKbBtn = document.getElementById('copyKbChunkToEditorBtn');
    const previewEl = document.getElementById('suggestedResponsePreview');
    const editorEl = document.getElementById('agentReplyEditor');
    const kbChunkEl = document.querySelector('.rag-chunk-text');

    if (copyBtn && previewEl && editorEl) {
      copyBtn.addEventListener('click', function () {
        const text = previewEl.textContent.trim();
        if (!text || text.startsWith('No automated AI') || text.startsWith('No draft generated')) {
          if (window.SupportDeskUI && window.SupportDeskUI.showToast) {
            window.SupportDeskUI.showToast('No AI suggestion available for this ticket.', 'warning');
          }
          return;
        }
        editorEl.value = text;
        editorEl.focus();
        if (window.SupportDeskUI && window.SupportDeskUI.showToast) {
          window.SupportDeskUI.showToast('Suggested response loaded into editor.', 'info');
        }
      });
    }

    if (copyKbBtn && kbChunkEl && editorEl) {
      copyKbBtn.addEventListener('click', function () {
        const kbText = kbChunkEl.textContent.trim();
        if (kbText) {
          editorEl.value = "Hello,\n\nBased on our knowledge base documentation, here is the relevant guidance:\n\n" + kbText + "\n\nPlease let us know if you have further questions.\n\nBest regards,\nSupport Team";
          editorEl.focus();
          if (window.SupportDeskUI && window.SupportDeskUI.showToast) {
            window.SupportDeskUI.showToast('KB reference text loaded into editor.', 'info');
          }
        }
      });
    }

    const replyForm = document.getElementById('agentReplyForm');
    if (!replyForm) return;

    const actionInput = document.getElementById('agentActionInput');
    const errorEl = document.getElementById('agentReplyError');

    replyForm.querySelectorAll('[data-agent-action]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        if (actionInput) {
          actionInput.value = btn.getAttribute('data-agent-action');
        }
      });
    });

    replyForm.addEventListener('submit', function (e) {
      const action = actionInput ? actionInput.value : 'send_reply';
      if (action !== 'reject' && editorEl.value.trim().length < 3) {
        e.preventDefault();
        window.SupportDeskUI.setFieldError(editorEl, errorEl, true);
        return;
      }
      window.SupportDeskUI.setFieldError(editorEl, errorEl, false);
    });
  }

  function initPendingApprovals() {
    document.querySelectorAll('[data-toggle-edit]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const id = btn.getAttribute('data-toggle-edit');
        const viewBox = document.querySelector('[data-view-box="' + id + '"]');
        const editBox = document.querySelector('[data-edit-box="' + id + '"]');
        if (!viewBox || !editBox) return;

        const editing = editBox.style.display === 'block';
        editBox.style.display = editing ? 'none' : 'block';
        viewBox.style.display = editing ? 'block' : 'none';
        btn.innerHTML = editing
          ? '<i class="fa-solid fa-pen-to-square"></i> Edit'
          : '<i class="fa-solid fa-eye"></i> Preview';
      });
    });

    // Synchronize textarea edits with hidden form input
    document.querySelectorAll('[data-edit-textarea]').forEach(function (textarea) {
      const id = textarea.getAttribute('data-edit-textarea');
      const hiddenInput = document.querySelector('[data-hidden-reply="' + id + '"]');
      if (hiddenInput) {
        textarea.addEventListener('input', function () {
          hiddenInput.value = textarea.value;
        });
      }
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initAgentQueue();
    initAgentReplyWorkspace();
    initPendingApprovals();
  });
})();
