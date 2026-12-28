(function () {
  'use strict';

  // Fields are cut out of the text with slice() rather than built a character
  // at a time: V8 keeps `field += ch` as a rope of one-character pieces, which
  // made a 70,000-row library take about 2 GB and five seconds to parse.
  function parseRows(csvText) {
    const text = String(csvText || '');
    const n = text.length;
    const rows = [];
    let row = [];
    let parts = [];      // pieces of the current field, joined when it ends
    let segStart = 0;    // start of the run of plain characters not yet in parts
    let inQuotes = false;

    const take = (end) => { if (end > segStart) parts.push(text.slice(segStart, end)); };
    const endField = () => {
      row.push(parts.length === 0 ? '' : parts.length === 1 ? parts[0] : parts.join(''));
      parts = [];
    };

    for (let i = 0; i < n; i++) {
      const c = text.charCodeAt(i);

      if (inQuotes) {
        if (c === 34) { // "
          if (text.charCodeAt(i + 1) === 34) {
            take(i + 1); // keep one quote of the pair
            i++;
          } else {
            take(i);
            inQuotes = false;
          }
          segStart = i + 1;
        }
        continue;
      }

      if (c === 34) {
        take(i);
        inQuotes = true;
        segStart = i + 1;
      } else if (c === 44) { // ,
        take(i);
        endField();
        segStart = i + 1;
      } else if (c === 10 || c === 13) { // \n or \r (\r\n is one break)
        take(i);
        endField();
        rows.push(row);
        row = [];
        if (c === 13 && text.charCodeAt(i + 1) === 10) i++;
        segStart = i + 1;
      }
    }
    take(n);

    // Flush tail field/row when needed.
    if (parts.length > 0 || row.length > 0 || text.endsWith(',') || text.endsWith('\n') || text.endsWith('\r')) {
      endField();
      rows.push(row);
    }

    return rows;
  }

  function isRowEmpty(row) {
    return !row || row.length === 0 || row.every(cell => String(cell || '').trim() === '');
  }

  function parse(csvText, options) {
    const opts = options || {};
    const header = !!opts.header;
    const skipEmptyLines = !!opts.skipEmptyLines;
    const rows = parseRows(csvText);

    if (!header) {
      const dataRows = skipEmptyLines ? rows.filter(r => !isRowEmpty(r)) : rows;
      return { data: dataRows, meta: { fields: [] } };
    }

    if (rows.length === 0) {
      return { data: [], meta: { fields: [] } };
    }

    const fields = (rows.shift() || []).map((name, idx) => {
      const value = String(name == null ? '' : name);
      // Strip UTF-8 BOM from the first header cell when present.
      return idx === 0 ? value.replace(/^\uFEFF/, '') : value;
    });

    const data = [];
    for (const row of rows) {
      if (skipEmptyLines && isRowEmpty(row)) continue;
      const record = {};
      for (let i = 0; i < fields.length; i++) {
        record[fields[i]] = row[i] != null ? row[i] : '';
      }
      data.push(record);
    }

    return {
      data,
      meta: { fields }
    };
  }

  window.KestrelCsv = { parse };
})();
