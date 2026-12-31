const moduleFilter = document.getElementById("module-filter");
const modules = document.getElementById("modules");

if (modules) {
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

  moduleFilter.addEventListener("input", () => {
    const text = moduleFilter.value.trim().toLowerCase();
    for (const row of body.rows) row.hidden = !row.dataset.name.includes(text);
  });
}

const entityFilter = document.getElementById("entity-filter");

if (entityFilter) {
  const sections = [...document.querySelectorAll(".submodule")];
  const shown = document.getElementById("shown");

  const apply = () => {
    const status = entityFilter.elements.status.value;
    const kind = entityFilter.elements.kind.value;
    const text = entityFilter.elements.text.value.trim().toLowerCase();
    let visible = 0;
    let total = 0;
    for (const section of sections) {
      let visibleHere = 0;
      for (const row of section.querySelectorAll("tbody tr")) {
        const matches = (!status || row.dataset.status === status)
          && (!kind || row.dataset.kind === kind)
          && (!text || row.dataset.name.includes(text));
        row.hidden = !matches;
        visibleHere += matches;
        total += 1;
      }
      section.hidden = visibleHere === 0;
      visible += visibleHere;
    }
    shown.textContent = `${visible.toLocaleString()} of ${total.toLocaleString()} shown`;
  };

  entityFilter.addEventListener("input", apply);
  entityFilter.addEventListener("submit", (event) => event.preventDefault());
  apply();
}
