# 部署说明 · AccelJoy 官网

本仓库包含**网站源码**与**邮件服务**两部分，交付方可根据服务器能力二选一。

```
acceljoy/
├── deploy-static/     ← 已构建好的成品（直接扔服务器即可，无需 Node 构建）
├── server/            ← 联系表单邮件服务（需要 Node 20.6+）
├── src/               ← 网站源码（React + Vite + TypeScript）
└── public/            ← 静态资源原图
```

---

## 路线 A：只部署网站（最快，5 分钟）

**适合**：只需要官网能打开；联系表单暂用「拉起访客邮件客户端」兜底。

1. 把 `deploy-static/` 里的**全部内容**上传到网站根目录（例如 `/var/www/acceljoy`）
2. Nginx 指向该目录即可：

```nginx
server {
    listen 80;
    server_name 你的域名;

    root /var/www/acceljoy;
    index index.html;

    # 单页应用路由回退
    location / {
        try_files $uri $uri/ /index.html;
    }

    location /assets/ {
        expires 30d;
        add_header Cache-Control "public, immutable";
    }
}
```

3. `nginx -t && nginx -s reload`，浏览器访问域名验证

> ⚠️ **必须用 HTTP 服务访问，不能双击 index.html 打开。** 页面使用 ES Module，浏览器在 `file://` 协议下会因跨域策略拒绝加载脚本，页面会白屏。

**验证**：打开首页 → 滚到底部 → 点邮箱 → 弹窗出现即正常。

---

## 路线 B：网站 + 邮件服务（表单真能发邮件）

**适合**：希望访客在官网表单点"发送"后，邮件直接进收件箱。

**环境要求**：Node.js ≥ 20.6（`node -v` 确认）、Nginx、可选 pm2。

### 步骤

```bash
# 1. 网站静态文件
mkdir -p /var/www/acceljoy
cp -r deploy-static/* /var/www/acceljoy/

# 2. 邮件服务
mkdir -p /opt/acceljoy-mailer
cp -r server/* /opt/acceljoy-mailer/
cd /opt/acceljoy-mailer && npm ci --omit=dev

# 3. 配置环境变量
cp .env.example .env
vim .env
#   MAIL_USER   = 发件 QQ 邮箱（需开通 SMTP 服务）
#   MAIL_PASS   = QQ 邮箱授权码（16 位，不是登录密码）
#   MAIL_TO     = 接收留言的邮箱
#   ALLOW_ORIGIN= https://你的域名,https://www.你的域名

# 4. 启动
npm start                 # 前台试跑，看到 "SMTP 验证通过 OK" 即为成功
# 或守护进程
npm i -g pm2 && pm2 start ecosystem.config.js && pm2 save && pm2 startup
```

### Nginx 反向代理

在路线 A 的 `server` 块内追加（完整示例见 `server/nginx.example.conf`）：

```nginx
location /api/ {
    proxy_pass http://127.0.0.1:8787;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 64k;
}
```

**验证**：

```bash
curl http://127.0.0.1:8787/api/health       # {"ok":true,...}
curl -X POST https://你的域名/api/contact \
  -H 'Content-Type: application/json' \
  -d '{"name":"部署测试","email":"test@example.com","message":"联调"}'
# 返回 {"ok":true} 且收件箱收到邮件 = 链路打通
```

### 修改源码后重新构建

```bash
npm install
npm run build
rm -rf deploy-static && cp -r dist deploy-static
```

---

## 安全须知

| 事项 | 说明 |
|---|---|
| `.env` 不进仓库 | 已在 `.gitignore` 排除；服务器上手动创建，切勿提交 |
| 授权码保密 | 授权码等于邮箱发信权，泄露后请立即在 QQ 邮箱重新生成 |
| `ALLOW_ORIGIN` | 上线后务必改为真实域名，避免任意站点调用你的邮件服务 |
| 限流 | 服务内置每 IP 每分钟 5 封限制，防止被刷爆邮箱 |

---

## 自动部署（GitHub Pages，可选）

仓库已含 `.github/workflows/deploy.yml`：推送到 `main` 分支时自动 `npm run build` 并发布到 GitHub Pages。若使用自有服务器部署，可忽略或删除该文件。
