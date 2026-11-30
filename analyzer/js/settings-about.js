// Settings > About: which release this is, and thanks to the open-source
// projects Kestrel is built on. Project names, people and licence names stay
// in English (they are names); what each project does is translated.
(function () {
  'use strict';

  const TEXT = {
    title: T('About'),
    intro: T('Project Kestrel is free and open source. It runs on your computer, and your photos stay there unless you choose to share them or use Cloud Compute.'),
    version: T('Version'),
    analysis: T('Analysis version'),
    system: T('System'),
    copy: T('Copy version info'),
    copied: T('Version info copied.'),
    copyFailed: T('Could not copy. Select the text and copy it instead.'),
    website: T('Website'),
    source: T('Source code'),
    licence: T('Licence: AGPLv3'),
    thanksTitle: T('Thank you'),
    thanks: T('Kestrel stands on the work of researchers and developers who chose to share what they made. Every photo Kestrel looks at passes through their models and code. Thank you to all of them, and to everyone who reports bugs, translates and suggests ideas.'),
    models: T('Models'),
    data: T('Bird names and data'),
    software: T('Software'),
    notices: T('Full licence texts and citations ship with the app, in each model folder\'s NOTICES.md.'),
    unknown: T('Unknown'),
  };

  const SITE = 'https://projectkestrel.org';
  const REPO = 'https://github.com/SanjaySoniLV/ProjectKestrel';

  // What ships in the app. Keep in step with requirements*.txt and models/*/NOTICES.md.
  const CREDITS = {
    models: [
      { name: 'MegaDetector', by: 'Dan Morris; Microsoft AI for Earth', licence: 'MIT', url: 'https://github.com/agentmorris/MegaDetector', what: T('Finds the animals in each photo.') },
      { name: 'SAM-HQ (Light HQ-SAM)', by: 'SysCV, ETH Zürich', licence: 'Apache-2.0', url: 'https://github.com/SysCV/sam-hq', what: T('Outlines each bird so its sharpness can be judged on the bird, not the background.') },
      { name: 'MobileSAM (TinyViT encoder)', by: 'Chaoning Zhang et al.', licence: 'Apache-2.0', url: 'https://github.com/ChaoningZhang/MobileSAM', what: T('The small, fast image encoder inside Light HQ-SAM.') },
      { name: 'BioCLIP 2', by: 'Imageomics Institute', licence: 'MIT', url: 'https://huggingface.co/imageomics/bioclip-2', what: T('Identifies the species of each bird.') },
      { name: 'SigLIP 2', by: 'Google Research', licence: 'Apache-2.0', url: 'https://github.com/google-research/big_vision', what: T('Scores how sharp each photo is, and powers search.') },
      { name: 'Kestrel quality model', by: 'Project Kestrel LLC', licence: 'AGPLv3', url: REPO, what: T('The original sharpness model, trained for Kestrel.') },
    ],
    data: [
      { name: 'IOC World Bird List', by: 'Frank Gill, David Donsker, Pamela Rasmussen', licence: 'CC BY 3.0', url: 'https://www.worldbirdnames.org/', what: T('The names, families and ranges of the world\'s birds, and their names in other languages.') },
      { name: 'IBP-AOS alpha codes', by: 'Peter Pyle, David DeSante, The Institute for Bird Populations', licence: '', url: 'https://www.birdpop.org/', what: T('Four-letter banding codes for finding a species quickly.') },
    ],
    software: [
      { name: 'ONNX Runtime', by: 'Microsoft', licence: 'MIT', url: 'https://onnxruntime.ai/', what: T('Runs the models on your computer\'s processor or graphics card.') },
      { name: 'pywebview', by: 'Roman Sirokov and contributors', licence: 'BSD-3-Clause', url: 'https://pywebview.flowrl.com/', what: T('The app window.') },
      { name: 'rawpy and LibRaw', by: 'Maik Riechert; LibRaw LLC', licence: 'MIT; LGPL-2.1 / CDDL-1.0', url: 'https://github.com/letmaik/rawpy', what: T('Opens RAW files from hundreds of cameras.') },
      { name: 'OpenCV', by: 'OpenCV team', licence: 'Apache-2.0', url: 'https://opencv.org/', what: T('Image processing.') },
      { name: 'Pillow', by: 'Jeffrey A. Clark and contributors', licence: 'MIT-CMU', url: 'https://python-pillow.github.io/', what: T('Reads and writes images.') },
      { name: 'NumPy', by: 'NumPy developers', licence: 'BSD-3-Clause', url: 'https://numpy.org/', what: T('Fast calculations behind every analysis.') },
      { name: 'pandas', by: 'pandas development team', licence: 'BSD-3-Clause', url: 'https://pandas.pydata.org/', what: T('Keeps each folder\'s analysis results.') },
      { name: 'pyexiv2 and Exiv2', by: 'LeoHsiao; Exiv2 team', licence: 'GPL-3.0; GPL-2.0-or-later', url: 'https://exiv2.org/', what: T('Writes star ratings and labels into your photos\' metadata.') },
      { name: 'ExifRead', by: 'ExifRead contributors', licence: 'BSD-3-Clause', url: 'https://github.com/ianare/exif-py', what: T('Reads camera settings and capture times.') },
      { name: 'Requests', by: 'Python Software Foundation', licence: 'Apache-2.0', url: 'https://requests.readthedocs.io/', what: T('Talks to Kestrel\'s online services when you use them.') },
      { name: 'keyring', by: 'Jason R. Coombs', licence: 'MIT', url: 'https://github.com/jaraco/keyring', what: T('Keeps your sign-in safe in your system\'s password store.') },
      { name: 'PyObjC', by: 'Ronald Oussoren', licence: 'MIT', url: 'https://github.com/ronaldoussoren/pyobjc', what: T('Connects Kestrel to macOS.') },
      { name: 'PyInstaller', by: 'PyInstaller development team', licence: 'GPL-2.0 with bootloader exception', url: 'https://pyinstaller.org/', what: T('Packages Kestrel into an app you can install.') },
      { name: 'Python', by: 'Python Software Foundation', licence: 'PSF-2.0', url: 'https://www.python.org/', what: T('The language Kestrel is written in.') },
    ],
  };

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }

  function openLink(url) {
    const api = window.pywebview?.api;
    if (api?.open_url) {
      api.open_url(url).catch(e => console.warn('[about] could not open link:', e));
    } else {
      window.open(url, '_blank', 'noopener');
    }
  }

  function link(label, url, cls) {
    const a = node('a', cls || 'about-link', label);
    a.href = url;
    a.addEventListener('click', (e) => { e.preventDefault(); openLink(url); });
    return a;
  }

  /** "Arctic Tern (FP 3) 7.3.0.0" → { name: 'Arctic Tern (FP 3)', number: '7.3.0' }. */
  function splitVersion(label) {
    const m = /^(.*?)\s*(\d+(?:\.\d+)+)$/.exec(String(label || '').trim());
    if (!m) return { name: String(label || '').trim(), number: '' };
    const parts = m[2].split('.');
    return { name: m[1], number: parts.slice(0, 3).join('.') };
  }

  function infoRow(label, valueId) {
    const row = node('div', 'k-row');
    const v = node('span', 'settings-value', '—');
    v.id = valueId;
    row.append(node('div', 'k-row-label', label), v);
    return row;
  }

  function creditList(title, items) {
    const sec = node('section', 'about-group');
    sec.appendChild(node('h5', 'about-group-title', title));
    const list = node('ul', 'about-credits');
    for (const c of items) {
      const li = node('li', 'about-credit');
      const head = node('div', 'about-credit-head');
      head.appendChild(link(c.name, c.url, 'about-credit-name'));
      if (c.licence) head.appendChild(node('span', 'k-pill about-credit-licence', c.licence));
      li.append(head, node('div', 'about-credit-what', c.what), node('div', 'about-credit-by', c.by));
      list.appendChild(li);
    }
    sec.appendChild(list);
    return sec;
  }

  function buildPane() {
    const pane = document.getElementById('aboutPane');
    if (!pane) return;
    const header = node('div', 'about-header');
    const name = node('div', 'about-app-name', 'Project Kestrel');
    name.id = 'aboutAppName';
    const release = node('div', 'about-release');
    release.id = 'aboutRelease';
    header.append(name, release);

    const links = node('div', 'about-links');
    links.append(link(TEXT.website, SITE), link(TEXT.source, REPO), link(TEXT.licence, REPO + '/blob/main/LICENSE'));
    const copy = node('button', 'k-btn--sm', TEXT.copy);
    copy.type = 'button';
    copy.addEventListener('click', () => { void copyInfo(); });

    const thanks = node('section', 'about-thanks');
    thanks.append(node('h5', 'about-group-title', TEXT.thanksTitle), node('p', 'settings-pane-intro', TEXT.thanks));

    pane.append(
      node('h4', 'settings-pane-title', TEXT.title),
      header,
      node('p', 'settings-pane-intro', TEXT.intro),
      infoRow(TEXT.version, 'aboutVersion'),
      infoRow(TEXT.analysis, 'aboutAnalysisVersion'),
      infoRow(TEXT.system, 'aboutSystem'),
      links, copy, thanks,
      creditList(TEXT.models, CREDITS.models),
      creditList(TEXT.data, CREDITS.data),
      creditList(TEXT.software, CREDITS.software),
      node('p', 'about-notices', TEXT.notices),
    );
  }

  const PLATFORM_NAMES = { windows: 'Windows', macos: 'macOS', linux: 'Linux' };
  let info = null;

  async function load() {
    const api = window.pywebview?.api;
    const out = { app: '', analysis: '', platform: '' };
    try {
      const [app, analysis, platform] = await Promise.all([
        api?.get_app_version?.(), api?.get_pipeline_version?.(), api?.get_platform_info?.(),
      ]);
      out.app = app?.version && app.version !== 'unknown' ? app.version : '';
      out.analysis = analysis?.version && analysis.version !== 'unknown' ? analysis.version : '';
      out.platform = PLATFORM_NAMES[platform?.platform] || '';
    } catch (e) {
      console.warn('[about] version info unavailable:', e);
    }
    return out;
  }

  function render(i) {
    const v = splitVersion(i.app);
    const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text || TEXT.unknown; };
    set('aboutVersion', v.number ? 'v' + v.number : '');
    set('aboutAnalysisVersion', i.analysis);
    set('aboutSystem', i.platform);
    const rel = document.getElementById('aboutRelease');
    if (rel) rel.textContent = v.name;
  }

  /** Called whenever Settings opens; the bridge answers are cached after the first. */
  async function open() {
    if (!info) info = await load();
    render(info);
  }

  async function copyInfo() {
    const i = info || await load();
    const text = [
      'Project Kestrel ' + (i.app || 'unknown'),
      'Analysis version ' + (i.analysis || 'unknown'),
      i.platform || 'unknown',
      navigator.userAgent,
    ].join('\n');
    try {
      await navigator.clipboard.writeText(text);
      showToast(TEXT.copied);
    } catch (e) {
      console.warn('[about] clipboard unavailable:', e);
      showToast(TEXT.copyFailed, 5000);
    }
  }

  buildPane();
  window.KestrelAboutSettings = { open, splitVersion, CREDITS };
})();
