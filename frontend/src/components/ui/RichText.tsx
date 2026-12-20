import { Fragment } from "react";

/** Minimal, safe renderer: paragraphs, line breaks, **bold**. No HTML is ever injected. */
export function RichText({ text }: { text: string }) {
  return (
    <>
      {text.split(/\n{2,}/).map((para, i) => (
        <p key={i} className={i ? "mt-2" : ""}>
          {para.split("\n").map((line, j) => (
            <Fragment key={j}>
              {j > 0 && <br />}
              {line.split(/(\*\*[^*]+\*\*)/g).map((seg, k) => seg.startsWith("**") && seg.endsWith("**") ? <strong key={k}>{seg.slice(2, -2)}</strong> : <Fragment key={k}>{seg}</Fragment>)}
            </Fragment>
          ))}
        </p>
      ))}
    </>
  );
}
