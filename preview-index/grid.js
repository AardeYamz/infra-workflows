// The PR previews table: reads prs.json and builds the AG Grid. Loaded by index.html; action.yml copies both beside prs.json.
// The grid fills its container (index.html sizes that to the window) and flex columns refit it on every window resize.
// Colours are yl-theme tokens passed as var() values, so the theme toggle repaints the grid without a reload.
addEventListener("DOMContentLoaded", async () => {
  const rows = await fetch("prs.json", { cache: "no-store" })
    .then((r) => r.json())
    .catch(() => []);
  const link = (href, text) => {
    const a = document.createElement("a");
    a.href = href;
    a.textContent = text;
    return a;
  };

  // The most actionable state first: draft, then a merge that conflicts, then reviews, then a merge that is blocked.
  const stateOf = (d) => {
    if (d.draft) return { tone: "draft", label: "Draft" };
    if (d.merge === "DIRTY")
      return {
        tone: "blocked",
        label: "Blocked",
        why: "Merge conflicts with the base branch",
      };
    if (d.review === "CHANGES_REQUESTED")
      return { tone: "blocked", label: "Changes requested" };
    if (d.requests > 0) return { tone: "requested", label: "Review requested" };
    if (d.merge === "BLOCKED")
      return {
        tone: "blocked",
        label: "Blocked",
        why: "A required check or review is missing",
      };
    return { tone: "open", label: "Open" };
  };
  const badge = (d) => {
    const { tone, label, why } = stateOf(d);
    const span = document.createElement("span");
    span.className = `pr-state pr-state--${tone}`;
    span.textContent = label;
    if (why) span.title = why;
    return span;
  };

  // Which columns show: a row of checkboxes above the grid. Author is off by default (mostly one person); the choice is
  // remembered in this browser.
  const KEY = "pr-previews-columns";
  const OFF_BY_DEFAULT = ["author"];
  const load = () => {
    try {
      return JSON.parse(localStorage.getItem(KEY));
    } catch {
      return null;
    }
  };
  const save = (hidden) => {
    try {
      localStorage.setItem(KEY, JSON.stringify(hidden));
    } catch {
      /* private window: not remembered */
    }
  };
  const saved = load();
  const hidden = new Set(Array.isArray(saved) ? saved : OFF_BY_DEFAULT);

  const api = agGrid.createGrid(document.getElementById("grid"), {
    theme: agGrid.themeQuartz.withParams({
      accentColor: "var(--md-sys-color-primary)",
      backgroundColor: "var(--md-sys-color-surface-container)",
      dataBackgroundColor: "var(--md-sys-color-surface-container)",
      foregroundColor: "var(--md-sys-color-on-surface)",
      textColor: "var(--md-sys-color-on-surface)",
      subtleTextColor: "var(--md-sys-color-on-surface-variant)",
      borderColor: "var(--md-sys-color-outline)",
      wrapperBorder: "1px solid var(--md-sys-color-outline)",
      wrapperBorderRadius: "var(--md-sys-shape-corner-medium)",
      headerBackgroundColor: "var(--md-sys-color-surface-container-high)",
      headerTextColor: "var(--md-sys-color-on-surface-variant)",
      headerFontWeight: 600,
      rowHoverColor:
        "color-mix(in srgb, var(--md-sys-color-primary) 10%, transparent)",
      selectedRowBackgroundColor:
        "color-mix(in srgb, var(--md-sys-color-primary) 16%, transparent)",
      inputBackgroundColor: "var(--md-sys-color-surface)",
      inputBorder: "1px solid var(--md-sys-color-outline)",
      menuBackgroundColor: "var(--md-sys-color-surface-container-high)",
      fontFamily: "var(--yl-font, system-ui)",
      browserColorScheme: "inherit",
    }),
    rowData: rows,
    domLayout: "normal",
    defaultColDef: { sortable: true, filter: true, resizable: true },
    suppressDragLeaveHidesColumns: true,
    // Short columns fit their content (header included); title and branch share the rest.
    onFirstDataRendered: (e) =>
      e.api.autoSizeColumns(["number", "author", "state", "sha", "updated"]),
    overlayNoRowsTemplate: "No open pull requests.",
    initialState: { sort: { sortModel: [{ colId: "number", sort: "desc" }] } },
    columnDefs: [
      {
        field: "number",
        headerName: "#",
        minWidth: 70,
        filter: "agNumberColumnFilter",
        cellRenderer: (p) => link(p.data.preview, `#${p.value}`),
      },
      {
        field: "title",
        flex: 3,
        minWidth: 200,
        cellRenderer: (p) => link(p.data.url, p.value),
      },
      { field: "author", minWidth: 90 },
      { field: "branch", flex: 2, minWidth: 160 },
      {
        colId: "state",
        headerName: "State",
        minWidth: 90,
        valueGetter: (p) => stateOf(p.data).label,
        filterValueGetter: (p) => stateOf(p.data).label,
        cellRenderer: (p) => badge(p.data),
      },
      {
        field: "sha",
        headerName: "Commit",
        minWidth: 90,
        sortable: false,
        cellStyle: { fontFamily: "var(--yl-mono, monospace)" },
      },
      {
        field: "updated",
        headerName: "Updated",
        minWidth: 150,
        filter: "agDateColumnFilter",
        valueFormatter: (p) => new Date(p.value).toLocaleString(),
      },
    ],
  });

  const picker = document.getElementById("columns");
  for (const col of api.getColumns()) {
    const id = col.getColId();
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = !hidden.has(id);
    box.addEventListener("change", () => {
      box.checked ? hidden.delete(id) : hidden.add(id);
      api.setColumnsVisible([id], box.checked);
      save([...hidden]);
    });
    label.append(box, " ", col.getColDef().headerName ?? id);
    picker.append(label);
  }
  api.setColumnsVisible([...hidden], false);
});
