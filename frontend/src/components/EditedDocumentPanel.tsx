"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  type DocumentChanges,
  type DocumentVersion,
  type RemovedSlide,
  type SlideInfo,
  documentFileUrl,
  getDocumentChanges,
  getDocumentFile,
  getDocumentPreview,
  getDocumentVersions,
  restoreDocumentVersion,
} from "@/lib/api";
import { formatBytes, kindLabel } from "@/lib/documents";
import { CloseIcon, SpinnerIcon } from "./icons";

/** 수정본 패널에 띄울 문서 (에이전트가 만든 수정본·새 문서). */
export interface EditedTarget {
  documentId: string;
  filename: string;
  kind: string;
}

const OpenEditedContext = createContext<((target: EditedTarget) => void) | null>(null);

/** 답변 아래 파일 칩이 수정본 패널을 열 수 있게 한다. */
export const OpenEditedProvider = OpenEditedContext.Provider;

/** 수정본 패널을 여는 함수. 패널이 없는 화면에서는 ``null`` (칩은 바로 받기로 동작). */
export function useOpenEdited() {
  return useContext(OpenEditedContext);
}

type Tab = "preview" | "changes" | "versions";

const TABS: { id: Tab; label: string }[] = [
  { id: "preview", label: "미리보기" },
  { id: "changes", label: "변경이력" },
  { id: "versions", label: "버전" },
];

const PROSE =
  "prose prose-sm prose-neutral max-w-none text-[13.5px] leading-relaxed text-fg dark:prose-invert prose-table:text-[12.5px]";

