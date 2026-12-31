// The Terms of Use / Privacy Policy banner. New users get links to read both
// documents; after an update the links go to each page's "What changed" summary.
(function () {
  'use strict';

  const DEFAULT_TERMS_URL = 'https://projectkestrel.org/terms-of-use';
  const DEFAULT_PRIVACY_URL = 'https://projectkestrel.org/privacy-policy';
  // The id of the summary on both website pages.
  const CHANGES_ANCHOR = '#what-changed';

  const TEXT = {
    updated: () => T('The Privacy Policy and/or Terms of Use have been updated. Please review and accept to continue using Project Kestrel.'),
    firstUse: () => T('By using Project Kestrel you agree to our Terms of Use and Privacy Policy.'),
    viewTerms: () => T('View Terms of Use'),
    viewPrivacy: () => T('View Privacy Policy'),
    termsChanges: () => T('See what changed in the Terms of Use'),
    privacyChanges: () => T('See what changed in the Privacy Policy'),
  };

  function setLink(id, url, updated, label) {
    const link = document.getElementById(id);
    if (!link) return;
    link.href = updated && !url.includes('#') ? url + CHANGES_ANCHOR : url;
    link.textContent = label();
  }

  /** Show the banner. status: the result of the get_legal_status bridge call. */
  function show(status) {
    const banner = document.getElementById('legalNotice');
    const msg = document.getElementById('legalNoticeMsg');
    if (!banner || !msg) return;
    const updated = status?.reason === 'terms_updated';
    msg.textContent = updated ? TEXT.updated() : TEXT.firstUse();
    setLink('legalViewTerms', status?.terms_url || DEFAULT_TERMS_URL, updated,
      updated ? TEXT.termsChanges : TEXT.viewTerms);
    setLink('legalViewPrivacy', status?.privacy_url || DEFAULT_PRIVACY_URL, updated,
      updated ? TEXT.privacyChanges : TEXT.viewPrivacy);
    banner.classList.remove('hidden');
  }

  window.KestrelLegalNotice = { show };
})();
