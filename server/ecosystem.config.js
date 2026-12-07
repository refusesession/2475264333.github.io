// pm2 进程守护配置
// 启动：pm2 start ecosystem.config.js
// 开机自启：pm2 save && pm2 startup
// 常用：pm2 status / pm2 logs mailer / pm2 restart mailer

module.exports = {
  apps: [
    {
      name: 'mailer',
      script: 'server.js',
      cwd: __dirname,
      // Node 20.6+ 原生读取 .env，无需 dotenv
      node_args: '--env-file=.env',
      instances: 1, // 单实例即可（限流计数存在内存中，多实例会各算各的）
      autorestart: true,
      max_memory_restart: '200M',
      // 崩溃后不要疯狂重启：最多 10 次内间隔 1 分钟，超过则停止
      max_restarts: 10,
      min_uptime: '60s',
      error_file: './logs/error.log',
      out_file: './logs/out.log',
      merge_logs: true,
      time: true,
      env: {
        NODE_ENV: 'production',
      },
    },
  ],
}
