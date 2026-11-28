/**
 * SupportDesk AI - Shared UI Helpers
 * Handles navigation drawers, password visibility toggles, modals, toasts, and Help Center FAQ.
 */
(function () {
  'use strict';

  function showToast(message, type) {
    const container = document.getElementById('toastContainer');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = 'toast ' + (type || 'info');

    const icon = document.createElement('i');
    icon.className =
      type === 'success'
        ? 'fa-solid fa-circle-check'
        : type === 'error'
        ? 'fa-solid fa-circle-exclamation'
        : 'fa-solid fa-circle-info';

    const span = document.createElement('span');
    span.textContent = message;

    toast.appendChild(icon);
    toast.appendChild(span);
    container.appendChild(toast);

    setTimeout(function () {
      toast.remove();
    }, 3400);
  }

  function setFieldError(inputEl, errorEl, show, customMessage) {
    if (!inputEl || !errorEl) return;
    if (show) {
      inputEl.classList.add('is-invalid');
      if (customMessage) errorEl.textContent = customMessage;
      errorEl.classList.add('visible');
    } else {
      inputEl.classList.remove('is-invalid');
      errorEl.classList.remove('visible');
    }
  }

  function initPublicNavbar() {
    const toggleBtn = document.getElementById('mobileNavToggle');
    const menu = document.getElementById('publicNavMenu');
    if (!toggleBtn || !menu) return;

    toggleBtn.addEventListener('click', function () {
      const isOpen = menu.classList.toggle('open');
      toggleBtn.setAttribute('aria-expanded', String(isOpen));
    });
  }

  function initDashboardSidebar() {
    const sidebar = document.getElementById('appSidebar');
    const backdrop = document.getElementById('sidebarBackdrop');
    const toggleBtn = document.getElementById('sidebarToggleBtn');
    if (!sidebar || !toggleBtn) return;

    function closeSidebar() {
      sidebar.classList.remove('open');
      if (backdrop) backdrop.classList.remove('open');
    }

    toggleBtn.addEventListener('click', function () {
      sidebar.classList.toggle('open');
      if (backdrop) backdrop.classList.toggle('open');
    });

    if (backdrop) {
      backdrop.addEventListener('click', closeSidebar);
    }
  }

  function initPasswordToggles() {
    const buttons = document.querySelectorAll('[data-toggle-password]');
    buttons.forEach(function (btn) {
      btn.addEventListener('click', function () {
        const targetId = btn.getAttribute('data-toggle-password');
        const input = document.getElementById(targetId);
        if (!input) return;

        const isHidden = input.type === 'password';
        input.type = isHidden ? 'text' : 'password';

        const icon = btn.querySelector('i');
        if (icon) {
          icon.className = isHidden ? 'fa-regular fa-eye-slash' : 'fa-regular fa-eye';
        }
      });
    });
  }

  function initModals() {
    document.querySelectorAll('[data-close-modal]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const modalId = btn.getAttribute('data-close-modal');
        const modal = document.getElementById(modalId);
        if (modal) modal.classList.remove('open');
      });
    });

    document.querySelectorAll('.modal-overlay').forEach(function (overlay) {
      overlay.addEventListener('click', function (e) {
        if (e.target === overlay) overlay.classList.remove('open');
      });
    });
  }

  function initHelpPage() {
    const faqToggles = document.querySelectorAll('.faq-toggle');
    faqToggles.forEach(function (btn) {
      btn.addEventListener('click', function () {
        const item = btn.closest('.faq-item');
        const answer = item ? item.querySelector('.faq-answer') : null;
        if (!answer) return;

        const isVisible = answer.style.display === 'block';
        answer.style.display = isVisible ? 'none' : 'block';
        const icon = btn.querySelector('i');
        if (icon) {
          icon.className = isVisible ? 'fa-solid fa-chevron-down text-muted' : 'fa-solid fa-chevron-up text-muted';
        }
      });
    });

    const searchInput = document.getElementById('helpSearchInput');
    if (searchInput) {
      searchInput.addEventListener('input', function () {
        const query = searchInput.value.trim().toLowerCase();
        document.querySelectorAll('.faq-item').forEach(function (item) {
          const text = (item.textContent + ' ' + (item.getAttribute('data-faq-text') || '')).toLowerCase();
          item.style.display = text.includes(query) ? '' : 'none';
        });
      });
    }
  }

  function initContactForm() {
    const form = document.querySelector('[data-demo-form="contact"]');
    if (!form) return;

    form.addEventListener('submit', function (e) {
      if (!form.checkValidity()) {
        e.preventDefault();
        showToast('Please fill in your name, valid email, and message.', 'error');
      }
    });
  }

  window.SupportDeskUI = {
    showToast: showToast,
    setFieldError: setFieldError
  };

  document.addEventListener('DOMContentLoaded', function () {
    initPublicNavbar();
    initDashboardSidebar();
    initPasswordToggles();
    initModals();
    initHelpPage();
    initContactForm();
  });
})();
