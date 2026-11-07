# Azure 应用注册指南（Microsoft To Do 授权前置）

> 一次性操作，约 3 分钟，免费。目的：获取 `MS_CLIENT_ID`，让 StudySync AI 能通过**设备码流**访问你自己的 To Do。
> 设备码流**不需要**重定向 URI、不需要客户端密码、不需要管理员审批。

## 步骤

1. **打开 [portal.azure.com](https://portal.azure.com)**，用你的 Microsoft 账号登录（个人账号 outlook/hotmail 或学校组织账号均可）。

2. 左侧搜索 **「应用注册」(App registrations)** → 点 **「新注册」(New registration)**：
   - 名称：`StudySync AI`
   - 受支持的帐户类型：选 **「任何组织目录中的帐户和个人 Microsoft 帐户」**（对应 `.env` 里 `MS_TENANT=common`）
   - 重定向 URI：**留空**
   - 点「注册」

3. 注册完成后进入概述页，复制 **「应用程序(客户端) ID」**（一串 GUID）。

4. 左侧菜单 **「API 权限」** → 「添加权限」→ **Microsoft Graph** → **「委托的权限」(Delegated)** → 勾选 **`Tasks.ReadWrite`** → 添加。
   （默认已有的 `User.Read` 不用管；个人账号无需管理员同意。）

5. 把 client ID 写入后端配置：
   ```
   # D:\头脑风暴\StudySync-AI\backend\.env
   MS_CLIENT_ID=粘贴你的GUID
   ```

6. 开始授权：
   ```
   cd D:\头脑风暴\StudySync-AI\backend
   .venv\Scripts\python -m app.cli auth-microsoft
   ```
   按提示在浏览器打开 microsoft.com/devicelogin，输入终端显示的代码，登录并确认。

## 安全说明

- client ID **不是**秘密（它只是标识，配合设备码流使用无泄露风险），可以出现在 .env；真正的访问令牌只存在你本机的 Windows 凭据管理器里。
- 该应用只能在你登录授权后访问**你自己的** To Do（委托权限的天然边界）。
