"use client";

import { useId, useState } from "react";
import { GLOSSARY, type TermKey } from "@/lib/glossary";

/** A word with a dotted underline that shows its plain-language meaning on hover, keyboard focus or tap. */
export function Term({ k, children, align = "center" }: { k: TermKey; children?: React.ReactNode; align?: "center" | "start" | "end" }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const g = GLOSSARY[k];
  const place = align === "end" ? "right-0" : align === "start" ? "left-0" : "left-1/2 -translate-x-1/2";
  return (
    <span className="relative inline" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" aria-describedby={id} onFocus={() => setOpen(true)} onBlur={() => { setOpen(false); setPinned(false); }}
        onClick={() => setPinned((p) => !p)} onKeyDown={(e) => { if (e.key === "Escape") { setOpen(false); setPinned(false); } }}
        style={{ textTransform: "inherit", letterSpacing: "inherit" }}
        className="cursor-help underline decoration-dotted decoration-muted underline-offset-4 hover:decoration-accent focus:outline-none focus-visible:decoration-accent">
        {children ?? g.term}
      </button>
      <span className={`absolute top-full z-30 w-72 max-w-[calc(100vw-2rem)] pt-2 ${place} ${open || pinned ? "block" : "hidden"}`}>
        <span id={id} role="tooltip"
          className="block rounded-xl border border-border bg-card p-3 text-left text-xs font-normal normal-case leading-relaxed tracking-normal text-foreground shadow-lg">
          <b className="block text-[13px]">{g.term}</b>
          <span className="mt-1 block">{g.simple}</span>
          {"example" in g && g.example && <span className="mt-1.5 block text-muted">Example: {g.example}</span>}
        </span>
      </span>
    </span>
  );
}
