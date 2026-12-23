import { useLibrarySync } from "./api/queries";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { LibraryPanel } from "./components/LibraryPanel";
import { MapPanel } from "./components/MapPanel";
import { Reader } from "./components/Reader";
import { SidePanel } from "./components/SidePanel";
import { TopBar } from "./components/TopBar";

/**
 * Three panels: the library on the left, the map in the middle, and questions,
 * search and details on the right. On a narrow screen they stack and the page
 * scrolls; from 1024px up they sit side by side and each scrolls on its own.
 *
 * Each panel is held to the width of its column (`min-w-0 grid-cols-1`).
 * Without that, one long title that cannot wrap widens its panel past the
 * edge of the window.
 */
export function App() {
  useLibrarySync();

  return (
    <div className="flex min-h-dvh flex-col lg:h-dvh">
      <TopBar />
      <main className="grid min-h-0 flex-1 grid-cols-1 gap-px bg-line lg:grid-cols-[17rem_minmax(0,1fr)_25rem] xl:grid-cols-[19rem_minmax(0,1fr)_28rem]">
        <div className="grid max-h-[28rem] min-h-0 min-w-0 grid-cols-1 lg:max-h-none">
          <ErrorBoundary name="library">
            <LibraryPanel />
          </ErrorBoundary>
        </div>
        <div className="grid h-[32rem] min-h-0 min-w-0 grid-cols-1 lg:h-auto">
          <ErrorBoundary name="map">
            <MapPanel />
          </ErrorBoundary>
        </div>
        <div className="grid h-[40rem] min-h-0 min-w-0 grid-cols-1 lg:h-auto">
          <ErrorBoundary name="side panel">
            <SidePanel />
          </ErrorBoundary>
        </div>
      </main>
      <ErrorBoundary name="reader">
        <Reader />
      </ErrorBoundary>
    </div>
  );
}
