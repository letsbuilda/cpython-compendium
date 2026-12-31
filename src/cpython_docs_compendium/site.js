const root = document.body.dataset.root;

const theme = document.getElementById("theme");
theme.value = document.documentElement.dataset.theme;
theme.addEventListener("change", () => {
  document.documentElement.dataset.theme = theme.value;
  localStorage.setItem("theme", theme.value);
});

const search = document.getElementById("search");
const results = document.getElementById("results");
let names;

const loadNames = async () => {
  names ??= fetch(`${root}search.json`).then((response) => response.json());
  return names;
};

const rank = (name, text) => {
  const lowered = name.toLowerCase();
  if (lowered === text) return 0;
  if (lowered.endsWith(`.${text}`)) return 1;
  if (lowered.startsWith(text)) return 2;
  return lowered.includes(text) ? 3 : -1;
};

const showResults = async () => {
  const text = search.value.trim().toLowerCase();
  if (text.length < 2) {
    results.hidden = true;
    return;
  }
  const matches = (await loadNames())
    .map((entry) => [rank(entry[0], text), entry])
    .filter(([score]) => score >= 0)
    .sort((first, second) => first[0] - second[0] || first[1][0].length - second[1][0].length)
    .slice(0, 40);
  results.replaceChildren(...matches.map(([, [name, kind, page]]) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = `${root}modules/${page}.html#${encodeURIComponent(name)}`;
    const label = document.createElement("code");
    label.textContent = name;
    const detail = document.createElement("small");
    detail.textContent = kind;
    link.append(label, detail);
    item.append(link);
    return item;
  }));
  if (matches.length === 0) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = "Nothing by that name";
    results.append(empty);
  }
  results.hidden = false;
};

search.addEventListener("focus", loadNames, { once: true });
search.addEventListener("input", showResults);
search.addEventListener("keydown", (event) => {
  if (event.key === "Escape") results.hidden = true;
  if (event.key === "Enter") results.querySelector("a")?.click();
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".search")) results.hidden = true;
});

const moduleFilter = document.getElementById("module-filter");
const modules = document.getElementById("modules");

if (modules && moduleFilter) {
  const rows = () => (modules.tBodies ? [...modules.tBodies[0].rows] : [...modules.children]);
  moduleFilter.addEventListener("input", () => {
    const text = moduleFilter.value.trim().toLowerCase();
    for (const row of rows()) row.hidden = !row.dataset.name.includes(text);
  });
}

if (modules?.tBodies) {
  const body = modules.tBodies[0];
  const headers = [...modules.tHead.rows[0].cells];

  const sortBy = (column, descending) => {
    const value = (row) => row.cells[column].dataset.value;
    const rows = [...body.rows].sort((first, second) => {
      const order = column === 0
        ? value(first).localeCompare(value(second))
        : Number(value(first)) - Number(value(second));
      return descending ? -order : order;
    });
    body.append(...rows);
    headers.forEach((header, index) => {
      if (index === column) header.setAttribute("aria-sort", descending ? "descending" : "ascending");
      else header.removeAttribute("aria-sort");
    });
  };

  headers.forEach((header, column) => {
    header.querySelector("button").addEventListener("click", () => {
      const current = header.getAttribute("aria-sort");
      sortBy(column, current ? current === "ascending" : column !== 0);
    });
  });
  sortBy(3, true);
}

const entityFilter = document.getElementById("entity-filter");

if (entityFilter) {
  const sections = [...document.querySelectorAll(".submodule")];
  const shown = document.getElementById("shown");
  const total = document.querySelectorAll(".entry").length;

  const apply = () => {
    const missingOnly = entityFilter.elements.status.checked;
    const kind = entityFilter.elements.kind.value;
    const text = entityFilter.elements.text.value.trim().toLowerCase();
    const filtering = missingOnly || kind || text;
    let visible = 0;
    for (const section of sections) {
      let visibleHere = 0;
      for (const entry of section.querySelectorAll(".entry")) {
        const matches = (!missingOnly || entry.dataset.status === "missing")
          && (!kind || entry.dataset.kind === kind)
          && (!text || entry.dataset.name.includes(text));
        entry.hidden = !matches;
        visibleHere += matches;
      }
      const sectionMatches = !filtering || (!kind && !text && section.dataset.status === "missing");
      section.hidden = visibleHere === 0 && !sectionMatches;
      visible += visibleHere;
    }
    shown.textContent = filtering ? `${visible.toLocaleString()} of ${total.toLocaleString()} shown` : "";
  };

  entityFilter.addEventListener("input", apply);
  entityFilter.addEventListener("submit", (event) => event.preventDefault());
}
