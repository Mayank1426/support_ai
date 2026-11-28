/**
 * SupportDesk AI - Ticket Details Interactions
 * Handles customer reply validation, close ticket modal, and AI answer feedback buttons.
 */
(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    const closeModalBtn = document.getElementById('openCloseTicketModalBtn');
    const closeModal = document.getElementById('closeTicketModal');
    if (closeModalBtn && closeModal) {
      closeModalBtn.addEventListener('click', function () {
        closeModal.classList.add('open');
      });
    }

    const replyForm = document.getElementById('customerReplyForm');
    if (replyForm) {
      const replyText = document.getElementById('customerReplyText');
      const replyErr = document.getElementById('customerReplyError');

      replyForm.addEventListener('submit', function (e) {
        if (replyText.value.trim().length < 3) {
          e.preventDefault();
          window.SupportDeskUI.setFieldError(replyText, replyErr, true);
          return;
        }
        window.SupportDeskUI.setFieldError(replyText, replyErr, false);
      });
    }

    const helpfulBtn = document.getElementById('markHelpfulBtn');
    if (helpfulBtn) {
      helpfulBtn.addEventListener('click', function () {
        window.SupportDeskUI.showToast('Glad this resolved your question! You can close the ticket anytime.', 'success');
      });
    }

    const humanBtn = document.getElementById('requestHumanBtn');
    if (humanBtn) {
      humanBtn.addEventListener('click', function () {
        const replyBox = document.getElementById('customerReplyText');
        if (replyBox) replyBox.focus();
        window.SupportDeskUI.showToast('Add any extra details below to notify a human support agent.', 'info');
      });
    }
  });
})();