/** 오류 메시지 (예외가 아닌 값도 글자로). */
function messageOf(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// --- 미리보기 ------------------------------------------------------------------------------------

/** 따옴표를 지키는 간단한 CSV 읽기 (미리보기용). */
function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      row.push(cell);
      cell = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += c;
  }
  if (cell || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

/** Word 파일을 브라우저에서 그린다 (docx-preview). 실제 Word 와 조금 다를 수 있다. */
function DocxPreview({ blob }: { blob: Blob }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [pageWidth, setPageWidth] = useState(0);
  const [zoom, setZoom] = useState(1);

  useEffect(() => {
    let cancelled = false;
    const page = pageRef.current;
    if (!page) return;
    page.replaceChildren();
    import("docx-preview")
      .then(({ renderAsync }) =>
        renderAsync(blob, page, undefined, {
          className: "docx",
          inWrapper: true,
          breakPages: true,
          ignoreLastRenderedPageBreak: true,
          renderComments: true,
          renderChanges: true,
          experimental: true,
        }),
      )
      .then(() => {
        if (cancelled) return;
        let widest = 0;
        for (const section of page.querySelectorAll<HTMLElement>("section.docx")) {
          widest = Math.max(widest, section.offsetWidth);
        }
        setPageWidth(widest);
        setError(null);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(messageOf(e));
      });
    return () => {
      cancelled = true;
    };
  }, [blob]);

  // 가로 용지와 혼합 문서도 가장 넓은 실제 쪽을 기준으로 비율을 유지한다.
  useEffect(() => {
    const box = boxRef.current;
    if (!box || !pageWidth) return;
    const observer = new ResizeObserver(() => {
      if (box.clientWidth > 0) setZoom(box.clientWidth / pageWidth);
    });
    observer.observe(box);
    return () => observer.disconnect();
  }, [pageWidth]);

  return (
    <div ref={boxRef} className="docx-preview-box">
      {error && (
        <p className="mb-2 text-sm text-red-600 dark:text-red-300">
          미리보기를 그리지 못했습니다: {error}
        </p>
      )}
      <div ref={pageRef} style={{ zoom }} />
    </div>
  );
}

/** 슬라이드를 그릴 캔버스 너비(px). 패널에서는 CSS 로 줄여 보여 준다 (고해상도 화면에서도 선명하게). */
const SLIDE_PIXELS = 1280;

const SLIDE_STATUS: Record<string, { label: string; className: string }> = {
  added: { label: "새로", className: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" },
  changed: { label: "고침", className: "bg-amber-500/15 text-amber-700 dark:text-amber-300" },
  moved: { label: "옮김", className: "bg-sky-500/15 text-sky-700 dark:text-sky-300" },
};

type PptxViewer = import("pptxviewjs").PPTXViewer;

interface LoadedDeck {
  blob: Blob;
  viewer: PptxViewer;
  count: number;
  /** 슬라이드 높이 / 너비 (16:9 면 0.5625). */
  ratio: number;
}

/** 슬라이드 하나. 화면 근처에 오면 그린다 (긴 덱도 처음에 몇 장만 그린다). */
function SlideCanvas({
  index,
  ratio,
  info,
  draw,
}: {
  index: number;
  ratio: number;
  info: SlideInfo | null;
  draw: (index: number, canvas: HTMLCanvasElement) => Promise<unknown>;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let started = false;
    const observer = new IntersectionObserver(
      (entries) => {
        if (started || !entries.some((e) => e.isIntersecting)) return;
        started = true;
        observer.disconnect();
        draw(index, canvas).catch(() => setFailed(true));
      },
      { rootMargin: "600px 0px" },
    );
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [index, draw]);

  const status = info?.status ? SLIDE_STATUS[info.status] : undefined;
  return (
    <figure>
      <figcaption className="mb-1 flex items-center gap-1.5 text-[11px] text-muted">
        <span className="font-medium text-fg">슬라이드 {index + 1}</span>
        {info?.hidden && <span className="rounded-md bg-hover px-1.5 py-0.5 text-[10.5px]">숨김</span>}
        {status && <span className={`rounded-md px-1.5 py-0.5 text-[10.5px] ${status.className}`}>{status.label}</span>}
      </figcaption>
      <div className={`relative overflow-hidden rounded-md border border-line ${info?.hidden ? "opacity-60" : ""}`}>
        <canvas
          ref={canvasRef}
          width={SLIDE_PIXELS}
          height={Math.round(SLIDE_PIXELS * ratio)}
          // pptxviewjs는 인라인 치수를 그리기 해상도로 읽는다. 표시 크기는 패널 폭을 따른다.
          style={{ width: SLIDE_PIXELS, height: Math.round(SLIDE_PIXELS * ratio) }}
          className="block h-auto! w-full! bg-white"
        />
        {failed && (
          <p className="absolute inset-0 flex items-center justify-center bg-app/90 p-4 text-center text-[12px] text-muted">
            이 슬라이드는 미리보기로 그리지 못했습니다. 내려받아 확인하세요.
          </p>
        )}
      </div>
    </figure>
  );
}

/** PowerPoint 파일을 슬라이드마다 그린다 (pptxviewjs). 실제 PowerPoint 와 조금 다를 수 있다. */
function PptxPreview({ blob, slides }: { blob: Blob; slides: SlideInfo[] | null }) {
  const [deck, setDeck] = useState<LoadedDeck | null>(null);
  const [error, setError] = useState<{ blob: Blob; message: string } | null>(null);
  const [onlyChanged, setOnlyChanged] = useState(false);
  // 뷰어 하나가 한 번에 한 슬라이드만 그린다: 그리기를 줄 세운다.
  const queue = useRef<Promise<unknown>>(Promise.resolve());

  useEffect(() => {
    let cancelled = false;
    let loaded: PptxViewer | null = null;
    (async () => {
      const { PPTXViewer } = await import("pptxviewjs");
      const viewer = new PPTXViewer({
        enableThumbnails: false,
        autoRenderFirstSlide: false,
        autoChartRerenderDelayMs: 0, // 늦은 다시 그리기가 다른 슬라이드 그리기와 겹치지 않게
      });
      loaded = viewer;
      await viewer.loadFile(await blob.arrayBuffer());
      const size = (viewer as unknown as { presentation?: { slideSize?: { cx: number; cy: number } } })
        .presentation?.slideSize;
      const ratio = size && size.cx > 0 && size.cy > 0 ? size.cy / size.cx : 9 / 16;
      if (!cancelled) setDeck({ blob, viewer, count: viewer.getSlideCount(), ratio });
    })().catch((e: unknown) => {
      if (!cancelled) setError({ blob, message: messageOf(e) });
    });
    return () => {
      cancelled = true;
      loaded?.destroy();
    };
  }, [blob]);

  const viewer = deck?.blob === blob ? deck.viewer : null;
  const draw = useCallback(
    (index: number, canvas: HTMLCanvasElement) => {
      if (!viewer) return Promise.reject(new Error("not loaded"));
      const run = queue.current.then(() => viewer.renderSlide(index, canvas));
      queue.current = run.catch(() => undefined);
      return run;
    },
    [viewer],
  );

  if (error && error.blob === blob) {
    return (
      <p className="mt-6 text-sm text-red-600 dark:text-red-300">
        미리보기를 그리지 못했습니다: {error.message}. 내려받아 PowerPoint 로 열어 보세요.
      </p>
    );
  }
  if (!deck || deck.blob !== blob) return <Loading />;
  // 슬라이드 정보(번호·숨김·바뀜)는 백엔드가 읽은 것. 수가 다르면 쓰지 않는다.
  const infos = slides && slides.length === deck.count ? slides : null;
  const changed = infos?.filter((s) => s.status && s.status !== "same").length ?? 0;
  const indexes = Array.from({ length: deck.count }, (_, i) => i).filter(
    (i) => !onlyChanged || (infos?.[i]?.status && infos[i].status !== "same"),
  );
  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <p className="min-w-0 flex-1 text-[11px] text-subtle">
          슬라이드 {deck.count}장 · 미리보기는 실제 PowerPoint 화면과 다를 수 있습니다 (글꼴·줄바꿈).
        </p>
        {changed > 0 && (
          <label className="flex shrink-0 items-center gap-1.5 text-[11.5px] text-muted">
            <input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} />
            바뀐 슬라이드만 ({changed})
          </label>
        )}
      </div>
      <div className="space-y-4">
        {indexes.map((i) => (
          <SlideCanvas key={`${i}-${onlyChanged}`} index={i} ratio={deck.ratio} info={infos?.[i] ?? null} draw={draw} />
        ))}
      </div>
    </div>
  );
}

