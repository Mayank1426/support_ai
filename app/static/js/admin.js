/**
 * SupportDesk AI - Admin Console Interactions
 * Handles user/agent table filtering, tier & agent status preview toggles, and Create Agent validation.
 */
(function () {
  'use strict';

  function initManageUsers() {
    const table = document.getElementById('adminUsersTable');
    if (!table) return;

    const searchInput = document.getElementById('adminUserSearch');
    const tierFilter = document.getElementById('adminUserTierFilter');
    const emptyState = document.getElementById('adminNoUsersFound');
    const rows = Array.from(table.querySelectorAll('tbody tr[data-search]'));

    function filterUsers() {
      const q = searchInput ? searchInput.value.trim().toLowerCase() : '';
      const tier = tierFilter ? tierFilter.value : 'all';
      let visible = 0;

      rows.forEach(function (row) {
        const matchSearch = (row.getAttribute('data-search') || '').includes(q);
        const matchTier = tier === 'all' || row.getAttribute('data-tier') === tier;
        const show = matchSearch && matchTier;
        row.style.display = show ? '' : 'none';
        if (show) visible += 1;
      });

      if (emptyState) emptyState.style.display = visible === 0 ? 'block' : 'none';
    }

    if (searchInput) searchInput.addEventListener('input', filterUsers);
    if (tierFilter) tierFilter.addEventListener('change', filterUsers);
  }

  function initManageAgents() {
    const table = document.getElementById('adminAgentsTable');
    if (!table) return;

    const searchInput = document.getElementById('adminAgentSearch');
    const statusFilter = document.getElementById('adminAgentStatusFilter');
    const emptyState = document.getElementById('adminNoAgentsFound');
    const rows = Array.from(table.querySelectorAll('tbody tr[data-search]'));

    function filterAgents() {
      const q = searchInput ? searchInput.value.trim().toLowerCase() : '';
      const status = statusFilter ? statusFilter.value : 'all';
      let visible = 0;

      rows.forEach(function (row) {
        const matchSearch = (row.getAttribute('data-search') || '').includes(q);
        const matchStatus = status === 'all' || row.getAttribute('data-status') === status;
        const show = matchSearch && matchStatus;
        row.style.display = show ? '' : 'none';
        if (show) visible += 1;
      });

      if (emptyState) emptyState.style.display = visible === 0 ? 'block' : 'none';
    }

    if (searchInput) searchInput.addEventListener('input', filterAgents);
    if (statusFilter) statusFilter.addEventListener('change', filterAgents);
  }

  function initCreateAgentForm() {
    const form = document.getElementById('createAgentForm');
    if (!form) return;

    form.addEventListener('submit', function (e) {
      const nameEl = document.getElementById('agentName');
      const nameErr = document.getElementById('agentNameError');
      const emailEl = document.getElementById('agentEmail');
      const emailErr = document.getElementById('agentEmailError');
      const deptEl = document.getElementById('agentDept');
      const deptErr = document.getElementById('agentDeptError');
      const passEl = document.getElementById('agentTempPassword');
      const passErr = document.getElementById('agentTempPasswordError');

      let valid = true;
      if (nameEl.value.trim().length < 2) {
        window.SupportDeskUI.setFieldError(nameEl, nameErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(nameEl, nameErr, false);
      }

      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailEl.value.trim())) {
        window.SupportDeskUI.setFieldError(emailEl, emailErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(emailEl, emailErr, false);
      }

      if (!deptEl.value) {
        window.SupportDeskUI.setFieldError(deptEl, deptErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(deptEl, deptErr, false);
      }

      if (passEl.value.length < 8) {
        window.SupportDeskUI.setFieldError(passEl, passErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(passEl, passErr, false);
      }

      if (!valid) {
        e.preventDefault();
        return;
      }

      const btn = document.getElementById('createAgentSubmitBtn');
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Creating Agent...';
      }
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initManageUsers();
    initManageAgents();
    initCreateAgentForm();
  });
})();
