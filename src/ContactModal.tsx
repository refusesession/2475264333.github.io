import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useLang } from './lang'

type Status = 'idle' | 'sending' | 'sent' | 'error'

interface Props {
  open: boolean
  onClose: () => void
  /** 关闭后把焦点还给它（无障碍礼仪） */
  returnFocusTo: React.RefObject<HTMLElement | null>
}

const COMPANY_MAIL = 'info@acceljoy.com'

/**
 * 联系我们弹窗：左侧品牌面板 + 右侧表单。
 * 提交策略：
 *  1. 配置了 VITE_FORMSPREE_ENDPOINT → POST 到 Formspree（静态站的"邮局代寄"）
 *  2. 未配置 → 降级为 mailto:（拉起访客本地邮件客户端，内容已预填）
 */
export function ContactModal({ open, onClose, returnFocusTo }: Props) {
  const { t } = useLang()
  const m = t.contact.modal

  const [status, setStatus] = useState<Status>('idle')
  const dialogRef = useRef<HTMLDivElement>(null)
  const firstFieldRef = useRef<HTMLInputElement>(null)
  const lastFocused = useRef<HTMLElement | null>(null)

  // ---- 打开 / 关闭的生命周期 ----
  useEffect(() => {
    if (!open) return
    lastFocused.current = document.activeElement as HTMLElement | null
    setStatus('idle')

    // 锁住背景滚动
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    // 焦点落到第一个输入框
    const timer = window.setTimeout(() => firstFieldRef.current?.focus(), 60)

    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
        return
      }
      // 简易焦点陷阱：Tab / Shift+Tab 只在弹窗内循环
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        )
        if (focusables.length === 0) return
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)

    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = prevOverflow
      // 焦点归还
      lastFocused.current?.focus?.()
      returnFocusTo.current?.focus?.()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  if (!open) return null

  // ---- 提交 ----
  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (status === 'sending') return
    const form = e.currentTarget
    const data = new FormData(form)
    const name = String(data.get('name') || '').trim()
    const email = String(data.get('email') || '').trim()
    const phone = String(data.get('phone') || '').trim()
    const message = String(data.get('message') || '').trim()
    const gotcha = String(data.get('_gotcha') || '')

    const formspree = import.meta.env.VITE_FORMSPREE_ENDPOINT as string | undefined

    // 路径 1：Formspree（配置了环境变量时）
    if (formspree) {
      try {
        setStatus('sending')
        const res = await fetch(formspree, {
          method: 'POST',
          headers: { Accept: 'application/json' },
          body: data,
        })
        if (res.ok) {
          setStatus('sent')
          form.reset()
        } else {
          setStatus('error')
        }
      } catch {
        setStatus('error')
      }
      return
    }

    // 路径 2：本站 /api/contact（服务器上由 mailer 处理，经 Nginx 反代）
    // 同源请求，无需 CORS；若 404 说明后端未部署（如静态托管），降级 mailto
    try {
      setStatus('sending')
      const res = await fetch('/api/contact', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, email, phone, message, _gotcha: gotcha }),
      })
      if (res.ok) {
        setStatus('sent')
        form.reset()
        return
      }
      if (res.status !== 404) {
        setStatus('error')
        return
      }
      // 404：后端不存在，继续走兜底
    } catch {
      // 网络错误：若已是 sending 状态，说明后端不可达，走兜底
    }

    // 路径 3：兜底——拉起访客本地邮件客户端
    const subject = encodeURIComponent(`[官网留言] ${name || '访客'} — ${phone || '无电话'}`)
    const body = encodeURIComponent(
      `姓名：${name}\n邮箱：${email}\n电话：${phone || '—'}\n\n${message}\n\n— 来自 acceljoy.com 联系表单`,
    )
    window.location.href = `mailto:${COMPANY_MAIL}?subject=${subject}&body=${body}`
    setStatus('sent')
  }

  return createPortal(
    <div
      className="modal-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className="contact-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="contact-modal-title"
        ref={dialogRef}
      >
        {/* 左侧品牌面板 */}
        <aside className="cm-brand">
          <p className="cm-brand-mark">{m.brand}</p>
          <h2 id="contact-modal-title">{m.title}</h2>
          <p className="cm-desc">{m.desc}</p>
          <a className="cm-mail-card" href={`mailto:${COMPANY_MAIL}`}>
            <span>{m.mailLabel}</span>
            <strong>{COMPANY_MAIL}</strong>
          </a>
        </aside>

        {/* 右侧表单 */}
        <div className="cm-form-wrap">
          <button className="cm-close" onClick={onClose} aria-label={m.close}>
            ×
          </button>

          {status === 'sent' ? (
            <div className="cm-success" role="status">
              <div className="cm-success-icon" aria-hidden="true">
                ✓
              </div>
              <p>{m.sent}</p>
              <button className="cm-send" onClick={onClose}>
                {m.close}
              </button>
            </div>
          ) : (
            <form className="cm-form" onSubmit={handleSubmit}>
              <div className="cm-row">
                <label className="cm-field">
                  <span className="cm-label">{m.name}</span>
                  <input
                    ref={firstFieldRef}
                    name="name"
                    type="text"
                    placeholder={m.namePh}
                    required
                    maxLength={60}
                    autoComplete="name"
                  />
                </label>
                <label className="cm-field">
                  <span className="cm-label">{m.email}</span>
                  <input
                    name="email"
                    type="email"
                    placeholder={m.emailPh}
                    required
                    maxLength={120}
                    autoComplete="email"
                  />
                </label>
              </div>

              <label className="cm-field">
                <span className="cm-label">{m.phone}</span>
                <input
                  name="phone"
                  type="tel"
                  placeholder={m.phonePh}
                  maxLength={30}
                  autoComplete="tel"
                />
              </label>

              <label className="cm-field">
                <span className="cm-label">{m.msg}</span>
                <textarea
                  name="message"
                  placeholder={m.msgPh}
                  rows={6}
                  required
                  maxLength={2000}
                />
              </label>

              {/* 蜜罐：视觉隐藏，人类不填、机器人会填；服务端填了即丢弃 */}
              <input
                className="cm-gotcha"
                type="text"
                name="_gotcha"
                tabIndex={-1}
                autoComplete="off"
                aria-hidden="true"
              />

              {status === 'error' && (
                <p className="cm-error" role="alert">
                  {m.failed}
                </p>
              )}

              <button className="cm-send" type="submit" disabled={status === 'sending'}>
                {status === 'sending' ? m.sending : m.send}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>,
    document.body,
  )
}
