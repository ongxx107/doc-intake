import { TriangleAlert } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "./ui";

interface Props {
  /** What this part of the page is called, for the message. */
  name: string;
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * Contains a rendering failure to the panel it happened in, so a bug in one
 * part of the page leaves the others usable. "Try again" renders the panel
 * afresh; whatever it had loaded is still in the query cache.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`The ${this.props.name} failed to render`, error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    return (
      <div
        role="alert"
        className="flex min-h-0 flex-col items-center justify-center bg-surface px-6 py-10 text-center"
      >
        <TriangleAlert aria-hidden className="mb-3 size-7 text-warning" />
        <p className="font-medium">The {this.props.name} could not be shown</p>
        <p className="mt-1 max-w-xs text-[13px] break-words text-ink-2">{error.message}</p>
        <Button size="sm" className="mt-4" onClick={() => this.setState({ error: null })}>
          Try again
        </Button>
      </div>
    );
  }
}
