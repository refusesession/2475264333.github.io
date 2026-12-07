// AccelJoy 官网 · 联系表单邮件服务（生产版）
//
// 职责：接收官网表单 POST /api/contact → 通过 QQ 邮箱 SMTP 发送到收件箱
// 原理：浏览器禁止直连 SMTP，所以需要这个"中间人"服务
//
// 环境变量（全部必填，除 PORT）：
//   MAIL_USER   发件 QQ 邮箱，如 your_sender@qq.com
//   MAIL_PASS   QQ 邮箱 SMTP 授权码（不是登录密码，16 位）
//   MAIL_TO     收件邮箱（官网留言发到哪）
//   PORT        监听端口，默认 8787
//   ALLOW_ORIGIN 允许的官网域名（CORS），多个用逗号分隔；* 表示不限制
//
// 启动：node --env-file=.env server.js   （Node 20.6+）
// 或 pm2：pm2 start ecosystem.config.js

const express = require('express')
const cors = require('cors')
const nodemailer = require('nodemailer')
const fs = require('fs')
const path = require('path')

// ---------- 日志：stdout + 文件双写（容器/后台环境下 stdout 可能丢） ----------
const LOG_FILE = path.join(__dirname, 'server.log')
function log(...a) {
  const line = `[${new Date().toISOString()}] ${a.join(' ')}`
  console.log(line)
  try {
    // 超过 5MB 自动轮转，防止日志无限增长
    try {
      if (fs.statSync(LOG_FILE).size > 5 * 1024 * 1024) {
        fs.renameSync(LOG_FILE, LOG_FILE + '.' + Date.now())
      }
    } catch {}
    fs.appendFileSync(LOG_FILE, line + '\n')
  } catch {}
}

// ---------- 配置 ----------
const MAIL_USER = process.env.MAIL_USER
const MAIL_PASS = process.env.MAIL_PASS
const MAIL_TO = process.env.MAIL_TO
const PORT = Number(process.env.PORT || 8787)
const ALLOW_ORIGIN = process.env.ALLOW_ORIGIN || '*'

if (!MAIL_USER || !MAIL_PASS || !MAIL_TO) {
  log('[mailer] 缺少 MAIL_USER / MAIL_PASS / MAIL_TO 环境变量，退出')
  process.exit(1)
}

// ---------- SMTP ----------
// QQ 邮箱 465 端口为隐式 TLS（连上即加密），secure: true
// 用 IP 直连 + name/servername 指定主机名：某些机器的 c-ares DNS 解析 smtp.qq.com 会超时，
// 直接给 IP 可绕过；TLS 证书校验仍按 servername 进行，安全性不受影响。
// 若 QQ 更换 IP 导致连不上，可用 `nslookup smtp.qq.com` 查最新地址替换。
const QQ_SMTP_IP = process.env.SMTP_IP || '121.14.22.61'
const transporter = nodemailer.createTransport({
  host: QQ_SMTP_IP,
  name: 'smtp.qq.com',
  port: 465,
  secure: true,
  tls: { servername: 'smtp.qq.com' },
  auth: { user: MAIL_USER, pass: MAIL_PASS },
  connectionTimeout: 15000,
  greetingTimeout: 15000,
  socketTimeout: 20000,
  pool: true, // 连接池：复用 SMTP 连接，连续发信更快
  maxConnections: 2,
  maxMessages: 20,
})

// ---------- 应用 ----------
const app = express()
app.disable('x-powered-by')
app.set('trust proxy', 1) // 在 Nginx 后面正确获取访客 IP

const originList = ALLOW_ORIGIN.split(',').map((s) => s.trim()).filter(Boolean)
app.use(
  cors({
    origin(origin, cb) {
      if (!origin || originList.includes('*') || originList.includes(origin)) return cb(null, true)
      cb(new Error('CORS not allowed'))
    },
    methods: ['POST', 'GET'],
  }),
)
app.use(express.json({ limit: '32kb' }))

// 限流：同一 IP 每分钟最多 5 封
const hits = new Map()
setInterval(() => {
  const now = Date.now()
  for (const [k, arr] of hits) {
    const left = arr.filter((t) => now - t < 60_000)
    if (left.length) hits.set(k, left)
    else hits.delete(k)
  }
}, 60_000).unref()

