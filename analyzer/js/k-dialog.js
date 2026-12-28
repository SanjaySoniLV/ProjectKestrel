// Styled confirm and notice dialogs, used instead of the browser's native
// confirm() / alert() boxes (unstyled, OS-dependent and not translatable).
//
//   if (!(await KestrelDialog.confirm('cloudCancelJob'))) return;
//   await KestrelDialog.notice('mergeDifferentFolders');
//
// All of the wording lives in MESSAGES below, keyed by id and translated with
// T() (js/i18n.js). {placeholders} are filled from the params object after
// translation; values are inserted as text, never as HTML.
(function () {
  const MESSAGES = {
    // Generic button labels.
    ok: T('OK'),
    cancel: T('Cancel'),

    desktopOnlyQueue: {
      title: T('Desktop app only'),
      body: T('The analysis queue is only available in the Kestrel desktop app.'),
    },
    desktopOnlyPicker: {
      title: T('Desktop app only'),
      body: T('The folder picker is only available in the Kestrel desktop app.'),
    },
    folderPickerFailed: {
      title: T('Folder picker failed'),
      body: T('The folder picker could not open.\n\n{error}'),
    },
    loadDatabaseFailed: {
      title: T('No Kestrel data in this folder'),
      body: T('Kestrel could not load analysis data from this folder.\n\nCheck that the folder has been analyzed with Kestrel and that you picked the folder itself, not a parent folder. On macOS the .kestrel folder is hidden; press Cmd+Shift+. in Finder to show it.\n\nError: {error}'),
    },
    queueStartFailed: {
      title: T('Analysis did not start'),
      body: T('The analysis queue could not start.\n\n{error}'),
    },
    queueCancel: {
      title: T('Cancel the analysis queue?'),
      body: T('Folders still waiting in the queue will not be analyzed.'),
      confirm: T('Cancel queue'),
      cancel: T('Keep running'),
      danger: true,
    },
    reanalyzeErasesData: {
      title: T('Erase data and re-analyze?'),
      body: T('These folders will lose all ratings, decisions and scene names:\n\n{names}'),
      confirm: T('Erase data and analyze'),
      danger: true,
    },
    revertChanges: {
      title: T('Revert unsaved changes?'),
      body: T('All unsaved changes are discarded and the last saved state is restored.'),
      confirm: T('Revert'),
      danger: true,
    },
    cloudCancelJob: {
      title: T('Cancel this cloud job?'),
      body: T('Uploaded images are deleted from the server. Results already downloaded stay on disk.'),
      confirm: T('Cancel job'),
      cancel: T('Keep running'),
      danger: true,
    },
    cloudCancelJobs: {
      title: T('Cancel {count} cloud jobs?'),
      body: T('Uploaded images are deleted from the server. Results already downloaded stay on disk.'),
      confirm: T('Cancel jobs'),
      cancel: T('Keep running'),
      danger: true,
    },
    resetAllDecisions: {
      title: T('Reset all decisions?'),
      body: T('Every manual and confirmed culling decision in “{name}” is reset. This cannot be undone.'),
      confirm: T('Reset all'),
      danger: true,
    },
    rescoreSpecies: {
      title: T('Re-score species?'),
      body: T('Species in “{name}” are re-scored for {regions}.\n\nKestrel reuses the data saved during analysis, so photos are not re-analyzed. Species you edited by hand and non-bird wildlife are not changed.'),
      confirm: 'Re-score',
    },
    perchUnlink: {
      title: T('Unlink this folder from Perch?'),
      body: T('The perch on projectkestrel.org is not deleted; delete it there to remove it from the web. This only removes the local link, so you can upload a fresh perch from this folder.'),
      confirm: T('Unlink'),
      danger: true,
    },
    perchDiscardPartial: {
      title: T('Discard the partial upload?'),
      body: T('The unfinished perch is deleted from Perch and the local progress file is removed. Your folder is not changed.'),
      confirm: T('Discard upload'),
      danger: true,
    },
    qualityFeedbackForget: {
      title: T('Delete shared quality feedback?'),
      body: T('All the quality feedback this computer has shared is deleted, and your anonymous feedback id is reset.'),
      confirm: T('Delete feedback'),
      danger: true,
    },
    crashReportAfterCrash: {
      title: T('Kestrel closed unexpectedly'),
      body: T('The previous session crashed. Send a crash report now?'),
      confirm: T('Send report'),
      cancel: T('Not now'),
    },
    crashReportAfterUncleanExit: {
      title: T('Kestrel did not close cleanly'),
      body: T('This is sometimes caused by a system shutdown or power loss. Send a report anyway?'),
      confirm: T('Send report'),
      cancel: T('Not now'),
    },
    gpuDriverCrashes: {
      title: T('Your graphics driver keeps crashing'),
      body: T('Kestrel has closed unexpectedly {count} times in the last month because the {vendor} driver crashed while the GPU was analyzing photos. This is a problem with the graphics driver, not with your photos.\n\nYou can analyze on the CPU instead. It is slower, but it does not use the graphics driver. Or open the troubleshooting guide: updating the driver often fixes it, and it explains how to send a report if nothing helps.'),
      choices: [
        { value: 'keep', label: T('Keep using the GPU') },
        { value: 'guide', label: T('Open the guide') },
        { value: 'cpu', label: T('Use the CPU'), primary: true },
      ],
    },
    crashReportFailed: {
      title: T('Report not sent'),
      body: T('The crash report could not be sent.\n\n{error}'),
    },
    mergeDifferentFolders: {
      title: T('Can’t merge these scenes'),
      body: T('The selected scenes come from different folders. Select scenes from one folder only.'),
    },
  };

  function fill(template, params) {
    return String(template).replace(/\{(\w+)\}/g, (m, key) =>
      (params && params[key] != null) ? String(params[key]) : m);
  }

  /** The text for a message id, with placeholders filled. */
  function text(id, params) {
    const msg = MESSAGES[id];
    if (msg == null) throw new Error(`KestrelDialog: unknown message "${id}"`);
    if (typeof msg === 'string') return fill(msg, params);
    const out = {};
    for (const k of Object.keys(msg)) out[k] = typeof msg[k] === 'string' ? fill(msg[k], params) : msg[k];
    return out;
  }

  // buttons: [{ value, label, className }], left to right. Resolves the value
  // of the button used, or '' when the dialog is closed with Escape.
  function open(msg, buttons, focusIndex) {
    return new Promise(resolve => {
      const dlg = document.createElement('dialog');
      dlg.className = 'kdlg kdlg--sm kdlg--flex k-ask';
      dlg.setAttribute('aria-labelledby', 'kAskTitle');
      const body = document.createElement('div');
      body.className = 'kdlg-body';
      const title = document.createElement('h3');
      title.className = 'k-dialog-title';
      title.id = 'kAskTitle';
      title.textContent = msg.title || '';
      const p = document.createElement('p');
      p.className = 'k-ask-body';
      p.textContent = msg.body || '';
      body.append(title, p);

      const footer = document.createElement('div');
      footer.className = 'kdlg-footer';
      for (const b of buttons) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = b.className;
        btn.textContent = b.label;
        btn.addEventListener('click', () => dlg.close(b.value));
        footer.append(btn);
      }

      dlg.append(body, footer);
      // Escape fires 'cancel' and then closes with an empty returnValue.
      dlg.addEventListener('close', () => {
        dlg.remove();
        resolve(dlg.returnValue || '');
      });
      document.body.append(dlg);
      dlg.showModal();
      footer.children[focusIndex].focus();
    });
  }

  function okButton(msg) {
    return { value: 'ok', label: msg.confirm || MESSAGES.ok, className: msg.danger ? 'k-btn--danger-solid' : 'primary' };
  }

  /** Ask a yes/no question. Resolves true only when the confirm button is used. */
  async function confirm(id, params) {
    const msg = text(id, params);
    const cancel = { value: 'cancel', label: msg.cancel || MESSAGES.cancel, className: 'k-btn--quiet' };
    // Destructive questions start on Cancel so Enter never confirms them.
    return (await open(msg, [cancel, okButton(msg)], msg.danger ? 0 : 1)) === 'ok';
  }

  /** Show a message with a single OK button. Resolves when it is closed. */
  async function notice(id, params) {
    const msg = text(id, params);
    await open(msg, [okButton(msg)], 0);
  }

  /**
   * Offer several answers. The message's `choices` list ({ value, label,
   * primary }) gives the buttons, left to right; the primary one is styled and
   * focused. Resolves the chosen value, or '' when closed with Escape.
   */
  function choose(id, params) {
    const msg = text(id, params);
    const buttons = (msg.choices || []).map(c => ({ value: c.value, label: c.label, className: c.primary ? 'primary' : 'k-btn--quiet' }));
    const focus = Math.max(0, (msg.choices || []).findIndex(c => c.primary));
    return open(msg, buttons, focus);
  }

  window.KestrelDialog = { confirm, notice, choose, text, MESSAGES };
})();
