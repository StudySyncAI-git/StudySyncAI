"use client";

import { useEffect, useState } from "react";
import { api, put } from "@/lib/api";
import { Btn, Section } from "@/components/ui";

interface SettingsResp {
  settings: Record<string, string | number | boolean>;
  overridden: string[];
  rejected_keys?: string[];
  note?: string;
}


const FIELDS: { key: string; label: string; hint: string; type?: string;
  options?: [string, string][] }[] = [
  { key: "poll_enabled", label: "自动轮询", hint: "关闭后仅手动采集", type: "bool" },
  { key: "poll_interval_minutes", label: "轮询间隔（分钟）", hint: "默认 10，±30 秒抖动", type: "number" },
  { key: "poll_interval_night_minutes", label: "夜间间隔（分钟）", hint: "静默时段内的间隔", type: "number" },
  { key: "quiet_start", label: "静默开始（时）", hint: "0–23", type: "number" },
  { key: "quiet_end", label: "静默结束（时）", hint: "0–23", type: "number" },
  { key: "withdrawn_strategy", label: "老师撤回时", hint: "对 To Do 待办的处理",
    options: [["mark_completed", "标记完成 [已撤回]"], ["delete_todo", "删除待办"], ["keep", "保留不动"]] },
  { key: "ai_enabled", label: "AI 解析", hint: "需已配置 API Key", type: "bool" },
  { key: "llm_model", label: "AI 模型", hint: "AIHubMix 兼容 OpenAI 协议" },
  { key: "confidence_threshold", label: "AI 置信度阈值", hint: "低于此值进人工确认（0–1）", type: "number" },
  { key: "todo_list_name", label: "To Do 列表", hint: "留空 = 系统「任务」列表" },
];

export default function Settings() {
  const [data, setData] = useState<SettingsResp | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");

  useEffect(() => {
    api<SettingsResp>("/settings").then((d) => {
      setData(d);
      setForm(Object.fromEntries(
        Object.entries(d.settings).map(([k, v]) => [k, String(v)])));
    }).catch(() => {});
  }, []);

  const save = async () => {
    const body: Record<string, unknown> = {};
    for (const f of FIELDS) {
      const raw = form[f.key] ?? "";
      if (f.type === "bool") body[f.key] = raw === "true" || raw === "True";
      else if (f.type === "number") body[f.key] = Number(raw);
      else body[f.key] = raw;
    }
    const r = await put<SettingsResp>("/settings", body).catch(
      (e: Error): SettingsResp => ({
        settings: {}, overridden: [], rejected_keys: [e.message],
      }));
    setMsg(`已保存${r.rejected_keys?.length ? `（未接受字段：${r.rejected_keys.join(", ")}）` : ""}`
      + (r.note ? ` · ${r.note}` : ""));
    setData(r);
  };

  return (
    <div>
      <h1 className="mb-6 text-xl font-semibold">设置</h1>

      <Section title="运行规则">
        <div className="glass-panel grid gap-x-8 gap-y-4 rounded-2xl p-6 sm:grid-cols-2">
          {FIELDS.map((f) => (
            <div key={f.key}>
              <label className="mb-1 flex items-center justify-between text-xs">
                <span>{f.label}</span>
                {data?.overridden.includes(f.key) && (
                  <span className="text-[var(--c-quiz)]">已覆盖 .env</span>
                )}
              </label>
              {f.type === "bool" ? (
                <button
                  onClick={() => setForm({ ...form, [f.key]: form[f.key] === "true" ? "false" : "true" })}
                  className={`h-6 w-11 rounded-full transition-colors ${
                    form[f.key] === "true" ? "bg-[var(--accent)]/70" : "bg-white/12"}`}>
                  <span className={`block h-5 w-5 translate-x-0.5 rounded-full bg-white transition-transform ${
                    form[f.key] === "true" ? "translate-x-[22px]" : ""}`} />
                </button>
              ) : f.options ? (
                <select value={form[f.key] ?? ""}
                  onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                  className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none">
                  {f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              ) : (
                <input value={form[f.key] ?? ""}
                  onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                  className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
              )}
              <div className="mt-1 text-[11px] text-[var(--ink-dim)]">{f.hint}</div>
            </div>
          ))}
          <div className="sm:col-span-2">
            <Btn tone="primary" onClick={save}>保存设置</Btn>
            {msg && <span className="ml-3 text-xs text-[var(--accent)]">{msg}</span>}
          </div>
        </div>
      </Section>

      <Section title="账号与密钥">
        <div className="glass-panel rounded-2xl p-6 text-sm">
          <p className="mb-3 text-xs text-[var(--ink-dim)]">
            学习通扫码、Microsoft 授权、AIHubMix Key 的录入都在「登录 / 重新授权」页完成；
            一切密钥只存本机 Windows 凭据管理器，不落明文文件。
          </p>
          <a href="/login" className="text-xs text-[var(--accent)] hover:underline">
            前往登录页
          </a>
        </div>
      </Section>
    </div>
  );
}
