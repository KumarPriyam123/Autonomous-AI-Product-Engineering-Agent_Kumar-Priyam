import { useMutation, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowUp, Bug, Lightbulb, PhoneOff, Scale, Sparkles, Wrench } from 'lucide-react'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Kbd, Textarea } from '@/components/ui'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'

const EXAMPLES = [
  { icon: Bug, label: 'Ambiguous bug', text: 'The collection dashboard is showing incorrect numbers.' },
  { icon: Lightbulb, label: 'Ambiguous requirement', text: 'We need AI to improve agent productivity.' },
  { icon: PhoneOff, label: 'Misleading report', text: 'The system is not allowing agents to call customers after 7 PM. Please fix this.' },
  { icon: Scale, label: 'Conflicting ask', text: 'Finance needs the collection report as a real-time Excel export, not the daily CSV.' },
  { icon: Wrench, label: 'Numbers not matching', text: 'EMI schedule totals are not matching the loan amount for some customers.' },
]

export default function NewCase() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  const create = useMutation({
    mutationFn: (msg: string) => api.createCase(msg),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ['cases'] })
      navigate(`/cases/${c.id}`)
    },
    onError: (e) => toast.error((e as Error).message),
  })

  const submit = () => {
    if (text.trim().length >= 3) create.mutate(text.trim())
  }

  return (
    <div className="relative h-full overflow-y-auto">
      <div className="bg-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_50%_0%,black,transparent_60%)]" />
      <div className="pointer-events-none absolute left-1/2 top-[-180px] h-[360px] w-[720px] -translate-x-1/2 rounded-full bg-brand/15 blur-[110px]" />

      <div className="relative mx-auto flex max-w-[760px] flex-col px-6 pb-16 pt-[12vh]">
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="text-center">
          <div className="mx-auto mb-4 inline-flex items-center gap-2 rounded-full border border-line-strong bg-surface px-3 py-1 text-[12px] text-fg-muted">
            <Sparkles className="h-3.5 w-3.5 text-brand-ink" /> Describe it the way you'd tell a colleague
          </div>
          <h1 className="text-[34px] font-semibold tracking-[-0.025em]">
            What's getting in your way, {user?.name.split(' ')[0]}?
          </h1>
          <p className="mx-auto mt-3 max-w-lg text-[15px] leading-relaxed text-fg-muted">
            No forms or templates. The agent asks only what it can't find out on its own, then investigates, fixes or
            writes the PRD, and keeps you posted until it's done.
          </p>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.08 }}
          className="mt-10 rounded-2xl border border-line-strong bg-surface p-2 shadow-[var(--shadow-glow)]"
        >
          <Textarea
            ref={ref}
            autoFocus
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit()
            }}
            placeholder="e.g. Customers in Jaipur stopped getting WhatsApp reminders since last week…"
            className="border-0 bg-transparent text-[15.5px] focus:ring-0"
          />
          <div className="flex items-center justify-between px-2 pb-1">
            <span className="flex items-center gap-1.5 text-[12px] text-fg-subtle"><Kbd>Ctrl</Kbd><Kbd>Enter</Kbd> to send</span>
            <Button onClick={submit} loading={create.isPending} disabled={text.trim().length < 3} icon={<ArrowUp className="h-4 w-4" />}>
              Start
            </Button>
          </div>
        </motion.div>

        <div className="mt-8">
          <div className="mb-3 text-center text-[12px] font-medium uppercase tracking-[0.08em] text-fg-subtle">Try a scenario</div>
          <div className="grid gap-2 sm:grid-cols-2">
            {EXAMPLES.map((ex, i) => (
              <motion.button
                key={ex.label}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.15 + i * 0.04 }}
                onClick={() => {
                  setText(ex.text)
                  ref.current?.focus()
                }}
                className="group flex items-start gap-3 rounded-xl border border-line bg-surface/70 px-3.5 py-3 text-left transition-all hover:border-brand/35 hover:bg-surface-2"
              >
                <ex.icon className="mt-0.5 h-4 w-4 shrink-0 text-fg-subtle group-hover:text-brand-ink" />
                <div>
                  <div className="text-[12px] font-medium text-fg-muted">{ex.label}</div>
                  <div className="mt-0.5 text-[13px] leading-snug text-fg-subtle group-hover:text-fg-muted">"{ex.text}"</div>
                </div>
              </motion.button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
