"use client";

import { useEffect, useState } from "react";
import { api, post, put } from "@/lib/api";
import { Btn, Section } from "@/components/ui";
import { fmtClock, themeApi, THEME_EVENT, type ThemeId, type ThemeMode } from "@/lib/theme";

interface SettingsResp {
  settings: Record<string, string | number | boolean>;
  overridden: string[];
  rejected_keys?: string[];
  note?: string;
  ms_client_id?: string;
  ms_client_id_configured?: boolean;
  env?: { frozen: boolean; data_dir: string };
}


const FIELDS: { key: string; label: string; hint: string; type?: string;
  options?: [string, string][] }[] = [
  { key: "poll_enabled", label: "自动轮询", hint: "安装版默认开；关闭后仅手动采集（提醒/重试不受影响），改完即时生效", type: "bool" },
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

interface ThemeSnapshot {
  mode: ThemeMode;
  theme: ThemeId;
  label: string;
  sunrise: string;
  sunset: string;
  next: string;
  geo: { lat: number; lon: number; label: string };
}

export default function Settings() {
  const [data, setData] = useState<SettingsResp | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const [msId, setMsId] = useState("");
  const [msOk, setMsOk] = useState<boolean | null>(null);
  const [msMsg, setMsMsg] = useState("");
  const [envInfo, setEnvInfo] = useState("");
  const [ai, setAi] = useState({
    base_url: "https://aihubmix.com/v1", model: "gpt-4o-mini", api_key: "",
    key_set: false, enabled: false, busy: false, ok: false, msg: "",
  });
  const [theme, setTheme] = useState<ThemeSnapshot | null>(null);
  const [geoForm, setGeoForm] = useState({ lat: "", lon: "" });
  const [themeMsg, setThemeMsg] = useState("");
  const [blog, setBlog] = useState({
    path: "", last_export: "", cells: 0, has_page: false, busy: false,
  });
  const [blogMsg, setBlogMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [lan, setLan] = useState<{ enabled: boolean; token: string; port: number; urls: string[] } | null>(null);
  const [lanQr, setLanQr] = useState("");
  const [lanMsg, setLanMsg] = useState("");

  const loadLan = () => {
    api<{ enabled: boolean; token: string; port: number; urls: string[] }>(
      "/system/lan-info").then(async (d) => {
      setLan(d);
      setLanQr("");
      if (d.enabled && d.urls.length && d.token) {
        const pairUrl = `${d.urls[0]}/#pair=${d.token}`;
        const QRCode = (await import("qrcode")).default;
        setLanQr(await QRCode.toDataURL(pairUrl, { width: 220, margin: 1 }));
      }
    }).catch(() => {});
  };

  const toggleLan = async () => {
    if (!lan) return;
    const next = !lan.enabled;
    setLanMsg(next ? "开启中…" : "关闭中…");
    const r = await put<SettingsResp>("/settings", { lan_enabled: next }).catch(
      (e: Error): SettingsResp => ({ settings: {}, overridden: [], rejected_keys: [e.message] }));
    if (r.rejected_keys?.length) {
      setLanMsg("保存失败：" + r.rejected_keys.join(", "));
      return;
    }
    setLanMsg(next
      ? "已开启——重启 StudySync 后手机才能连上（关掉窗口再打开即可）"
      : "已关闭（重启后手机将无法访问）");
    loadLan();
  };

  useEffect(() => {
    api<SettingsResp>("/settings").then((d) => {
      setData(d);
      setForm(Object.fromEntries(
        Object.entries(d.settings).map(([k, v]) => [k, String(v)])));
      setMsId(d.ms_client_id ?? "");
      setMsOk(Boolean(d.ms_client_id_configured));
      if (d.env) {
        setEnvInfo((d.env.frozen ? "安装版" : "开发版")
          + " · 数据目录 " + d.env.data_dir);
      }
    }).catch(() => {});
    api<{ path: string; last_export?: string; cells?: number; has_page?: boolean }>(
      "/blog/config").then((b) => {
      setBlog((p) => ({ ...p, path: b.path,
        last_export: b.last_export ?? "", cells: b.cells ?? 0,
        has_page: Boolean(b.has_page) }));
    }).catch(() => {});
    loadLan();
    api<{ key_set: boolean; base_url: string; model: string; enabled: boolean }>(
      "/ai/status").then((s) => {
      setAi((prev) => ({ ...prev, base_url: s.base_url, model: s.model,
        key_set: s.key_set, enabled: s.enabled }));
    }).catch(() => {});
  }, []);

  useEffect(() => {
    const refresh = () => {
      const t = themeApi();
      if (!t) return;
      const s = t.sunTimes();
      const mode = t.getMode();
      setTheme({
        mode,
        theme: t.resolve(),
        label: t.MODE_LABEL[mode],
        sunrise: fmtClock(s.sunrise),
        sunset: fmtClock(s.sunset),
        next: fmtClock(t.nextSwitch()),
        geo: t.getGeo(),
      });
    };
    const initial = themeApi();
    if (initial) {
      const g = initial.getGeo();
      setGeoForm({ lat: String(g.lat), lon: String(g.lon) });
    }
    refresh();
    window.addEventListener(THEME_EVENT, refresh);
    const timer = setInterval(refresh, 60000);
    return () => {
      window.removeEventListener(THEME_EVENT, refresh);
      clearInterval(timer);
    };
  }, []);

  const saveAi = async () => {
    setAi({ ...ai, busy: true, msg: "" });
    const body: Record<string, unknown> = { base_url: ai.base_url, model: ai.model };
    if (ai.api_key) body.api_key = ai.api_key;
    const r = await post<string[]>("/ai/config", body)
      .catch(() => [] as string[]);
    setAi({ ...ai, busy: false, ok: r.length > 0,
      msg: r.length ? `已保存：${r.join("、")}` : "保存失败" });
    api<{ key_set: boolean }>("/ai/status")
      .then((s) => setAi((p) => ({ ...p, key_set: s.key_set })))
      .catch(() => {});
  };

  const testAi = async () => {
    setAi({ ...ai, busy: true, msg: "测试中…" });
    interface TestResp { ok: boolean; detail?: string; error?: string }
    const r = await post<TestResp>("/ai/test")
      .catch((e: Error): TestResp => ({ ok: false, error: e.message }));
    setAi({ ...ai, busy: false, ok: r.ok, msg: r.ok ? (r.detail ?? "成功") : (r.error ?? "失败") });
  };

  const toggleAi = async () => {
    const next = !ai.enabled;
    setAi({ ...ai, enabled: next });
    await put("/ai/config", { enabled: next }).catch(() => {});
  };

  const saveMsId = async () => {
    if (!msId.trim()) { setMsMsg("应用 ID 不能为空"); return; }
    const r = await put<SettingsResp>("/settings", { ms_client_id: msId.trim() })
      .catch((e: Error): SettingsResp => ({ settings: {}, overridden: [],
        rejected_keys: [e.message] }));
    if (r.rejected_keys?.length) {
      setMsMsg("保存失败：" + r.rejected_keys.join(", "));
      return;
    }
    setMsOk(Boolean(r.ms_client_id_configured));
    setMsMsg("已保存并立即生效——回到「登录」页重新授权 Microsoft");
  };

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

  const saveGeo = () => {
    const t = themeApi();
    if (!t) return;
    const lat = Number(geoForm.lat);
    const lon = Number(geoForm.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)
      || Math.abs(lat) > 90 || Math.abs(lon) > 180) {
      setThemeMsg("纬度需在 -90~90、经度需在 -180~180 之间");
      return;
    }
    t.setGeo(lat, lon, "自定义位置");
    setThemeMsg(`已按 ${lat.toFixed(3)}, ${lon.toFixed(3)} 重算日出日落`);
  };

  const locate = () => {
    if (!navigator.geolocation) {
      setThemeMsg("此浏览器不支持定位——可手动填写经纬度");
      return;
    }
    setThemeMsg("正在获取位置…");
    navigator.geolocation.getCurrentPosition(
      (p) => {
        const lat = p.coords.latitude;
        const lon = p.coords.longitude;
        themeApi()?.setGeo(lat, lon, "本机位置");
        setGeoForm({ lat: lat.toFixed(4), lon: lon.toFixed(4) });
        setThemeMsg("已按本机位置重算");
      },
      () => setThemeMsg("定位未授权或失败——可手动填写经纬度"),
      { timeout: 10000 },
    );
  };

  const saveBlog = async () => {
    const path = blog.path.trim();
    const r = await post<{ ok: boolean; error?: string }>("/blog/config", { path })
      .catch((e: Error): { ok: boolean; error?: string } => ({ ok: false, error: e.message }));
    setBlogMsg(r.ok
      ? { ok: true, text: path ? "目录已保存" : "已停用联动" }
      : { ok: false, text: r.error ?? "保存失败" });
  };

  const exportBlog = async () => {
    if (!blog.path.trim()) {
      setBlogMsg({ ok: false, text: "先填博客根目录并保存" });
      return;
    }
    interface BlogExportResp { ok: boolean; path?: string; cells?: number; error?: string }
    setBlog((p) => ({ ...p, busy: true }));
    setBlogMsg({ ok: true, text: "导出中…" });
    const r = await post<BlogExportResp>("/blog/export").catch(
      (e: Error): BlogExportResp => ({ ok: false, error: e.message }));
    setBlog((p) => ({ ...p, busy: false }));
    if (!r.ok) {
      setBlogMsg({ ok: false, text: r.error ?? "导出失败" });
      return;
    }
    setBlogMsg({ ok: true, text: `已导出 ${r.cells} 格热力图到 source/studysync/` });
    api<{ last_export?: string; cells?: number }>("/blog/config").then((b) => {
      setBlog((p) => ({ ...p,
        last_export: b.last_export ?? p.last_export,
        cells: b.cells ?? p.cells }));
    }).catch(() => {});
  };

  return (
    <div>
      <h1 className="mb-6 text-xl font-semibold">设置</h1>

      <Section title="Microsoft 连接（To Do 同步）">
        <div className="glass-panel flex flex-col gap-3 rounded-2xl p-6">
          {msOk === false && (
            <div className="rounded-lg bg-[var(--accent)]/15 px-4 py-3 text-xs leading-relaxed">
              ⚠️ 未配置 Microsoft 应用 ID——采集到的任务无法推送到 To Do
              （采集正常、只是同步失败，别被「刷新令牌失败」吓到）。
              在下方填入后立即生效，再去「登录」页完成授权。
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-dim)]">
              应用 ID（Azure 应用的 client_id，非机密，存于本机 .env）
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <input value={msId}
                onChange={(e) => setMsId(e.target.value)}
                placeholder="00000000-0000-0000-0000-000000000000"
                className="min-w-72 flex-1 rounded-lg bg-white/8 px-3 py-2 font-mono text-sm outline-none focus:bg-white/12" />
              <Btn tone="primary" onClick={saveMsId}>保存</Btn>
              {msMsg && <span className="text-xs text-[var(--accent)]">{msMsg}</span>}
            </div>
          </div>
          {envInfo && (
            <p className="text-[11px] leading-relaxed text-[var(--ink-dim)]">
              运行环境：{envInfo}（安装版与开发版各用各的数据库——专注/任务数据不互通）
            </p>
          )}
        </div>
      </Section>

      <Section title="自动主题（仅保存在本机浏览器）">
        <div className="glass-panel flex flex-col gap-4 rounded-2xl p-6">
          <div className="text-xs leading-relaxed">
            {theme ? (
              <>
                <div>
                  当前：<span className="text-[var(--accent)]">{theme.label}</span>
                  {" · "}生效：{theme.theme === "light" ? "麦金晴昼（白天）" : "樱粉夜色（夜间）"}
                </div>
                <div className="mt-1 text-[var(--ink-dim)]">
                  今日日出 {theme.sunrise} · 日落 {theme.sunset}（{theme.geo.label}）
                  {theme.mode === "auto" && ` · 下次切换 ${theme.next}`}
                </div>
              </>
            ) : "读取主题状态…"}
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs text-[var(--ink-dim)]">纬度（-90 ~ 90）</label>
              <input type="number" step="0.0001" value={geoForm.lat}
                onChange={(e) => setGeoForm({ ...geoForm, lat: e.target.value })}
                className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            </div>
            <div>
              <label className="mb-1 block text-xs text-[var(--ink-dim)]">经度（-180 ~ 180）</label>
              <input type="number" step="0.0001" value={geoForm.lon}
                onChange={(e) => setGeoForm({ ...geoForm, lon: e.target.value })}
                className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Btn tone="primary" onClick={saveGeo}>保存位置</Btn>
            <Btn onClick={locate}>使用本机位置</Btn>
            {themeMsg && <span className="text-xs text-[var(--accent)]">{themeMsg}</span>}
          </div>
          <p className="text-[11px] leading-relaxed text-[var(--ink-dim)]">
            日出/日落由本地天文算法按当前日期计算（不联网），默认坐标为北京。
            主题偏好与位置只存在这台设备的浏览器里；想临时固定主题，用左侧的「夜色 / 晴昼」按钮，
            点「自动」即可恢复按日落切换。
          </p>
        </div>
      </Section>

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

      <Section title="博客联动（脱敏学习快照）">
        <div className="glass-panel flex flex-col gap-4 rounded-2xl p-6">
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-dim)]">
              Hexo 博客根目录（如 D:\Blog；清空保存 = 停用联动）
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <input value={blog.path}
                onChange={(e) => setBlog({ ...blog, path: e.target.value })}
                placeholder="D:\Blog"
                className="min-w-72 flex-1 rounded-lg bg-white/8 px-3 py-2 font-mono text-sm outline-none focus:bg-white/12" />
              <Btn tone="primary" onClick={saveBlog}>保存目录</Btn>
              <Btn onClick={exportBlog} disabled={blog.busy}>
                {blog.busy ? "导出中…" : "立即导出"}
              </Btn>
            </div>
          </div>
          {blogMsg && (
            <span className={`text-xs ${blogMsg.ok ? "text-[var(--accent)]" : "text-[var(--c-exam)]"}`}>
              {blogMsg.text}
            </span>
          )}
          <p className="text-xs leading-relaxed">
            {blog.path ? (
              <>
                {blog.last_export
                  ? `上次导出 ${blog.last_export.slice(0, 16).replace("T", " ")}（${blog.cells} 格热力图）`
                  : "尚未导出过"}
                {" · "}博客页面{blog.has_page ? "已就绪" : "缺 index.html（首次配置时从博客侧放一次）"}
                {" · "}每日 00:15 自动导出
              </>
            ) : "未启用——配置目录后，专注热力图与完成计数会定时同步到你的博客。"}
          </p>
          <p className="text-[11px] leading-relaxed text-[var(--ink-dim)]">
            只导出聚合数字（专注分钟、热度分档、任务完成计数），课程名与任务标题绝不出本机；
            快照写到博客的 source/studysync/snapshot.json，由同目录静态页原样发布。
          </p>
        </div>
      </Section>

      <Section title="手机互联（同一账户，多端同步）">
        <div className="glass-panel flex flex-col gap-4 rounded-2xl p-6">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="text-sm">允许手机 / 平板在局域网访问本机</div>
              <div className="mt-0.5 text-[11px] leading-relaxed text-[var(--ink-dim)]">
                手机会配对到这台电脑的数据：勾任务、计专注都是同一个账户，实时互通。
              </div>
            </div>
            <button
              onClick={toggleLan}
              className={`h-6 w-11 shrink-0 rounded-full transition-colors ${
                lan?.enabled ? "bg-[var(--accent)]/70" : "bg-white/12"}`}>
              <span className={`block h-5 w-5 translate-x-0.5 rounded-full bg-white transition-transform ${
                lan?.enabled ? "translate-x-[22px]" : ""}`} />
            </button>
          </div>

          {lanMsg && <div className="text-xs text-[var(--accent)]">{lanMsg}</div>}

          {lan?.enabled && (
            lan.urls.length ? (
              <div className="flex flex-wrap items-center gap-5">
                {lanQr && (
                  <div className="rounded-2xl bg-white p-2.5 shadow-lg">
                    <img src={lanQr} alt="手机配对二维码" width={200} height={200} />
                  </div>
                )}
                <div className="min-w-0 flex-1 text-xs leading-relaxed">
                  <div className="mb-1 font-medium">手机配对三步：</div>
                  <ol className="list-decimal space-y-1 pl-5 text-[var(--ink-dim)]">
                    <li>手机连上和电脑相同的 WiFi，扫码（或输入地址）打开</li>
                    <li>页面自动完成配对（令牌存手机，不上传任何服务器）</li>
                    <li>浏览器菜单里「添加到主屏幕」，以后一点就开</li>
                  </ol>
                  <div className="mt-2 break-all rounded-lg bg-[color-mix(in_srgb,var(--ink)_6%,transparent)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--ink)]">
                    {lan.urls[0]}
                  </div>
                  {lan.urls.length > 1 && (
                    <div className="mt-1 text-[11px] text-[var(--ink-dim)]">
                      其他网卡地址：{lan.urls.slice(1).join(" · ")}
                    </div>
                  )}
                  <div className="mt-2 text-[11px] text-[var(--ink-dim)]">
                    校外想连：在两端装 Tailscale（免费）后同样方式访问；
                    想真正「安装」成 App（安卓 PWA 完整安装）也需要 Tailscale 的 HTTPS。
                  </div>
                </div>
              </div>
            ) : (
              <div className="text-xs text-[var(--c-quiz)]">
                已开启，但没找到局域网地址——检查电脑是否连着 WiFi/网线（重启应用后生效）
              </div>
            )
          )}
          <p className="text-[11px] leading-relaxed text-[var(--ink-dim)]">
            安全：数据永远不经过任何云服务器，手机直连本机；API 需要配对令牌才放行，
            局域网内他人扫不出也猜不到。关闭开关并重启后，端口对外完全封闭。
          </p>
        </div>
      </Section>

      <Section title="AI 接口（老师手写通知的智能解析）">
        <div className="glass-panel flex flex-col gap-4 rounded-2xl p-6">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs text-[var(--ink-dim)]">
                接口地址（OpenAI 兼容）
              </label>
              <input value={ai.base_url}
                onChange={(e) => setAi({ ...ai, base_url: e.target.value })}
                placeholder="https://aihubmix.com/v1"
                className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            </div>
            <div>
              <label className="mb-1 block text-xs text-[var(--ink-dim)]">模型</label>
              <input value={ai.model}
                onChange={(e) => setAi({ ...ai, model: e.target.value })}
                placeholder="gpt-4o-mini"
                className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs text-[var(--ink-dim)]">
                API Key（只存本机凭据管理器{ai.key_set ? "，已配置——留空保存则清除" : ""}）
              </label>
              <input type="password" value={ai.api_key}
                onChange={(e) => setAi({ ...ai, api_key: e.target.value })}
                placeholder={ai.key_set ? "••••••（已保存）" : "sk-..."}
                className="w-full rounded-lg bg-white/8 px-3 py-2 text-sm outline-none focus:bg-white/12" />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Btn tone="primary" onClick={saveAi} disabled={ai.busy}>
              {ai.busy ? "处理中…" : "保存 AI 配置"}
            </Btn>
            <Btn onClick={testAi} disabled={ai.busy}>测试连接</Btn>
            <button onClick={toggleAi}
              className={`rounded-lg px-3 py-1.5 text-xs transition-colors ${
                ai.enabled ? "bg-[var(--accent)]/20 text-[var(--ink)]"
                  : "text-[var(--ink-dim)] hover:bg-white/8"}`}>
              {ai.enabled ? "● AI 解析已开启" : "○ AI 解析已关闭"}
            </button>
            {ai.msg && (
              <span className={`text-xs ${ai.ok ? "text-[var(--accent)]" : "text-[var(--c-exam)]"}`}>
                {ai.msg}
              </span>
            )}
          </div>
          <p className="text-[11px] leading-relaxed text-[var(--ink-dim)]">
            AI 只用于解析老师手写通知（系统模板通知不经过 AI）；AI 给出的时间必须通过确定性校验才会生效，
            拿不准的进「AI 解析」页人工确认。推荐 AIHubMix（aihubmix.com），任何 OpenAI 兼容服务均可。
          </p>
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