/** PPTX 수정본: 파일과 슬라이드 정보(변경이력 API)를 함께 읽는다. 슬라이드 정보가 없어도 그림은 그린다. */
function PptxFile({ documentId, blob }: { documentId: string; blob: Blob }) {
  const [slides, setSlides] = useState<{ id: string; list: SlideInfo[] | null } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getDocumentChanges(documentId, controller.signal)
      .then((data) => setSlides({ id: documentId, list: data.slides }))
      .catch(() => {
        if (!controller.signal.aborted) setSlides({ id: documentId, list: null });
      });
    return () => controller.abort();
  }, [documentId]);

  if (!slides || slides.id !== documentId) return <Loading />;
  return <PptxPreview blob={blob} slides={slides.list} />;
}

function TextPreview({ text, kind }: { text: string; kind: string }) {
  if (kind === "md") {
    return (
      <div className={PROSE}>
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
      </div>
    );
  }
  if (kind === "csv") {
    const [head, ...rows] = parseCsv(text);
    return (
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[12.5px]">
          <thead>
            <tr>
              {(head ?? []).map((cell, i) => (
                <th key={i} className="border border-line bg-hover px-2 py-1 text-left font-medium text-fg">
                  {cell}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                {row.map((cell, i) => (
                  <td key={i} className="border border-line px-2 py-1 align-top text-fg">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return <pre className="whitespace-pre-wrap break-words font-mono text-[12.5px] text-fg">{text}</pre>;
}

function HwpPreview({ documentId }: { documentId: string }) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = "";
    getDocumentPreview(documentId, controller.signal).then((blob) => {
      if (controller.signal.aborted) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
    }).catch((e: unknown) => {
      if (!controller.signal.aborted) setError(messageOf(e));
    });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [documentId]);
  if (error) return <p role="alert" className="mt-6 text-sm text-red-600">{error}</p>;
  if (!url) return <Loading />;
  return (
    <object data={`${url}#navpanes=0&view=FitH&zoom=page-width`} type="application/pdf" aria-label="한글 문서 미리보기" className="block h-full min-h-64 w-full">
      <a href={url} target="_blank" rel="noopener noreferrer">PDF 열기</a>
    </object>
  );
}

function Preview({ documentId, kind }: { documentId: string; kind: string }) {
  if (kind === "hwpx" || kind === "hwp") return <HwpPreview key={documentId} documentId={documentId} />;
  return <FilePreview documentId={documentId} kind={kind} />;
}

function FilePreview({ documentId, kind }: { documentId: string; kind: string }) {
  const [file, setFile] = useState<{ id: string; blob: Blob; text: string | null } | null>(null);
  const [error, setError] = useState<{ id: string; message: string } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getDocumentFile(documentId, controller.signal)
      .then(async (blob) => {
        const binary = kind === "docx" || kind === "pptx";
        const text = binary ? null : (await blob.text()).replace(/^﻿/, "");
        setFile({ id: documentId, blob, text });
      })
      .catch((e: unknown) => {
        if (!controller.signal.aborted) setError({ id: documentId, message: messageOf(e) });
      });
    return () => controller.abort();
  }, [documentId, kind]);

  if (error && error.id === documentId) return <p className="mt-6 text-sm text-red-600 dark:text-red-300">{error.message}</p>;
  if (!file || file.id !== documentId) return <Loading />;
  if (kind === "pptx") return <PptxFile documentId={documentId} blob={file.blob} />;
  if (kind === "docx") {
    return (
      <>
        <p className="mb-2 text-[11px] text-subtle">미리보기는 실제 Word 화면과 조금 다를 수 있습니다.</p>
        <DocxPreview blob={file.blob} />
      </>
    );
  }
  return <TextPreview text={file.text ?? ""} kind={kind} />;
}

// --- 변경이력 -------------------------------------------------------------------------------------

const BLOCK_STYLE: Record<string, string> = {
  changed: "border-amber-500/70",
  added: "border-emerald-500/70",
  removed: "border-red-500/70",
  same: "border-transparent",
};

const BLOCK_LABEL: Record<string, string> = { changed: "고침", added: "넣음", removed: "지움" };

/** PPTX 변경이력 위의 슬라이드 요약: 새로·고침·옮김·지움 개수와 그 슬라이드들. */
function SlideSummary({ slides, removed }: { slides: SlideInfo[]; removed: RemovedSlide[] }) {
  const groups = (["added", "changed", "moved"] as const)
    .map((status) => ({ status, items: slides.filter((s) => s.status === status) }))
    .filter((g) => g.items.length > 0);
  if (!groups.length && !removed.length) {
    return <p className="mt-2 text-[12px] text-muted">슬라이드 구성과 내용은 그대로입니다.</p>;
  }
  const name = (s: { number: number; title: string }) => `${s.number}번${s.title ? ` ${s.title}` : ""}`;
  return (
    <ul className="mt-2 space-y-1 rounded-lg border border-line px-3 py-2 text-[12px] text-fg">
      {groups.map(({ status, items }) => (
        <li key={status} className="flex gap-2">
          <span className={`shrink-0 rounded-md px-1.5 py-0.5 text-[10.5px] ${SLIDE_STATUS[status].className}`}>
            {SLIDE_STATUS[status].label} {items.length}
          </span>
          <span className="min-w-0 text-muted">{items.map(name).join(" · ")}</span>
        </li>
      ))}
      {removed.length > 0 && (
        <li className="flex gap-2">
          <span className="shrink-0 rounded-md bg-red-500/15 px-1.5 py-0.5 text-[10.5px] text-red-700 dark:text-red-300">
            지움 {removed.length}
          </span>
          <span className="min-w-0 text-muted">
            {removed.map((s) => `직전 ${name(s)}`).join(" · ")}
          </span>
        </li>
      )}
    </ul>
  );
}

function Changes({ documentId }: { documentId: string }) {
  const [result, setResult] = useState<{ id: string; data: DocumentChanges } | null>(null);
  const [error, setError] = useState<{ id: string; message: string } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getDocumentChanges(documentId, controller.signal)
      .then((data) => setResult({ id: documentId, data }))
      .catch((e: unknown) => {
        if (!controller.signal.aborted) setError({ id: documentId, message: messageOf(e) });
      });
    return () => controller.abort();
  }, [documentId]);

  if (error && error.id === documentId) return <p className="mt-6 text-sm text-red-600 dark:text-red-300">{error.message}</p>;
  if (!result || result.id !== documentId) return <Loading />;
  const { data } = result;
  if (!data.previous) {
    return <p className="mt-6 text-sm text-subtle">처음 버전이라 비교할 직전 버전이 없습니다.</p>;
  }
  const unit = data.unit === "paragraph" ? "문단" : "줄";
  return (
    <div>
      <p className="text-[12px] text-muted">
        <span className="font-medium text-fg">{data.previous.filename}</span> 과 비교 ·{" "}
        {data.changed ? `바뀐 ${unit} ${data.changed}개` : `글자가 바뀐 ${unit}이 없습니다`}
      </p>
      <p className="mt-1 text-[11px] text-subtle">
        글자만 비교합니다. 굵게·색 같은 서식만 바꾼 곳은 여기에 보이지 않으니 미리보기에서 확인하세요.
      </p>
      {data.slides && <SlideSummary slides={data.slides} removed={data.removed_slides} />}
      <div className="mt-3 space-y-1">
        {data.blocks.map((block, i) =>
          block.kind === "skipped" ? (
            <div key={i} className="flex items-center gap-2 py-1 text-[11px] text-subtle">
              <span className="h-px flex-1 bg-line" />
              <span>
                같은 {unit} {block.skipped}개
              </span>
              <span className="h-px flex-1 bg-line" />
            </div>
          ) : (
            <div key={i} className={`border-l-2 pl-3 ${BLOCK_STYLE[block.kind]}`}>
              <div className="flex gap-1.5 text-[10.5px] text-subtle">
                <span>{block.label}</span>
                {block.where && <span>· {block.where}</span>}
                {BLOCK_LABEL[block.kind] && <span>· {BLOCK_LABEL[block.kind]}</span>}
              </div>
              <p className={`whitespace-pre-wrap break-words text-[13px] leading-relaxed ${block.kind === "same" ? "text-muted" : "text-fg"}`}>
                {block.parts.map((part, k) =>
                  part.op === "insert" ? (
                    <ins key={k} className="rounded-sm bg-emerald-500/20 text-emerald-800 no-underline dark:text-emerald-200">
                      {part.text}
                    </ins>
                  ) : part.op === "delete" ? (
                    <del key={k} className="rounded-sm bg-red-500/15 text-red-700 dark:text-red-300">
                      {part.text}
                    </del>
                  ) : (
                    <span key={k}>{part.text}</span>
                  ),
                )}
              </p>
            </div>
          ),
        )}
      </div>
    </div>
  );
}

// --- 버전 ----------------------------------------------------------------------------------------

function versionLabel(version: DocumentVersion): string {
  if (version.created_by === "agent") return version.source_document_id ? "에이전트가 고침" : "에이전트가 만듦";
  return version.source_document_id ? "예전 버전으로 되돌림" : "올린 원본";
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString("ko-KR", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function Versions({
  documentId,
  onShow,
  onRestored,
}: {
  documentId: string;
  onShow: (version: DocumentVersion) => void;
  onRestored: (version: DocumentVersion) => void;
}) {
  const [list, setList] = useState<DocumentVersion[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback((signal?: AbortSignal) => {
    getDocumentVersions(documentId, signal)
      .then((versions) => {
        setList(versions);
        setError(null);
      })
      .catch((e: unknown) => {
        if (!signal?.aborted) setError(messageOf(e));
      });
  }, [documentId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function restore(version: DocumentVersion) {
    const question = `${version.filename} 을(를) 복사해 새 버전으로 만들까요? 지금까지의 버전은 그대로 남습니다.`;
    if (!window.confirm(question)) return;
    setBusy(version.id);
    try {
      const created = await restoreDocumentVersion(version.id);
      onRestored(created);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(null);
    }
  }

  if (error) return <p className="mt-6 text-sm text-red-600 dark:text-red-300">{error}</p>;
  if (!list) return <Loading />;
  const latest = list[list.length - 1]?.id;
  return (
    <div>
      <p className="text-[11px] text-subtle">
        되돌리기는 그 버전을 복사해 가장 새 버전 뒤에 붙입니다. 예전 버전은 지워지지 않습니다.
      </p>
      <ol className="mt-3 space-y-2">
        {[...list].reverse().map((version) => (
          <li
            key={version.id}
            className={`rounded-xl border px-3 py-2.5 ${version.id === documentId ? "border-fg/30 bg-hover" : "border-line"}`}
          >
            <div className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg" title={version.filename}>
                {version.filename}
              </span>
              {version.id === latest && (
                <span className="shrink-0 rounded-md bg-emerald-500/15 px-1.5 py-0.5 text-[10.5px] text-emerald-700 dark:text-emerald-300">
                  최신
                </span>
              )}
              {version.id === documentId && (
                <span className="shrink-0 rounded-md bg-hover px-1.5 py-0.5 text-[10.5px] text-muted">보는 중</span>
              )}
            </div>
            <p className="mt-0.5 text-[11px] text-muted">
              v{version.revision} · {versionLabel(version)} · {formatTime(version.created_at)} ·{" "}
              {formatBytes(version.size_bytes)}
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {version.id !== documentId && (
                <button type="button" onClick={() => onShow(version)} className={SMALL_BUTTON}>
                  보기
                </button>
              )}
              <a href={documentFileUrl(version.id)} className={SMALL_BUTTON}>
                다운로드
              </a>
              {version.id !== latest && (
                <button
                  type="button"
                  onClick={() => void restore(version)}
                  disabled={busy !== null}
                  className={SMALL_BUTTON}
                >
                  {busy === version.id ? "되돌리는 중…" : "이 버전으로 되돌리기"}
                </button>
              )}
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

const SMALL_BUTTON =
  "rounded-lg border border-line px-2 py-0.5 text-[11.5px] text-muted hover:bg-hover hover:text-fg disabled:opacity-50";

function Loading() {
  return (
    <div className="mt-6 flex items-center gap-2 text-sm text-subtle">
      <SpinnerIcon /> 불러오는 중
    </div>
  );
}

// --- 패널 ----------------------------------------------------------------------------------------

/**
 * 에이전트가 만든 수정본·새 문서의 오른쪽 패널: 미리보기, 직전 버전과의 변경이력, 버전 목록과 되돌리기.
 * 넓은 화면은 대화 옆에 붙고, 좁은 화면은 전체를 덮는다.
 */
export function EditedDocumentPanel({
  target,
  onClose,
  onNotice,
}: {
  target: EditedTarget;
  onClose: () => void;
  onNotice: (message: string) => void;
}) {
  const [shown, setShown] = useState<EditedTarget>(target);
  const [tab, setTab] = useState<Tab>("preview");

  // 다른 칩을 누르면 그 문서로 바꾼다.
  const [opened, setOpened] = useState(target);
  if (opened !== target) {
    setOpened(target);
    setShown(target);
    setTab("preview");
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const show = (version: DocumentVersion) => {
    setShown({ documentId: version.id, filename: version.filename, kind: version.kind });
    setTab("preview");
  };

  return (
    <aside
      className="fixed inset-0 z-40 flex flex-col bg-app md:static md:z-auto md:w-full md:shrink-0 md:border-l md:border-line"
      aria-label="수정본 보기"
    >
      <header className="flex items-center gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-medium text-fg" title={shown.filename}>
            {shown.filename}
          </h2>
          <p className="truncate text-[11px] text-subtle">{kindLabel(shown.kind)}</p>
        </div>
        <a
          href={documentFileUrl(shown.documentId)}
          className="shrink-0 rounded-lg border border-line px-2.5 py-1 text-xs text-muted hover:bg-hover hover:text-fg"
        >
          다운로드
        </a>
        <button
          type="button"
          onClick={onClose}
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-hover hover:text-fg"
          aria-label="수정본 보기 닫기"
          title="닫기 (Esc)"
        >
          <CloseIcon className="h-3.5 w-3.5" />
        </button>
      </header>
      <nav className="flex gap-1 border-b border-line px-3" role="tablist">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`-mb-px border-b-2 px-2.5 py-2 text-[12.5px] ${
              tab === id ? "border-fg font-medium text-fg" : "border-transparent text-muted hover:text-fg"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className={tab === "preview" && (shown.kind === "hwp" || shown.kind === "hwpx")
        ? "min-h-0 flex-1 overflow-hidden"
        : "flex-1 overflow-y-auto px-4 pb-10 pt-3"}>
        {tab === "preview" && <Preview documentId={shown.documentId} kind={shown.kind} />}
        {tab === "changes" && <Changes documentId={shown.documentId} />}
        {tab === "versions" && (
          <Versions
            documentId={shown.documentId}
            onShow={show}
            onRestored={(version) => {
              show(version);
              onNotice(`${version.filename} 을(를) 만들었습니다. 다음 수정은 이 버전에서 이어집니다.`);
            }}
          />
        )}
      </div>
    </aside>
  );
}
