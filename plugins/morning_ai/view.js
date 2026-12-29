// Sub-app a schermo intero: MorningAI Core (Mazzo · Progetti · Libreria · Sistema)
export async function mount(container, host) {
  const TABS = [
    { id: "mazzo", label: "Mazzo" },
    { id: "progetti", label: "Progetti" },
    { id: "libreria", label: "Libreria" },
    { id: "sistema", label: "Sistema" },
  ];
  const validIds = new Set(TABS.map((t) => t.id));
  let curTab = validIds.has(host.initialTab) ? host.initialTab : "mazzo";

  host.setHeaderAction(`<button class="btn sm primary">+ Secchio</button>`, () => {
    host.openSubView("bucket");
  });

  function showTab(tabId, fromRouter = false) {
    if (!validIds.has(tabId)) tabId = "mazzo";
    curTab = tabId;
    if (!fromRouter) host.syncTabUrl(curTab, false);
    host.setNav(TABS, curTab, (next) => showTab(next, false));

    if (curTab === "mazzo") {
      host.mountLegacyView("deck");
    } else if (curTab === "progetti") {
      host.mountLegacyView("projects");
    } else if (curTab === "libreria") {
      host.mountLegacyView("more", "libreria");
    } else if (curTab === "sistema") {
      host.mountLegacyView("more", "sistema");
    }
  }

  host.registerTabHandler(async (tabId) => showTab(tabId, true));
  host.syncTabUrl(curTab, true);
  showTab(curTab, true);
}
