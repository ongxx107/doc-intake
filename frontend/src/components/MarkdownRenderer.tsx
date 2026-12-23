import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export interface MarkdownProps {
  children: string;
  /** Called when a citation link ("#source-2") is clicked. */
  onCitation?: (index: number) => void;
}

/**
 * Renders markdown from documents and from the model.
 *
 * Both are untrusted, so raw HTML is not rendered: react-markdown drops it
 * unless a plugin opts in, and none does.
 */
export default function MarkdownRenderer({ children, onCitation }: MarkdownProps) {
  return (
    <div className="prose-doc">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          table: ({ children }) => (
            <div className="table-scroll">
              <table>{children}</table>
            </div>
          ),
          a: ({ href, children }) => {
            const citation = href?.match(/^#source-(\d+)$/);
            if (citation) {
              const index = Number(citation[1]);
              return (
                <button
                  type="button"
                  onClick={() => onCitation?.(index)}
                  aria-label={`Source ${index}`}
                  className="mx-0.5 inline-flex h-[1.35em] min-w-[1.35em] items-center justify-center rounded bg-surface-2 px-1 align-baseline text-[0.8em] font-semibold tabular-nums hover:bg-line-2"
                >
                  {index}
                </button>
              );
            }
            return (
              <a href={href} target="_blank" rel="noreferrer noopener">
                {children}
              </a>
            );
          },
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  );
}
