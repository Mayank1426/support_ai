/**
 * SupportDesk AI - Authentication UI Validation
 * Note: Client-side validation only. Real authentication & role enforcement happen in Flask.
 */
(function () {
  'use strict';

  function isValidEmail(email) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
  }

  function initLoginPage() {
    const loginForm = document.getElementById('loginForm');
    if (!loginForm) return;

    const roleTabs = document.querySelectorAll('[data-role-tab]');
    const roleInput = document.getElementById('loginRoleInput');
    const roleHint = document.getElementById('selectedRoleHint');
    const registerPrompt = document.getElementById('registerPrompt');
    const staffNotice = document.getElementById('staffLoginNotice');

    function updateRoleUI(role) {
      if (roleInput) roleInput.value = role;
      roleTabs.forEach(function (tab) {
        tab.classList.toggle('active', tab.getAttribute('data-role-tab') === role);
      });
      if (roleHint) {
        const label = role.charAt(0).toUpperCase() + role.slice(1);
        roleHint.innerHTML = 'Signing in as <strong>' + label + '</strong>';
      }
      if (registerPrompt) {
        registerPrompt.style.display = role === 'customer' ? 'block' : 'none';
      }
      if (staffNotice) {
        staffNotice.style.display = role === 'customer' ? 'none' : 'flex';
      }
    }

    roleTabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        updateRoleUI(tab.getAttribute('data-role-tab'));
      });
    });

    loginForm.addEventListener('submit', function (e) {
      const emailEl = document.getElementById('loginEmail');
      const emailErr = document.getElementById('loginEmailError');
      const passEl = document.getElementById('loginPassword');
      const passErr = document.getElementById('loginPasswordError');

      let valid = true;
      if (!isValidEmail(emailEl.value.trim())) {
        window.SupportDeskUI.setFieldError(emailEl, emailErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(emailEl, emailErr, false);
      }

      if (passEl.value.length < 6) {
        window.SupportDeskUI.setFieldError(passEl, passErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(passEl, passErr, false);
      }

      if (!valid) {
        e.preventDefault();
        return;
      }

      const submitBtn = document.getElementById('loginSubmitBtn');
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Signing In...';
      }
    });
  }

  function initRegisterPage() {
    const regForm = document.getElementById('registerForm');
    if (!regForm) return;

    const passInput = document.getElementById('regPassword');
    const strengthBar = document.getElementById('passwordStrengthBar');
    const strengthText = document.getElementById('passwordStrengthText');

    if (passInput && strengthBar) {
      passInput.addEventListener('input', function () {
        const val = passInput.value;
        let score = 0;
        if (val.length >= 8) score += 1;
        if (/[A-Z]/.test(val) && /[a-z]/.test(val)) score += 1;
        if (/\d/.test(val)) score += 1;
        if (/[^A-Za-z0-9]/.test(val)) score += 1;

        const widths = ['0%', '25%', '50%', '75%', '100%'];
        const colors = ['#e2e8f0', '#dc2626', '#d97706', '#2563eb', '#16a34a'];
        const labels = [
          'Use at least 8 characters with letters and numbers.',
          'Weak password',
          'Fair password',
          'Good password',
          'Strong password'
        ];

        strengthBar.style.width = widths[score];
        strengthBar.style.backgroundColor = colors[score];
        if (strengthText) strengthText.textContent = labels[score];
      });
    }

    regForm.addEventListener('submit', function (e) {
      const nameEl = document.getElementById('regName');
      const nameErr = document.getElementById('regNameError');
      const emailEl = document.getElementById('regEmail');
      const emailErr = document.getElementById('regEmailError');
      const passEl = document.getElementById('regPassword');
      const passErr = document.getElementById('regPasswordError');
      const confirmEl = document.getElementById('regConfirmPassword');
      const confirmErr = document.getElementById('regConfirmPasswordError');
      const termsEl = document.getElementById('regTerms');
      const termsErr = document.getElementById('regTermsError');

      let valid = true;

      if (nameEl.value.trim().length < 2) {
        window.SupportDeskUI.setFieldError(nameEl, nameErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(nameEl, nameErr, false);
      }

      if (!isValidEmail(emailEl.value.trim())) {
        window.SupportDeskUI.setFieldError(emailEl, emailErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(emailEl, emailErr, false);
      }

      if (passEl.value.length < 8) {
        window.SupportDeskUI.setFieldError(passEl, passErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(passEl, passErr, false);
      }

      if (confirmEl.value !== passEl.value || !confirmEl.value) {
        window.SupportDeskUI.setFieldError(confirmEl, confirmErr, true);
        valid = false;
      } else {
        window.SupportDeskUI.setFieldError(confirmEl, confirmErr, false);
      }

      if (!termsEl.checked) {
        termsErr.classList.add('visible');
        valid = false;
      } else {
        termsErr.classList.remove('visible');
      }

      if (!valid) {
        e.preventDefault();
        return;
      }

      const submitBtn = document.getElementById('registerSubmitBtn');
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Creating Account...';
      }
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initLoginPage();
    initRegisterPage();
  });
})();