function rateLimit(req, res, next) {
  const key = req.ip || 'unknown'
  const now = Date.now()
  const arr = (hits.get(key) || []).filter((t) => now - t < 60_000)
  if (arr.length >= 5) {
    log(`[mailer] 限流触发 ip=${key}`)
    return res.status(429).json({ ok: false, error: 'too_many' })
  }
  arr.push(now)
  hits.set(key, arr)
  next()
}

const esc = (s) =>
  String(s || '').replace(/[<>&"]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' }[c]))

app.get('/api/health', (req, res) => {
  res.json({ ok: true, smtp: transporter.isIdle(), to: MAIL_TO })
})

app.post('/api/contact', rateLimit, async (req, res) => {
  const { name, email, phone, message, _gotcha } = req.body || {}

  // 蜜罐字段：人类看不见，机器人会填；填了就静默丢弃
  if (_gotcha) return res.json({ ok: true })

  if (!name || !email || !message) {
    return res.status(400).json({ ok: false, error: 'missing_fields' })
  }
  if (String(message).length > 2000 || String(name).length > 60 || String(email).length > 120) {
    return res.status(400).json({ ok: false, error: 'too_long' })
  }

  const when = new Date().toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
  const html = `
    <div style="font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:560px;margin:0 auto;padding:24px;color:#1a1c1e">
      <h2 style="margin:0 0 16px;font-size:20px;color:#149a89">官网新留言 · AccelJoy Tech</h2>
      <table style="width:100%;border-collapse:collapse;font-size:15px;line-height:1.7">
        <tr><td style="width:90px;color:#8a9096;padding:6px 0">姓名</td><td style="padding:6px 0;font-weight:600">${esc(name)}</td></tr>
        <tr><td style="color:#8a9096;padding:6px 0">邮箱</td><td style="padding:6px 0"><a href="mailto:${esc(email)}" style="color:#149a89">${esc(email)}</a></td></tr>
        <tr><td style="color:#8a9096;padding:6px 0">电话</td><td style="padding:6px 0">${esc(phone) || '—'}</td></tr>
        <tr><td style="color:#8a9096;padding:6px 0">来源</td><td style="padding:6px 0">${esc(req.headers.referer || '—')} · IP ${esc(req.ip)}</td></tr>
      </table>
      <div style="margin-top:18px;padding:16px 18px;background:#f7f5f0;border-left:3px solid #149a89;border-radius:6px;white-space:pre-wrap;font-size:15px;line-height:1.8">${esc(message)}</div>
      <p style="margin-top:20px;font-size:12px;color:#8a9096">时间：${when}（北京时间）</p>
    </div>
  `

  try {
    await transporter.sendMail({
      from: `AccelJoy 官网 <${MAIL_USER}>`,
      to: MAIL_TO,
      replyTo: email, // 收件人点"回复"直接回到访客邮箱
      subject: `【官网留言】${name}${phone ? ` · ${phone}` : ''}`,
      text: `姓名：${name}\n邮箱：${email}\n电话：${phone || '—'}\n来源：${req.headers.referer || '—'}\n\n${message}\n\n时间：${when}`,
      html,
    })
    log(`[mailer] OK name="${name}" email=<${email}> -> ${MAIL_TO}`)
    res.json({ ok: true })
  } catch (err) {
    log(`[mailer] FAIL ${err.message}`)
    res.status(500).json({ ok: false, error: 'send_failed' })
  }
})

// ---------- 启动 ----------
let server
transporter.verify((err) => {
  if (err) {
    log(`[mailer] SMTP 验证失败：${err.message}（请检查 MAIL_USER / MAIL_PASS 授权码）`)
    process.exit(1)
  }
  server = app.listen(PORT, '127.0.0.1', () => {
    log(`[mailer] SMTP 验证通过 OK  监听 http://127.0.0.1:${PORT}  发件 ${MAIL_USER} -> 收件 ${MAIL_TO}`)
  })
})

// 优雅退出：收到 SIGINT/SIGTERM 时先关服务再断 SMTP
function shutdown(signal) {
  log(`[mailer] 收到 ${signal}，正在关闭…`)
  if (server) server.close(() => transporter.close(() => process.exit(0)))
  else transporter.close(() => process.exit(0))
  setTimeout(() => process.exit(1), 5000).unref()
}
process.on('SIGINT', () => shutdown('SIGINT'))
process.on('SIGTERM', () => shutdown('SIGTERM'))
