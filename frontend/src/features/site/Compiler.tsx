import { Play, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { area, Page, SimNote } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/primitives";
import { usePageContext } from "@/lib/usePageContext";

const SAMPLES: Record<string, string> = {
  "Hello, world": `console.log("Hello from the Techsnap-inspired compiler!");`,
  "Fibonacci": `function fib(n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }\nfor (let i = 0; i < 10; i++) console.log("fib(" + i + ") =", fib(i));`,
  "Array methods": `const nums = [3, 1, 4, 1, 5, 9, 2, 6];\nconsole.log("sorted:", [...nums].sort((a, b) => a - b));\nconsole.log("sum:", nums.reduce((a, b) => a + b, 0));\nconsole.log("unique:", [...new Set(nums)]);`,
  "Infinite loop (gets stopped)": `while (true) {}`,
};
const WORKER = `onmessage = (e) => {
  const out = [];
  const fmt = (a) => typeof a === "string" ? a : (() => { try { return JSON.stringify(a); } catch { return String(a); } })();
  const console = { log: (...a) => out.push(a.map(fmt).join(" ")), error: (...a) => out.push("error: " + a.map(fmt).join(" ")) };
  try { new Function("console", e.data)(console); postMessage({ out, ok: true }); }
  catch (err) { postMessage({ out, ok: false, error: String(err && err.message || err) }); }
};`;
const LIMIT_MS = 3000;

export function Compiler() {
  usePageContext("compiler");
  const [lang, setLang] = useState("javascript");
  const [code, setCode] = useState(SAMPLES["Hello, world"]);
  const [out, setOut] = useState<{ text: string; kind: "ok" | "error" | "info" } | null>(null);
  const [running, setRunning] = useState(false);
  const worker = useRef<Worker | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const stop = () => { worker.current?.terminate(); worker.current = null; window.clearTimeout(timer.current); setRunning(false); };
  useEffect(() => stop, []);

  function run() {
    stop(); setOut(null); setRunning(true);
    const url = URL.createObjectURL(new Blob([WORKER], { type: "text/javascript" }));
    const w = new Worker(url); worker.current = w;
    w.onmessage = e => { const { out: lines, ok, error } = e.data as { out: string[]; ok: boolean; error?: string }; setOut({ text: [...lines, ...(ok ? [] : ["Error: " + error])].join("\n") || "(no output)", kind: ok ? "ok" : "error" }); stop(); URL.revokeObjectURL(url); };
    w.onerror = e => { setOut({ text: "Error: " + e.message, kind: "error" }); stop(); URL.revokeObjectURL(url); };
    timer.current = window.setTimeout(() => { stop(); URL.revokeObjectURL(url); setOut({ text: `Stopped: the program ran longer than ${LIMIT_MS / 1000} seconds.`, kind: "error" }); }, LIMIT_MS);
    w.postMessage(code);
  }
  return (
    <Page title="Online compiler" intro="Write and run code in a sandbox. JavaScript runs in a Web Worker in your own browser: no DOM, no network access from your code to this site." actions={<SimNote>Only JavaScript is available in this demo.</SimNote>}>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <label className="sr-only" htmlFor="lang">Language</label>
        <select id="lang" value={lang} onChange={e => setLang(e.target.value)} className="h-11 max-w-full rounded-sm bg-surface-high border border-outline-strong px-3 font-semibold">
          <option value="javascript">JavaScript</option>
          <option value="python" disabled>Python (not built: needs a server sandbox)</option><option value="java" disabled>Java (not built)</option><option value="cpp" disabled>C++ (not built)</option>
        </select>
        <label className="sr-only" htmlFor="sample">Examples</label>
        <select id="sample" onChange={e => { if (e.target.value) setCode(SAMPLES[e.target.value]); e.target.value = ""; }} defaultValue="" className="h-11 max-w-full rounded-sm bg-surface-high border border-outline-strong px-3">
          <option value="">Load an example…</option>{Object.keys(SAMPLES).map(k => <option key={k}>{k}</option>)}
        </select>
        <div className="ml-auto flex gap-2">
          {running ? <Button variant="danger" onClick={stop}><Square size={16} /> Stop</Button> : <Button onClick={run}><Play size={16} /> Run</Button>}
        </div>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <label className="grid gap-1 text-sm font-semibold">Code
          <textarea value={code} onChange={e => setCode(e.target.value)} spellCheck={false} className={area + " font-mono text-sm min-h-[340px] resize-y leading-6"} aria-label="Code editor" /></label>
        <div className="grid gap-1 text-sm font-semibold">Output
          <Card className={"p-4 min-h-[340px] font-mono text-sm whitespace-pre-wrap " + (out?.kind === "error" ? "text-danger" : "")} role="region" aria-live="polite" aria-label="Output">
            {running ? "Running…" : out ? out.text : <span className="text-on-surface-muted">Press Run to see output here.</span>}</Card></div>
      </div>
    </Page>
  );
}
