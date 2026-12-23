import { lazy, Suspense } from "react";

import type { MarkdownProps } from "./MarkdownRenderer";

// The markdown parser is a large share of the bundle and nothing on the first
// screen needs it, so it loads on first use. Until then the text shows as typed.
const Renderer = lazy(() => import("./MarkdownRenderer"));

export function Markdown(props: MarkdownProps) {
  return (
    <Suspense fallback={<div className="prose-doc whitespace-pre-wrap">{props.children}</div>}>
      <Renderer {...props} />
    </Suspense>
  );
}
