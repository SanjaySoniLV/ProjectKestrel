// Explains why a picked folder couldn't be added. The bridge's list_subfolders
// returns a `reason` code (folder_inspector.root_access_problem) when it can't
// use a path; without this the folder just looks empty.
(function () {
  'use strict';

  const MESSAGES = {
    file: T('"{name}" is a single file, not a folder. Choose the folder that holds your photos instead.'),
    permission: T('Kestrel isn\'t allowed to read "{name}". On a Mac, open System Settings > Privacy & Security > Files & Folders (or Full Disk Access), allow Project Kestrel, then add the folder again.'),
    missing: T('"{name}" can\'t be found. It may have been moved or renamed, or its drive is no longer connected.'),
    not_folder: T('Kestrel couldn\'t open "{name}" because it isn\'t a folder.'),
    unreadable: T('Kestrel couldn\'t read "{name}". Check that the drive is connected and try again.'),
  };

  function folderName(path) {
    const parts = String(path || '').split(/[\\/]+/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : String(path || '');
  }

  // Returns the message for a reason code, or '' when there is nothing to say.
  function message(path, reason) {
    const template = MESSAGES[reason];
    return template ? template.replace('{name}', folderName(path)) : '';
  }

  function explain(path, reason) {
    const text = message(path, reason);
    if (text && typeof showToast === 'function') showToast(text, 12000);
    return text;
  }

  window.KestrelFolderAccess = { message, explain };
})();
