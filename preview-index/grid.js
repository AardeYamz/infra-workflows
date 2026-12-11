// The PR previews table: reads prs.json and builds the AG Grid. Loaded by index.html; action.yml copies both beside prs.json.
addEventListener('DOMContentLoaded', async () => {
  const rows = await fetch('prs.json', { cache: 'no-store' }).then(r => r.json()).catch(() => []);
  const link = (href, text) => { const a = document.createElement('a'); a.href = href; a.textContent = text; return a; };
  const api = agGrid.createGrid(document.getElementById('grid'), {
    theme: agGrid.themeQuartz.withParams({ accentColor: getComputedStyle(document.documentElement).getPropertyValue('--md-sys-color-primary').trim() || undefined }),
    rowData: rows,
    domLayout: rows.length > 10 ? 'normal' : 'autoHeight',
    defaultColDef: { sortable: true, filter: true, resizable: true },
    suppressDragLeaveHidesColumns: true,
    overlayNoRowsTemplate: 'No open pull requests.',
    initialState: { sort: { sortModel: [{ colId: 'number', sort: 'desc' }] } },
    columnDefs: [
      { field: 'number', headerName: '#', width: 90, filter: 'agNumberColumnFilter', cellRenderer: p => link(p.data.preview, `#${p.value}`) },
      { field: 'title', flex: 3, minWidth: 220, cellRenderer: p => link(p.data.url, p.value) },
      { field: 'author', flex: 1, minWidth: 110 },
      { field: 'branch', flex: 2, minWidth: 160 },
      { field: 'draft', headerName: 'Draft', width: 100, valueFormatter: p => (p.value ? 'Draft' : '') },
      { field: 'sha', headerName: 'Commit', width: 110, cellStyle: { fontFamily: 'var(--yl-mono, monospace)' } },
      { field: 'updated', headerName: 'Updated', flex: 1, minWidth: 150, filter: 'agDateColumnFilter', valueFormatter: p => new Date(p.value).toLocaleString() },
    ],
  });
  api.sizeColumnsToFit();
});
