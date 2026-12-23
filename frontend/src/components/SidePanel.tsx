import { cx } from "../lib/cx";
import { useUi, type Tab } from "../store";
import { AskTab } from "./AskTab";
import { DetailsTab } from "./DetailsTab";
import { SearchTab } from "./SearchTab";

const TABS: { value: Tab; label: string }[] = [
  { value: "ask", label: "Ask" },
  { value: "search", label: "Search" },
  { value: "details", label: "Details" },
];

export function SidePanel() {
  const tab = useUi((state) => state.tab);
  const setTab = useUi((state) => state.setTab);

  return (
    <section aria-label="Ask, search and details" className="flex min-h-0 flex-col bg-surface">
      <div role="tablist" className="flex gap-1 border-b border-line px-3 pt-2">
        {TABS.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            id={`tab-${item.value}`}
            aria-selected={tab === item.value}
            aria-controls={`panel-${item.value}`}
            onClick={() => setTab(item.value)}
            className={cx(
              "-mb-px border-b-2 px-2.5 pb-2 text-[13px] font-medium transition-colors",
              tab === item.value
                ? "border-ink text-ink"
                : "border-transparent text-ink-2 hover:text-ink",
            )}
          >
            {item.label}
          </button>
        ))}
      </div>
      {/* Every panel stays mounted, so a search or a half-typed question survives a tab switch. */}
      {TABS.map((item) => (
        <div
          key={item.value}
          role="tabpanel"
          id={`panel-${item.value}`}
          aria-labelledby={`tab-${item.value}`}
          hidden={tab !== item.value}
          className="scroll-quiet min-h-0 flex-1 overflow-y-auto px-4 pt-4 pb-4 data-[ask]:pb-0"
          data-ask={item.value === "ask" || undefined}
        >
          {item.value === "ask" ? <AskTab /> : item.value === "search" ? <SearchTab /> : <DetailsTab />}
        </div>
      ))}
    </section>
  );
}
