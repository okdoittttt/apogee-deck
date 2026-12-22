"use client";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { panelBounds, savedPanelRatio } from "@/lib/documentPanelWidth";

const STORAGE_KEY = "document-panel-width-ratio";

export function DocumentPanelFrame({ edited, children }: { edited: boolean; children: ReactNode }) {
  const frame = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: number; x: number; width: number; raf: number } | null>(null);
  const [available, setAvailable] = useState(0);
  const [ratio, setRatio] = useState<number | null>(null);
  const [draft, setDraft] = useState<number | null>(null);

  useLayoutEffect(() => {
    const container = frame.current!.parentElement!;
    const desktop = window.matchMedia("(min-width: 768px)");
    function measure() {
      const width = desktop.matches ? container.clientWidth : 0;
      if (width <= 680) cancel();
      setAvailable(width);
    }
    measure();
    try {
      setRatio(savedPanelRatio(localStorage.getItem(STORAGE_KEY)));
    } catch { /* Storage can be disabled. */ }
    const observer = new ResizeObserver(measure);
    observer.observe(container);
    desktop.addEventListener("change", measure);
    window.addEventListener("blur", cancel);
    return () => {
      observer.disconnect();
      desktop.removeEventListener("change", measure);
      window.removeEventListener("blur", cancel);
      if (drag.current) cancelAnimationFrame(drag.current.raf);
    };
  }, []);

  const dragging = draft !== null;
  useEffect(() => {
    if (!dragging) return;
    const previous = document.body.style.userSelect;
    document.body.style.userSelect = "none";
    return () => { document.body.style.userSelect = previous; };
  }, [dragging]);

  const { min, max } = panelBounds(available);
  const clamp = (value: number) => Math.max(min, Math.min(max, value));
  const initial = edited ? Math.min(640, windowWidth() * 0.45) : Math.min(600, windowWidth() * 0.42);
  const width = clamp(draft ?? (ratio === null ? initial : available * ratio));

  function cancel() {
    if (drag.current) cancelAnimationFrame(drag.current.raf);
    drag.current = null;
    setDraft(null);
  }

  function commit(value: number) {
    const next = clamp(value) / available;
    setRatio(next);
    try { localStorage.setItem(STORAGE_KEY, String(next)); } catch { /* In-memory preference remains. */ }
    cancel();
  }

  return (
    <div ref={frame} className="contents md:relative md:flex md:shrink-0" style={{ width }}>
      {available > 680 && (
        <div
          role="separator" tabIndex={0} aria-label="문서 패널 너비" aria-orientation="vertical"
          aria-controls="document-panel-content" aria-valuemin={Math.round(min)} aria-valuemax={Math.round(max)}
          aria-valuenow={Math.round(width)} aria-valuetext={`${Math.round(width)}픽셀`}
          className="group absolute inset-y-0 left-0 z-20 w-2.5 -translate-x-1/2 touch-none cursor-col-resize outline-none"
          onPointerDown={(event) => {
            if (!event.isPrimary || event.button !== 0 || drag.current) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            drag.current = { id: event.pointerId, x: event.clientX, width, raf: 0 };
            setDraft(width);
          }}
          onPointerMove={(event) => {
            const active = drag.current;
            if (!active || active.id !== event.pointerId) return;
            cancelAnimationFrame(active.raf);
            const next = active.width + active.x - event.clientX;
            active.raf = requestAnimationFrame(() => setDraft(next));
          }}
          onPointerUp={(event) => {
            const active = drag.current;
            if (active?.id === event.pointerId) commit(active.width + active.x - event.clientX);
          }}
          onLostPointerCapture={cancel} onPointerCancel={cancel}
          onKeyDown={(event) => {
            const values: Record<string, number> = { ArrowLeft: width + 16, ArrowRight: width - 16, Home: min, End: max };
            if (!Object.hasOwn(values, event.key)) return;
            event.preventDefault();
            commit(values[event.key]);
          }}
        >
          <span className="absolute inset-y-0 left-1/2 w-px group-hover:bg-muted group-focus-visible:bg-fg" />
        </div>
      )}
      {draft !== null && <div aria-hidden className="fixed inset-0 z-50 cursor-col-resize" />}
      <div id="document-panel-content" className="contents">{children}</div>
    </div>
  );
}

function windowWidth() {
  return typeof window === "undefined" ? 0 : window.innerWidth;
}
