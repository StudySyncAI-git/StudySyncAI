"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, post } from "@/lib/api";
import { Btn, Section } from "@/components/ui";

interface KbCourse {
  id: number; name: string; teacher: string;
  documents: number; chunks: number;
}
interface Mat { name: string; type: string; data_id: number }
interface IngestResult {
  course_id: number; course_name: string; total: number; done: number;
  failed: number; folders: number; error: string; message: string;
  finished_at: number;
}
interface IngestStatus {
  running: boolean; course_id: number; total: number; done: number;
  failed: number; current: string; finished_at: number;
  last_result?: IngestResult | null;
}
interface Citation {
  doc_name: string; page: number; text: string; score: number;
}
interface QaTurn { q: string; a: string; citations?: Citation[]; error?: string }

export default function KnowledgeBase() {
  const [courses, setCourses] = useState<KbCourse[]>([]);
  const [status, setStatus] = useState<IngestStatus | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [materials, setMaterials] = useState<Mat[]>([]);
  const [matLoading, setMatLoading] = useState(false);
  const [matError, setMatError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busyBtn, setBusyBtn] = useState<number | null>(null);
  const [question, setQuestion] = useState("");
  const [chat, setChat] = useState<QaTurn[]>([]);
  const [asking, setAsking] = useState(false);
  const [scope, setScope] = useState<number | null>(null);  // 提问范围（null=全部）
  const lastFinishedRef = useRef(0);

  const load = useCallback(() => {
    api<KbCourse[]>("/kb/courses").then(setCourses).catch(() => {});
    api<IngestStatus>("/kb/status").then(setStatus).catch(() => {});
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(() => {
      api<IngestStatus>("/kb/status").then(setStatus).catch(() => {});
    }, status?.running ? 2000 : 15000);
    return () => clearInterval(t);
  }, [load, status?.running]);

  // 入库结束时给出明确结果反馈（而不是无声无息）
  useEffect(() => {
    const lr = status?.last_result;
    if (!lr || lr.finished_at === lastFinishedRef.current) return;
    lastFinishedRef.current = lr.finished_at;
    if (status?.running) return;
    if (lr.error) {
      setFeedback(`✗ ${lr.course_name}：${lr.error}`);
    } else if (lr.total === 0) {
      setFeedback(`⚠ ${lr.course_name}：${lr.message || "没有找到可导入的文件"}`);
    } else {
      setFeedback(`✓ ${lr.course_name}：${lr.done} 个成功`
        + (lr.failed ? ` / ${lr.failed} 个失败` : "")
        + `（共 ${lr.total} 个文件${lr.folders ? `，扫描了 ${lr.folders} 个文件夹` : ""}）`);
    }
  }, [status?.last_result, status?.running]);

  const showMaterials = async (cid: number) => {
    setSelected(cid);
    setMaterials([]);
    setMatError("");
    setMatLoading(true);
    api<{ course: string; items: Mat[] } | { error: string }>(`/kb/materials/${cid}`)
      .then((d) => {
        if ("error" in d) { setMatError(d.error); setMaterials([]); }
        else setMaterials(d.items || []);
      })
      .catch((e: Error) => { setMatError(e.message); setMaterials([]); })
      .finally(() => setMatLoading(false));
  };

  const ingest = async (cid: number) => {
    setBusyBtn(cid);
    try {
      const r = await post<{ started: boolean; reason?: string }>(`/kb/ingest/${cid}`);
      if (!r.started) setFeedback(r.reason || "未能启动导入");
      else setFeedback("已开始：正在读取资料清单（含文件夹下钻）…");
    } catch (e) {
      setFeedback(`启动失败：${e instanceof Error ? e.message : "未知错误"}`);
    } finally {
      setBusyBtn(null);
    }
    api<IngestStatus>("/kb/status").then(setStatus).catch(() => {});
  };

  const ask = async () => {
    if (!question.trim()) return;
    setAsking(true);
    const q = question;
    setQuestion("");
    setChat((c) => [...c, { q, a: "" }]);
    interface AskResp { answer?: string; citations?: Citation[]; error?: string }
    const r = await post<AskResp>("/kb/ask", { question: q, course_id: scope })
      .catch((e: Error): AskResp => ({ error: e.message }));
    setChat((c) => [...c.slice(0, -1),
      { q, a: r.answer ?? "", error: r.error, citations: r.citations }]);
    setAsking(false);
  };

  const lr = status?.last_result;

  return (
    <div>
      <h1 className="mb-2 text-xl font-semibold">知识库</h1>
      <p className="mb-6 text-xs text-[var(--ink-dim)]">
        把课程资料（PDF/Word/PPT）喂给 AI——之后可以随时提问，回答带出处，资料里没有就直说。
        文件只存本机。导入会自动下钻资料库里的文件夹。
      </p>

      {/* 提问栏置顶：高频操作不该沉在课程列表下面 */}
      <Section
        title="提问"
        right={
          <select value={scope ?? ""} onChange={(e) => setScope(e.target.value ? Number(e.target.value) : null)}
            className="rounded-lg bg-white/8 px-2 py-1 text-xs outline-none">
            <option value="">全部课程</option>
            {courses.filter((c) => c.chunks > 0).map((c) => (
              <option key={c.id} value={c.id}>{c.name.slice(0, 14)}</option>
            ))}
          </select>
        }
      >
        <div className="glass-panel mb-3 rounded-2xl p-4">
          <div className="flex gap-2">
            <input value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && !asking && ask()}
              placeholder="如：期末论文的格式要求是什么？"
              className="flex-1 rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            <Btn tone="primary" onClick={ask} disabled={asking}>
              {asking ? "思考中…" : "提问"}
            </Btn>
          </div>
        </div>
        {chat.length > 0 && (
          <div className="flex flex-col gap-3">
            {chat.map((turn, i) => (
              <div key={i} className="glass-panel rounded-2xl p-4">
                <div className="mb-2 text-sm font-medium">问：{turn.q}</div>
                {turn.error ? (
                  <div className="text-xs text-[var(--c-exam)]">{turn.error}</div>
                ) : (
                  <div className="whitespace-pre-wrap text-sm leading-relaxed">{turn.a}</div>
                )}
                {turn.citations && turn.citations.length > 0 && (
                  <div className="mt-3 border-t border-white/8 pt-2">
                    <div className="mb-1 text-[11px] text-[var(--ink-dim)]">引用来源：</div>
                    {turn.citations.map((c, j) => (
                      <div key={j} className="mb-1 text-[11px] leading-relaxed text-[var(--ink-dim)]">
                        [{j + 1}] {c.doc_name} · 第{c.page}处 · {c.text.slice(0, 60)}…
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
        {chat.length === 0 && (
          <div className="px-2 py-8 text-center text-xs text-[var(--ink-dim)]">
            先在下方导入课程资料，然后就能提问了
            {lr && lr.done > 0 && `（最近一次：${lr.course_name} ${lr.done} 个文件）`}
          </div>
        )}
      </Section>

      <Section title="课程资料">
        {status?.running && (
          <div className="mb-3 rounded-xl bg-[var(--accent)]/12 px-4 py-2.5 text-xs text-[var(--accent)]">
            入库中（{status.done + status.failed}/{status.total}）：{status.current.slice(0, 50)}
          </div>
        )}
        {!status?.running && feedback && (
          <div className={`mb-3 rounded-xl px-4 py-2.5 text-xs ${
            feedback.startsWith("✓") ? "bg-[var(--accent)]/12 text-[var(--accent)]"
              : feedback.startsWith("✗") ? "bg-[var(--c-exam)]/12 text-[var(--c-exam)]"
                : "bg-white/8 text-[var(--ink)]"}`}>
            {feedback}
          </div>
        )}
        {courses.length === 0 && (
          <div className="glass-panel rounded-2xl px-4 py-8 text-center text-sm text-[var(--ink-dim)]">
            课程加载中……若长时间空白，请确认本地服务已启动
          </div>
        )}
        <div className="glass-panel rounded-2xl px-2 py-1">
          {courses.map((c) => (
            <div key={c.id}
              className="flex items-center gap-3 rounded-xl px-4 py-3 transition-colors hover:bg-white/5">
              <div className="min-w-0 flex-1 cursor-pointer"
                onClick={() => showMaterials(c.id)}>
                <div className="truncate text-sm">{c.name}</div>
                <div className="mt-0.5 text-xs text-[var(--ink-dim)]">
                  {c.teacher}
                  {c.chunks > 0 && ` · ${c.documents} 个文件 / ${c.chunks} 个知识块`}
                </div>
              </div>
              {selected === c.id && !matLoading && !matError && materials.length > 0 && (
                <span className="text-xs text-[var(--ink-dim)]">{materials.length} 个资料</span>
              )}
              <Btn tone="primary" onClick={() => ingest(c.id)}
                disabled={!!status?.running || busyBtn === c.id}>
                {status?.running && status.course_id === c.id ? "入库中…"
                  : busyBtn === c.id ? "启动中…"
                    : c.chunks > 0 ? "更新" : "导入"}
              </Btn>
            </div>
          ))}
        </div>
        {selected !== null && (
          <div className="glass-panel mt-2 rounded-2xl px-2 py-1">
            {matLoading ? (
              <div className="px-4 py-4 text-xs text-[var(--ink-dim)]">资料清单加载中…</div>
            ) : matError ? (
              <div className="px-4 py-4 text-xs text-[var(--c-exam)]">
                读取资料清单失败：{matError.slice(0, 120)}
              </div>
            ) : materials.length ? materials.map((m) => (
              <div key={m.data_id} className="flex items-center gap-2 px-4 py-2 text-xs">
                <span className="w-14 text-[var(--ink-dim)]">
                  {m.type === "afolder" ? "📁 文件夹" : m.type}
                </span>
                <span className="min-w-0 flex-1 truncate">{m.name}</span>
              </div>
            )) : (
              <div className="px-4 py-4 text-xs text-[var(--ink-dim)]">
                这门课的资料库顶层没有条目（文件可能在文件夹里或章节中）
              </div>
            )}
          </div>
        )}
      </Section>
    </div>
  );
}
