"""Microsoft Graph 客户端：设备码流 OAuth + To Do CRUD。

- 令牌只存 keyring（Windows 凭据管理器），不落盘明文
- 401 自动刷新重试一次；429 按 Retry-After 简单等待
- To Do 域：/me/todo/*
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from app.core import security
from app.core.config import Settings

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["Tasks.ReadWrite", "offline_access"]


class AuthError(RuntimeError):
    pass


class GraphError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"Graph {status}: {message}")
        self.status = status


class GraphClient:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._http = httpx.Client(timeout=30)
        self._access: str | None = None
        self._expires: float = 0.0
        self._closed = False
        # 请求内创建的实例由请求级中间件在响应后显式关闭；非请求路径靠 __del__
        try:
            from app.core.resources import register
            register(self)
        except ImportError:  # 精简环境未带 resources 模块
            pass

    def close(self) -> None:
        """释放底层连接池（幂等）。"""
        if not self._closed:
            self._closed = True
            self._http.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # noqa: BLE001  解释器关闭阶段属性可能已清空
            pass

    # ---------------- OAuth 2.0 设备码流 ----------------

    def start_device_flow(self) -> dict[str, Any]:
        if not self.s.ms_client_id:
            raise AuthError("未配置 MS_CLIENT_ID（见 .env / docs/06-Azure应用注册指南.md）")
        r = self._http.post(
            f"https://login.microsoftonline.com/{self.s.ms_tenant}/oauth2/v2.0/devicecode",
            data={"client_id": self.s.ms_client_id, "scope": " ".join(SCOPES)})
        if r.status_code != 200:
            raise AuthError(f"devicecode 失败: {r.text[:200]}")
        return r.json()  # device_code/user_code/verification_url/expires_in/interval

    def complete_device_flow(self, device_code: str,
                             timeout: int = 900, interval: int = 5) -> dict[str, Any]:
        """轮询直到用户在浏览器完成授权；成功后令牌入 keyring。"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = self._http.post(
                f"https://login.microsoftonline.com/{self.s.ms_tenant}/oauth2/v2.0/token",
                data={"client_id": self.s.ms_client_id,
                      "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                      "device_code": device_code})
            j = r.json()
            err = j.get("error")
            if err == "authorization_pending":
                time.sleep(interval)
                continue
            if err == "slow_down":
                interval += 5
                time.sleep(interval)
                continue
            if err:
                raise AuthError(f"设备码授权失败: {err}: {j.get('error_description', '')[:200]}")
            return self._store_tokens(j)
        raise AuthError("设备码授权超时（15 分钟）")

    def _store_tokens(self, j: dict[str, Any]) -> dict[str, Any]:
        # 刷新令牌是命脉，最先落库；访问令牌只是缓存，失败不致命
        security.set_secret(security.K_MS_REFRESH, j["refresh_token"])
        exp = time.time() + int(j.get("expires_in", 3600)) - 120
        try:
            security.set_secret(security.K_MS_ACCESS, j["access_token"])
            security.set_secret(security.K_MS_EXPIRES, str(exp))
        except Exception:
            pass  # 缓存失败可接受：下次用刷新令牌换新
        self._access, self._expires = j["access_token"], exp
        return j

    def has_refresh_token(self) -> bool:
        return bool(security.get_secret(security.K_MS_REFRESH))

    def get_access_token(self) -> str:
        if self._access and time.time() < self._expires:
            return self._access
        cached = security.get_secret(security.K_MS_ACCESS)
        try:
            exp = float(security.get_secret(security.K_MS_EXPIRES) or 0)
        except ValueError:
            exp = 0.0
        if cached and time.time() < exp:
            self._access, self._expires = cached, exp
            return cached
        return self._refresh()

    def _force_refresh(self) -> str:
        self._access, self._expires = None, 0.0
        return self._refresh()

    def _refresh(self) -> str:
        rt = security.get_secret(security.K_MS_REFRESH)
        if not rt:
            raise AuthError("未授权——请先运行 auth-microsoft")
        if not self.s.ms_client_id:
            # 安装版没有 .env 时会走到这：别让 AADSTS900144 吓到用户
            raise AuthError("未配置 Microsoft 应用 ID——设置页「集成」里填写后立即生效")
        r = self._http.post(
            f"https://login.microsoftonline.com/{self.s.ms_tenant}/oauth2/v2.0/token",
            data={"client_id": self.s.ms_client_id, "grant_type": "refresh_token",
                  "refresh_token": rt, "scope": " ".join(SCOPES)})
        if r.status_code != 200:
            raise AuthError(f"刷新令牌失败（需重新授权）: {r.text[:200]}")
        return self._store_tokens(r.json())["access_token"]

    def logout(self) -> None:
        for k in (security.K_MS_REFRESH, security.K_MS_ACCESS, security.K_MS_EXPIRES):
            security.delete_secret(k)
        self._access, self._expires = None, 0.0

    # ---------------- Graph 调用 ----------------

    def _g(self, method: str, path: str, json_body: dict | None = None,
           refresh_retry: bool = True) -> httpx.Response:
        url = path if path.startswith("http") else f"{GRAPH}{path}"
        r = self._http.request(
            method, url, json=json_body,
            headers={"Authorization": f"Bearer {self.get_access_token()}"},
            params=None if method == "GET" or json_body is not None else {})
        if r.status_code == 401 and refresh_retry:
            self._force_refresh()  # 真正强制刷新（绕过 keyring 缓存）
            return self._g(method, path, json_body, refresh_retry=False)
        if r.status_code == 429:
            wait = float(r.headers.get("Retry-After", "5"))
            time.sleep(min(wait, 30))
            return self._g(method, path, json_body, refresh_retry=False)
        if r.status_code >= 400:
            raise GraphError(r.status_code, r.text[:300])
        return r

    # ---------------- To Do ----------------

    def list_lists(self) -> list[dict[str, Any]]:
        """全部 To Do 列表（任务中心枚举用）。"""
        return self._g("GET", "/me/todo/lists").json().get("value", [])

    def ensure_list(self, name: str) -> str:
        """解析目标列表：name 为空 = 系统默认列表（defaultList，客户端显示「任务」）；
        非空 = 按名称查找专用列表，不存在才创建。

        注意：自定义列表的 wellknownListName 实测见过三种值：""（组织账号）、
        JSON null、以及字符串 "none"（个人账号，最坑）——三种都视为非知名列表。
        """
        for lst in self.list_lists():
            wk = lst.get("wellknownListName")
            is_custom = wk in ("", None, "none")
            if not name and wk == "defaultList":
                return lst["id"]
            if name and is_custom and lst.get("displayName") == name:
                return lst["id"]
        if not name:
            raise GraphError(404, "未找到系统默认列表（defaultList）")
        r = self._g("POST", "/me/todo/lists", {"displayName": name})
        return r.json()["id"]

    def create_task(self, list_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        r = self._g("POST", f"/me/todo/lists/{list_id}/tasks", payload)
        return r.json()

    def update_task(self, list_id: str, task_id: str,
                    patch: dict[str, Any]) -> dict[str, Any]:
        r = self._g("PATCH", f"/me/todo/lists/{list_id}/tasks/{task_id}", patch)
        return r.json()

    def get_task(self, list_id: str, task_id: str) -> dict[str, Any]:
        return self._g("GET", f"/me/todo/lists/{list_id}/tasks/{task_id}").json()

    def delete_task(self, list_id: str, task_id: str) -> None:
        self._g("DELETE", f"/me/todo/lists/{list_id}/tasks/{task_id}")

    # ---------------- 清单项（AI 学习计划 FR-6 用）----------------

    def list_checklist_items(self, list_id: str, task_id: str) -> list[dict[str, Any]]:
        return self._g(
            "GET", f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems"
        ).json().get("value", [])

    def add_checklist_item(self, list_id: str, task_id: str,
                           display_name: str) -> dict[str, Any]:
        r = self._g("POST", f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems",
                    {"displayName": display_name[:255]})
        return r.json()

    def delete_checklist_item(self, list_id: str, task_id: str,
                              item_id: str) -> None:
        self._g("DELETE",
                f"/me/todo/lists/{list_id}/tasks/{task_id}/checklistItems/{item_id}")

    def list_tasks(self, list_id: str) -> list[dict[str, Any]]:
        return self._g("GET", f"/me/todo/lists/{list_id}/tasks").json().get("value", [])

    def tasks_delta(self, list_id: str, delta_link: str | None = None
                    ) -> tuple[list[dict[str, Any]], str | None]:
        """delta query：返回 (变更项, 新 deltaLink)。首次全量，之后仅变更/删除(@removed)。"""
        url = delta_link or f"/me/todo/lists/{list_id}/tasks/delta"
        items: list[dict[str, Any]] = []
        for _ in range(10):  # 翻页防御上限
            j = self._g("GET", url).json()
            items.extend(j.get("value", []))
            if "@odata.nextLink" in j:
                url = j["@odata.nextLink"]
                continue
            return items, j.get("@odata.deltaLink")
        return items, None
