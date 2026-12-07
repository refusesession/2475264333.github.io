# AccelJoy 官网 · 邮件服务部署指南

官网联系表单的"邮差"：接收表单提交 → 通过 QQ 邮箱 SMTP 发到收件箱。

```
访客浏览器 ──表单──▶ Nginx ──/api/contact──▶ mailer(Node) ──SMTP──▶ QQ 邮箱 ──▶ your_inbox@qq.com
                        │
                        └── 静态文件(官网 dist/) ── 直接返回
```

## 一、环境要求

| 项目 | 要求 |
|---|---|
| Node.js | **20.6 或更高**（`node -v` 查看；需要 `--env-file` 原生支持） |
| 进程守护 | pm2（推荐）或 systemd |
| Web 服务器 | Nginx（配置示例见 `nginx.example.conf`） |

## 二、首次部署（5 步）

```bash
# 1. 把 mailer 目录上传到服务器，例如 /opt/mailer
cd /opt/mailer

# 2. 安装依赖
npm ci --omit=dev

# 3. 配置环境变量（复制模板后填写）
cp .env.example .env
vim .env
#   MAIL_USER   发件 QQ 邮箱
#   MAIL_PASS   SMTP 授权码（16 位，非登录密码）
#   MAIL_TO     收件邮箱
#   ALLOW_ORIGIN  真实官网域名，如 https://www.acceljoy.com,https://acceljoy.com

# 4. 验证能否连通 SMTP（必须通过，否则后面全白搭）
node --env-file=.env -e "
const t=require('nodemailer').createTransport({host:'121.14.22.61',name:'smtp.qq.com',port:465,secure:true,tls:{servername:'smtp.qq.com'},auth:{user:process.env.MAIL_USER,pass:process.env.MAIL_PASS}});
t.verify(e=>{console.log(e?'SMTP 验证失败: '+e.message:'SMTP 验证通过 OK');process.exit(e?1:0)})"
# 若报 ETIMEOUT，用 nslookup smtp.qq.com 查最新 IP，在 .env 加一行 SMTP_IP=新IP

# 5. 用 pm2 启动并设置开机自启
npm i -g pm2
pm2 start ecosystem.config.js
pm2 save
pm2 startup   # 按屏幕提示执行它输出的那条命令
```

## 三、配置 Nginx

```bash
cp nginx.example.conf /etc/nginx/conf.d/acceljoy.conf
# 编辑：替换域名、root 路径（指向官网 dist 目录）
vim /etc/nginx/conf.d/acceljoy.conf
nginx -t && nginx -s reload
```

> 官网静态文件（`dist/` 目录内容）放到 Nginx 的 `root` 下即可。
> 部署在子目录时，构建时已使用相对路径 `base: './'`，可直接放在任意目录。

## 四、验证

```bash
# 服务存活
curl http://127.0.0.1:8787/api/health
# 期望：{"ok":true,"smtp":true,"to":"your_inbox@qq.com"}

# 通过 Nginx 发一封测试邮件（替换为真实域名）
curl -X POST https://www.acceljoy.com/api/contact \
  -H "Content-Type: application/json" \
  -d '{"name":"部署测试","email":"test@example.com","phone":"","message":"这是一封部署验证邮件"}'
# 期望：{"ok":true}  然后去 your_inbox@qq.com 查收
```

## 五、日常维护

```bash
pm2 status          # 查看状态（应为 online）
pm2 logs mailer     # 看实时日志
pm2 restart mailer  # 改了 .env 后重启生效
pm2 stop mailer     # 停止
tail -f server.log  # 发信记录（每封邮件一行）
```

## 六、安全说明

- `.env` 含授权码，**已排除在 Git 之外**（`.gitignore`），切勿提交
- mailer 只监听 `127.0.0.1`，外网无法直接访问，只能经 Nginx 转发
- 授权码泄露应对：QQ 邮箱 → 设置 → 账户 → 删除该授权码并重新生成，更新 `.env` 后 `pm2 restart mailer`
- 限流：同一 IP 每分钟最多 5 封；蜜罐字段过滤机器人

## 七、常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 启动报 "SMTP 验证失败 535" | 授权码错误或未开通 SMTP 服务 | 重新生成授权码填入 `MAIL_PASS` |
| 启动报 "queryA ETIMEOUT" | 服务器 DNS 解析 smtp.qq.com 超时 | `.env` 加 `SMTP_IP=121.14.22.61`（或 nslookup 查最新 IP） |
| 官网提交返回 CORS 错误 | `ALLOW_ORIGIN` 不含官网域名 | 改成真实域名，重启 mailer |
| 邮件进垃圾箱 | 发件频率/内容触发 QQ 过滤 | 在收件箱把发件人加入白名单 |
